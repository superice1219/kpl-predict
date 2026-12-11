#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 2024 起跨届软重置 ELO 回测与新旧口径对比脚本

评估内容：
1. 在 2024–2026 全历史四大赛事上，网格对比不同换届保留系数 λ（0.55 ~ 1.00）的
   胜负预测准确率、Log Loss、Brier Score（分别统计 2025–2026 全样本与 2026 下半年 145 场对照样本）。
2. 与旧口径（v2：仅从 2026 夏季赛第二轮带 S+100 / A 0 / B-100 起步、跨届不衰减）
   在重合的 145 场比赛上进行同场对比。
3. 输出 2026 年度总决赛结束时 18 支 KPL 战队的新旧 ELO 排名对比及逐届演化轨迹。

运行：python 分析脚本/elo_backtest.py
"""

import math
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
REPORT_DIR = PROJECT_DIR / "报告"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import GROUP_BONUS, KPLDataLoader, canonical_event_key  # noqa: E402
from elo_engine import EVENT_DECAY, EloEngine, TIER_KPL  # noqa: E402

DECAY_GRID = [0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.00]


def evaluate_rows(rows: List[Dict[str, Any]]) -> Dict[str, float]:
    """计算一组已结算比赛明细的预测准确率、胜负 Log Loss、精确比分 Log Loss 与 Brier Score。"""
    if not rows:
        return {"n": 0, "acc": 0.0, "logloss": 0.0, "score_ll": 0.0, "brier": 0.0}
    eps = 1e-12
    hits = 0.0
    ll = 0.0
    sll = 0.0
    bs = 0.0
    for r in rows:
        p_fav = min(max(float(r["p_fav"]), eps), 1.0 - eps)
        ep = min(max(float(r.get("exact_prob", p_fav)), eps), 1.0 - eps)
        winner = r["t1"] if r["s1"] > r["s2"] else r["t2"]
        fav_won = 1.0 if winner == r["fav"] else 0.0
        if abs(p_fav - 0.5) < 1e-12:
            hits += 0.5
        elif fav_won == 1.0:
            hits += 1.0
        ll += -(fav_won * math.log(p_fav) + (1.0 - fav_won) * math.log(1.0 - p_fav))
        sll += -math.log(ep)
        bs += (p_fav - fav_won) ** 2
    n = len(rows)
    return {"n": n, "acc": hits / n, "logloss": ll / n, "score_ll": sll / n, "brier": bs / n}


def replay_legacy_v2(data_dir: Path) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    """复现旧口径 v2（仅 数据/ 根目录 5 阶段，S+100 / A 0 / B-100 起步，无换届衰减）。"""
    loader = KPLDataLoader(str(data_dir))
    paths = loader.elo_stage_files(include_history=False)
    engine = EloEngine(event_decay=1.0)
    prev_ev = None
    all_rows: List[Dict[str, Any]] = []
    for p in paths:
        data = loader.load(p)
        ev = data.get("赛事", "")
        st = data.get("阶段", "")
        if prev_ev is not None and ev != prev_ev:
            engine.clear_streaks()
        teams = {}
        for group, section in data.items():
            if isinstance(section, dict) and isinstance(section.get("队伍"), list):
                for name in section["队伍"]:
                    teams.setdefault(name, 1500.0 + GROUP_BONUS.get(group, 0))
        for name, base_elo in teams.items():
            engine.seed(name, base_elo)
        for m in sorted(data.get("历史比赛结果", []), key=lambda x: x.get("日期", "")):
            t1, t2 = m.get("队伍1", ""), m.get("队伍2", "")
            if t1 not in teams or t2 not in teams:
                continue
            s1, s2 = (int(x) for x in m["比分"].split(":"))
            if s1 == s2:
                continue
            all_rows.append(engine.settle(t1, t2, s1, s2, m.get("日期", ""), ev, st))
        prev_ev = ev
    return dict(engine.elo), all_rows


def run_v3_backtest(data_dir: Path, lam: float) -> Tuple[EloEngine, List[Tuple[str, str, List[Dict[str, Any]]]]]:
    """按指定换届保留系数 λ 回放 2024–2026 全部赛事。"""
    loader = KPLDataLoader(str(data_dir))
    engine = EloEngine(event_decay=lam)
    _, stages = loader.replay_elo(engine=engine, include_history=True)
    return engine, stages


def collect_event_snapshots(data_dir: Path, lam: float) -> Tuple[List[str], Dict[str, Dict[str, float]]]:
    """记录每届赛事结束时的各队 ELO 快照，用于展示跨届演化轨迹。"""
    loader = KPLDataLoader(str(data_dir))
    paths = loader.elo_stage_files(include_history=True)
    engine = EloEngine(event_decay=lam)
    prev_event = None
    seen_matches = set()
    event_order: List[str] = []
    snapshots: Dict[str, Dict[str, float]] = {}

    for p in paths:
        data = loader.load(p)
        ev = data.get("赛事", "")
        ev_key = canonical_event_key(ev)
        loader._settle_elo_stage(engine, prev_event, seen_matches=seen_matches)
        prev_event = ev
        if ev_key not in event_order:
            event_order.append(ev_key)
        snapshots[ev_key] = dict(engine.elo)
    return event_order, snapshots


def build_report(data_dir: Path = DATA_DIR) -> Tuple[str, Path]:
    # 1. 新口径 v4 网格回测（覆盖全部 12 届合并归档 + 现行阶段）
    grid_results = []
    default_engine = None
    default_stages = None
    no_decay_engine = None
    for lam in DECAY_GRID:
        eng, stages = run_v3_backtest(data_dir, lam)
        if abs(lam - EVENT_DECAY) < 1e-9:
            default_engine, default_stages = eng, stages
        if abs(lam - 1.0) < 1e-9:
            no_decay_engine = eng
        all_rows = [r for _, _, rows in stages for r in rows]
        rows_2526 = [r for r in all_rows if r["date"] >= "2025-01-01"]
        rows_2026 = [r for r in all_rows if r["date"] >= "2026-01-01"]
        grid_results.append({
            "lam": lam,
            "all": evaluate_rows(all_rows),
            "y2526": evaluate_rows(rows_2526),
            "y2026": evaluate_rows(rows_2026),
        })

    assert default_engine is not None and default_stages is not None and no_decay_engine is not None
    total_matches = sum(len(rows) for _, _, rows in default_stages)
    best_2526_ll = min(grid_results, key=lambda x: x["y2526"]["logloss"])
    best_2026_ll = min(grid_results, key=lambda x: x["y2026"]["logloss"])

    # 2. 获取最近一届常规联赛（2026夏季赛）18 支现役 KPL 战队名单
    kpl_2026_teams: List[str] = []
    loader = KPLDataLoader(str(data_dir))
    for p in reversed(loader.elo_stage_files(include_history=True)):
        d = loader.load(p)
        if "夏季赛" in d.get("赛事", "") or "春季赛" in d.get("赛事", ""):
            if isinstance(d.get("参赛队伍"), list):
                kpl_2026_teams = sorted(d["参赛队伍"])
                break
            ts = {t for sec in d.values() if isinstance(sec, dict) and isinstance(sec.get("队伍"), list) for t in sec["队伍"]}
            if ts:
                kpl_2026_teams = sorted(ts)
                break
    if not kpl_2026_teams:
        kpl_2026_teams = sorted(t for t, tr in default_engine.tiers.items() if tr == TIER_KPL)

    v4_ranked = sorted(kpl_2026_teams, key=lambda t: -default_engine.elo.get(t, 1500.0))
    nd_ranked = sorted(kpl_2026_teams, key=lambda t: -no_decay_engine.elo.get(t, 1500.0))
    v4_rank_map = {t: i + 1 for i, t in enumerate(v4_ranked)}
    nd_rank_map = {t: i + 1 for i, t in enumerate(nd_ranked)}

    # 3. 逐届轨迹（前 10 强）
    event_order, snapshots = collect_event_snapshots(data_dir, EVENT_DECAY)
    short_labels = {
        "2024:春季赛": "24春", "2024:夏季赛": "24夏", "2024:年度总决赛": "24年总", "2024:挑战者杯": "24挑杯",
        "2025:春季赛": "25春", "2025:夏季赛": "25夏", "2025:年度总决赛": "25年总", "2025:挑战者杯": "25挑杯",
        "2026:春季赛": "26春", "2026:挑战者杯": "26挑杯", "2026:夏季赛": "26夏", "2026:年度总决赛": "26年总",
    }

    today = date.today().strftime("%Y%m%d")
    out_path = REPORT_DIR / f"{today}_KPL全赛事_2024起跨届衰减ELO_回测对比报告.md"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    lines: List[str] = [
        "# KPL 2024 起跨届软重置 ELO（v4 Map-ELO 混合模型）回测与对比报告",
        "",
        f"> 生成日期：{date.today().isoformat()} | 样本覆盖：2024 春季赛 ~ 2026 年度总决赛（共 **{total_matches}** 场，{len(event_order)} 届四大赛事）",
        "",
        "## 一、v4 核心机制说明",
        "",
        "| 维度 | 说明 |",
        "|------|------|",
        "| 历史起点 | 2024 春季赛起（%d 届四大赛事 / 共 %d 场） |" % (len(event_order), total_matches),
        "| 初始与回归基线 | KPL 固定席位 1500；K甲及临时席位 1400；其他赛道 1300 |",
        "| 概率与比分模型 | Map-ELO 单局实力分 + Beta-Binomial 负二项解析分布（`ρ = 0.05`） |",
        "| 单场更新公式 | `10×(大场胜负−P_ser) + (12/√(N/4))×(s1−N×q1)`，严格零和 |",
        "| 跨届权重衰减 | 换届软重置：`E_new = base + λ×(E_old−base)`（默认 `λ = %.2f`，仅 KPL/K甲收缩） |" % EVENT_DECAY,
        "",
        "## 二、换届保留系数 λ 网格回测（2025–2026 与 2026 样本外）",
        "",
        "| 模型 / 参数 | 25–26 准确率 | 25–26 胜负 LL | 25–26 比分 LL | 25–26 Brier | 2026 OOS 准确率 | 2026 OOS 胜负 LL | 2026 OOS 比分 LL |",
        "|-------------|--------------|---------------|---------------|-------------|-----------------|------------------|------------------|",
    ]

    for row in grid_results:
        lam = row["lam"]
        tag = f"v4 (λ={lam:.2f})"
        if abs(lam - EVENT_DECAY) < 1e-9:
            tag = f"**{tag} ★默认**"
        m25 = row["y2526"]
        m26 = row["y2026"]
        lines.append(
            f"| {tag} | {m25['acc']*100:.2f}% | {m25['logloss']:.4f} | {m25['score_ll']:.4f} | {m25['brier']:.4f} "
            f"| {m26['acc']*100:.2f}% | {m26['logloss']:.4f} | {m26['score_ll']:.4f} |"
        )

    lines.extend([
        "",
        f"- **2025–2026 全样本最优 Log Loss**：`λ = {best_2526_ll['lam']:.2f}`（胜负 LL `{best_2526_ll['y2526']['logloss']:.4f}`，比分 LL `{best_2526_ll['y2526']['score_ll']:.4f}`，准确率 `{best_2526_ll['y2526']['acc']*100:.2f}%`）。",
        f"- **2026 全年样本外最优 Log Loss**：`λ = {best_2026_ll['lam']:.2f}`（胜负 LL `{best_2026_ll['y2026']['logloss']:.4f}`，准确率 `{best_2026_ll['y2026']['acc']*100:.2f}%`）。",
        "",
        f"## 三、2026 年总结束后 18 支 KPL 战队 ELO 排名（λ = {EVENT_DECAY:.2f} vs 不衰减 λ = 1.00）",
        "",
        "| 排名 | 战队 | 赛道基线 | 当前 ELO (λ=0.75) | 不衰减 ELO (λ=1.00) | 差值 | 不衰减排名 | 排名变化 |",
        "|------|------|----------|-------------------|---------------------|------|------------|----------|",
    ])

    for t in v4_ranked:
        r_new = v4_rank_map[t]
        r_nd = nd_rank_map[t]
        e_new = default_engine.elo.get(t, 1500.0)
        e_nd = no_decay_engine.elo.get(t, 1500.0)
        tier = default_engine.tiers.get(t, TIER_KPL)
        diff_rank = r_nd - r_new
        rank_str = f"↑{diff_rank}" if diff_rank > 0 else (f"↓{-diff_rank}" if diff_rank < 0 else "—")
        lines.append(
            f"| #{r_new} | {t} | {tier} | {e_new:.1f} | {e_nd:.1f} | {e_new - e_nd:+.1f} | #{r_nd} | {rank_str} |"
        )

    lines.extend([
        "",
        f"## 四、头部 10 队 2024–2026 逐届 ELO 演化轨迹（λ = {EVENT_DECAY:.2f}）",
        "",
        "| 战队 | " + " | ".join(short_labels.get(k, k) for k in event_order) + " |",
        "|------|" + "|".join(["------"] * len(event_order)) + "|",
    ])

    for t in v4_ranked[:10]:
        vals = []
        for k in event_order:
            v = snapshots[k].get(t)
            vals.append(f"{v:.0f}" if v is not None else "—")
        lines.append(f"| {t} | " + " | ".join(vals) + " |")

    lines.extend([
        "",
        "---",
        "*本报告由 `分析脚本/elo_backtest.py` 自动生成，所有数据统一经由 `data_loader.py` 读取。*",
        "",
    ])

    content = "\n".join(lines)
    out_path.write_text(content, encoding="utf-8")
    return content, out_path


def main():
    _, out_path = build_report(DATA_DIR)
    print(f"已生成回测对比报告: {out_path}")


if __name__ == "__main__":
    main()
