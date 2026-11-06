#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 2026 年度总决赛 淘汰赛预测（8 队双败，全程 BO7）"""

import json
import random
import sys
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
REPORT_DIR = PROJECT_DIR / "报告"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes  # noqa: E402
from predictor import predict_series  # noqa: E402
from tournament import double_elim_bracket  # noqa: E402

STAGE_FILES = ["2026夏季赛_常规赛第二轮.json", "KPL_2026夏季赛_常规赛第三轮.json",
               "KPL_2026夏季赛_季后赛.json", "KPL_2026年度总决赛_擂台赛.json"]
KNOCKOUT_FILE = "KPL_2026年度总决赛_淘汰赛.json"
NUM_SIMS = 1_000_000
SIM_SEED = 20261022


def build_elo():
    """ELO 链：常规赛第二轮 → 第三轮 → 季后赛 → 擂台赛（含突围赛）→ 淘汰赛已赛"""
    merged, streaks = {}, None
    for fn in STAGE_FILES:
        loader = KPLDataLoader(str(DATA_DIR))
        loader.load(DATA_DIR / fn)
        merged.update(loader.compute_elo_ratings(initial_elo=merged, initial_streaks=streaks))
        streaks = loader.last_streaks
    loader = KPLDataLoader(str(DATA_DIR))
    loader.load(DATA_DIR / KNOCKOUT_FILE)
    merged.update(loader.compute_elo_ratings(initial_elo=merged, initial_streaks=streaks))
    return merged


def main():
    with open(DATA_DIR / KNOCKOUT_FILE, encoding="utf-8") as f:
        data = json.load(f)
    state_loader = KPLDataLoader(str(DATA_DIR))
    state_loader.load(DATA_DIR / KNOCKOUT_FILE)

    teams = data["淘汰赛"]["队伍"]
    pairs = [tuple(p) for p in data["淘汰赛"]["首轮对阵"]]
    elo_all = build_elo()
    elo = {t: elo_all.get(t, 1500) for t in teams}

    real = []
    history_by_pair = {}
    for m in sorted(data.get("历史比赛结果", []), key=lambda x: x.get("日期", "")):
        s1, s2 = map(int, m["比分"].split(":"))
        winner = m["队伍1"] if s1 > s2 else m["队伍2"]
        real.append((m["队伍1"], m["队伍2"], winner))
        history_by_pair[frozenset((m["队伍1"], m["队伍2"]))] = m
    remaining_by_pair = {}
    for m in data.get("剩余赛程", []):
        if m.get("队伍1") != "待定" and m.get("队伍2") != "待定":
            remaining_by_pair[frozenset((m["队伍1"], m["队伍2"]))] = m

    res = double_elim_bracket(teams, elo, 7, NUM_SIMS, random.Random(SIM_SEED),
                              pairs=pairs, real=real)
    prev = state_loader.load_previous_elo()
    prev_elo = prev.get("ELO", {})
    prev_label = f"{prev.get('数据日期', '')} {prev.get('阶段', '')}".strip()

    R = []
    R.append("# KPL 2026年度总决赛 淘汰赛 - 晋级预测")
    R.append("")
    R.append(f"**报告日期**: {date.today().isoformat()}  ")
    R.append("**赛制**: 8 队双败淘汰，全程 BO7  ")
    R.append(f"**方法**: ELO（常规赛→季后赛→擂台赛→淘汰赛继承） + 蒙特卡洛 {NUM_SIMS:,} 次  ")
    R.append("")

    # ELO
    R.append("## 一、ELO评分")
    R.append("")
    R.append("| 排名 | 战队 | ELO | 较上次 |")
    R.append("|------|------|-----|--------|")
    for i, t in enumerate(sorted(teams, key=lambda x: -elo[x]), 1):
        R.append(f"| {i} | {t} | {elo[t]:.0f} | "
                 f"{format_elo_delta(elo[t], prev_elo.get(t))} |")
    R.append("")
    if prev_label:
        R.append(f"> 较上次输出（{prev_label}）：{summarize_elo_changes(elo, prev_elo)}  ")
    else:
        R.append("> 较上次输出：本次没有可对比的历史快照  ")
    R.append("")

    # 首轮
    R.append("## 二、首轮对阵（BO7）")
    R.append("")
    R.append("| 日期 | 对阵 | 胜率 | 最可能比分 |")
    R.append("|------|------|------|-----------|")
    for a, b in pairs:
        done = history_by_pair.get(frozenset((a, b)))
        if done:
            s1, s2 = map(int, done["比分"].split(":"))
            score = f"{s1}:{s2}" if s1 > s2 else f"{s2}:{s1}"
            R.append(f"| {done.get('日期', '')} | {a} vs {b} | — | 已结束："
                     f"{done['队伍1'] if s1 > s2 else done['队伍2']} {score} 取胜 |")
            continue
        d = remaining_by_pair.get(frozenset((a, b)), {}).get("日期", "")
        pred = predict_series(elo[a], elo[b], 7)
        best = pred["best"]
        x, y = best["score"]
        label = f"{a} {x}:{y} {b}" if best["winner"] == "a" else f"{b} {y}:{x} {a}"
        R.append(f"| {d} | {a} vs {b} | {pred['p_a']*100:.0f}% / {pred['p_b']*100:.0f}% "
                 f"| {label}（{best['prob']*100:.0f}%） |")
    R.append("")

    # 晋级概率
    R.append("## 三、晋级概率")
    R.append("")
    R.append("| 战队 | 胜者组决赛 | 败者组决赛 | 总决赛 | 冠军 |")
    R.append("|------|-----------|-----------|--------|------|")
    for t in sorted(teams, key=lambda x: -res["champ"].get(x, 0)):
        R.append(f"| {t} | {res['wb_final'].get(t, 0) / NUM_SIMS * 100:.1f}% "
                 f"| {res['lb_final'].get(t, 0) / NUM_SIMS * 100:.1f}% "
                 f"| {res['finalist'].get(t, 0) / NUM_SIMS * 100:.1f}% "
                 f"| {res['champ'].get(t, 0) / NUM_SIMS * 100:.1f}% |")
    R.append("")

    # 赛程
    R.append("## 四、后续赛程")
    R.append("")
    R.append("| 日期 | 时间 | 对阵 | 状态 |")
    R.append("|------|------|------|------|")
    for m in data.get("剩余赛程", []):
        R.append(f"| {m.get('日期','')} | {m.get('时间','')} | "
                 f"{m.get('队伍1','')} vs {m.get('队伍2','')} | {m.get('状态','')} |")
    R.append("")
    R.append("> 「待定」场次的对手由双败对阵决定；完成结果录入后，对应场次会自动锁定。")
    if data.get("赛制说明", {}).get("赛程说明"):
        R.append(f"> 赛程说明：{data['赛制说明']['赛程说明']}")
    R.append("")

    # 自检
    checks = [
        ("冠军计数和", sum(res["champ"].values()) == NUM_SIMS),
        ("总决赛计数和", sum(res["finalist"].values()) == 2 * NUM_SIMS),
        ("胜者组决赛计数和", sum(res["wb_final"].values()) == 2 * NUM_SIMS),
        ("败者组决赛计数和", sum(res["lb_final"].values()) == 2 * NUM_SIMS),
    ]
    R.append("## 五、自检")
    R.append("")
    for name, ok in checks:
        R.append(f"- {'✅' if ok else '❌'} {name}")
    R.append("")

    REPORT_DIR.mkdir(exist_ok=True)
    out_file = REPORT_DIR / f"{date.today().strftime('%Y%m%d')}_KPL 2026年度总决赛淘汰赛_晋级预测.md"
    out_file.write_text("\n".join(R), encoding="utf-8")
    print(f"报告已保存: {out_file}")
    try:
        state_loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f"警告: ELO 快照写入失败，下次报告将无法对比（{exc}）")
    if not all(ok for _, ok in checks):
        raise SystemExit("自检失败")


if __name__ == "__main__":
    main()
