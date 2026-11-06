#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则层（第二层）：把第一层的比分预测套进赛制规则

- 排名：积分 → 净胜分 → 官方加赛（2 队 BO1 / 3 队循环 / 4 队分组）
- 单败：固定对阵的一轮淘汰（突围赛）
- 双败：2026 夏季赛季后赛对阵图
"""

import random
from collections import defaultdict, deque
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from predictor import pick_outcome, predict_series, series_outcomes


def _make_sampler(elo: Dict[str, float], best_of: int,
                  rng: random.Random) -> Callable[[str, str], str]:
    """固定 ELO 下的胜者抽样器：每对比分分布只算一次"""
    cache = {}

    def sample(t1: str, t2: str) -> str:
        outcomes = cache.get((t1, t2))
        if outcomes is None:
            outcomes = series_outcomes(elo.get(t1, 1500), elo.get(t2, 1500), best_of)
            cache[(t1, t2)] = outcomes
        side, _ = pick_outcome(outcomes, rng)
        return t1 if side == "a" else t2

    return sample


# ====== 排名 ======
def rank_arena(teams: Sequence[str], points: Dict[str, int], netscore: Dict[str, int],
               bo1_winner: Callable[[str, str], str],
               rng: Optional[random.Random] = None) -> List[str]:
    """组内排名：先积分、再净胜分，同分同净胜按官方加赛规则排定"""
    rng = rng or random
    ranked = sorted(teams, key=lambda t: (-points[t], -netscore[t]))
    result = []
    i = 0
    while i < len(ranked):
        j = i + 1
        while (j < len(ranked)
               and points[ranked[j]] == points[ranked[i]]
               and netscore[ranked[j]] == netscore[ranked[i]]):
            j += 1
        block = ranked[i:j]
        if len(block) > 1:
            block = _resolve_tie(block, bo1_winner, rng)
        result.extend(block)
        i = j
    return result


def _resolve_tie(block: List[str], bo1_winner: Callable[[str, str], str],
                 rng: random.Random) -> List[str]:
    """官方加赛规则：2 队 BO1、3 队 BO1 单循环、4 队抽签分两组"""
    n = len(block)
    if n == 1:
        return block
    if n == 2:
        w = bo1_winner(block[0], block[1])
        return [w, block[1] if w == block[0] else block[0]]
    if n == 3:
        for _ in range(50):
            wins = {t: 0 for t in block}
            for a in range(3):
                for b in range(a + 1, 3):
                    wins[bo1_winner(block[a], block[b])] += 1
            order = sorted(block, key=lambda t: -wins[t])
            if wins[order[0]] == 2 or wins[order[2]] == 0:
                return order
        return order
    if n == 4:
        shuffled = block[:]
        rng.shuffle(shuffled)
        g1, g2 = shuffled[:2], shuffled[2:]
        w1 = bo1_winner(g1[0], g1[1])
        l1 = g1[1] if w1 == g1[0] else g1[0]
        w2 = bo1_winner(g2[0], g2[1])
        l2 = g2[1] if w2 == g2[0] else g2[0]
        first = bo1_winner(w1, w2)
        second = w2 if first == w1 else w1
        third = bo1_winner(l1, l2)
        fourth = l2 if third == l1 else l1
        return [first, second, third, fourth]
    return block


# ====== 单败（突围赛） ======
def single_elim_advancement(matches: Sequence[Tuple[str, str]], elo: Dict[str, float],
                            best_of: int, completed: Optional[Dict[frozenset, str]] = None
                            ) -> Dict[str, object]:
    """固定对阵的一轮单败淘汰。

    matches: [(队伍1, 队伍2), ...]；completed: {frozenset({队1, 队2}): 胜者}
    返回每场预测与各队晋级概率（所有对局相互独立，可直接乘）。
    """
    completed = completed or {}
    rows = []
    advance = {}
    for t1, t2 in matches:
        winner = completed.get(frozenset((t1, t2)))
        if winner:
            other = t2 if winner == t1 else t1
            rows.append({"t1": t1, "t2": t2, "p1": 1.0 if winner == t1 else 0.0,
                         "p2": 1.0 if winner == t2 else 0.0,
                         "best": None, "winner": winner, "status": "已结束"})
            advance[winner] = 1.0
            advance[other] = 0.0
            continue
        pred = predict_series(elo.get(t1, 1500), elo.get(t2, 1500), best_of)
        rows.append({"t1": t1, "t2": t2, "p1": pred["p_a"], "p2": pred["p_b"],
                     "best": pred["best"], "winner": None, "status": "未开始"})
        advance[t1] = pred["p_a"]
        advance[t2] = pred["p_b"]
    return {"matches": rows, "advance": advance}


# ====== 双败（2026 夏季赛季后赛） ======
def summer_playoff_double_elim(elo: Dict[str, float], real: Dict[Tuple[str, str], str],
                               sims: int, best_of: int = 7,
                               rng: Optional[random.Random] = None) -> Dict[str, Dict[str, int]]:
    """2026 夏季赛季后赛双败淘汰模拟：已完成对局用真实结果，其余按比分模型抽样"""
    rng = rng or random
    sample = _make_sampler(elo, best_of, rng)

    def get_real_or_simulate(t1: str, t2: str) -> str:
        if (t1, t2) in real:
            return real[(t1, t2)]
        if (t2, t1) in real:
            return real[(t2, t1)]
        return sample(t1, t2)

    def simulate_once() -> Dict[str, object]:
        s1, s2, s3, s4 = '重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'
        a1, a2, a3, a4 = '上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'
        s5, s6 = '北京WB', '成都AG超玩会'

        l1_w = get_real_or_simulate(a1, a4)
        l2_w = get_real_or_simulate(a2, a3)
        w1_w = get_real_or_simulate(s1, s4)
        w1_l = s4 if w1_w == s1 else s1
        w2_w = get_real_or_simulate(s2, s3)
        w2_l = s3 if w2_w == s2 else s2
        l3_w = get_real_or_simulate(s5, l1_w)
        l4_w = get_real_or_simulate(s6, l2_w)
        l5_w = get_real_or_simulate(w1_l, l3_w)
        l6_w = get_real_or_simulate(w2_l, l4_w)
        wf_w = get_real_or_simulate(w1_w, w2_w)
        wf_l = w2_w if wf_w == w1_w else w1_w
        lsf_w = get_real_or_simulate(l5_w, l6_w)
        lf_w = get_real_or_simulate(wf_l, lsf_w)
        champ = get_real_or_simulate(wf_w, lf_w)
        return {
            "champ": champ, "wb_final_w": wf_w, "lb_final_w": lf_w,
            "wb_r1": {w1_w, w2_w},
            "lb_round3": {l5_w, l6_w},
            "lb_round2": {s5, s6, l1_w, l2_w},
            "lb_round1": {a1, a2, a3, a4},
        }

    champion, finalist = defaultdict(int), defaultdict(int)
    wb_r1, lb_round3, lb_round2 = defaultdict(int), defaultdict(int), defaultdict(int)
    for _ in range(sims):
        r = simulate_once()
        champion[r["champ"]] += 1
        finalist[r["wb_final_w"]] += 1
        finalist[r["lb_final_w"]] += 1
        for t in r["wb_r1"]:
            wb_r1[t] += 1
        for t in r["lb_round3"]:
            lb_round3[t] += 1
        for t in r["lb_round2"]:
            lb_round2[t] += 1
    return {"champ": dict(champion), "finalist": dict(finalist),
            "wb_r1": dict(wb_r1), "lb_round3": dict(lb_round3),
            "lb_round2": dict(lb_round2)}


# ====== 通用淘汰赛（任意 8 队，供新赛事/测试使用） ======
def seed_pairs(seeds: Sequence[str]) -> List[Tuple[str, str]]:
    """标准 8 队种子对阵：1-8 / 4-5 / 2-7 / 3-6"""
    if len(seeds) != 8:
        raise ValueError("当前通用淘汰赛只支持 8 队")
    return [(seeds[0], seeds[7]), (seeds[3], seeds[4]),
            (seeds[2], seeds[5]), (seeds[1], seeds[6])]


def single_elim_once(pairs: Sequence[Tuple[str, str]],
                     sample: Callable[[str, str], str]) -> Dict[str, object]:
    """跑一局单败，返回完整对阵记录（用于确定性测试）"""
    r1 = [(a, b, sample(a, b)) for a, b in pairs]
    r1w = [w for _, _, w in r1]
    sf = [(r1w[0], r1w[1], sample(r1w[0], r1w[1])),
          (r1w[2], r1w[3], sample(r1w[2], r1w[3]))]
    sfw = [w for _, _, w in sf]
    final = (sfw[0], sfw[1], sample(sfw[0], sfw[1]))
    return {"r1": r1, "sf": sf, "final": final, "champ": final[2]}


def single_elim_bracket(seeds: Sequence[str], elo: Dict[str, float], best_of: int = 5,
                        sims: int = 100_000, rng: Optional[random.Random] = None,
                        sample_fn: Optional[Callable[[str, str], str]] = None
                        ) -> Dict[str, Dict[str, int]]:
    """8 队单败：首轮 4 场 → 半决赛 2 场 → 决赛 1 场"""
    rng = rng or random
    sample = sample_fn or _make_sampler(elo, best_of, rng)
    pairs = seed_pairs(seeds)
    champion, finalist, semi, round1 = {}, {}, {}, {}

    def inc(counter, team):
        counter[team] = counter.get(team, 0) + 1

    for _ in range(sims):
        r = single_elim_once(pairs, sample)
        for _, _, w in r["r1"]:
            inc(round1, w)
            inc(semi, w)
        for _, _, w in r["sf"]:
            inc(finalist, w)
        inc(champion, r["champ"])
    return {"champ": champion, "finalist": finalist, "semi": semi, "round1": round1}


def double_elim_once(pairs: Sequence[Tuple[str, str]],
                     sample: Callable[[str, str], str]) -> Dict[str, object]:
    """跑一局双败，返回完整对阵记录（用于确定性测试）

    胜者组 3 轮（首轮 / 半决赛 / 胜者组决赛），败者组 4 轮
    （首轮 / 第二轮交叉接收胜者组半决赛败者 / 第三轮 / 败者组决赛），
    最后是总决赛。
    """
    wb1 = [(a, b, sample(a, b)) for a, b in pairs]
    wb1w = [w for _, _, w in wb1]
    wb1l = [b if w == a else a for a, b, w in wb1]

    wb2 = [(wb1w[0], wb1w[1], sample(wb1w[0], wb1w[1])),
           (wb1w[2], wb1w[3], sample(wb1w[2], wb1w[3]))]
    wb2w = [w for _, _, w in wb2]
    wb2l = [b if w == a else a for a, b, w in wb2]

    wb3 = (wb2w[0], wb2w[1], sample(wb2w[0], wb2w[1]))
    wb3l = wb2w[1] if wb3[2] == wb2w[0] else wb2w[0]

    lb1 = [(wb1l[0], wb1l[1], sample(wb1l[0], wb1l[1])),
           (wb1l[2], wb1l[3], sample(wb1l[2], wb1l[3]))]
    lb1w = [w for _, _, w in lb1]
    # 交叉接败者：上半区 LB 胜者打下半区 SF 败者，反之亦然
    lb2 = [(lb1w[0], wb2l[1], sample(lb1w[0], wb2l[1])),
           (lb1w[1], wb2l[0], sample(lb1w[1], wb2l[0]))]
    lb2w = [w for _, _, w in lb2]
    lb3 = (lb2w[0], lb2w[1], sample(lb2w[0], lb2w[1]))
    lb4 = (lb3[2], wb3l, sample(lb3[2], wb3l))
    final = (wb3[2], lb4[2], sample(wb3[2], lb4[2]))
    return {
        "wb_r1": wb1, "wb_sf": wb2, "wb_f": wb3,
        "lb_r1": lb1, "lb_r2": lb2, "lb_r3": lb3, "lb_f": lb4,
        "final": final, "champ": final[2],
        "finalist": [wb3[2], lb4[2]],
        "wb_final": [wb3[0], wb3[1]],
        "lb_final": [lb3[2], wb3l],
    }


def double_elim_bracket(seeds: Sequence[str], elo: Dict[str, float], best_of: int = 5,
                        sims: int = 100_000, rng: Optional[random.Random] = None,
                        sample_fn: Optional[Callable[[str, str], str]] = None,
                        pairs: Optional[Sequence[Tuple[str, str]]] = None,
                        real: Optional[Dict[Tuple[str, str], str]] = None
                        ) -> Dict[str, Dict[str, int]]:
    """8 队双败：胜者组 3 轮 + 败者组 4 轮 + 总决赛

    pairs: 自定义首轮对阵（默认按 1-8/4-5/2-7/3-6 种子）
    real: 已完成的真实结果，列表 [(队1, 队2, 胜者)]（按日期顺序）或 {(队1, 队2): 胜者}；
          同一对队伍多次交手时按顺序依次取用
    """
    rng = rng or random
    base_sample = sample_fn or _make_sampler(elo, best_of, rng)
    if isinstance(real, dict):
        real_items = [(a, b, w) for (a, b), w in real.items()]
    else:
        real_items = list(real or [])

    def make_sample():
        """每局模拟新建一份真实结果队列，避免重复交手复用同一结果"""
        if not real_items:
            return base_sample
        queues = defaultdict(deque)
        for a, b, w in real_items:
            queues[frozenset((a, b))].append(w)

        def sample(a, b):
            q = queues.get(frozenset((a, b)))
            if q:
                return q.popleft()
            return base_sample(a, b)

        return sample
    bracket_pairs = list(pairs) if pairs else seed_pairs(seeds)
    if len(bracket_pairs) != 4:
        raise ValueError("双败淘汰赛需要 4 场首轮对阵")
    champion, finalist, wb_final, lb_final = {}, {}, {}, {}

    def inc(counter, team):
        counter[team] = counter.get(team, 0) + 1

    for _ in range(sims):
        r = double_elim_once(bracket_pairs, make_sample())
        inc(champion, r["champ"])
        for t in r["finalist"]:
            inc(finalist, t)
        for t in r["wb_final"]:
            inc(wb_final, t)
        for t in r["lb_final"]:
            inc(lb_final, t)
    return {"champ": champion, "finalist": finalist,
            "wb_final": wb_final, "lb_final": lb_final}
