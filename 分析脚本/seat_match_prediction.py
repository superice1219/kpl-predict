#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 春季赛 / 夏季赛 卡位赛预测（SA 卡位赛 + AB 卡位赛，单场 BO7 单败）

支持两种输入：
1. 卡位赛 JSON（含 SA卡位赛/AB卡位赛 对阵或 剩余赛程/历史比赛结果）
2. 常规赛第二轮 JSON（自动按当前积分榜生成 S5 vs A2, S6 vs A1 与 A5 vs B2, A6 vs B1 模拟对阵）
"""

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
from tournament import build_seat_match_pairs, seat_match_prediction  # noqa: E402


def _extract_pairs(loader: KPLDataLoader, data: Dict) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """从卡位赛 JSON 或第二轮 JSON 提取 SA/AB 卡位赛对阵"""
    sa_pairs: List[Tuple[str, str]] = []
    ab_pairs: List[Tuple[str, str]] = []

    if isinstance(data.get("SA卡位赛"), dict) and data["SA卡位赛"].get("对阵"):
        sa_pairs = [tuple(p) for p in data["SA卡位赛"]["对阵"]]
    if isinstance(data.get("AB卡位赛"), dict) and data["AB卡位赛"].get("对阵"):
        ab_pairs = [tuple(p) for p in data["AB卡位赛"]["对阵"]]

    if not sa_pairs and not ab_pairs:
        # 尝试从历史比赛结果与剩余赛程按组别标签提取
        seen_sa, seen_ab = set(), set()
        for key in ("历史比赛结果", "剩余赛程"):
            for m in data.get(key, []):
                t1, t2 = m.get("队伍1", ""), m.get("队伍2", "")
                if not t1 or not t2 or t1 == "待定" or t2 == "待定":
                    continue
                g = m.get("组别", "")
                pair_key = frozenset((t1, t2))
                if "SA" in g.upper() and pair_key not in seen_sa:
                    seen_sa.add(pair_key)
                    sa_pairs.append((t1, t2))
                elif "AB" in g.upper() and pair_key not in seen_ab:
                    seen_ab.add(pair_key)
                    ab_pairs.append((t1, t2))

    if not sa_pairs and not ab_pairs:
        # 若传入常规赛第二轮数据，按当前积分榜推算官方对阵
        standings = loader.compute_standings()
        if all(g in standings for g in ("S组", "A组", "B组")):
            auto = build_seat_match_pairs(standings["S组"], standings["A组"], standings["B组"])
            sa_pairs, ab_pairs = auto["SA卡位赛"], auto["AB卡位赛"]

    return sa_pairs, ab_pairs


def _format_match_table(rows: List[Dict], history_map: Dict[frozenset, Dict],
                        remaining_map: Dict[frozenset, Dict], win_desc: str, lose_desc: str) -> List[str]:
    lines = [
        "| 日期 | 对阵 | 胜率 | 最可能比分 | 状态/结果 |",
        "|------|------|------|-----------|-----------|",
    ]
    for row in rows:
        key = frozenset((row["t1"], row["t2"]))
        if row["winner"]:
            m = history_map.get(key, {})
            d = m.get("日期", "")
            s1, s2 = map(int, m.get("比分", "4:0").split(":"))
            score = f"{s1}:{s2}" if row["winner"] == m.get("队伍1") else f"{s2}:{s1}"
            lines.append(
                f"| {d} | {row['t1']} vs {row['t2']} | — | — "
                f"| 已结束：{row['winner']} {score}（{win_desc}） |"
            )
        else:
            d = remaining_map.get(key, {}).get("日期", "")
            best = row["best"]
            a, b = best["score"]
            label = (f"{row['t1']} {a}:{b} {row['t2']}" if best["winner"] == "a"
                     else f"{row['t2']} {b}:{a} {row['t1']}")
            lines.append(
                f"| {d} | {row['t1']} vs {row['t2']} | {row['p1']*100:.1f}% / {row['p2']*100:.1f}% "
                f"| {label}（{best['prob']*100:.1f}%） | 未开始（胜→{win_desc}，负→{lose_desc}） |"
            )
    lines.append("")
    return lines


def main(filepath=None):
    loader = KPLDataLoader(str(DATA_DIR))
    if filepath is None:
        seat_files = sorted(DATA_DIR.glob("*卡位赛*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not seat_files:
            raise FileNotFoundError("未找到卡位赛 JSON 文件（可传入指定文件路径或第二轮 JSON）")
        filepath = seat_files[0]

    elo, _ = loader.replay_elo(filepath)
    data = loader.current_data
    event_name = data.get("赛事", "KPL")
    stage_name = data.get("阶段", "卡位赛")

    sa_pairs, ab_pairs = _extract_pairs(loader, data)
    if not sa_pairs and not ab_pairs:
        raise ValueError(f"无法从 {filepath} 中解析 SA/AB 卡位赛对阵")

    completed = {}
    history_map = {}
    for m in data.get("历史比赛结果", []):
        if not m.get("比分"):
            continue
        s1, s2 = map(int, m["比分"].split(":"))
        key = frozenset((m["队伍1"], m["队伍2"]))
        completed[key] = m["队伍1"] if s1 > s2 else m["队伍2"]
        history_map[key] = m

    remaining_map = {}
    for m in data.get("剩余赛程", []):
        if m.get("队伍1") and m.get("队伍2"):
            remaining_map[frozenset((m["队伍1"], m["队伍2"]))] = m

    res = seat_match_prediction(sa_pairs, ab_pairs, elo, completed=completed, best_of=7)

    prev = loader.load_previous_elo()
    prev_elo = prev.get("ELO", {})
    prev_label = f"{prev.get('数据日期', '')} {prev.get('阶段', '')}".strip()

    involved = list(dict.fromkeys(
        [t for p in sa_pairs + ab_pairs for t in p]
    ))

    R = [
        f"# {event_name} {stage_name} - BO7 单败预测",
        "",
        f"**报告日期**: {date.today().isoformat()}  ",
        "**赛制**: 单场 BO7 单败淘汰（全局 BP + 巅峰对决）  ",
        "**规则**: SA 胜者进第三轮 S组、败者进 A组；AB 胜者留第三轮 A组、败者直接淘汰（第 13-14 名）  ",
        "",
        "## 一、参赛战队 ELO 评分",
        "",
        "| 战队 | ELO | 较上次 |",
        "|------|-----|--------|",
    ]
    for t in sorted(involved, key=lambda x: -elo.get(x, 1500)):
        R.append(f"| {t} | {elo.get(t, 1500):.0f} | {format_elo_delta(elo.get(t, 1500), prev_elo.get(t))} |")
    R.append("")
    if prev_label:
        R.append(f"> 较上次输出（{prev_label}）：{summarize_elo_changes({t: elo.get(t, 1500) for t in involved}, prev_elo)}  ")
        R.append("")

    if sa_pairs:
        R.append("## 二、SA 卡位赛（S5 vs A2 / S6 vs A1）")
        R.append("")
        R.extend(_format_match_table(
            res["SA卡位赛"]["matches"], history_map, remaining_map, "第三轮S组", "第三轮A组"
        ))

    if ab_pairs:
        R.append("## 三、AB 卡位赛（A5 vs B2 / A6 vs B1）")
        R.append("")
        R.extend(_format_match_table(
            res["AB卡位赛"]["matches"], history_map, remaining_map, "第三轮A组", "淘汰"
        ))

    R.append("## 四、各队去向概率汇总")
    R.append("")
    R.append("| 战队 | 第三轮 S组 | 第三轮 A组 | 直接淘汰 |")
    R.append("|------|-----------|-----------|----------|")
    for t, dest in sorted(res["去向概率"].items(),
                          key=lambda kv: (-kv[1]["S组"], -kv[1]["A组"], kv[0])):
        R.append(f"| {t} | {dest['S组']*100:.1f}% | {dest['A组']*100:.1f}% | {dest['淘汰']*100:.1f}% |")
    R.append("")

    REPORT_DIR.mkdir(exist_ok=True)
    out_file = REPORT_DIR / f"{date.today().strftime('%Y%m%d')}_{event_name}{stage_name}_预测.md"
    out_file.write_text("\n".join(R), encoding="utf-8")
    print(f"报告已保存: {out_file}")
    try:
        loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f"警告: ELO 快照写入失败，下次报告将无法对比（{exc}）")


if __name__ == "__main__":
    main(*sys.argv[1:])
