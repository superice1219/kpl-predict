#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 评分与比分模型 v4（Map-ELO 单局统一建模 + Beta-Binomial 负二项赛制映射）

本模块将「预测」与「结算」统一在同一套概率模型下：
1. 单小局实力分（Map-ELO）：
   q1 = 1 / (1 + 10^((E2 - E1) / 400)) 表示队伍1在单小局中的理论胜率。
2. Beta-Binomial 负二项赛制映射（支持任意 BO1/BO3/BO5/BO7/BO9）：
   引入同场相关性参数 SERIES_RHO（默认 0.05，刻画当日状态/BP压制带来的横扫偏多），
   解析导出任意 n 胜制下全部精确比分概率 P(n:k) 与系列赛胜率 P_series，
   彻底取代手工锚点表与硬夹紧区间。
3. 混合逐场结算（大场胜负 + √N 归一化小局净胜偏差）：
   ΔE1 = K_SERIES × (I(s1 > s2) − P_series) + (K_MAP / √(N / 4)) × (s1 − N × q1)
   双方严格零和、主客互换严格反对称；既赋予赢下系列赛明确价值（消除 4:2 扣分），
   又保留大比分横扫含金量，同时抑制 BO7/BO9 的方差膨胀。
4. 换届软重置（均值回归）：
   每进入新一届赛事时，对所有已登记的 KPL（基线 1500）与 K甲/临时席位（基线 1400）战队
   向各自赛道基线收缩 E_new = base + EVENT_DECAY × (E_old - base)（默认保留 75%），
   其他非职业赛道（基线 1300）不收缩；同一赛事内各阶段连续继承不衰减。
"""

import math
import sys
from typing import Dict, List, Optional, Tuple

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# ====== 超参数（v4，经 2024–2025 冻结选参 + 2026 样本外盲测验证） ======
ELO_DIVISOR = 400.0      # 标准 ELO 标度（单小局胜率）
K_SERIES = 10.0          # 大场系列赛胜负更新权重
K_MAP = 12.0             # 小局净胜偏差权重（按 √(N/4) 归一化）
SERIES_RHO = 0.05        # 同场局间相关性（Beta-Binomial 过离散系数）
UPSET_THRESHOLD = 0.65   # 爆冷判定阈值：赛前系列赛胜率 ≥ 此值的优势方输球记为爆冷

# 赛道基线与换届衰减（2024 起跨届累计机制）
TIER_KPL = "KPL"
TIER_KGL = "K甲"
TIER_OTHER = "其他"
BASE_ELO_KPL = 1500.0    # KPL 固定席位统一初始分与回归基线
BASE_ELO_KGL = 1400.0    # K甲及 KPL 临时席位初始分与回归基线
BASE_ELO_OTHER = 1300.0  # 其他赛道（主播/全国大赛/青训/海外等）初始分
TIER_BASE_ELO = {
    TIER_KPL: BASE_ELO_KPL,
    TIER_KGL: BASE_ELO_KGL,
    TIER_OTHER: BASE_ELO_OTHER,
}
DECAY_TIERS = {TIER_KPL, TIER_KGL}  # 换届时统一收缩的赛道（其他赛道不收缩）
EVENT_DECAY = 0.75       # 换届保留系数 λ：每进入新一届赛事，偏离基线部分保留 75%

# 历史爆冷连击口径常量（保留供 upset_threshold_tool.py 统计分析，v4 正式结算默认不放大）
STREAK_TRIGGER = 3
STREAK_STEP = 0.3
STREAK_CAP = 2.2
STREAK_MODE_STRICT = "strict"
STREAK_MODE_COUNT = "count"


# ====== 单小局胜率与系列赛 Beta-Binomial 分布 ======
def map_win_prob(elo_a: float, elo_b: float) -> float:
    """A队单小局获胜概率（标准 400 标度）"""
    return 1.0 / (1.0 + 10.0 ** ((elo_b - elo_a) / ELO_DIVISOR))


def _log_beta(a: float, b: float) -> float:
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)


def beta_binom_series_probs(q: float, n_win: int,
                            rho: float = SERIES_RHO) -> Tuple[List[float], List[float]]:
    """计算 n_win 胜制（BO(2*n_win-1)）下全部精确比分的概率分布。

    返回 (a_probs, b_probs)：
    - a_probs[k] = P(A 以 n_win:k 胜), k = 0, ..., n_win - 1
    - b_probs[k] = P(B 以 n_win:k 胜), k = 0, ..., n_win - 1
    当 rho <= 0 时退化为标准独立同分布负二项分布；总概率恒为 1。
    """
    if n_win < 1:
        raise ValueError(f"n_win 必须为正整数，收到: {n_win}")
    q = min(max(q, 1e-9), 1.0 - 1e-9)
    if n_win == 1:
        return [q], [1.0 - q]

    if rho <= 1e-9:
        a_probs = [
            math.comb(n_win - 1 + k, k) * (q ** n_win) * ((1.0 - q) ** k)
            for k in range(n_win)
        ]
        b_probs = [
            math.comb(n_win - 1 + k, k) * ((1.0 - q) ** n_win) * (q ** k)
            for k in range(n_win)
        ]
        return a_probs, b_probs

    m = (1.0 - rho) / rho
    alpha = q * m
    beta = (1.0 - q) * m
    log_b0 = _log_beta(alpha, beta)

    a_probs: List[float] = []
    b_probs: List[float] = []
    for k in range(n_win):
        log_c = math.lgamma(n_win + k) - math.lgamma(n_win) - math.lgamma(k + 1)
        a_probs.append(math.exp(log_c + _log_beta(alpha + n_win, beta + k) - log_b0))
        b_probs.append(math.exp(log_c + _log_beta(alpha + k, beta + n_win) - log_b0))
    return a_probs, b_probs


def series_win_prob(elo_a: float, elo_b: float, best_of: int = 5,
                    rho: float = SERIES_RHO) -> float:
    """A队在指定赛制（BO1/BO3/BO5/BO7/BO9）下赢得整个系列赛的概率。"""
    if best_of < 1 or best_of % 2 == 0:
        raise ValueError(f"赛制 best_of 必须为正奇数，收到: {best_of}")
    q = map_win_prob(elo_a, elo_b)
    if best_of == 1:
        return q
    n_win = (best_of + 1) // 2
    a_probs, _ = beta_binom_series_probs(q, n_win, rho)
    return sum(a_probs)


def elo_win_prob(elo_a: float, elo_b: float, best_of: int = 1,
                 rho: float = SERIES_RHO) -> float:
    """胜率入口：默认 best_of=1 返回单局胜率（Map-ELO），指定 best_of 返回对应系列赛胜率。"""
    if best_of == 1:
        return map_win_prob(elo_a, elo_b)
    return series_win_prob(elo_a, elo_b, best_of=best_of, rho=rho)


def get_match_outcomes(elo_or_q: float, elo_b: Optional[float] = None,
                       best_of: int = 5, rho: float = SERIES_RHO) -> List[Dict[str, float]]:
    """返回指定赛制（默认 BO5）全部比分结果的净胜分与概率分布。

    支持两种传参：
    - get_match_outcomes(elo_a, elo_b, best_of=5)：按双方 Map-ELO 计算（推荐）
    - get_match_outcomes(q_map)：直接传入主队单局胜率 q_map（向后兼容旧签名）
    """
    q = map_win_prob(elo_or_q, elo_b) if elo_b is not None else float(elo_or_q)
    n_win = (best_of + 1) // 2
    a_probs, b_probs = beta_binom_series_probs(q, n_win, rho)

    outcomes: List[Dict[str, float]] = []
    for k, prob in enumerate(a_probs):
        net = n_win - k
        outcomes.append({"home_net": net, "away_net": -net, "prob": prob})
    for k, prob in enumerate(b_probs):
        net = n_win - k
        outcomes.append({"home_net": -net, "away_net": net, "prob": prob})
    return outcomes


# ====== 逐场结算公式（v4：大场胜负 + √N 归一化小局偏差） ======
def match_delta(e1: float, e2: float, s1: int, s2: int,
                mult: float = 1.0, k_map: float = K_MAP,
                k_series: float = K_SERIES,
                rho: float = SERIES_RHO) -> Tuple[float, float]:
    """结算一场已完赛对阵，返回 (队伍1变化, 队伍2变化)，双方严格零和。

    公式：
        q1 = map_win_prob(e1, e2)
        P_series = series_win_prob(e1, e2, best_of=2*max(s1,s2)-1, rho=rho)
        ΔE1 = mult × [K_SERIES × (I(s1 > s2) − P_series)
                      + (K_MAP / √((s1 + s2) / 4)) × (s1 − (s1 + s2) × q1)]
    """
    if s1 == s2:
        return 0.0, 0.0
    q1 = map_win_prob(e1, e2)
    n_win = max(s1, s2)
    a_probs, _ = beta_binom_series_probs(q1, n_win, rho)
    p_series = sum(a_probs)

    win1 = 1.0 if s1 > s2 else 0.0
    total_games = s1 + s2
    d1 = mult * (
        k_series * (win1 - p_series)
        + (k_map / math.sqrt(total_games / 4.0)) * (s1 - total_games * q1)
    )
    return d1, -d1


class EloEngine:
    """逐场结算引擎：维护 Map-ELO、赛道层级与爆冷统计状态（仅内存，不落盘）"""

    def __init__(self, elo: Optional[Dict[str, float]] = None,
                 streaks: Optional[Dict[str, List[int]]] = None,
                 threshold: float = UPSET_THRESHOLD,
                 k_map: float = K_MAP, k_series: float = K_SERIES,
                 rho: float = SERIES_RHO,
                 trigger: int = STREAK_TRIGGER, step: float = STREAK_STEP,
                 cap: float = STREAK_CAP, streak_mode: str = STREAK_MODE_STRICT,
                 use_streak_mult: bool = False,
                 event_decay: float = EVENT_DECAY,
                 team_tiers: Optional[Dict[str, str]] = None):
        self.elo = dict(elo or {})
        self.streaks = {t: list(v) for t, v in (streaks or {}).items()}
        self.tiers = {t: TIER_KPL for t in self.elo}
        if team_tiers:
            self.tiers.update(team_tiers)
        self.threshold = threshold
        self.k_map = k_map
        self.k_series = k_series
        self.rho = rho
        self.trigger = trigger
        self.step = step
        self.cap = cap
        self.streak_mode = streak_mode
        self.use_streak_mult = use_streak_mult
        self.event_decay = event_decay

    def seed(self, team: str, default_elo: Optional[float] = None,
             tier: Optional[str] = None):
        """登记队伍：缺省按赛道基线起步，连击从 0 起（幂等）。

        若队伍从低级赛道升入更高级赛道（如经显式标注升为固定席位 KPL），
        同步更新其赛道层级，但不覆盖已有 ELO。
        """
        tier_rank = {TIER_OTHER: 0, TIER_KGL: 1, TIER_KPL: 2}
        if tier is not None:
            prev = self.tiers.get(team)
            if prev is None or tier_rank.get(tier, 0) > tier_rank.get(prev, 0):
                self.tiers[team] = tier
        else:
            self.tiers.setdefault(team, TIER_KPL)

        if default_elo is None:
            default_elo = TIER_BASE_ELO.get(self.tiers[team], BASE_ELO_KPL)
        self.elo.setdefault(team, default_elo)
        self.streaks.setdefault(team, [0, 0])

    def clear_streaks(self):
        """清空全部连击（用于赛事边界）"""
        self.streaks = {t: [0, 0] for t in self.streaks}

    def decay_for_new_event(self, decay: Optional[float] = None) -> Dict[str, float]:
        """换届软重置（均值回归）并清空爆冷连击。

        仅对 DECAY_TIERS（KPL 与 K甲）中的全部已登记队伍向各自赛道基线收缩：
            E_new = base + lam * (E_old - base)
        其他赛道（主播/全国大赛/青训/海外等）不收缩。
        """
        lam = self.event_decay if decay is None else decay
        changes: Dict[str, float] = {}
        if lam != 1.0:
            for team, old_elo in list(self.elo.items()):
                tier = self.tiers.get(team, TIER_KPL)
                if tier not in DECAY_TIERS:
                    continue
                base = TIER_BASE_ELO.get(tier, BASE_ELO_KPL)
                new_elo = base + lam * (old_elo - base)
                self.elo[team] = new_elo
                if new_elo != old_elo:
                    changes[team] = new_elo - old_elo
        self.clear_streaks()
        return changes

    def settle(self, t1: str, t2: str, s1: int, s2: int,
               date: str = "", event: str = "", stage: str = "") -> Dict[str, object]:
        """结算一场已打完的比赛，原地更新 ELO 与爆冷记录，返回本场明细。"""
        e1, e2 = self.elo[t1], self.elo[t2]
        q1 = map_win_prob(e1, e2)
        n_win = max(s1, s2)
        a_probs, b_probs = beta_binom_series_probs(q1, n_win, self.rho)
        p1 = sum(a_probs)
        exact_prob = a_probs[s2] if s1 > s2 else b_probs[s1]

        winner = t1 if s1 > s2 else t2
        if p1 >= 0.5:
            fav, dog, p_fav = t1, t2, p1
        else:
            fav, dog, p_fav = t2, t1, 1.0 - p1
        is_upset = s1 != s2 and winner == dog and p_fav >= self.threshold

        w1, l1 = self.streaks[t1]
        w2, l2 = self.streaks[t2]
        if is_upset:
            if dog == t1:
                w1, l2 = w1 + 1, l2 + 1
                if self.streak_mode == STREAK_MODE_STRICT:
                    l1 = w2 = 0
            else:
                w2, l1 = w2 + 1, l1 + 1
                if self.streak_mode == STREAK_MODE_STRICT:
                    l2 = w1 = 0
        elif self.streak_mode == STREAK_MODE_STRICT:
            w1 = l1 = w2 = l2 = 0
        self.streaks[t1] = [w1, l1]
        self.streaks[t2] = [w2, l2]

        n_dog = w1 if dog == t1 else w2
        n_fav = l1 if fav == t1 else l2
        if self.use_streak_mult and is_upset:
            mult = min(1.0 + self.step * max(0, max(n_dog, n_fav) - self.trigger + 1), self.cap)
        else:
            mult = 1.0

        d1_base = match_delta(
            e1, e2, s1, s2,
            mult=1.0, k_map=self.k_map, k_series=self.k_series, rho=self.rho,
        )[0]
        d1 = d1_base * mult
        self.elo[t1] = e1 + d1
        self.elo[t2] = e2 - d1

        return {
            "date": date, "event": event, "stage": stage,
            "t1": t1, "t2": t2, "s1": s1, "s2": s2,
            "q1": q1, "p1": p1, "exact_prob": exact_prob,
            "p_fav": p_fav, "fav": fav, "dog": dog, "upset": is_upset,
            "streak_dog": n_dog, "streak_fav": n_fav, "mult": mult,
            "d1_base": d1_base, "d1": d1, "d2": -d1,
        }
