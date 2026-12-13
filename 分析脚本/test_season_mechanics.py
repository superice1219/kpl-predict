#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 全年赛程与赛事机制单元测试（仅标准库 unittest）

覆盖：
1. season_rules：2026 全年四大赛事时间轴、阶段识别、JSON 模板、年总积分与同分规则
2. predictor & elo_engine：BO1/BO3/BO5/BO7/BO9 比分分布与 ELO 结算（含 BO9 5:3 等）
3. tournament：常规赛卡位赛、通用 10 队季后赛双败、挑战者杯 32 队两轮单败、8 队双败+BO9总决赛
4. data_loader：常规赛第一轮动态分组、非积分淘汰赛段过滤、现有真实数据全链路回归
"""

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KPLDataLoader  # noqa: E402
from elo_engine import match_delta, series_win_prob  # noqa: E402
from predictor import predict_series, series_outcomes, wins_needed  # noqa: E402
from season_rules import (  # noqa: E402
    ANNUAL_CALENDAR_2026,
    EVENT_ANNUAL_FINALS,
    EVENT_CHALLENGER,
    EVENT_SPRING,
    EVENT_SUMMER,
    STAGE_CHALLENGER_DOUBLE,
    STAGE_CHALLENGER_SINGLE,
    STAGE_FINALS_ARENA,
    STAGE_FINALS_KNOCKOUT,
    STAGE_PLAYOFF,
    STAGE_REGULAR_R1,
    STAGE_REGULAR_R2,
    STAGE_REGULAR_R3,
    STAGE_SEAT_MATCH,
    build_stage_template,
    compute_annual_finals_standings,
    format_annual_calendar_markdown,
    get_annual_points,
    get_regular_promo_rules,
    identify_event_type,
    identify_stage_kind,
)
from tournament import (  # noqa: E402
    build_seat_match_pairs,
    double_elim_bracket,
    extract_playoff_seeds,
    kpl_playoff_double_elim,
    multi_round_single_elim,
    seat_match_prediction,
)


class TestSeasonRules(unittest.TestCase):
    def test_calendar_order_and_four_events(self):
        self.assertEqual(len(ANNUAL_CALENDAR_2026), 4)
        types = [e["event_type"] for e in ANNUAL_CALENDAR_2026]
        self.assertEqual(types, [EVENT_SPRING, EVENT_CHALLENGER, EVENT_SUMMER, EVENT_ANNUAL_FINALS])
        # 时间顺序递增
        starts = [e["start_date"] for e in ANNUAL_CALENDAR_2026]
        self.assertEqual(starts, sorted(starts))
        md = format_annual_calendar_markdown()
        self.assertIn("KPL 2026春季赛", md)
        self.assertIn("2026王者荣耀挑战者杯", md)
        self.assertIn("KPL 2026夏季赛", md)
        self.assertIn("KPL 2026年度总决赛", md)

    def test_stage_identification_and_templates(self):
        cases = [
            ("KPL 2026春季赛", "常规赛第一轮", EVENT_SPRING, STAGE_REGULAR_R1),
            ("KPL 2026春季赛", "常规赛第二轮", EVENT_SPRING, STAGE_REGULAR_R2),
            ("KPL 2026春季赛", "SA卡位赛", EVENT_SPRING, STAGE_SEAT_MATCH),
            ("KPL 2026春季赛", "常规赛第三轮", EVENT_SPRING, STAGE_REGULAR_R3),
            ("KPL 2026春季赛", "季后赛", EVENT_SPRING, STAGE_PLAYOFF),
            ("2026王者荣耀挑战者杯", "单败淘汰赛", EVENT_CHALLENGER, STAGE_CHALLENGER_SINGLE),
            ("2026王者荣耀挑战者杯", "双败淘汰赛", EVENT_CHALLENGER, STAGE_CHALLENGER_DOUBLE),
            ("KPL 2026夏季赛", "卡位赛", EVENT_SUMMER, STAGE_SEAT_MATCH),
            ("KPL 2026年度总决赛", "擂台赛", EVENT_ANNUAL_FINALS, STAGE_FINALS_ARENA),
            ("KPL 2026年度总决赛", "淘汰赛", EVENT_ANNUAL_FINALS, STAGE_FINALS_KNOCKOUT),
        ]
        for event, stage, exp_ev, exp_kind in cases:
            self.assertEqual(identify_event_type(event), exp_ev)
            self.assertEqual(identify_stage_kind(event, stage), exp_kind)
            tpl = build_stage_template(event, stage)
            self.assertEqual(tpl["赛事"], event)
            self.assertEqual(tpl["阶段"], stage)
            self.assertIn("赛制说明", tpl)

    def test_regular_r1_promo_rules(self):
        rules = get_regular_promo_rules(STAGE_REGULAR_R1, ["一组", "二组", "三组"])
        for g in ("一组", "二组", "三组"):
            self.assertEqual(rules[g][1], "S组")
            self.assertEqual(rules[g][2], "S组")
            self.assertEqual(rules[g][3], "A组")
            self.assertEqual(rules[g][4], "A组")
            self.assertEqual(rules[g][5], "B组")
            self.assertEqual(rules[g][6], "B组")

    def test_annual_points_and_tiebreaker(self):
        # 2026 年总积分核对（含挑杯季军40/殿军20 与 春/夏季军殿军同分）
        self.assertEqual(get_annual_points(EVENT_SPRING, 1), 100)
        self.assertEqual(get_annual_points(EVENT_SPRING, 3), 60)
        self.assertEqual(get_annual_points(EVENT_SPRING, 4), 60)
        self.assertEqual(get_annual_points(EVENT_CHALLENGER, 1), 85)
        self.assertEqual(get_annual_points(EVENT_CHALLENGER, 3), 40)
        self.assertEqual(get_annual_points(EVENT_CHALLENGER, 4), 20)
        self.assertEqual(get_annual_points(EVENT_CHALLENGER, 7), 0)
        self.assertEqual(get_annual_points(EVENT_SUMMER, 1), 120)
        self.assertEqual(get_annual_points(EVENT_SUMMER, 12), 10)
        self.assertEqual(get_annual_points(EVENT_SUMMER, 13), 0)

        # 构造 14 支 KPL 队 + 1 支非 KPL 挑杯队，验证总分、同分夏季赛优先与非 KPL 过滤
        kpl_teams = [f"队{i}" for i in range(1, 15)]
        # 队1: 春季冠(100) + 挑杯5(10) + 夏季3(80) = 190
        # 队2: 春季2(80) + 挑杯5(10) + 夏季2(100) = 190 → 同分但夏季赛第2 > 第3，队2排前！
        spring = {f"队{i}": i for i in range(1, 15)}
        challenger = {"队1": 5, "队2": 5, "非KPL战队": 1}
        summer = {"队2": 2, "队1": 3, "队3": 1}
        for i in range(4, 15):
            summer[f"队{i}"] = i

        board = compute_annual_finals_standings(spring, challenger, summer, kpl_teams=kpl_teams)
        names = [r["战队"] for r in board]
        self.assertNotIn("非KPL战队", names)
        self.assertEqual(board[0]["战队"], "队2")
        self.assertEqual(board[0]["总积分"], 190)
        self.assertEqual(board[1]["战队"], "队1")
        self.assertEqual(board[1]["总积分"], 190)
        self.assertEqual(board[0]["年总分组"], "大师组")
        self.assertEqual(board[5]["年总分组"], "大师组")
        self.assertEqual(board[6]["年总分组"], "精英组")
        self.assertEqual(board[11]["年总分组"], "精英组")
        self.assertEqual(board[12]["年总分组"], "未晋级")


class TestPredictorAndEloBO9(unittest.TestCase):
    def test_all_best_of_formats(self):
        for bo, expected_outcomes in [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]:
            self.assertEqual(wins_needed(bo), (bo + 1) // 2)
            outs = series_outcomes(1680, 1540, bo)
            self.assertEqual(len(outs), expected_outcomes)
            self.assertAlmostEqual(sum(o["prob"] for o in outs), 1.0, places=9)
            pred_ab = predict_series(1680, 1540, bo)
            pred_ba = predict_series(1540, 1680, bo)
            self.assertAlmostEqual(pred_ab["p_a"] + pred_ba["p_a"], 1.0, places=9)

    def test_bo9_elo_settlement_properties(self):
        # 5:3 双方零和且交换顺序对称
        d1, d2 = match_delta(1650, 1520, 5, 3)
        self.assertAlmostEqual(d1 + d2, 0.0, places=9)
        rd1, rd2 = match_delta(1520, 1650, 3, 5)
        self.assertAlmostEqual(d1, rd2, places=9)
        self.assertAlmostEqual(d2, rd1, places=9)
        # BO9 优势方胜率应高于 BO7/BO5（长局制降低爆冷概率）
        self.assertGreater(series_win_prob(1650, 1520, 9), series_win_prob(1650, 1520, 7))
        self.assertGreater(series_win_prob(1650, 1520, 7), series_win_prob(1650, 1520, 5))


class TestTournamentMechanics(unittest.TestCase):
    def test_seat_match_pairs_and_prediction(self):
        s = [{"战队": f"S{i}"} for i in range(1, 7)]
        a = [{"战队": f"A{i}"} for i in range(1, 7)]
        b = [{"战队": f"B{i}"} for i in range(1, 7)]
        pairs = build_seat_match_pairs(s, a, b)
        self.assertEqual(pairs["SA卡位赛"], [("S5", "A2"), ("S6", "A1")])
        self.assertEqual(pairs["AB卡位赛"], [("A5", "B2"), ("A6", "B1")])

        elo = {f"S{i}": 1600 for i in range(1, 7)}
        elo.update({f"A{i}": 1520 for i in range(1, 7)})
        elo.update({f"B{i}": 1420 for i in range(1, 7)})
        res = seat_match_prediction(
            pairs["SA卡位赛"], pairs["AB卡位赛"], elo,
            completed={frozenset(("S5", "A2")): "A2"},
        )
        self.assertEqual(res["去向概率"]["A2"]["S组"], 1.0)
        self.assertEqual(res["去向概率"]["S5"]["A组"], 1.0)
        for team, dest in res["去向概率"].items():
            self.assertAlmostEqual(dest["S组"] + dest["A组"] + dest["淘汰"], 1.0, places=9)

    def test_challenger_cup_32_team_single_elim(self):
        teams = [f"T{i:02d}" for i in range(1, 33)]
        pairs = [(teams[i], teams[i + 1]) for i in range(0, 32, 2)]
        elo = {t: 1700 - idx * 8 for idx, t in enumerate(teams)}
        sims = 10_000
        res = multi_round_single_elim(
            pairs, elo, [5, 7], sims=sims, rng=random.Random(42),
            real=[("T01", "T02", "T02")],  # 锁定一场首轮爆冷
        )
        self.assertEqual(sum(res["rounds"][0].values()), 16 * sims)
        self.assertEqual(sum(res["rounds"][1].values()), 8 * sims)
        self.assertEqual(res["rounds"][0].get("T02", 0), sims)
        self.assertEqual(res["rounds"][0].get("T01", 0), 0)

    def test_challenger_cup_8_team_double_elim_bo9_final(self):
        teams = [f"C{i}" for i in range(1, 9)]
        elo = {t: 1720 - idx * 25 for idx, t in enumerate(teams)}
        sims = 10_000
        res = double_elim_bracket(
            teams, elo, best_of=7, sims=sims, rng=random.Random(99), final_best_of=9
        )
        self.assertEqual(sum(res["champ"].values()), sims)
        self.assertEqual(sum(res["finalist"].values()), 2 * sims)
        self.assertEqual(sum(res["wb_final"].values()), 2 * sims)
        self.assertEqual(sum(res["lb_final"].values()), 2 * sims)

    def test_generic_10_team_playoff_double_elim(self):
        wb = ["S1", "S2", "S3", "S4"]
        lb1 = ["A1", "A2", "A3", "A4"]
        lb2 = ["S5", "S6"]
        elo = {t: 1650 - i * 15 for i, t in enumerate(wb + lb2 + lb1)}
        # 模拟同一对队伍在胜者组首轮和总决赛再次相遇（列表 real 按顺序消费）
        sims = 5_000
        res = kpl_playoff_double_elim(wb, lb1, lb2, elo, real=[], sims=sims, rng=random.Random(7))
        self.assertEqual(sum(res["champ"].values()), sims)
        self.assertEqual(sum(res["finalist"].values()), 2 * sims)


class TestDataLoaderAndRealRegression(unittest.TestCase):
    def test_regular_r1_dynamic_groups_in_temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpl = build_stage_template("KPL 2026春季赛", "常规赛第一轮")
            tpl["一组"]["队伍"] = ["A", "B"]
            tpl["二组"]["队伍"] = ["C", "D"]
            tpl["三组"]["队伍"] = ["E", "F"]
            tpl["历史比赛结果"] = [
                {"日期": "2026-01-14", "组别": "一组", "队伍1": "A", "队伍2": "B", "比分": "3:1"},
            ]
            p = Path(tmp) / "spring_r1.json"
            p.write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")

            loader = KPLDataLoader(tmp)
            loader.load(p)
            self.assertEqual(loader.get_standings_groups(), ["一组", "二组", "三组"])
            self.assertEqual(loader.get_team_group("C"), "二组")
            standings = loader.compute_standings()
            self.assertEqual(standings["一组"][0]["战队"], "A")
            self.assertEqual(standings["一组"][0]["积分"], 1)

    def test_existing_real_data_regression(self):
        data_dir = PROJECT_DIR / "数据"
        loader = KPLDataLoader(str(data_dir))

        # 含 数据/历史赛事/（2024–2026 完整 12 届四大赛事合并归档 + 跨届衰减）
        ratings_full, stages_full = loader.replay_elo(include_history=True)
        self.assertGreaterEqual(len(stages_full), 12)
        self.assertGreaterEqual(sum(len(rows) for _, _, rows in stages_full), 1127)
        self.assertTrue(len(ratings_full) > 0)

        # 验证季后赛 JSON 模板可动态解析 10 队种子
        playoff_tpl = build_stage_template("KPL 2026夏季赛", "季后赛")
        playoff_tpl["胜者组"]["队伍"] = [f"W{i}" for i in range(1, 5)]
        playoff_tpl["败者组"]["队伍"] = [f"L{i}" for i in range(1, 7)]
        wb, lb1, lb2 = extract_playoff_seeds(playoff_tpl)
        self.assertEqual(len(wb), 4)
        self.assertEqual(len(lb1), 4)
        self.assertEqual(len(lb2), 2)

    def test_kpl_analyze_inspect_all_stages_and_validation(self):
        from kpl_analyze import inspect_stage_file
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. 季后赛应自动联动 2 个引擎（双败概率 + 逐场比分）
            po = build_stage_template("KPL 2027春季赛", "季后赛")
            po["胜者组"]["队伍"] = ["A", "B", "C", "D"]
            po["败者组"]["队伍"] = ["E", "F", "G", "H", "I", "J"]
            po_p = root / "po.json"
            po_p.write_text(json.dumps(po, ensure_ascii=False), encoding="utf-8")
            po_info = inspect_stage_file(po_p)
            self.assertEqual(po_info["stage_kind"], STAGE_PLAYOFF)
            self.assertEqual(len(po_info["engines"]), 2)
            self.assertEqual(po_info["errors"], [])

            # 2. 阶段名留空但含 大师组/精英组 → 结构嗅探识别为年总擂台赛
            fa = {"赛事": "自定义赛事", "阶段": "", "大师组": {"队伍": ["A"]}, "精英组": {"队伍": ["B"]}, "历史比赛结果": [], "剩余赛程": []}
            fa_p = root / "fa.json"
            fa_p.write_text(json.dumps(fa, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(inspect_stage_file(fa_p)["stage_kind"], STAGE_FINALS_ARENA)

            # 3. 非法比分格式应被前置体检拦截
            bad = build_stage_template("KPL 2027春季赛", "常规赛第一轮")
            bad["一组"]["队伍"] = ["A", "B"]
            bad["历史比赛结果"] = [{"日期": "2027-01-15", "队伍1": "A", "队伍2": "B", "比分": "3-1"}]
            bad_p = root / "bad.json"
            bad_p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            self.assertTrue(len(inspect_stage_file(bad_p)["errors"]) > 0)

    def test_dashboard_backend_payloads(self):
        from dashboard_server import (
            compute_elo_history_payload,
            compute_head_to_head_predict,
            compute_stage_detail_payload,
            list_all_stages,
            list_reports,
        )
        stages = list_all_stages()
        self.assertGreaterEqual(len(stages), 13)
        detail = compute_stage_detail_payload(stages[0]["id"])
        self.assertIn("standings", detail)
        self.assertIn("matches", detail)
        elo_hist = compute_elo_history_payload()
        self.assertGreaterEqual(elo_hist["total_matches"], 1127)
        self.assertIn("当前 Top 5", elo_hist["presets"])
        pred = compute_head_to_head_predict("北京JDG", "北京WB", 7)
        self.assertAlmostEqual(pred["series_prob_a"] + pred["series_prob_b"], 100.0, places=1)
        self.assertEqual(len(pred["outcomes"]), 8)
        self.assertIsInstance(list_reports(), list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
