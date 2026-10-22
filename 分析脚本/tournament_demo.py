#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""虚拟淘汰赛测试：8 支虚拟队分别跑单败/双败引擎并生成报告

只使用虚拟队名与虚拟 ELO，不读写任何真实赛事数据，用于验证：
第一层（按赛制预测比分）+ 第二层（单败/双败规则）的完整链路。
"""

import random
import sys
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from predictor import predict_series  # noqa: E402
from tournament import (double_elim_bracket, double_elim_once, seed_pairs,  # noqa: E402
                        single_elim_bracket, single_elim_once)

TEAMS = ["青龙", "白虎", "朱雀", "玄武", "麒麟", "凤凰", "饕餮", "貔貅"]
ELO = {"青龙": 1760, "白虎": 1710, "朱雀": 1685, "玄武": 1630,
       "麒麟": 1595, "凤凰": 1550, "饕餮": 1505, "貔貅": 1460}
SIMS = 100_000
BEST_OF = 5
SEED = 20261021
REPORT_DIR = PROJECT_DIR / "报告"


def pct(count: int, total: int = SIMS) -> str:
    return f"{count / total * 100:.1f}%"


def first_round_rows():
    """首轮对阵的胜率与最可能比分（第一层精确计算）"""
    rows = []
    for a, b in seed_pairs(TEAMS):
        pred = predict_series(ELO[a], ELO[b], BEST_OF)
        best = pred["best"]
        x, y = best["score"]
        label = (f"{a} {x}:{y} {b}" if best["winner"] == "a" else f"{b} {y}:{x} {a}")
        rows.append({"t1": a, "t2": b, "p1": pred["p_a"], "p2": pred["p_b"],
                     "label": label, "prob": best["prob"]})
    return rows


def deterministic_sample(t1: str, t2: str) -> str:
    """确定性抽样器：ELO 高者必胜（用于对阵图校验）"""
    return t1 if ELO[t1] >= ELO[t2] else t2


def base_lines(title: str, note: str):
    lines = [f"# 虚拟赛事 - {title}测试报告", ""]
    lines += [f"**报告日期**: {date.today().isoformat()}  ",
              f"**用途**: {note}  ",
              f"**参数**: 8 队 / BO{BEST_OF} / 蒙特卡洛 {SIMS:,} 次 / 随机种子 {SEED}  ",
              "", "## 一、参赛队伍", "",
              "| 种子 | 战队 | ELO |", "|------|------|-----|"]
    for i, t in enumerate(TEAMS, 1):
        lines.append(f"| {i} | {t} | {ELO[t]} |")
    lines.append("")
    return lines


def matchup_section(rows):
    lines = ["## 二、首轮对阵（固定种子）", "",
             "| 对阵 | 胜率 | 最可能比分 |", "|------|------|-----------|"]
    for r in rows:
        lines.append(f"| {r['t1']} vs {r['t2']} | {r['p1']*100:.0f}% / {r['p2']*100:.0f}% "
                     f"| {r['label']}（{r['prob']*100:.0f}%） |")
    lines.append("")
    return lines


def table(columns, counts):
    """columns: [(表头, 计数字段)]；按冠军数排序"""
    lines = ["| " + " | ".join(["战队"] + [label for label, _ in columns]) + " |",
             "|------" + "|------" * len(columns) + "|"]
    for t in sorted(TEAMS, key=lambda x: -counts["champ"].get(x, 0)):
        cells = [t] + [pct(counts[key].get(t, 0)) for _, key in columns]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def checks_section(checks):
    lines = ["## 四、自检", ""]
    for name, ok, detail in checks:
        lines.append(f"- {'✅' if ok else '❌'} {name}：{detail}")
    lines.append("")
    return lines


def write_single():
    res = single_elim_bracket(TEAMS, ELO, BEST_OF, SIMS, random.Random(SEED))
    rows = first_round_rows()
    golden = single_elim_once(seed_pairs(TEAMS), deterministic_sample)
    checks = [
        ("冠军计数和", sum(res["champ"].values()) == SIMS,
         f"{sum(res['champ'].values()):,} / {SIMS:,}"),
        ("决赛计数和", sum(res["finalist"].values()) == 2 * SIMS,
         f"{sum(res['finalist'].values()):,} / {2 * SIMS:,}"),
        ("四强计数和", sum(res["semi"].values()) == 4 * SIMS,
         f"{sum(res['semi'].values()):,} / {4 * SIMS:,}"),
        ("首轮晋级计数和", sum(res["round1"].values()) == 4 * SIMS,
         f"{sum(res['round1'].values()):,} / {4 * SIMS:,}"),
        ("逐队 冠军≤决赛≤四强",
         all(res["champ"].get(t, 0) <= res["finalist"].get(t, 0) <= res["semi"].get(t, 0)
             for t in TEAMS), "全部通过"),
        ("首轮概率和为 1", all(abs(r["p1"] + r["p2"] - 1) < 1e-9 for r in rows), "全部通过"),
        ("确定性对阵图：高 ELO 必胜时冠军", golden["champ"] == "青龙", golden["champ"]),
        ("确定性对阵图：决赛双方",
         {golden["final"][0], golden["final"][1]} == {"青龙", "白虎"},
         f'{golden["final"][0]} vs {golden["final"][1]}'),
    ]

    lines = base_lines("单败淘汰赛", "虚拟 8 队单败，验证 predictor + single_elim_bracket，与真实数据无关")
    lines += ["## 结构", "", "首轮（4 场）→ 半决赛（2 场）→ 决赛（1 场），胜者晋级、败者淘汰。", ""]
    lines += matchup_section(rows)
    lines += ["## 三、晋级概率", ""]
    lines += table([("首轮晋级", "round1"), ("决赛", "finalist"), ("冠军", "champ")], res)
    lines += checks_section(checks)
    path = REPORT_DIR / f"{date.today().strftime('%Y%m%d')}_虚拟赛事_单败淘汰赛_测试报告.md"
    path.write_text("\n".join(lines), encoding="utf-8")

    assert all(ok for _, ok, _ in checks), "单败自检失败"
    return path


def write_double():
    res = double_elim_bracket(TEAMS, ELO, BEST_OF, SIMS, random.Random(SEED + 1))
    rows = first_round_rows()
    golden = double_elim_once(seed_pairs(TEAMS), deterministic_sample)
    golden_lb2 = {frozenset((a, b)) for a, b, _ in golden["lb_r2"]}
    golden_expected = {frozenset(("麒麟", "朱雀")), frozenset(("凤凰", "玄武"))}
    r1_pairs = {frozenset(p) for p in seed_pairs(TEAMS)}
    checks = [
        ("冠军计数和", sum(res["champ"].values()) == SIMS,
         f"{sum(res['champ'].values()):,} / {SIMS:,}"),
        ("总决赛计数和", sum(res["finalist"].values()) == 2 * SIMS,
         f"{sum(res['finalist'].values()):,} / {2 * SIMS:,}"),
        ("胜者组决赛计数和", sum(res["wb_final"].values()) == 2 * SIMS,
         f"{sum(res['wb_final'].values()):,} / {2 * SIMS:,}"),
        ("败者组决赛计数和", sum(res["lb_final"].values()) == 2 * SIMS,
         f"{sum(res['lb_final'].values()):,} / {2 * SIMS:,}"),
        ("逐队 冠军≤决赛", all(res["champ"].get(t, 0) <= res["finalist"].get(t, 0)
                          for t in TEAMS), "全部通过"),
        ("首轮概率和为 1", all(abs(r["p1"] + r["p2"] - 1) < 1e-9 for r in rows), "全部通过"),
        ("确定性对阵图：高 ELO 必胜时冠军", golden["champ"] == "青龙", golden["champ"]),
        ("败者组第二轮交叉接败者", golden_lb2 == golden_expected,
         "、".join(f"{a} vs {b}" for a, b, _ in golden["lb_r2"])),
        ("败者组第二轮无首轮重赛", not (golden_lb2 & r1_pairs), "无重赛"),
    ]

    lines = base_lines("双败淘汰赛", "虚拟 8 队双败，验证 predictor + double_elim_bracket，与真实数据无关")
    lines += ["## 结构", "",
              "胜者组：首轮（4 场）→ 半决赛（2 场）→ 胜者组决赛；",
              "败者组：首轮 4 队 → 第二轮接收胜者组半决赛败者 → 第三轮 → 败者组决赛（对手为胜者组决赛败者）；",
              "总决赛：胜者组冠军 vs 败者组冠军。", ""]
    lines += matchup_section(rows)
    lines += ["## 三、晋级概率", ""]
    lines += table([("胜者组决赛", "wb_final"), ("败者组决赛", "lb_final"),
                    ("总决赛", "finalist"), ("冠军", "champ")], res)
    lines += checks_section(checks)
    path = REPORT_DIR / f"{date.today().strftime('%Y%m%d')}_虚拟赛事_双败淘汰赛_测试报告.md"
    path.write_text("\n".join(lines), encoding="utf-8")

    assert all(ok for _, ok, _ in checks), "双败自检失败"
    return path


def main():
    REPORT_DIR.mkdir(exist_ok=True)
    for path in (write_single(), write_double()):
        print(f"报告已保存: {path}")


if __name__ == "__main__":
    main()
