#!/usr/bin/env python3
"""
KPL 2026夏季赛 排名预测与晋级量化分析
基于ELO评分系统 + 全排列精确概率计算（7776种组合）
"""

import json
import sys
import time
from datetime import date
from itertools import product
from collections import defaultdict
from pathlib import Path
from data_loader import KPLDataLoader

# Windows终端UTF-8输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

DATA_DIR = Path("数据")
OUTPUT_DIR = Path("报告")

# ====== ELO评分系统 ======
def elo_win_prob(elo_a, elo_b):
    """A队获胜概率"""
    return 1 / (1 + 10 ** ((elo_b - elo_a) / 400))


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


def score_weights(gap):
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
def get_match_outcomes(home_prob):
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


# ====== 胜负关系解析 ======
def parse_match_history(data):
    """从历史比赛结果中提取组内战绩和胜负关系"""
    groups_map = {}
    for g in ["S组", "A组", "B组"]:
        for t in computed[g]:
            groups_map[t["战队"]] = g

    # 各队战绩
    team_stats = {}
    # 胜负关系: h2h[group][(a, b)] = a赢b的次数
    h2h = {"S组": {}, "A组": {}, "B组": {}}

    for m in data["历史比赛结果"]:
        home, away = m["队伍1"], m["队伍2"]
        g_home = groups_map.get(home)
        g_away = groups_map.get(away)
        if not g_home or not g_away or g_home != g_away:
            continue  # 跳过跨组比赛

        group = g_home
        scores = m["比分"].split(":")
        hs, as_ = int(scores[0]), int(scores[1])

        # 更新战绩
        for team, w, l, ns in [(home, hs, as_, hs - as_), (away, as_, hs, as_ - hs)]:
            if team not in team_stats:
                team_stats[team] = {"胜": 0, "负": 0, "净胜分": 0, "积分": 0}
            team_stats[team]["净胜分"] += ns
            if team == home and hs > as_ or team == away and as_ > hs:
                team_stats[team]["胜"] += 1
                team_stats[team]["积分"] += 1
            else:
                team_stats[team]["负"] += 1

        # 记录胜负关系
        if hs > as_:
            h2h[group][(home, away)] = h2h[group].get((home, away), 0) + 1
        else:
            h2h[group][(away, home)] = h2h[group].get((away, home), 0) + 1

    return team_stats, h2h


def apply_h2h_tiebreaker(teams, h2h_records, group_rank_order):
    """
    KPL排序: 积分 → 净胜分 → 两两胜负关系 → 官方排名
    group_rank_order: {战队名: 排名} 用于3+人并列最终拆分
    """
    sorted_teams = sorted(teams, key=lambda t: (-t["积分"], -t["净胜分"]))

    result = []
    i = 0
    while i < len(sorted_teams):
        j = i + 1
        while j < len(sorted_teams) \
              and sorted_teams[j]["积分"] == sorted_teams[i]["积分"] \
              and sorted_teams[j]["净胜分"] == sorted_teams[i]["净胜分"]:
            j += 1

        group = sorted_teams[i:j]
        if len(group) >= 2:
            names = [t["战队"] for t in group]
            within_wins = {n: 0 for n in names}
            for a in names:
                for b in names:
                    if a != b:
                        within_wins[a] += h2h_records.get((a, b), 0)

            if len(group) == 2:
                a, b = names
                if within_wins[b] > within_wins[a]:
                    group = [group[1], group[0]]
            else:
                # 3+人循环: 组内战绩相同 → 用官方排名拆分
                group = sorted(group,
                    key=lambda t: (-within_wins[t["战队"]], -t["净胜分"],
                                   group_rank_order.get(t["战队"], 99)))

        result.extend(group)
        i = j

    return result


def record_ranks(sorted_teams, rank_probs, promo_counts, group, combo_prob, promo_rules=None):
    """记录排名概率。sorted_teams已由apply_h2h_tiebreaker排好序，直接按位置记录。
    promo_rules: 按组别的晋级规则映射 {组别: {rank: 标签}}，缺省用第二轮规则"""
    if promo_rules is None:
        # 默认第二轮规则
        promo_rules = {
            "S组": {1: "直接晋级", 2: "直接晋级", 3: "直接晋级", 4: "直接晋级",
                    5: "SA卡位赛", 6: "SA卡位赛"},
            "A组": {1: "SA卡位赛", 2: "SA卡位赛", 3: "留在A组", 4: "留在A组",
                    5: "AB卡位赛", 6: "AB卡位赛"},
            "B组": {1: "AB卡位赛", 2: "AB卡位赛", 3: "直接淘汰", 4: "直接淘汰",
                    5: "直接淘汰", 6: "直接淘汰"},
        }

    rules = promo_rules.get(group, {})
    for rank_pos, t in enumerate(sorted_teams, 1):
        name = t["战队"]
        rank_probs[name][rank_pos] += combo_prob
        key = rules.get(rank_pos, "其他")
        promo_counts[group][name][key] += combo_prob


def main():
    # 加载最新数据文件
    loader = KPLDataLoader()
    json_files = sorted(DATA_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    json_files = [f for f in json_files if "分析快照" not in f.name]
    if not json_files:
        print("未找到数据文件")
        return
    data_file = json_files[0]
    if len(sys.argv) > 2:  # argv[2] 显式指定分析对象（kpl_analyze 选择阶段时传入）
        specified = Path(sys.argv[2])
        if not specified.is_file():
            print(f"指定的数据文件无效: {specified}")
            return
        data_file = specified
    data = loader.load(data_file)
    # 动态检测组别（S/A/B组、胜者组/败者组等任意含"队伍"的键）
    SKIP_KEYS = {"赛事", "阶段", "数据日期", "赛制说明", "剩余赛程", "历史比赛结果"}
    groups = [k for k in data if k not in SKIP_KEYS
              and isinstance(data[k], dict) and "队伍" in data[k]]

    # 确定晋级规则（按阶段）
    stage = data.get("阶段", "")
    if "第三轮" in stage or "第三阶段" in stage:
        promo_rules = {
            "S组": {1: "胜者组", 2: "胜者组", 3: "胜者组", 4: "胜者组",
                    5: "败者组", 6: "败者组"},
            "A组": {1: "败者组", 2: "败者组", 3: "败者组", 4: "败者组",
                    5: "淘汰", 6: "淘汰"},
        }
    else:
        promo_rules = None  # 用默认第二轮规则

    # 从比赛结果自动计算积分榜（不依赖JSON手填字段）
    computed = loader.compute_standings()
    h2h = loader.get_h2h_records()

    # 当前积分（来自自动计算）
    current = {}
    for g in groups:
        current[g] = [{"战队": t["战队"], "积分": t["积分"], "净胜分": t["净胜分"]}
                       for t in computed[g]]

    # ELO评分（继承上一阶段ELO，再逐场更新）
    prev_elo = None
    if len(sys.argv) > 1:
        prev_file = Path(sys.argv[1])
        if prev_file.exists():
            prev_loader = KPLDataLoader()
            prev_loader.load(prev_file)
            prev_elo = prev_loader.compute_elo_ratings()
    elo = loader.compute_elo_ratings(initial_elo=prev_elo)

    # 各组排名顺序（用于3+人并列tiebreaker）
    rank_order = {}
    for g in groups:
        rank_order[g] = {t["战队"]: t["排名"] for t in computed[g]}

    # 预处理剩余赛程 → 6种结果（跳过对手待定的场次）
    match_list = []
    for m in data["剩余赛程"]:
        home, away, group = m["队伍1"], m["队伍2"], m["组别"]
        if not home or not away or home not in elo or away not in elo:
            continue  # 对手待定
        p = elo_win_prob(elo[home], elo[away])
        outcomes = get_match_outcomes(p)
        match_list.append({
            "home": home, "away": away, "group": group,
            "outcomes": outcomes, "elo_prob": p, "date": m["日期"]
        })

    # 初始化概率计数器
    rank_probs = {t["战队"]: defaultdict(float)
                  for g in groups for t in computed[g]}
    promo_counts = {g: {t["战队"]: defaultdict(float) for t in computed[g]} for g in groups}

    # ====== 全排列精确计算 ======
    all_outcomes = [m["outcomes"] for m in match_list]
    total_combos = 1
    for o in all_outcomes:
        total_combos *= len(o)

    # 方法选择：≤9场全排列，≥10场蒙特卡洛
    if len(match_list) <= 9:
        method_name = f"全排列精确计算（{total_combos:,}种组合）"
        use_mc = False
    else:
        method_name = f"蒙特卡洛模拟（10,000,000次，路径内ELO演化）"
        use_mc = True

    print(f"KPL 2026夏季赛 排名预测 - {method_name}")
    print(f"剩余{len(match_list)}场比赛")
    print(f"正在计算...")

    start = time.time()
    prob_sum = 0.0

    if not use_mc:
        for combo in product(*all_outcomes):
            # 组合概率 = 各场概率之积
            combo_prob = 1.0
            for o in combo:
                combo_prob *= o["prob"]

            if combo_prob < 1e-30:
                continue

            prob_sum += combo_prob

            # 创建模拟积分副本
            sim = {}
            for g in groups:
                sim[g] = [{"战队": t["战队"], "积分": t["积分"], "净胜分": t["净胜分"]}
                           for t in current[g]]

            # 应用比赛结果
            for idx, outcome in enumerate(combo):
                m = match_list[idx]
                g = m["group"]
                for t in sim[g]:
                    if t["战队"] == m["home"]:
                        t["净胜分"] += outcome["home_net"]
                        if outcome["home_net"] > 0:
                            t["积分"] += 1
                    elif t["战队"] == m["away"]:
                        t["净胜分"] += outcome["away_net"]
                        if outcome["away_net"] > 0:
                            t["积分"] += 1

            # 排名 & 记录概率（含胜负关系tiebreaker）
            for g in groups:
                ranked = apply_h2h_tiebreaker(sim[g], h2h[g], rank_order[g])
                record_ranks(ranked, rank_probs, promo_counts, g, combo_prob, promo_rules)
    else:
        # 蒙特卡洛模拟（路径内ELO演化：每场赛后更新双方ELO，体现状态动量）
        import random
        NUM_SIMS = 10_000_000

        # 缓存比分分布（按胜率取整，避免重复计算）
        outcome_cache = {}

        def get_outcomes_cached(p):
            key = round(p, 2)
            if key not in outcome_cache:
                outcome_cache[key] = get_match_outcomes(key)
            return outcome_cache[key]

        for _ in range(NUM_SIMS):
            # 路径内ELO（继承当前ELO，随比赛演化）
            path_elo = dict(elo)

            sim = {}
            for g in groups:
                sim[g] = [{"战队": t["战队"], "积分": t["积分"], "净胜分": t["净胜分"]}
                           for t in current[g]]

            for m in match_list:
                # 用当前路径ELO计算胜率
                p = elo_win_prob(path_elo[m["home"]], path_elo[m["away"]])
                outcomes = get_outcomes_cached(p)

                r = random.random()
                cum = 0
                chosen = outcomes[-1]
                for o in outcomes:
                    cum += o["prob"]
                    if r < cum:
                        chosen = o
                        break

                # 更新积分/净胜分
                for t in sim[m["group"]]:
                    if t["战队"] == m["home"]:
                        t["净胜分"] += chosen["home_net"]
                        if chosen["home_net"] > 0:
                            t["积分"] += 1
                    elif t["战队"] == m["away"]:
                        t["净胜分"] += chosen["away_net"]
                        if chosen["away_net"] > 0:
                            t["积分"] += 1

                # 更新ELO（比分差距 + 爆冷加成）
                if chosen["home_net"] > 0:
                    winner, loser = m["home"], m["away"]
                else:
                    winner, loser = m["away"], m["home"]
                margin = abs(chosen["home_net"])
                margin_mult = {3: 1.5, 2: 1.0, 1: 0.6}.get(margin, 1.0)
                upset = abs(1.0 - p)
                K = 32 * (1 + upset * 2) * margin_mult
                delta = K * (1.0 - p)
                path_elo[winner] += delta
                path_elo[loser] -= delta

            for g in groups:
                ranked = apply_h2h_tiebreaker(sim[g], h2h[g], rank_order[g])
                record_ranks(ranked, rank_probs, promo_counts, g, 1.0 / NUM_SIMS, promo_rules)

    elapsed = time.time() - start
    print(f"完成! 耗时{elapsed:.3f}秒")

    # ====== 生成报告 ======
    report = []
    r = report.append

    r(f"# KPL 2026夏季赛 {data['阶段']} - 排名预测与晋级量化分析")
    r(f"")
    r(f"**数据日期**: {data['数据日期']}  ")
    r(f"**报告日期**: {date.today().isoformat()}  ")
    r(f"**计算方法**: 动态ELO（含比分差距+爆冷加成） + {method_name}  ")
    r(f"**剩余比赛**: {len(match_list)}场  ")
    r(f"")

    # ---- ELO评分 ----
    r(f"## 一、ELO评分")
    r(f"")
    r(f"| 组别 | 战队 | 战绩 | ELO评分 | 净胜分 |")
    r(f"|------|------|------|---------|--------|")
    for g in groups:
        for t in computed[g]:
            name = t["战队"]
            record = f"{t['胜']}W-{t['负']}L"
            r(f"| {g} | {name} | {record} | {elo[name]:.0f} | {t['净胜分']:+d} |")
    r(f"")
    r(f"> ELO公式: 1500 + (胜率-0.5)×600 + 净胜分×20 + 组别加成(S:+100, A:0, B:-100)")
    r(f"")

    # ---- 剩余赛程预测 ----
    r(f"## 二、剩余赛程预测")
    r(f"")
    r(f"| 日期 | 组别 | 队伍1 | 队伍2 | 队伍1胜率 | 队伍2胜率 | 预测净胜分 |")
    r(f"|------|------|------|------|----------|----------|------------|")
    for m in match_list:
        p = m["elo_prob"]
        # 最可能的比分
        outcomes = m["outcomes"]
        best = max(outcomes, key=lambda o: o["prob"])
        if best["home_net"] > 0:
            score_str = f"{3}:{3-best['home_net']} ({m['home']}胜)"
        else:
            score_str = f"{3+best['home_net']}:3 ({m['away']}胜)"
        r(f"| {m['date']} | {m['group']} | {m['home']} | {m['away']} "
          f"| {p*100:.1f}% | {(1-p)*100:.1f}% | {score_str} |")
    r(f"")

    # ---- 各组排名概率 ----
    for g in groups:
        r(f"## {'三四五六七八'[groups.index(g)]}、{g} 排名概率")
        r(f"")

        team_names = [t["战队"] for t in computed[g]]
        header = "| 战队 | 当前 | " + " | ".join([f"第{n}名" for n in range(1, 7)]) + " |"
        sep = "|------|------" + "|------" * 6 + "|"
        r(header)
        r(sep)

        for t in computed[g]:
            name = t["战队"]
            rank_str = f"第{t['排名']}名"
            probs = [rank_probs[name][n] * 100 for n in range(1, 7)]
            cells = []
            for p in probs:
                if p >= 99.95:
                    cells.append(f"**{p:.1f}%**")
                elif p >= 0.05:
                    cells.append(f"{p:.2f}%")
                else:
                    cells.append(f"{p:.4f}%")
            r(f"| {name} | {rank_str} | " + " | ".join(cells) + " |")
        r(f"")

    # ---- 晋级分析（动态组别） ----
    r(f"## 七、晋级分析")
    r(f"")
    if "S组" in groups:
        r(f"### S组")
        if promo_rules:
            r(f"S组规则: **前4名**进胜者组, **后2名**进败者组")
            r(f"")
            r(f"| 战队 | 当前排名 | 胜者组(前4) | 败者组(后2) |")
            r(f"|------|----------|-------------|-------------|")
            for t in computed["S组"]:
                name = t["战队"]
                w = promo_counts["S组"][name]["胜者组"] * 100
                l = promo_counts["S组"][name]["败者组"] * 100
                w_s = f"**{w:.2f}%**" if w > 99.95 else f"{w:.2f}%"
                l_s = f"**{l:.2f}%**" if l > 99.95 else f"{l:.2f}%"
                r(f"| {name} | 第{t['排名']}名 | {w_s} | {l_s} |")
        else:
            r(f"S组规则: **前4名**直接晋级, **后2名**参加卡位赛")
            r(f"")
            r(f"| 战队 | 当前排名 | 直接晋级(前4) | 卡位赛(后2) |")
            r(f"|------|----------|---------------|-------------|")
            for t in computed["S组"]:
                name = t["战队"]
                adv = promo_counts["S组"][name]["直接晋级"] * 100
                sa = promo_counts["S组"][name]["SA卡位赛"] * 100
                adv_s = f"**{adv:.2f}%**" if adv > 99.95 else f"{adv:.2f}%"
                sa_s = f"**{sa:.2f}%**" if sa > 99.95 else f"{sa:.2f}%"
                r(f"| {name} | 第{t['排名']}名 | {adv_s} | {sa_s} |")
        r(f"")

    if "A组" in groups:
        r(f"### A组")
        if promo_rules:
            r(f"A组规则: **前4名**进败者组, **后2名**淘汰")
            r(f"")
            r(f"| 战队 | 当前排名 | 败者组(前4) | 淘汰(后2) |")
            r(f"|------|----------|-------------|-----------|")
            for t in computed["A组"]:
                name = t["战队"]
                lb = promo_counts["A组"][name]["败者组"] * 100
                elim = promo_counts["A组"][name]["淘汰"] * 100
                r(f"| {name} | 第{t['排名']}名 | {lb:.2f}% | {elim:.2f}% |")
        else:
            r(f"A组规则: **前4名**直接晋级, **后2名**淘汰")
            r(f"")
            r(f"| 战队 | 当前排名 | 直接晋级(前4) | 淘汰(后2) |")
            r(f"|------|----------|---------------|-----------|")
            for t in computed["A组"]:
                name = t["战队"]
                adv = promo_counts["A组"][name]["直接晋级"] * 100
                elim = promo_counts["A组"][name]["直接淘汰"] * 100
                r(f"| {name} | 第{t['排名']}名 | {adv:.2f}% | {elim:.2f}% |")
        r(f"")

    if "B组" in groups:
        r(f"### B组")
        r(f"B组规则: **B1/B2**参加卡位赛, **B3-B6**直接淘汰")
        r(f"")
        r(f"| 战队 | 当前排名 | 卡位赛(B1/B2) | 直接淘汰(B3-B6) |")
        r(f"|------|----------|---------------|-----------------|")
        for t in computed["B组"]:
            name = t["战队"]
            ab = promo_counts["B组"][name]["AB卡位赛"] * 100
            elim = promo_counts["B组"][name]["直接淘汰"] * 100
            r(f"| {name} | 第{t['排名']}名 | {ab:.2f}% | {elim:.2f}% |")
        r(f"")

    # ---- 关键结论 ----
    r(f"## 十、关键结论")
    r(f"")

    if "S组" in groups:
        r(f"### S组")
        if promo_rules:
            s_sorted = sorted(computed["S组"],
                              key=lambda t: -promo_counts["S组"][t["战队"]]["胜者组"])
            for t in s_sorted:
                name = t["战队"]
                w = promo_counts["S组"][name]["胜者组"] * 100
                if w >= 99.99:
                    status = "锁定胜者组"
                elif w > 99:
                    status = "极大概率胜者组"
                elif w > 80:
                    status = "大概率胜者组"
                elif w > 50:
                    status = "有望胜者组"
                elif w > 20:
                    status = "有胜者组可能"
                else:
                    status = "大概率败者组"
                r(f"- **{name}**: 胜者组 {w:.2f}% ({status})")
        else:
            s_sorted = sorted(computed["S组"],
                              key=lambda t: -promo_counts["S组"][t["战队"]]["直接晋级"])
            for t in s_sorted:
                name = t["战队"]
                adv = promo_counts["S组"][name]["直接晋级"] * 100
                if adv >= 99.99:
                    status = "锁定晋级"
                elif adv > 99:
                    status = "极大概率晋级"
                elif adv > 80:
                    status = "大概率晋级"
                elif adv > 50:
                    status = "有望晋级"
                elif adv > 20:
                    status = "有晋级可能"
                else:
                    status = "大概率卡位赛"
                r(f"- **{name}**: 直接晋级 {adv:.2f}% ({status})")
        r(f"")

    if "A组" in groups:
        r(f"### A组")
        if promo_rules:
            for t in computed["A组"]:
                name = t["战队"]
                lb = promo_counts["A组"][name].get("败者组", 0) * 100
                elim = promo_counts["A组"][name].get("淘汰", 0) * 100
                if lb >= 99.99:
                    status = "锁定败者组"
                elif elim >= 99.99:
                    status = "锁定淘汰"
                elif lb > 99:
                    status = "极大概率败者组"
                elif elim > 99:
                    status = "极大概率淘汰"
                else:
                    status = f"败者组{lb:.0f}%"
                r(f"- **{name}**: 败者组 {lb:.1f}% | 淘汰 {elim:.1f}% ({status})")
        else:
            for t in computed["A组"]:
                name = t["战队"]
                sa = promo_counts["A组"][name]["SA卡位赛"] * 100
                stay = promo_counts["A组"][name]["留在A组"] * 100
                ab = promo_counts["A组"][name]["AB卡位赛"] * 100
                outcomes = {"SA卡位赛": sa, "留在A组": stay, "AB卡位赛": ab}
                best = max(outcomes, key=outcomes.get)
                r(f"- **{name}**: SA卡位赛{sa:.1f}% | 留在A组{stay:.1f}% | AB卡位赛{ab:.1f}% → 最可能: {best}")
        r(f"")

    if "B组" in groups:
        r(f"### B组")
        for t in computed["B组"]:
            name = t["战队"]
            ab = promo_counts["B组"][name]["AB卡位赛"] * 100
            elim = promo_counts["B组"][name]["直接淘汰"] * 100
            if elim >= 99.99:
                status = "已锁定淘汰"
            elif elim > 99:
                status = "极大概率淘汰"
            elif elim > 80:
                status = "大概率淘汰"
            elif ab > 80:
                status = "大概率晋级卡位赛"
            else:
                status = "形势不明"
            r(f"- **{name}**: AB卡位赛{ab:.1f}% | 直接淘汰{elim:.1f}% ({status})")
        r(f"")

    r(f"---")
    r(f"*动态ELO：继承上一阶段ELO，比分差距（3:0×1.5 / 3:1×1.0 / 3:2×0.6）+ 爆冷加成（K最高×3）*")
    r(f"*蒙特卡洛路径内ELO演化：每场赛后更新双方ELO，连胜队伍状态动量更强*")
    r(f"*{method_name}*")

    # 输出
    output = "\n".join(report)
    print()
    print(output)

    # 保存文件（文件名用报告生成日期）
    OUTPUT_DIR.mkdir(exist_ok=True)
    report_date = date.today().isoformat().replace('-', '')
    output_file = OUTPUT_DIR / f"{report_date}_{data['赛事']}{data['阶段']}_排名预测.md"
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f"\n报告已保存: {output_file}")


if __name__ == "__main__":
    main()
