import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from data_loader import HISTORY_DIR_NAME, KPLDataLoader, canonical_event_key
from elo_engine import (
    BASE_ELO_KGL,
    BASE_ELO_KPL,
    BASE_ELO_OTHER,
    EVENT_DECAY,
    EloEngine,
    K_MAP,
    K_SERIES,
    STREAK_MODE_COUNT,
    STREAK_MODE_STRICT,
    TIER_KGL,
    TIER_KPL,
    TIER_OTHER,
    beta_binom_series_probs,
    elo_win_prob,
    map_win_prob,
    match_delta,
    series_win_prob,
)


class EloEngineTests(unittest.TestCase):
    def test_bo1_uses_hybrid_map_probability(self):
        q = map_win_prob(1600, 1400)
        self.assertAlmostEqual(q, elo_win_prob(1600, 1400))
        # BO1: N=1, sqrt(1/4)=0.5 => (K_SERIES + 2*K_MAP) * (1 - q)
        delta = (K_SERIES + 2.0 * K_MAP) * (1.0 - q)
        d1, d2 = match_delta(1600, 1400, 1, 0)
        self.assertAlmostEqual(d1, delta)
        self.assertAlmostEqual(d2, -delta)
        swapped = match_delta(1400, 1600, 0, 1)
        self.assertAlmostEqual(swapped[0], -delta)
        self.assertAlmostEqual(swapped[1], delta)

    def test_series_win_prob_increases_with_series_length(self):
        # 强队（+100 Map-ELO）在越长的系列赛中胜率严格单调递增，且各比分概率和恒为 1
        probs = [series_win_prob(1600, 1500, best_of=bo) for bo in (1, 3, 5, 7, 9)]
        for prev_p, next_p in zip(probs, probs[1:]):
            self.assertLess(prev_p, next_p)
        for n_win in (1, 2, 3, 4, 5):
            a_p, b_p = beta_binom_series_probs(0.62, n_win)
            self.assertAlmostEqual(sum(a_p) + sum(b_p), 1.0, places=12)

    def test_hybrid_update_symmetry_and_no_4_2_penalty(self):
        # 普通强队（+100 Map-ELO，BO7 赛前胜率约 77%）4:2 获胜应为正加分，不再倒扣
        d1, d2 = match_delta(1600, 1500, 4, 2)
        self.assertGreater(d1, 0.0)
        self.assertAlmostEqual(d1 + d2, 0.0, places=12)
        rd1, rd2 = match_delta(1500, 1600, 2, 4)
        self.assertAlmostEqual(d1, rd2, places=12)

    def test_strict_streak_resets_when_upset_role_changes(self):
        for mode, expected in [(STREAK_MODE_STRICT, [0, 1]), (STREAK_MODE_COUNT, [2, 1])]:
            with self.subTest(mode=mode):
                engine = EloEngine(streaks={'甲': [2, 0]}, streak_mode=mode)
                engine.seed('甲', 1700)
                engine.seed('乙', 1500)
                result = engine.settle('乙', '甲', 3, 1)
                self.assertTrue(result['upset'])
                self.assertEqual(engine.streaks['甲'], expected)

    def test_event_decay_only_shrinks_kpl_and_kgl_not_other(self):
        engine = EloEngine(event_decay=0.75)
        engine.seed('KPL队', 1700.0, tier=TIER_KPL)
        engine.seed('K甲队', 1480.0, tier=TIER_KGL)
        engine.seed('主播队', 1360.0, tier=TIER_OTHER)
        engine.streaks['KPL队'] = [2, 0]

        changes = engine.decay_for_new_event()
        # KPL: 1500 + 0.75 * (1700 - 1500) = 1650
        self.assertAlmostEqual(engine.elo['KPL队'], BASE_ELO_KPL + 0.75 * 200.0)
        # K甲: 1400 + 0.75 * (1480 - 1400) = 1460
        self.assertAlmostEqual(engine.elo['K甲队'], BASE_ELO_KGL + 0.75 * 80.0)
        # 其他赛道不收缩
        self.assertAlmostEqual(engine.elo['主播队'], 1360.0)
        self.assertNotIn('主播队', changes)
        # 换届同步清空连击
        self.assertEqual(engine.streaks['KPL队'], [0, 0])

    def test_seed_promotes_tier_without_overwriting_elo(self):
        engine = EloEngine()
        engine.seed('新锐队', tier=TIER_KGL)
        self.assertEqual(engine.elo['新锐队'], BASE_ELO_KGL)
        engine.elo['新锐队'] = 1520.0
        # 晋升 KPL 后不覆盖 ELO，但下次换届按 KPL 基线 1500 收缩
        engine.seed('新锐队', tier=TIER_KPL)
        self.assertEqual(engine.elo['新锐队'], 1520.0)
        self.assertEqual(engine.tiers['新锐队'], TIER_KPL)
        engine.decay_for_new_event(decay=0.75)
        self.assertAlmostEqual(engine.elo['新锐队'], BASE_ELO_KPL + 0.75 * 20.0)


class EloReplayTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.loader = KPLDataLoader(self.root)

    def stage(self, name, data_date, event, groups, *, history=(), schedule=()):
        file = self.root / f'{name}.json'
        data = {
            '赛事': event, '阶段': name, '数据日期': data_date,
            '历史比赛结果': list(history), '剩余赛程': list(schedule),
            **{group: {'队伍': teams} for group, teams in groups.items()},
        }
        file.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        return file

    def test_replay_keeps_inactive_ratings_and_stops_at_selected_stage(self):
        first_game = {'日期': '2026-01-01', '队伍1': '甲', '队伍2': '乙', '比分': '0:3'}
        first = self.stage('第一阶段', '2026-01-31', '夏季赛',
                           {'S组': ['甲'], 'B组': ['乙']}, history=[first_game])
        self.stage('第二阶段', '2026-01-31', '夏季赛', {'S组': ['甲']},
                   schedule=[{'日期': '2026-01-02'}])
        target = self.stage('第三阶段', '2026-01-03', '夏季赛',
                            {'S组': ['乙', '丙'], 'B组': ['甲']})
        later_game = {**first_game, '日期': '2026-01-04', '比分': '3:0'}
        later = self.stage('第四阶段', '2026-01-04', '年度赛',
                           {'S组': ['甲', '乙']}, history=[later_game])
        os.utime(first, (later.stat().st_mtime + 60,) * 2)

        ratings, stages = self.loader.replay_elo(target, previous_file=first)
        # v3 起所有 KPL 队统一从 1500 起步，取消 S/A/B 组初始加成
        delta, _ = match_delta(1500, 1500, 0, 3)
        self.assertEqual(ratings, {'甲': 1500 + delta, '乙': 1500 - delta, '丙': 1500})
        self.assertEqual([len(matches) for _, _, matches in stages], [1, 0, 0])
        # 1500 vs 1500 赛前胜率 0.50 < 0.65，不触发爆冷连击
        self.assertEqual(self.loader.last_streaks['队伍'], {})

        # 跨赛事（夏季赛 → 年度赛）触发换届软重置，甲/乙先向 1500 收缩再结算第四阶段
        ratings_later, _ = self.loader.replay_elo(later)
        e_a_decayed = 1500 + EVENT_DECAY * ((1500 + delta) - 1500)
        e_b_decayed = 1500 + EVENT_DECAY * ((1500 - delta) - 1500)
        d_later, _ = match_delta(e_a_decayed, e_b_decayed, 3, 0)
        self.assertAlmostEqual(ratings_later['甲'], e_a_decayed + d_later)
        self.assertAlmostEqual(ratings_later['乙'], e_b_decayed - d_later)
        self.assertEqual(self.loader.last_streaks, {'赛事': '年度赛', '队伍': {}})

    def test_explicit_stage_replaces_local_copy(self):
        groups = {'S组': ['甲'], 'B组': ['乙']}
        result = {'日期': '2026-01-01', '队伍1': '甲', '队伍2': '乙', '比分': '3:0'}
        original = self.stage('第一阶段', '2026-01-01', '夏季赛', groups, history=[result])
        target = self.stage('第二阶段', '2026-01-02', '夏季赛', groups)
        alternate = self.root / '修正版.json'
        corrected = self.loader.load(original)
        corrected['历史比赛结果'][0]['比分'] = '1:3'
        alternate.write_text(json.dumps(corrected, ensure_ascii=False), encoding='utf-8')
        os.utime(original, (alternate.stat().st_mtime + 60,) * 2)

        ratings, stages = self.loader.replay_elo(target, previous_file=alternate)
        delta, _ = match_delta(1500, 1500, 1, 3)
        self.assertEqual(ratings, {'甲': 1500 + delta, '乙': 1500 - delta})
        self.assertEqual([len(matches) for _, _, matches in stages], [1, 0])
        self.assertEqual(self.loader.elo_stage_files(), [original, target])

    def test_history_dir_decay_inactive_and_dedup(self):
        hist_dir = self.root / HISTORY_DIR_NAME
        hist_dir.mkdir()
        # 2024 春季赛（历史归档）：甲赢乙 3:0，丙未参赛但同属 KPL
        hist_2024 = {
            '赛事': 'KPL 2024春季赛', '阶段': '全赛季', '数据日期': '2024-05-01',
            '参赛队伍': ['甲', '乙', '丙'],
            '历史比赛结果': [{'日期': '2024-03-01', '队伍1': '甲', '队伍2': '乙', '比分': '3:0'}],
        }
        (hist_dir / '2024_01_春季赛.json').write_text(json.dumps(hist_2024, ensure_ascii=False), encoding='utf-8')
        # 2024 挑杯：含主播队（其他赛道，起步 1300 且换届不收缩）
        hist_chal = {
            '赛事': '2024王者荣耀挑战者杯', '阶段': '全赛季', '数据日期': '2024-12-10',
            '参赛队伍': ['甲', '主播队'],
            '队伍赛道': {'甲': TIER_KPL, '主播队': TIER_OTHER},
            '历史比赛结果': [{'日期': '2024-12-08', '队伍1': '主播队', '队伍2': '甲', '比分': '3:2'}],
        }
        (hist_dir / '2024_04_挑杯.json').write_text(json.dumps(hist_chal, ensure_ascii=False), encoding='utf-8')
        # 2025 春季赛：仅乙和丙对阵（验证甲和主播队不在本届时的衰减行为）
        # 同时故意写一条同日重复赛果验证去重
        cur = self.stage('常规赛第一轮', '2025-03-01', '2025年KPL春季赛', {'一组': ['乙', '丙']}, history=[
            {'日期': '2025-02-20', '队伍1': '乙', '队伍2': '丙', '比分': '3:1'},
        ])
        self.assertEqual(canonical_event_key('2025年KPL春季赛'), canonical_event_key('KPL 2025春季赛'))

        engine = EloEngine()
        _, stages = self.loader.replay_elo(cur, engine=engine)
        self.assertEqual([len(rows) for _, _, rows in stages], [1, 1, 1])

        # 逐步手算验证：
        d1, _ = match_delta(1500, 1500, 3, 0)
        # 2024春 → 2024挑杯：甲/乙均衰减 0.75
        e_a = 1500 + EVENT_DECAY * d1
        e_b = 1500 + EVENT_DECAY * (-d1)
        d_chal, _ = match_delta(BASE_ELO_OTHER, e_a, 3, 2)
        e_anchor_after_chal = BASE_ELO_OTHER + d_chal
        e_a_after_chal = e_a - d_chal
        # 2024挑杯 → 2025春：甲/乙再衰减 0.75，主播队（其他赛道）不收缩！
        e_a_final = 1500 + EVENT_DECAY * (e_a_after_chal - 1500)
        self.assertAlmostEqual(engine.elo['甲'], e_a_final)
        self.assertAlmostEqual(engine.elo['主播队'], e_anchor_after_chal)

    def test_kgl_temp_seat_regresses_to_1400_even_in_kpl(self):
        s1 = self.stage('春季赛第一轮', '2026-01-20', 'KPL 2026春季赛',
                        {'一组': ['重庆狼队', 'SYG']},
                        history=[{'日期': '2026-01-15', '队伍1': '重庆狼队', '队伍2': 'SYG', '比分': '3:1'}])
        s2 = self.stage('夏季赛第一轮', '2026-06-20', 'KPL 2026夏季赛',
                        {'一组': ['重庆狼队', 'SYG']})
        engine = EloEngine()
        ratings, _ = self.loader.replay_elo(s2, previous_file=s1, engine=engine)
        d1, _ = match_delta(BASE_ELO_KPL, BASE_ELO_KGL, 3, 1)
        self.assertEqual(engine.tiers['SYG'], TIER_KGL)
        self.assertAlmostEqual(ratings['重庆狼队'], BASE_ELO_KPL + EVENT_DECAY * d1)
        self.assertAlmostEqual(ratings['SYG'], BASE_ELO_KGL + EVENT_DECAY * (-d1))

    def test_snapshot_requires_current_rating_version(self):
        snapshot = self.root / '.ELO快照.json'
        snapshot.write_text('{"ELO": {"A": 1600}}', encoding='utf-8')
        self.assertEqual(self.loader.load_previous_elo(), {})

        current = self.stage('常规赛第一轮', '2026-01-01', '夏季赛', {'S组': ['A']})
        ratings, _ = self.loader.replay_elo(current)
        self.loader.save_elo_snapshot(ratings)
        self.assertEqual(self.loader.load_previous_elo()['ELO'], ratings)


if __name__ == '__main__':
    unittest.main()
