#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系列赛比分预测（第一层）

按赛制（BO1/BO3/BO5/BO7）给出双方获胜概率与各比分概率。
所有分析脚本的"比分预测"都应走这里，避免每个报告各写一套分布。

口径：
- BO5 沿用 elo_engine.score_weights 的既有锚点（不改动现有预测数值）
- BO7 使用 4:0/4:1/4:2/4:3 锚点：形状参考 2026 赛季 17 场 BO7
  （4:0 罕见、4:1 最多），按 ELO 差距倾斜；劣势方爆冷更偏向打满
- BO3 使用 2:0/2:1 锚点；BO1 只有 1:0/0:1
"""

import random
from typing import Dict, List, Optional, Sequence, Tuple

from elo_engine import elo_win_prob, score_weights

# (gap, 优势方丢局权重, 劣势方丢局权重)
# BO7 权重顺序: 4:0, 4:1, 4:2, 4:3
_BO7_ANCHORS = [
    (0.00, (0.02, 0.28, 0.30, 0.40), (0.02, 0.28, 0.30, 0.40)),
    (0.10, (0.03, 0.34, 0.29, 0.34), (0.02, 0.16, 0.30, 0.52)),
    (0.25, (0.06, 0.40, 0.28, 0.26), (0.01, 0.08, 0.28, 0.63)),
    (0.45, (0.12, 0.46, 0.24, 0.18), (0.00, 0.03, 0.25, 0.72)),
]

# BO3 权重顺序: 2:0, 2:1
_BO3_ANCHORS = [
    (0.00, (0.42, 0.58), (0.42, 0.58)),
    (0.10, (0.48, 0.52), (0.30, 0.70)),
    (0.25, (0.58, 0.42), (0.18, 0.82)),
    (0.45, (0.68, 0.32), (0.10, 0.90)),
]


def wins_needed(best_of: int) -> int:
    """系列赛需要赢几局（BO5 → 3）"""
    if best_of not in (1, 3, 5, 7):
        raise ValueError(f"不支持的赛制: BO{best_of}")
    return (best_of + 1) // 2


def _interp(anchors: Sequence, gap: float) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """按 gap 在锚点间线性插值（C0 连续）"""
    if gap <= anchors[0][0]:
        return anchors[0][1], anchors[0][2]
    for k in range(len(anchors) - 1):
        g0, fav0, dog0 = anchors[k]
        g1, fav1, dog1 = anchors[k + 1]
        if g0 <= gap <= g1:
            t = (gap - g0) / (g1 - g0)
            return (tuple(a + (b - a) * t for a, b in zip(fav0, fav1)),
                    tuple(a + (b - a) * t for a, b in zip(dog0, dog1)))
    return anchors[-1][1], anchors[-1][2]


def series_weights(gap: float, best_of: int) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """优势方/劣势方"丢局数"分布；BO5 直接复用 elo_engine 的既有锚点"""
    n = wins_needed(best_of)
    if n == 1:
        return (1.0,), (1.0,)
    if n == 3:
        return score_weights(gap)
    if n == 2:
        return _interp(_BO3_ANCHORS, gap)
    return _interp(_BO7_ANCHORS, gap)


def series_outcomes(elo_a: float, elo_b: float, best_of: int) -> List[Dict[str, object]]:
    """列出全部比分结果：winner 为 'a'/'b'，score 为 (a局数, b局数)"""
    p_a = elo_win_prob(elo_a, elo_b)
    fav_w, dog_w = series_weights(abs(p_a - 0.5), best_of)
    a_w, b_w = (fav_w, dog_w) if p_a >= 0.5 else (dog_w, fav_w)
    n = wins_needed(best_of)
    outcomes = []
    for lost, w in enumerate(a_w):
        outcomes.append({"winner": "a", "score": (n, lost), "label": f"{n}:{lost}", "prob": p_a * w})
    for lost, w in enumerate(b_w):
        outcomes.append({"winner": "b", "score": (lost, n), "label": f"{lost}:{n}", "prob": (1 - p_a) * w})
    return outcomes


def predict_series(elo_a: float, elo_b: float, best_of: int) -> Dict[str, object]:
    """一场系列赛的完整预测：双方胜率、最可能比分、比分分布"""
    outcomes = series_outcomes(elo_a, elo_b, best_of)
    p_a = sum(o["prob"] for o in outcomes if o["winner"] == "a")
    best = max(outcomes, key=lambda o: o["prob"])
    return {"p_a": p_a, "p_b": 1 - p_a, "best": best, "outcomes": outcomes}


def sample_series(elo_a: float, elo_b: float, best_of: int,
                  rng: Optional[random.Random] = None) -> Tuple[str, Tuple[int, int]]:
    """按比分分布抽样一场系列赛，返回 (胜者 a/b, 比分)"""
    return pick_outcome(series_outcomes(elo_a, elo_b, best_of), rng)


def pick_outcome(outcomes: List[Dict[str, object]],
                 rng: Optional[random.Random] = None) -> Tuple[str, Tuple[int, int]]:
    """从已计算好的比分分布中抽样（供固定 ELO 的大批量模拟复用）"""
    rng = rng or random
    r = rng.random()
    cum = 0.0
    for o in outcomes:
        cum += o["prob"]
        if r < cum:
            return o["winner"], o["score"]
    return outcomes[-1]["winner"], outcomes[-1]["score"]
