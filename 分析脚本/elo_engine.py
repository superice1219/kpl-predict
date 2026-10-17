#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 评分与比分模型（预测与结算共用同一处口径）

本模块集中两件事，避免同一套公式散落在多个脚本里：
1. 比分先验模型：由赛前胜率推出 6 种比分（3:0/3:1/3:2 双方）的概率分布
2. ELO 逐局结算引擎：按「实际小局得分 − 预期小局得分」更新 ELO，含爆冷连击放大

口径要点：
- 赛前胜率 p = 1/(1+10^(ΔELO/400))，沿用标准 400 标度
- 预期小局胜率 p_map 由比分先验模型推出，并按"极限 x:1"双向夹紧到
  [1/(N+1), N/(N+1)]：BO5 → [1/4, 3/4]、BO7 → [1/5, 4/5]、BO3 → [1/3, 2/3]。
  这个"每局胜率"是两队实力对比的属性，与系列赛长度无关，因此 BO5 与 BO7 共用同一个
  期望值；差异只体现在总局数（BO7 局数多，同一份偏差带来更大变化）。
  BO5 在 ELO 差约 500 以上时上限生效，3:1 恰好零变动（"给一分的空间"）；
  BO7 的 4:1 理论零点是 0.8，而模型期望的上确界约 0.796，所以 4:1 是接近 0 的
  小幅加分（约 +3 分），不是精确零点。
- 每场变化 = K_MAP × (实际小局胜数 − 总局数 × p_map)，双方零和
- 碾压折扣：被看好的一方"超额赢球"（通常是横扫）时，正变化再乘 w(ΔELO)，
  ΔELO ≤ 300 不打折、≥ 600 折到 0.1；爆冷（劣势方赢）的奖励不打折
- 爆冷 = 赛前胜率≥UPSET_THRESHOLD 的优势方输球；连续 STREAK_TRIGGER 次起放大，
  倍率 = 1 + STREAK_STEP × (连击 − STREAK_TRIGGER + 1)，封顶 STREAK_CAP，双方对称施加
- 连击只在同一赛事内累计（赛事边界由调用方负责重置），口径两种：
  STREAK_MODE_STRICT 严格连续（中间出现任何非爆冷场次就清零）、
  STREAK_MODE_COUNT 累计（只在爆冷/被爆冷时递增，其它场次忽略）
"""

import sys
from typing import Dict, List, Optional, Tuple

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# ====== 超参数 ======
ELO_DIVISOR = 400.0      # 标准 ELO 标度
K_MAP = 32.0             # 每小局 K 值（沿用旧公式在势均力敌时的量级）
UPSET_THRESHOLD = 0.65   # 爆冷阈值：赛前胜率≥此值的优势方输球才算爆冷（2026-10-15 定标）
STREAK_TRIGGER = 3       # 连击达到此次数起开始放大
STREAK_STEP = 0.3        # 连击每多一次，倍率增加多少
STREAK_CAP = 2.2         # 倍率封顶

# 碾压折扣（只作用于"被看好一方的正变化"）
STEAMROLL_START = 300.0  # ELO 差 ≤ 300：不打折
STEAMROLL_END = 600.0    # ELO 差 ≥ 600：打到底
STEAMROLL_FLOOR = 0.1    # 折扣下限

# 连击口径（决定"连续三次"怎么算）
STREAK_MODE_STRICT = "strict"  # 严格连续：中间出现任何非爆冷场次就清零
STREAK_MODE_COUNT = "count"    # 累计：只在爆冷/被爆冷时递增，其它场次忽略（赛事边界重新计数）


# ====== 赛前胜率 ======
def elo_win_prob(elo_a: float, elo_b: float) -> float:
    """A队获胜概率（标准 400 标度）"""
    return 1 / (1 + 10 ** ((elo_b - elo_a) / ELO_DIVISOR))


# ====== 比分先验权重（锚点线性插值，C0连续） ======
# 锚点: (gap, 优势方权重[3:0,3:1,3:2], 劣势方爆冷权重)
# 全局均值以历史 94 场 BO5 实测分布(38.3%/27.7%/29.8%)为锚,
# 端点编码设计意图: 势均力敌→3:2最常见; 碾压→3:0最可能; 爆冷→打满五局占七成
_WEIGHT_ANCHORS = [
    (0.00, (0.24, 0.28, 0.48), (0.24, 0.28, 0.48)),
    (0.10, (0.30, 0.28, 0.42), (0.18, 0.28, 0.54)),
    (0.25, (0.42, 0.28, 0.30), (0.10, 0.27, 0.63)),
    (0.45, (0.48, 0.27, 0.25), (0.05, 0.25, 0.70)),
]


def score_weights(gap: float) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """按实力差 gap=|胜率-0.5| 线性插值比分先验权重。

    返回 (fav_weights, dog_weights)，各为 (3:0, 3:1, 3:2) 元组。
    C0 连续无档位跳变；每组权重和恒为 1；
    3:0 随 gap 单调升、3:2 单调降、3:1 近似恒定(0.25~0.28)。
    """
    if gap <= _WEIGHT_ANCHORS[0][0]:
        first = _WEIGHT_ANCHORS[0]
        return first[1], first[2]
    for k in range(len(_WEIGHT_ANCHORS) - 1):
        g0, fav0, dog0 = _WEIGHT_ANCHORS[k]
        g1, fav1, dog1 = _WEIGHT_ANCHORS[k + 1]
        if g0 <= gap <= g1:
            t = (gap - g0) / (g1 - g0)
            fav = tuple(a + (b - a) * t for a, b in zip(fav0, fav1))
            dog = tuple(a + (b - a) * t for a, b in zip(dog0, dog1))
            return fav, dog
    last = _WEIGHT_ANCHORS[-1]
    return last[1], last[2]


# ====== BO5比分概率分布 ======
def get_match_outcomes(home_prob: float) -> List[Dict[str, float]]:
    """
    根据队伍1胜率返回6种结果的概率分布:
    队伍1胜3-0, 3-1, 3-2; 队伍2胜3-0, 3-1, 3-2
    优势方赢球更可能出现大比分，劣势方爆冷更可能3-2
    """
    gap = abs(home_prob - 0.5)
    fav_dist, dog_dist = score_weights(gap)

    if home_prob >= 0.5:
        home_dist, away_dist = fav_dist, dog_dist
    else:
        home_dist, away_dist = dog_dist, fav_dist

    outcomes = []
    for i, net in enumerate([3, 2, 1]):
        outcomes.append({"home_net": net, "away_net": -net, "prob": home_prob * home_dist[i]})
    for i, net in enumerate([3, 2, 1]):
        outcomes.append({"home_net": -net, "away_net": net, "prob": (1 - home_prob) * away_dist[i]})

    return outcomes


def expected_map_prob(p1: float, n_win: int = 3) -> float:
    """预期小局胜率（队伍1视角）

    期望值取自比分先验模型：E[队伍1小局数] / E[总局数]。这是"每局胜率"，
    与系列赛长度无关，所以 BO5 与 BO7 用同一个期望值，只是靠 n_win 决定夹紧区间
    （BO5 → [1/4, 3/4]、BO7 → [1/5, 4/5]、BO3 → [1/3, 2/3]；BO1 不夹紧）。
    上下限同时夹紧且互为镜像（1−上限 = 下限），因此 p_map(p) + p_map(1−p) = 1，
    强弱双方互换录入顺序时结算结果一致。
    """
    e_maps = e_games = 0.0
    for o in get_match_outcomes(p1):
        games = 6 - abs(o["home_net"])
        e_maps += o["prob"] * (games + o["home_net"]) / 2
        e_games += o["prob"] * games
    lo, hi = (1 / (n_win + 1), n_win / (n_win + 1)) if n_win >= 2 else (0.0, 1.0)
    return min(max(e_maps / e_games, lo), hi)


def steamroll_weight(elo_gap: float) -> float:
    """碾压折扣系数：ELO 差越大，被看好一方超额赢球的加分越少。"""
    if elo_gap <= STEAMROLL_START:
        return 1.0
    if elo_gap >= STEAMROLL_END:
        return STEAMROLL_FLOOR
    t = (elo_gap - STEAMROLL_START) / (STEAMROLL_END - STEAMROLL_START)
    return 1.0 - (1.0 - STEAMROLL_FLOOR) * t


def match_delta(e1: float, e2: float, s1: int, s2: int,
                mult: float = 1.0, k_map: float = K_MAP) -> Tuple[float, float]:
    """逐局结算一场比赛，返回 (队伍1变化, 队伍2变化)，双方零和。

    不看输赢，只看实际小局得分相对预期小局胜率的偏差：
    优势方 3:0 加分、3:1 约等于零变动、3:2 反而减分；劣势方对称。
    被看好的一方若本场为正变化（通常是横扫），再按 ELO 差打"碾压折扣"；
    劣势方爆冷所得不打折。
    """
    if s1 == s2:
        return 0.0, 0.0
    p1 = elo_win_prob(e1, e2)
    p_map = expected_map_prob(p1, max(s1, s2))
    d1 = mult * k_map * (s1 - (s1 + s2) * p_map)
    fav_delta = d1 if p1 >= 0.5 else -d1
    if fav_delta > 0:
        d1 *= steamroll_weight(abs(e1 - e2))
    return d1, -d1


class EloEngine:
    """逐场结算引擎：维护 ELO 与爆冷连击状态（仅内存，不落盘、不读写数据文件）"""

    def __init__(self, elo: Optional[Dict[str, float]] = None,
                 streaks: Optional[Dict[str, List[int]]] = None,
                 threshold: float = UPSET_THRESHOLD, k_map: float = K_MAP,
                 trigger: int = STREAK_TRIGGER, step: float = STREAK_STEP,
                 cap: float = STREAK_CAP, streak_mode: str = STREAK_MODE_STRICT):
        self.elo = dict(elo or {})
        self.streaks = {t: list(v) for t, v in (streaks or {}).items()}
        self.threshold = threshold
        self.k_map = k_map
        self.trigger = trigger
        self.step = step
        self.cap = cap
        self.streak_mode = streak_mode

    def seed(self, team: str, default_elo: float = 1500.0):
        """登记队伍：ELO 缺省用 default_elo，连击从 0 起（幂等）"""
        self.elo.setdefault(team, default_elo)
        self.streaks.setdefault(team, [0, 0])

    def clear_streaks(self):
        """清空全部连击（用于赛事边界）"""
        self.streaks = {t: [0, 0] for t in self.streaks}

    def settle(self, t1: str, t2: str, s1: int, s2: int,
               date: str = "", event: str = "", stage: str = "") -> Dict[str, object]:
        """结算一场已打完的比赛，原地更新 ELO 与连击，返回本场明细。

        要求双方已 seed 过（与 data_loader 原有行为一致：未知队伍的比赛由调用方跳过）。
        """
        e1, e2 = self.elo[t1], self.elo[t2]
        p1 = elo_win_prob(e1, e2)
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
            else:
                w2, l1 = w2 + 1, l1 + 1
        elif self.streak_mode == STREAK_MODE_STRICT:
            # 严格连续：中间出现任何非爆冷场次就清零
            w1 = l1 = w2 = l2 = 0
        # 累计口径：非爆冷场次忽略，连击保留
        self.streaks[t1] = [w1, l1]
        self.streaks[t2] = [w2, l2]

        n_dog = w1 if dog == t1 else w2
        n_fav = l1 if fav == t1 else l2
        if is_upset:
            mult = min(1 + self.step * max(0, max(n_dog, n_fav) - self.trigger + 1), self.cap)
        else:
            mult = 1.0

        d1_base = match_delta(e1, e2, s1, s2, 1.0, self.k_map)[0]
        d1 = d1_base * mult
        self.elo[t1] = e1 + d1
        self.elo[t2] = e2 - d1

        return {
            "date": date, "event": event, "stage": stage,
            "t1": t1, "t2": t2, "s1": s1, "s2": s2,
            "p_fav": p_fav, "fav": fav, "dog": dog, "upset": is_upset,
            "streak_dog": n_dog, "streak_fav": n_fav, "mult": mult,
            "d1_base": d1_base, "d1": d1, "d2": -d1,
        }
