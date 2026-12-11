#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则层（第二层）：把第一层的比分预测套进赛制规则

覆盖 KPL 全年四大赛事的全部核心赛制：
- 排名：积分 → 净胜分 → 官方加赛（2 队 BO1 / 3 队循环 / 4 队分组）
- 单败（单轮）：卡位赛（SA/AB BO7）、年度总决赛突围赛（6 队 BO7）
- 单败（多轮）：挑战者杯第一阶段（32→16 BO5 + 16→8 BO7）及通用 8 队单败
- 10 队双败：KPL 春季赛 / 夏季赛季后赛（S1-S4 胜者组 + A1-A4/S5-S6 败者组，BO7）
- 8 队双败：年度总决赛淘汰赛（全程 BO7）、挑战者杯双败阶段（胜败组 BO7 + 总决赛 BO9）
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


# ====== 单败（卡位赛） ======
def build_seat_match_pairs(s_standings: Sequence[Dict[str, object]],
                           a_standings: Sequence[Dict[str, object]],
                           b_standings: Sequence[Dict[str, object]]
                           ) -> Dict[str, List[Tuple[str, str]]]:
    """根据常规赛第二轮 S/A/B 积分榜生成官方卡位赛对阵。

    SA 卡位赛：S5 vs A2、S6 vs A1
    AB 卡位赛：A5 vs B2、A6 vs B1
    """
    if len(s_standings) < 6 or len(a_standings) < 6 or len(b_standings) < 2:
        raise ValueError("生成卡位赛对阵需要 S组6队、A组6队、B组至少2队")
    s5, s6 = str(s_standings[4]["战队"]), str(s_standings[5]["战队"])
    a1, a2 = str(a_standings[0]["战队"]), str(a_standings[1]["战队"])
    a5, a6 = str(a_standings[4]["战队"]), str(a_standings[5]["战队"])
    b1, b2 = str(b_standings[0]["战队"]), str(b_standings[1]["战队"])
    return {
        "SA卡位赛": [(s5, a2), (s6, a1)],
        "AB卡位赛": [(a5, b2), (a6, b1)],
    }


def seat_match_prediction(sa_pairs: Sequence[Tuple[str, str]],
                          ab_pairs: Sequence[Tuple[str, str]],
                          elo: Dict[str, float],
                          completed: Optional[Dict[frozenset, str]] = None,
                          best_of: int = 7) -> Dict[str, object]:
    """KPL 春/夏季赛卡位赛预测（SA 卡位赛 + AB 卡位赛，单场 BO7 单败）。

    返回 SA/AB 各自逐场预测以及每支队伍进入第三轮 S组 / A组 / 淘汰 的概率。
    """
    completed = completed or {}
    sa_res = single_elim_advancement(sa_pairs, elo, best_of, completed)
    ab_res = single_elim_advancement(ab_pairs, elo, best_of, completed)

    destinations: Dict[str, Dict[str, float]] = {}
    for team, p_win in sa_res["advance"].items():
        destinations[team] = {"S组": p_win, "A组": 1.0 - p_win, "淘汰": 0.0}
    for team, p_win in ab_res["advance"].items():
        destinations[team] = {"S组": 0.0, "A组": p_win, "淘汰": 1.0 - p_win}
    return {
        "SA卡位赛": sa_res,
        "AB卡位赛": ab_res,
        "去向概率": destinations,
    }


# ====== 单败（多轮，挑战者杯 32→16→8 等） ======
def multi_round_single_elim(pairs: Sequence[Tuple[str, str]],
                            elo: Dict[str, float],
                            round_best_ofs: Sequence[int],
                            sims: int = 100_000,
                            rng: Optional[random.Random] = None,
                            real: Optional[Sequence[Tuple[str, str, str]]] = None
                            ) -> Dict[str, object]:
    """多轮单败淘汰赛模拟（支持每轮不同赛制，如挑战者杯 32进16 BO5 + 16进8 BO7）。

    pairs: 首轮对阵列表（长度须为 2 的幂，如 16 场对应 32 队，相邻两场胜者在下一轮相遇）
    round_best_ofs: 要模拟的轮次赛制列表，如 [5, 7] 表示跑两轮（32→16→8）；
                    轮次数不得超过 log2(2 * len(pairs))
    real: 已完成的真实赛果，列表 [(队1, 队2, 胜者)] 或 {(队1, 队2): 胜者}
    返回：
        rounds: [每轮过关计数 {队: 次数}, ...]（下标 0 为首轮胜出）
        qualified: 最终晋级（通过全部指定轮次）计数 {队: 次数}
        first_round: 首轮各场精确预测明细
    """
    n_pairs = len(pairs)
    if n_pairs == 0 or (n_pairs & (n_pairs - 1)) != 0:
        raise ValueError(f"单败首轮对阵数必须为 2 的幂，当前为 {n_pairs}")
    n_rounds = len(round_best_ofs)
    if n_rounds == 0 or (1 << (n_rounds - 1)) > n_pairs:
        raise ValueError(f"轮次数 {n_rounds} 与首轮 {n_pairs} 场对阵不匹配")

    rng = rng or random
    samplers = [_make_sampler(elo, bo, rng) for bo in round_best_ofs]
    if isinstance(real, dict):
        real_items = [(a, b, w) for (a, b), w in real.items()]
    else:
        real_items = list(real or [])

    # 首轮精确预测
    real_map = {frozenset((a, b)): w for a, b, w in real_items}
    first_round = []
    for a, b in pairs:
        done_w = real_map.get(frozenset((a, b)))
        if done_w:
            first_round.append({
                "t1": a, "t2": b, "p1": 1.0 if done_w == a else 0.0,
                "p2": 1.0 if done_w == b else 0.0, "best": None,
                "winner": done_w, "best_of": round_best_ofs[0],
            })
        else:
            pred = predict_series(elo.get(a, 1500), elo.get(b, 1500), round_best_ofs[0])
            first_round.append({
                "t1": a, "t2": b, "p1": pred["p_a"], "p2": pred["p_b"],
                "best": pred["best"], "winner": None, "best_of": round_best_ofs[0],
            })

    round_counts: List[Dict[str, int]] = [defaultdict(int) for _ in range(n_rounds)]

    for _ in range(sims):
        queues = None
        if real_items:
            queues = defaultdict(deque)
            for a, b, w in real_items:
                queues[frozenset((a, b))].append(w)

        cur_pairs = list(pairs)
        for r_idx, sample_fn in enumerate(samplers):
            winners = []
            for a, b in cur_pairs:
                w = None
                if queues is not None:
                    q = queues.get(frozenset((a, b)))
                    if q:
                        w = q.popleft()
                if w is None:
                    w = sample_fn(a, b)
                winners.append(w)
                round_counts[r_idx][w] += 1
            if r_idx + 1 < n_rounds:
                cur_pairs = [(winners[i], winners[i + 1]) for i in range(0, len(winners), 2)]

    rounds_out = [dict(c) for c in round_counts]
    return {
        "rounds": rounds_out,
        "qualified": rounds_out[-1],
        "first_round": first_round,
    }


# ====== 双败（KPL 春季赛 / 夏季赛 10 队季后赛） ======
_DEFAULT_2026_SUMMER_SEEDS = (
    ('重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'),       # S1-S4
    ('上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'),  # A1-A4
    ('北京WB', '成都AG超玩会'),                              # S5-S6
)


def extract_playoff_seeds(data: Dict[str, object]
                          ) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
    """从季后赛 JSON 动态解析 10 队种子落位。

    约定：
    - 胜者组.队伍 依次为 [S1, S2, S3, S4]
    - 败者组.队伍 依次为 [A1, A2, A3, A4, S5, S6]
    """
    wb = list((data.get("胜者组") or {}).get("队伍", []))
    lb = list((data.get("败者组") or {}).get("队伍", []))
    if len(wb) != 4 or len(lb) != 6:
        raise ValueError(f"10 队季后赛需要胜者组 4 队与败者组 6 队，当前为 {len(wb)} / {len(lb)}")
    return tuple(wb), tuple(lb[:4]), tuple(lb[4:6])


def kpl_playoff_double_elim(wb_seeds: Sequence[str],
                            lb_r1_seeds: Sequence[str],
                            lb_r2_seeds: Sequence[str],
                            elo: Dict[str, float],
                            real: Optional[object],
                            sims: int,
                            best_of: int = 7,
                            rng: Optional[random.Random] = None
                            ) -> Dict[str, Dict[str, int]]:
    """通用 KPL 春/夏季赛 10 队季后赛双败淘汰模拟（BO7）。

    wb_seeds: [S1, S2, S3, S4]（胜者组首轮 S1 vs S4, S2 vs S3）
    lb_r1_seeds: [A1, A2, A3, A4]（败者组首轮 A1 vs A4, A2 vs A3）
    lb_r2_seeds: [S5, S6]（败者组第二轮分别迎战 L1/L2 胜者）
    real: 已完成赛果，支持 {(队1, 队2): 胜者} 或 [(队1, 队2, 胜者)]（重复交手按顺序消费）
    """
    if len(wb_seeds) != 4 or len(lb_r1_seeds) != 4 or len(lb_r2_seeds) != 2:
        raise ValueError("KPL 10 队季后赛种子须为 S1-S4(4)、A1-A4(4)、S5-S6(2)")
    rng = rng or random
    base_sample = _make_sampler(elo, best_of, rng)
    s1, s2, s3, s4 = wb_seeds
    a1, a2, a3, a4 = lb_r1_seeds
    s5, s6 = lb_r2_seeds

    if isinstance(real, dict):
        real_items = [(a, b, w) for (a, b), w in real.items()]
    else:
        real_items = list(real or [])

    def make_resolver():
        if not real_items:
            return base_sample
        queues = defaultdict(deque)
        for a, b, w in real_items:
            queues[frozenset((a, b))].append(w)

        def resolve(t1: str, t2: str) -> str:
            q = queues.get(frozenset((t1, t2)))
            if q:
                return q.popleft()
            return base_sample(t1, t2)

        return resolve

    champion, finalist = defaultdict(int), defaultdict(int)
    wb_r1, lb_round3, lb_round2 = defaultdict(int), defaultdict(int), defaultdict(int)
    for _ in range(sims):
        resolve = make_resolver()
        l1_w = resolve(a1, a4)
        l2_w = resolve(a2, a3)
        w1_w = resolve(s1, s4)
        w1_l = s4 if w1_w == s1 else s1
        w2_w = resolve(s2, s3)
        w2_l = s3 if w2_w == s2 else s2
        l3_w = resolve(s5, l1_w)
        l4_w = resolve(s6, l2_w)
        l5_w = resolve(w1_l, l3_w)
        l6_w = resolve(w2_l, l4_w)
        wf_w = resolve(w1_w, w2_w)
        wf_l = w2_w if wf_w == w1_w else w1_w
        lsf_w = resolve(l5_w, l6_w)
        lf_w = resolve(wf_l, lsf_w)
        champ = resolve(wf_w, lf_w)

        champion[champ] += 1
        finalist[wf_w] += 1
        finalist[lf_w] += 1
        wb_r1[w1_w] += 1
        wb_r1[w2_w] += 1
        lb_round3[l5_w] += 1
        lb_round3[l6_w] += 1
        for t in (s5, s6, l1_w, l2_w):
            lb_round2[t] += 1

    return {"champ": dict(champion), "finalist": dict(finalist),
            "wb_r1": dict(wb_r1), "lb_round3": dict(lb_round3),
            "lb_round2": dict(lb_round2)}


def summer_playoff_double_elim(elo: Dict[str, float], real: Dict[Tuple[str, str], str],
                               sims: int, best_of: int = 7,
                               rng: Optional[random.Random] = None) -> Dict[str, Dict[str, int]]:
    """2026 夏季赛季后赛双败淘汰模拟（向后兼容入口；新代码建议用 kpl_playoff_double_elim）"""
    wb, lb1, lb2 = _DEFAULT_2026_SUMMER_SEEDS
    return kpl_playoff_double_elim(wb, lb1, lb2, elo, real, sims, best_of=best_of, rng=rng)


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
                     sample: Callable[[str, str], str],
                     final_sample: Optional[Callable[[str, str], str]] = None
                     ) -> Dict[str, object]:
    """跑一局双败，返回完整对阵记录（用于确定性测试）

    胜者组 3 轮（首轮 / 半决赛 / 胜者组决赛），败者组 4 轮
    （首轮 / 第二轮交叉接收胜者组半决赛败者 / 第三轮 / 败者组决赛），
    最后是总决赛（可指定独立赛制抽样器 final_sample，如挑战者杯总决赛 BO9）。
    """
    final_fn = final_sample or sample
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
    final = (wb3[2], lb4[2], final_fn(wb3[2], lb4[2]))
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
                        real: Optional[Dict[Tuple[str, str], str]] = None,
                        final_best_of: Optional[int] = None
                        ) -> Dict[str, Dict[str, int]]:
    """8 队双败：胜者组 3 轮 + 败者组 4 轮 + 总决赛

    pairs: 自定义首轮对阵（默认按 1-8/4-5/2-7/3-6 种子）
    real: 已完成的真实结果，列表 [(队1, 队2, 胜者)]（按日期顺序）或 {(队1, 队2): 胜者}；
          同一对队伍多次交手时按顺序依次取用
    final_best_of: 总决赛独立赛制（缺省同 best_of；挑战者杯传 best_of=7, final_best_of=9）
    """
    rng = rng or random
    base_sample = sample_fn or _make_sampler(elo, best_of, rng)
    if sample_fn is None and final_best_of is not None and final_best_of != best_of:
        base_final_sample = _make_sampler(elo, final_best_of, rng)
    else:
        base_final_sample = base_sample

    if isinstance(real, dict):
        real_items = [(a, b, w) for (a, b), w in real.items()]
    else:
        real_items = list(real or [])

    def make_samplers():
        """每局模拟新建一份真实结果队列，避免重复交手复用同一结果"""
        if not real_items:
            return base_sample, base_final_sample
        queues = defaultdict(deque)
        for a, b, w in real_items:
            queues[frozenset((a, b))].append(w)

        def sample(a, b):
            q = queues.get(frozenset((a, b)))
            if q:
                return q.popleft()
            return base_sample(a, b)

        def final_sample(a, b):
            q = queues.get(frozenset((a, b)))
            if q:
                return q.popleft()
            return base_final_sample(a, b)

        return sample, final_sample
    bracket_pairs = list(pairs) if pairs else seed_pairs(seeds)
    if len(bracket_pairs) != 4:
        raise ValueError("双败淘汰赛需要 4 场首轮对阵")
    champion, finalist, wb_final, lb_final = {}, {}, {}, {}

    def inc(counter, team):
        counter[team] = counter.get(team, 0) + 1

    for _ in range(sims):
        s_fn, f_fn = make_samplers()
        r = double_elim_once(bracket_pairs, s_fn, f_fn)
        inc(champion, r["champ"])
        for t in r["finalist"]:
            inc(finalist, t)
        for t in r["wb_final"]:
            inc(wb_final, t)
        for t in r["lb_final"]:
            inc(lb_final, t)
    return {"champ": champion, "finalist": finalist,
            "wb_final": wb_final, "lb_final": lb_final}
