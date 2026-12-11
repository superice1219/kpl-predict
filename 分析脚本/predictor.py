#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系列赛比分预测（第一层，v4 统一走 Map-ELO + Beta-Binomial 负二项解析分布）

按赛制（BO1/BO3/BO5/BO7/BO9）给出双方获胜概率与全部精确比分概率。
所有分析脚本的"比分预测"统一经由本模块，与 elo_engine.py 共用同一概率口径，
不再维护手工比分锚点表。
"""

import random
from typing import Dict, List, Optional, Tuple

from elo_engine import SERIES_RHO, beta_binom_series_probs, map_win_prob


def wins_needed(best_of: int) -> int:
    """系列赛需要赢几局（BO1 → 1，BO3 → 2，BO5 → 3，BO7 → 4，BO9 → 5）"""
    if best_of not in (1, 3, 5, 7, 9):
        raise ValueError(f"不支持的赛制: BO{best_of}")
    return (best_of + 1) // 2


def series_outcomes(elo_a: float, elo_b: float, best_of: int,
                    rho: float = SERIES_RHO) -> List[Dict[str, object]]:
    """列出全部比分结果：winner 为 'a'/'b'，score 为 (a局数, b局数)，prob 为精确概率"""
    n = wins_needed(best_of)
    q = map_win_prob(elo_a, elo_b)
    a_probs, b_probs = beta_binom_series_probs(q, n, rho=rho)

    outcomes: List[Dict[str, object]] = []
    for lost, prob in enumerate(a_probs):
        outcomes.append({"winner": "a", "score": (n, lost), "label": f"{n}:{lost}", "prob": prob})
    for lost, prob in enumerate(b_probs):
        outcomes.append({"winner": "b", "score": (lost, n), "label": f"{lost}:{n}", "prob": prob})
    return outcomes


def predict_series(elo_a: float, elo_b: float, best_of: int,
                   rho: float = SERIES_RHO) -> Dict[str, object]:
    """一场系列赛的完整预测：双方系列赛胜率、最可能比分、完整比分分布"""
    outcomes = series_outcomes(elo_a, elo_b, best_of, rho=rho)
    p_a = sum(o["prob"] for o in outcomes if o["winner"] == "a")
    best = max(outcomes, key=lambda o: o["prob"])
    return {"p_a": p_a, "p_b": 1.0 - p_a, "best": best, "outcomes": outcomes}


def sample_series(elo_a: float, elo_b: float, best_of: int,
                  rng: Optional[random.Random] = None,
                  rho: float = SERIES_RHO) -> Tuple[str, Tuple[int, int]]:
    """按比分分布抽样一场系列赛，返回 (胜者 a/b, 比分)"""
    return pick_outcome(series_outcomes(elo_a, elo_b, best_of, rho=rho), rng)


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
