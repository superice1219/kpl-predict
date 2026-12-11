#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""王者荣耀挑战者杯（HCC）预测脚本

支持挑战者杯 2026 双阶段赛制：
1. 第一阶段「单败淘汰赛」：32 队两轮单败（32进16 BO5 + 16进8 BO7），
   跨级赛道对局注明「挑战者的祝福」机制，输出 16 强与 8 强晋级概率。
2. 第二阶段「双败淘汰赛」：8 队双败淘汰（胜败组全程 BO7 + 总决赛 BO9），
   输出胜者组决赛、败者组决赛、总决赛、冠军概率，以及热门总决赛对阵的 BO9 比分预测
   与 2026 年总积分说明（冠军85/亚军60/季军40/殿军20/5-6名10）。
"""

import random
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Tuple

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
REPORT_DIR = PROJECT_DIR / "报告"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes  # noqa: E402
from predictor import predict_series  # noqa: E402
from season_rules import (  # noqa: E402
    STAGE_CHALLENGER_DOUBLE,
    identify_stage_kind,
)
from tournament import double_elim_bracket, multi_round_single_elim  # noqa: E402

NUM_SIMS = 200_000
SIM_SEED = 20260425


def _parse_real(data: Dict) -> Tuple[List[Tuple[str, str, str]], Dict[frozenset, Dict]]:
    real = []
    history_by_pair = {}
    for m in sorted(data.get("历史比赛结果", []), key=lambda x: x.get("日期", "")):
        if not m.get("比分"):
            continue
        s1, s2 = map(int, m["比分"].split(":"))
        winner = m["队伍1"] if s1 > s2 else m["队伍2"]
        real.append((m["队伍1"], m["队伍2"], winner))
        history_by_pair[frozenset((m["队伍1"], m["队伍2"]))] = m
    return real, history_by_pair


def _render_single_elim(data: Dict, elo: Dict[str, float],
                        prev_elo: Dict[str, float], prev_label: str) -> Tuple[str, str]:
    event_name = data.get("赛事", "2026王者荣耀挑战者杯")
    stage_name = data.get("阶段", "单败淘汰赛")
    section = data.get("单败淘汰赛") or {}
    teams = list(section.get("队伍", []))
    pairs = [tuple(p) for p in section.get("首轮对阵", [])]
    round_best_ofs = list(section.get("轮次赛制", [5, 7]))
    tracks = data.get("参赛赛道", {})

    if not pairs:
        raise ValueError("挑战者杯单败淘汰赛 JSON 缺少 单败淘汰赛.首轮对阵")
    if not teams:
        teams = [t for p in pairs for t in p]

    real, history_by_pair = _parse_real(data)
    res = multi_round_single_elim(
        pairs, elo, round_best_ofs, sims=NUM_SIMS, rng=random.Random(SIM_SEED), real=real
    )

    n_teams = len(pairs) * 2
    r_labels = [f"{n_teams >> (i + 1)}强" for i in range(len(round_best_ofs))]
    bo_desc = " → ".join(f"第{i+1}轮({n_teams >> i}进{n_teams >> (i+1)}) BO{bo}"
                         for i, bo in enumerate(round_best_ofs))

    R = [
        f"# {event_name} {stage_name} - 晋级预测",
        "",
        f"**报告日期**: {date.today().isoformat()}  ",
        f"**赛制**: {n_teams} 队单败淘汰（{bo_desc}）  ",
        f"**方法**: 动态 ELO + 蒙特卡洛 {NUM_SIMS:,} 次（已完成 {len(real)} 场用真实结果）  ",
        "> 特色规则「挑战者的祝福」：单败淘汰赛跨级赛道对局中，低级别战队跨 1 级可二选一（天命英雄 / 重置英雄池），跨 2 级及以上可各用一次。",
        "",
        f"## 一、首轮对阵（BO{round_best_ofs[0]}）",
        "",
        "| 对阵 | 赛道提示 | 胜率 | 最可能比分 | 状态 |",
        "|------|---------|------|-----------|------|",
    ]

    for row in res["first_round"]:
        a, b = row["t1"], row["t2"]
        ta, tb = tracks.get(a, ""), tracks.get(b, "")
        track_note = f"{ta} vs {tb}" if (ta or tb) else "—"
        if ta and tb and ta != tb:
            track_note += "（触发祝福）"
        if row["winner"]:
            done = history_by_pair.get(frozenset((a, b)), {})
            R.append(f"| {a} vs {b} | {track_note} | — | — | 已结束：{row['winner']} {done.get('比分', '')} |")
        else:
            best = row["best"]
            x, y = best["score"]
            label = f"{a} {x}:{y} {b}" if best["winner"] == "a" else f"{b} {y}:{x} {a}"
            R.append(
                f"| {a} vs {b} | {track_note} | {row['p1']*100:.1f}% / {row['p2']*100:.1f}% "
                f"| {label}（{best['prob']*100:.1f}%） | 未开始 |"
            )
    R.append("")

    R.append("## 二、各队晋级概率")
    R.append("")
    header = "| 排名 | 战队 | ELO | 较上次 | " + " | ".join(r_labels) + " |"
    sep = "|------|------|-----|--------" + "|------" * len(r_labels) + "|"
    R.append(header)
    R.append(sep)
    ordered = sorted(teams, key=lambda t: (-res["qualified"].get(t, 0), -elo.get(t, 1500)))
    for idx, t in enumerate(ordered, 1):
        cells = [f"{res['rounds'][i].get(t, 0) / NUM_SIMS * 100:.1f}%" for i in range(len(r_labels))]
        R.append(
            f"| {idx} | {t} | {elo.get(t, 1500):.0f} | {format_elo_delta(elo.get(t, 1500), prev_elo.get(t))} "
            f"| " + " | ".join(cells) + " |"
        )
    R.append("")
    if prev_label:
        R.append(f"> 较上次输出（{prev_label}）：{summarize_elo_changes({t: elo.get(t, 1500) for t in teams}, prev_elo)}  ")
        R.append("")

    # 自检
    checks = [
        (f"{r_labels[i]}晋级计数和",
         sum(res["rounds"][i].values()) == (n_teams >> (i + 1)) * NUM_SIMS)
        for i in range(len(r_labels))
    ]
    R.append("## 三、自检")
    R.append("")
    for name, ok in checks:
        R.append(f"- {'✅' if ok else '❌'} {name}")
    R.append("")
    if not all(ok for _, ok in checks):
        raise SystemExit("挑战者杯单败自检失败")

    fname = f"{date.today().strftime('%Y%m%d')}_{event_name}{stage_name}_晋级预测.md"
    return "\n".join(R), fname


def _render_double_elim(data: Dict, elo: Dict[str, float],
                        prev_elo: Dict[str, float], prev_label: str) -> Tuple[str, str]:
    event_name = data.get("赛事", "2026王者荣耀挑战者杯")
    stage_name = data.get("阶段", "双败淘汰赛")
    section = data.get("双败淘汰赛") or data.get("淘汰赛") or {}
    teams = list(section.get("队伍", []))
    pairs = [tuple(p) for p in section.get("首轮对阵", [])]
    best_of = int(section.get("常规赛制", 7))
    final_best_of = int(section.get("总决赛赛制", 9))

    if len(pairs) != 4:
        raise ValueError(f"挑战者杯双败淘汰赛需要 4 场首轮对阵（8 队），当前为 {len(pairs)} 场")
    if not teams:
        teams = [t for p in pairs for t in p]

    real, history_by_pair = _parse_real(data)
    res = double_elim_bracket(
        teams, elo, best_of=best_of, sims=NUM_SIMS,
        rng=random.Random(SIM_SEED + 1), pairs=pairs, real=real,
        final_best_of=final_best_of,
    )

    R = [
        f"# {event_name} {stage_name} - 晋级与夺冠预测",
        "",
        f"**报告日期**: {date.today().isoformat()}  ",
        f"**赛制**: 8 队双败淘汰（胜败组全程 BO{best_of}，总决赛 BO{final_best_of} + 巅峰对决）  ",
        f"**方法**: 动态 ELO + 蒙特卡洛 {NUM_SIMS:,} 次（已完成 {len(real)} 场用真实结果）  ",
        "> 2026 年总积分：冠军 85 / 亚军 60 / 季军 40 / 殿军 20 / 5-6 名 10（仅 KPL 战队计入年总积分）。",
        "",
        "## 一、ELO 评分",
        "",
        "| 排名 | 战队 | ELO | 较上次 |",
        "|------|------|-----|--------|",
    ]
    for idx, t in enumerate(sorted(teams, key=lambda x: -elo.get(x, 1500)), 1):
        R.append(f"| {idx} | {t} | {elo.get(t, 1500):.0f} | {format_elo_delta(elo.get(t, 1500), prev_elo.get(t))} |")
    R.append("")
    if prev_label:
        R.append(f"> 较上次输出（{prev_label}）：{summarize_elo_changes({t: elo.get(t, 1500) for t in teams}, prev_elo)}  ")
        R.append("")

    R.append(f"## 二、首轮对阵（BO{best_of}）")
    R.append("")
    R.append("| 对阵 | 胜率 | 最可能比分 | 状态 |")
    R.append("|------|------|-----------|------|")
    for a, b in pairs:
        done = history_by_pair.get(frozenset((a, b)))
        if done:
            s1, s2 = map(int, done["比分"].split(":"))
            w = done["队伍1"] if s1 > s2 else done["队伍2"]
            R.append(f"| {a} vs {b} | — | — | 已结束：{w} {done['比分']} |")
        else:
            pred = predict_series(elo.get(a, 1500), elo.get(b, 1500), best_of)
            best = pred["best"]
            x, y = best["score"]
            label = f"{a} {x}:{y} {b}" if best["winner"] == "a" else f"{b} {y}:{x} {a}"
            R.append(
                f"| {a} vs {b} | {pred['p_a']*100:.1f}% / {pred['p_b']*100:.1f}% "
                f"| {label}（{best['prob']*100:.1f}%） | 未开始 |"
            )
    R.append("")

    R.append("## 三、晋级与夺冠概率")
    R.append("")
    R.append("| 战队 | 胜者组决赛 | 败者组决赛 | 总决赛 | 冠军 |")
    R.append("|------|-----------|-----------|--------|------|")
    ranked_teams = sorted(teams, key=lambda x: -res["champ"].get(x, 0))
    for t in ranked_teams:
        R.append(
            f"| {t} | {res['wb_final'].get(t, 0) / NUM_SIMS * 100:.1f}% "
            f"| {res['lb_final'].get(t, 0) / NUM_SIMS * 100:.1f}% "
            f"| {res['finalist'].get(t, 0) / NUM_SIMS * 100:.1f}% "
            f"| {res['champ'].get(t, 0) / NUM_SIMS * 100:.1f}% |"
        )
    R.append("")

    # 热门总决赛 BO9 模拟展示（取总决赛概率前两名的直接 BO9 预测）
    top_finalists = sorted(teams, key=lambda x: -res["finalist"].get(x, 0))[:2]
    if len(top_finalists) == 2:
        fa, fb = top_finalists
        pred_f = predict_series(elo.get(fa, 1500), elo.get(fb, 1500), final_best_of)
        best_f = pred_f["best"]
        fx, fy = best_f["score"]
        best_label = f"{fa} {fx}:{fy} {fb}" if best_f["winner"] == "a" else f"{fb} {fy}:{fx} {fa}"
        R.append(f"## 四、焦点总决赛 BO{final_best_of} 比分预测（{fa} vs {fb}）")
        R.append("")
        R.append(f"**胜率**: {fa} {pred_f['p_a']*100:.1f}% / {fb} {pred_f['p_b']*100:.1f}%；"
                 f"**最可能比分**: {best_label}（{best_f['prob']*100:.1f}%）")
        R.append("")
        R.append("| 比分 | 概率 |")
        R.append("|------|------|")
        for o in sorted(pred_f["outcomes"], key=lambda x: -x["prob"]):
            if o["prob"] < 0.02:
                continue
            x, y = o["score"]
            lbl = f"{fa} {x}:{y} {fb}" if o["winner"] == "a" else f"{fb} {y}:{x} {fa}"
            R.append(f"| {lbl} | {o['prob']*100:.1f}% |")
        R.append("")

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
    if not all(ok for _, ok in checks):
        raise SystemExit("挑战者杯双败自检失败")

    fname = f"{date.today().strftime('%Y%m%d')}_{event_name}{stage_name}_晋级预测.md"
    return "\n".join(R), fname


def main(filepath=None):
    loader = KPLDataLoader(str(DATA_DIR))
    if filepath is None:
        files = sorted(DATA_DIR.glob("*挑战者杯*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise FileNotFoundError("未找到挑战者杯 JSON 文件（可传入指定文件路径）")
        filepath = files[0]

    elo, _ = loader.replay_elo(filepath)
    data = loader.current_data
    prev = loader.load_previous_elo()
    prev_elo = prev.get("ELO", {})
    prev_label = f"{prev.get('数据日期', '')} {prev.get('阶段', '')}".strip()

    kind = identify_stage_kind(data.get("赛事", ""), data.get("阶段", ""), data)
    if kind == STAGE_CHALLENGER_DOUBLE:
        content, fname = _render_double_elim(data, elo, prev_elo, prev_label)
    else:
        content, fname = _render_single_elim(data, elo, prev_elo, prev_label)

    REPORT_DIR.mkdir(exist_ok=True)
    out_file = REPORT_DIR / fname
    out_file.write_text(content, encoding="utf-8")
    print(f"报告已保存: {out_file}")
    try:
        loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f"警告: ELO 快照写入失败，下次报告将无法对比（{exc}）")


if __name__ == "__main__":
    main(*sys.argv[1:])
