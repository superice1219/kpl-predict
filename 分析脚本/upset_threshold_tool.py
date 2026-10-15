#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 爆冷阈值调节工具（只读）

拖动滑条调整"爆冷"判定阈值，实时查看全赛季哪些比赛会被判为爆冷、
连击次数与放大倍率，用于给 elo_engine.UPSET_THRESHOLD 定标。
只读工具：不修改数据文件，也不参与正式分析。

运行：python 分析脚本/upset_threshold_tool.py
"""

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KPLDataLoader  # noqa: E402  数据统一走 data_loader
from elo_engine import (EloEngine, K_MAP, STREAK_CAP, STREAK_MODE_COUNT,  # noqa: E402
                        STREAK_MODE_STRICT, STREAK_STEP, STREAK_TRIGGER,
                        UPSET_THRESHOLD)

GROUP_BONUS = {"S组": 100, "A组": 0, "B组": -100}  # 与 data_loader.compute_elo_ratings 保持一致


def load_stages():
    """读取 数据/ 下所有阶段文件，按数据日期排序（跳过 .分析快照.json 等隐藏文件）"""
    stages = []
    loader = KPLDataLoader(str(DATA_DIR))
    for path in DATA_DIR.glob("*.json"):
        if path.name.startswith("."):
            continue
        data = loader.load(path)
        groups = [k for k in data if isinstance(data[k], dict) and "队伍" in data[k]]
        stages.append({
            "赛事": data.get("赛事", ""),
            "阶段": data.get("阶段", ""),
            "数据日期": data.get("数据日期", ""),
            "队伍": [(t, g) for g in groups for t in data[g]["队伍"]],
            "比赛": data.get("历史比赛结果", []),
        })
    stages.sort(key=lambda s: (s["数据日期"], s["阶段"]))
    return stages


STAGES = load_stages()


def simulate(threshold, streak_mode=STREAK_MODE_STRICT):
    """按给定阈值跑一遍全赛季链，返回 (爆冷明细, 汇总)

    连击只在同一赛事内累计（赛事边界重置）；
    严格连续口径下非爆冷场次双方连击清零，累计口径下这些场次忽略不计。
    """
    engine = EloEngine(threshold=threshold, streak_mode=streak_mode)
    rows = []
    stats = {"总场次": 0, "爆冷": 0, "触发": 0, "最长爆冷连击": 0,
             "最长被爆冷连击": 0, "分阶段": []}
    cur_event = None
    for st in STAGES:
        if st["赛事"] != cur_event:
            engine.clear_streaks()  # 赛事边界：连击重新开始
            cur_event = st["赛事"]
        for team, group in st["队伍"]:
            engine.seed(team, 1500 + GROUP_BONUS.get(group, 0))

        n_upset = 0
        for m in sorted(st["比赛"], key=lambda x: x.get("日期", "")):
            t1, t2 = m["队伍1"], m["队伍2"]
            if t1 not in engine.elo or t2 not in engine.elo:
                continue
            s1, s2 = (int(x) for x in m["比分"].split(":"))
            if s1 == s2:
                continue
            r = engine.settle(t1, t2, s1, s2, m.get("日期", ""), st["赛事"], st["阶段"])
            stats["总场次"] += 1
            if not r["upset"]:
                continue
            n_upset += 1
            stats["爆冷"] += 1
            stats["触发"] += 1 if r["mult"] > 1.0 else 0
            stats["最长爆冷连击"] = max(stats["最长爆冷连击"], r["streak_dog"])
            stats["最长被爆冷连击"] = max(stats["最长被爆冷连击"], r["streak_fav"])
            rows.append(r)
        stats["分阶段"].append((st["赛事"], st["阶段"], n_upset))
    return rows, stats


def fav_delta(r, key):
    """被爆冷方（优势方）的变化：r[key] 是队伍1的变化，按优势方归属取符号"""
    return r[key] if r["fav"] == r["t1"] else -r[key]


class UpsetThresholdTool:
    COLUMNS = [
        ("日期", 92), ("赛事", 150), ("阶段", 108), ("对阵", 210),
        ("优势方（赛前胜率）", 178), ("爆冷方", 150), ("连击 爆冷/被爆冷", 150),
        ("倍率", 62), ("被爆冷方 ELO 变化", 152),
    ]

    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("KPL 爆冷阈值调节工具")
        root.geometry(f"{sum(w for _, w in self.COLUMNS) + 40}x640")
        self.threshold = tk.DoubleVar(value=UPSET_THRESHOLD)
        self.streak_mode = tk.StringVar(value=STREAK_MODE_STRICT)
        self._build()
        self.refresh()

    def _build(self):
        top = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        top.pack(fill="x")

        ttk.Label(top, text="爆冷阈值（优势方赛前胜率 ≥）", font=("Microsoft YaHei", 10, "bold")
                  ).pack(side="left")
        ttk.Label(top, text="0.50").pack(side="left", padx=(10, 2))
        scale = ttk.Scale(top, from_=0.50, to=0.95, orient="horizontal",
                          variable=self.threshold, command=lambda _v: self.refresh())
        scale.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Label(top, text="0.95").pack(side="left", padx=(2, 10))
        self.value_label = ttk.Label(top, text="0.60", font=("Consolas", 12, "bold"), width=6)
        self.value_label.pack(side="left")

        mode_bar = ttk.Frame(self.root, padding=(12, 4, 12, 0))
        mode_bar.pack(fill="x")
        ttk.Label(mode_bar, text="连击口径", font=("Microsoft YaHei", 10, "bold")).pack(side="left")
        ttk.Radiobutton(mode_bar, text="严格连续（中间出现任何非爆冷场次就清零）",
                        value=STREAK_MODE_STRICT, variable=self.streak_mode,
                        command=lambda: self.refresh()).pack(side="left", padx=(10, 16))
        ttk.Radiobutton(mode_bar, text="累计（只在爆冷/被爆冷时递增，其它场次忽略）",
                        value=STREAK_MODE_COUNT, variable=self.streak_mode,
                        command=lambda: self.refresh()).pack(side="left")

        info = ttk.Frame(self.root, padding=(12, 0, 12, 6))
        info.pack(fill="x")
        self.summary_label = ttk.Label(info, text="", font=("Microsoft YaHei", 10, "bold"))
        self.summary_label.pack(anchor="w")
        self.stage_label = ttk.Label(info, text="", font=("Microsoft YaHei", 9))
        self.stage_label.pack(anchor="w", pady=(2, 0))

        table = ttk.Frame(self.root, padding=(12, 0, 12, 0))
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=[c for c, _ in self.COLUMNS], show="headings")
        for col, width in self.COLUMNS:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=width, anchor="center", stretch=False)
        self.tree.tag_configure("amp", background="#fff3cd")  # 触发放大的场次底色
        bar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        note = (
            f"连击仅在同一赛事内累计（跨赛事重新计数）；第 {STREAK_TRIGGER} 次起放大，"
            f"倍率 = 1 + {STREAK_STEP} × (连击 − {STREAK_TRIGGER - 1})，封顶 {STREAK_CAP}；"
            f"K_MAP = {K_MAP:g}；黄底行为触发放大的场次"
        )
        ttk.Label(self.root, text=note, padding=(12, 6, 12, 10),
                  font=("Microsoft YaHei", 9), foreground="#555555").pack(fill="x")

    def refresh(self):
        threshold = round(self.threshold.get(), 2)
        rows, stats = simulate(threshold, self.streak_mode.get())
        self.value_label.config(text=f"{threshold:.2f}")
        total = stats["总场次"] or 1
        self.summary_label.config(
            text=f"全赛季 {stats['总场次']} 场：判为爆冷 {stats['爆冷']} 场"
                 f"（{stats['爆冷'] / total * 100:.0f}%），触发放大 {stats['触发']} 次，"
                 f"最长连击 爆冷方 {stats['最长爆冷连击']} 次 / 被爆冷方 {stats['最长被爆冷连击']} 次"
        )
        self.stage_label.config(
            text="分阶段爆冷场次：" + "，".join(f"{ev} {st} {n} 场" for ev, st, n in stats["分阶段"])
        )

        self.tree.delete(*self.tree.get_children())
        for r in rows:
            base, amp = fav_delta(r, "d1_base"), fav_delta(r, "d1")
            self.tree.insert("", "end", values=(
                r["date"], r["event"], r["stage"],
                f"{r['t1']} {r['s1']}:{r['s2']} {r['t2']}",
                f"{r['fav']}（{r['p_fav'] * 100:.1f}%）",
                r["dog"],
                f"{r['streak_dog']} / {r['streak_fav']}",
                f"×{r['mult']:.1f}" if r["mult"] > 1.0 else "—",
                f"{base:+.0f} → {amp:+.0f}" if r["mult"] > 1.0 else f"{amp:+.0f}",
            ), tags=("amp",) if r["mult"] > 1.0 else ())


def main():
    root = tk.Tk()
    UpsetThresholdTool(root)
    root.mainloop()


if __name__ == "__main__":
    main()
