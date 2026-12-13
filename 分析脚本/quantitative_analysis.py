#!/usr/bin/env python3
"""
KPL 常规赛排名预测与晋级量化分析（支持春季赛 / 夏季赛常规赛第一、二、三轮）
基于动态ELO评分系统 + 全排列精确概率计算 / 蒙特卡洛模拟
"""

import json
import os
import sys
import time
from datetime import date
from itertools import product
from collections import defaultdict
from pathlib import Path
from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes
from season_rules import (
    STAGE_REGULAR_R1,
    STAGE_REGULAR_R2,
    STAGE_REGULAR_R3,
    get_regular_promo_rules,
    identify_stage_kind,
)

# Windows终端UTF-8输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

DATA_DIR = Path("数据")
OUTPUT_DIR = Path("报告")

# ====== 赛前胜率与比分先验模型 ======
# 统一放在 elo_engine，供预测与 ELO 结算共用；此处保持原名可用（finals_prediction 等依赖）
from elo_engine import get_match_outcomes, series_win_prob  # noqa: E402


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
    from argparse import ArgumentParser

    parser = ArgumentParser()
    parser.add_argument("previous", nargs="?", type=Path, help="旧版调用可附带的历史阶段文件")
    parser.add_argument("target", nargs="?", type=Path, help="旧版调用指定的目标阶段文件")
    parser.add_argument("--stage", type=Path, help="指定目标阶段文件")
    args = parser.parse_args()

    loader = KPLDataLoader(DATA_DIR)
    data_file = args.stage or args.target
    if data_file is None:
        candidates = (p for p in DATA_DIR.glob("*.json") if not p.name.startswith("."))
        regular_files = (p for p in candidates if '常规赛' in loader.load(p).get('阶段', ''))
        data_file = max(regular_files, key=lambda p: p.stat().st_mtime, default=None)
        if data_file is None:
            print("未找到常规赛数据文件")
            return
    if not data_file.is_file():
        parser.error(f"指定的数据文件无效: {data_file}")
    previous_file = args.previous if args.previous and args.previous.is_file() else None
    elo, _ = loader.replay_elo(data_file, previous_file=previous_file)
    data = loader.current_data
    event_name = data.get("赛事", "KPL")
    stage = data.get("阶段", "")
    # 动态检测参与积分榜的组别（一组/二组/三组、S/A/B组等）
    groups = loader.get_standings_groups()

    # 确定晋级规则（按常规赛第一轮/第二轮/第三轮自动匹配）
    stage_kind = identify_stage_kind(event_name, stage, data)
    promo_rules = get_regular_promo_rules(stage_kind, groups)

    # 从比赛结果自动计算积分榜（不依赖JSON手填字段）
    computed = loader.compute_standings()
    h2h = loader.get_h2h_records()

    # 当前积分（来自自动计算）
    current = {}
    for g in groups:
        current[g] = [{"战队": t["战队"], "积分": t["积分"], "净胜分": t["净胜分"]}
                       for t in computed[g]]

    # 与上次输出的 ELO 对比（快照由上次生成报告时写入）
    prev_snapshot = loader.load_previous_elo()
    prev_elo = prev_snapshot.get('ELO', {})
    prev_label = f"{prev_snapshot.get('数据日期', '')} {prev_snapshot.get('阶段', '')}".strip()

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
        p = series_win_prob(elo[home], elo[away], best_of=5)
        outcomes = get_match_outcomes(elo[home], elo[away], best_of=5)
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
    num_sims = int(os.environ.get("KPL_MC_SIMS", "500000"))
    if len(match_list) <= 9:
        method_name = f"全排列精确计算（{total_combos:,}种组合）"
        use_mc = False
    else:
        method_name = f"蒙特卡洛模拟（{num_sims:,}次，固定当前ELO）"
        use_mc = True

    print(f"{event_name} {stage} 排名预测 - {method_name}")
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
        # 蒙特卡洛模拟（固定当前 ELO：按组独立高效模拟，所有剩余场次均用分析当下的 BO5 分布）
        import random
        NUM_SIMS = num_sims
        inv_sims = 1.0 / NUM_SIMS

        # 按组预编译下标与累积概率，避免内循环重复查字典
        for g in groups:
            g_teams = [t["战队"] for t in current[g]]
            idx_map = {name: i for i, name in enumerate(g_teams)}
            base_pts = [t["积分"] for t in current[g]]
            base_net = [t["净胜分"] for t in current[g]]
            g_matches = []
            for m in match_list:
                if m["group"] != g:
                    continue
                cum_list = []
                c = 0.0
                for o in m["outcomes"]:
                    c += o["prob"]
                    cum_list.append((c, o["home_net"], o["away_net"]))
                g_matches.append((idx_map[m["home"]], idx_map[m["away"]], cum_list))

            n_t = len(g_teams)
            g_h2h = h2h[g]
            g_order = rank_order[g]
            rand = random.random
            rank_counts = [[0] * n_t for _ in range(n_t)]

            for _ in range(NUM_SIMS):
                pts = base_pts.copy()
                net = base_net.copy()
                sim_h2h = {}
                for hi, ai, cum_list in g_matches:
                    rv = rand()
                    for c_prob, h_net, a_net in cum_list:
                        if rv < c_prob:
                            net[hi] += h_net
                            net[ai] += a_net
                            if h_net > 0:
                                pts[hi] += 1
                                sim_h2h[(hi, ai)] = sim_h2h.get((hi, ai), 0) + 1
                            else:
                                pts[ai] += 1
                                sim_h2h[(ai, hi)] = sim_h2h.get((ai, hi), 0) + 1
                            break

                # 按积分 → 净胜分排序，并列时比两两胜负（历史+本轮模拟）
                order_idx = sorted(range(n_t), key=lambda i: (-pts[i], -net[i]))
                i = 0
                while i < n_t:
                    j = i + 1
                    while j < n_t and pts[order_idx[j]] == pts[order_idx[i]] and net[order_idx[j]] == net[order_idx[i]]:
                        j += 1
                    if j - i == 2:
                        a, b = order_idx[i], order_idx[i + 1]
                        na, nb = g_teams[a], g_teams[b]
                        aw = g_h2h.get((na, nb), 0) + sim_h2h.get((a, b), 0)
                        bw = g_h2h.get((nb, na), 0) + sim_h2h.get((b, a), 0)
                        if bw > aw:
                            order_idx[i], order_idx[i + 1] = b, a
                    elif j - i > 2:
                        block = order_idx[i:j]
                        within = {a: sum(g_h2h.get((g_teams[a], g_teams[b]), 0) + sim_h2h.get((a, b), 0)
                                         for b in block if b != a) for a in block}
                        block.sort(key=lambda a: (-within[a], -net[a], g_order.get(g_teams[a], 99)))
                        order_idx[i:j] = block
                    i = j

                for rk, ti in enumerate(order_idx):
                    rank_counts[ti][rk] += 1

            for ti, name in enumerate(g_teams):
                for rk in range(n_t):
                    prob = rank_counts[ti][rk] * inv_sims
                    if prob > 0:
                        rank_probs[name][rk + 1] += prob
                        status = promo_rules[g].get(rk + 1)
                        if status:
                            promo_counts[g][name][status] += prob

    elapsed = time.time() - start
    print(f"完成! 耗时{elapsed:.3f}秒")

    # ====== 生成报告 ======
    report = []
    r = report.append

    r(f"# {event_name} {stage} - 排名预测与晋级量化分析")
    r(f"")
    r(f"**数据日期**: {data['数据日期']}  ")
    r(f"**报告日期**: {date.today().isoformat()}  ")
    r(f"**计算方法**: 动态ELO（v4 Map-ELO + Beta-Binomial 负二项解析模型，模拟中固定当前ELO） + {method_name}  ")
    r(f"**剩余比赛**: {len(match_list)}场  ")
    r(f"")

    # ---- ELO评分 ----
    r(f"## 一、ELO评分")
    r(f"")
    r(f"| 组别 | 战队 | 战绩 | ELO评分 | 较上次 | 净胜分 |")
    r(f"|------|------|------|---------|--------|--------|")
    for g in groups:
        for t in computed[g]:
            name = t["战队"]
            record = f"{t['胜']}W-{t['负']}L"
            r(f"| {g} | {name} | {record} | {elo[name]:.0f} "
              f"| {format_elo_delta(elo[name], prev_elo.get(name))} | {t['净胜分']:+d} |")
    r(f"")
    if prev_label:
        r(f"> 较上次输出（{prev_label}）：{summarize_elo_changes(elo, prev_elo)}  ")
    else:
        r(f"> 较上次输出：本次没有可对比的历史快照（首次分析或快照已清空）  ")
    r(f"")
    r(f"> 动态ELO（v4）：2024 起跨届软重置（λ=0.75，KPL 回归 1500 / K甲回归 1400），Map-ELO + Beta-Binomial 混合结算")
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
    sec_nums = "三四五六七八九十"
    for idx_g, g in enumerate(groups):
        sec_label = sec_nums[idx_g] if idx_g < len(sec_nums) else str(idx_g + 3)
        r(f"## {sec_label}、{g} 排名概率")
        r(f"")

        team_count = len(computed[g])
        header = "| 战队 | 当前 | " + " | ".join([f"第{n}名" for n in range(1, team_count + 1)]) + " |"
        sep = "|------|------" + "|------" * team_count + "|"
        r(header)
        r(sep)

        for t in computed[g]:
            name = t["战队"]
            rank_str = f"第{t['排名']}名"
            probs = [rank_probs[name][n] * 100 for n in range(1, team_count + 1)]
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

    # ---- 晋级分析（支持第一轮/第二轮/第三轮） ----
    r(f"## 七、晋级分析")
    r(f"")
    if stage_kind == STAGE_REGULAR_R1:
        r("第一轮规则: 各组 **1-2名** 进第二轮 S组，**3-4名** 进第二轮 A组，**5-6名** 进第二轮 B组")
        r("")
        for g in groups:
            r(f"### {g}")
            r("")
            r("| 战队 | 当前排名 | S组(1-2名) | A组(3-4名) | B组(5-6名) |")
            r("|------|----------|------------|------------|------------|")
            for t in computed[g]:
                name = t["战队"]
                ps = promo_counts[g][name]["S组"] * 100
                pa = promo_counts[g][name]["A组"] * 100
                pb = promo_counts[g][name]["B组"] * 100
                r(f"| {name} | 第{t['排名']}名 | {ps:.2f}% | {pa:.2f}% | {pb:.2f}% |")
            r("")
    else:
        if "S组" in groups:
            r(f"### S组")
            if stage_kind == STAGE_REGULAR_R3:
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
                r(f"S组规则: **前4名**直接晋级, **后2名**参加SA卡位赛")
                r(f"")
                r(f"| 战队 | 当前排名 | 直接晋级(前4) | SA卡位赛(后2) |")
                r(f"|------|----------|---------------|---------------|")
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
            if stage_kind == STAGE_REGULAR_R3:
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
                r(f"A组规则: **A1/A2**参加SA卡位赛, **A3/A4**留在A组, **A5/A6**参加AB卡位赛")
                r(f"")
                r(f"| 战队 | 当前排名 | SA卡位赛(A1/A2) | 留在A组(A3/A4) | AB卡位赛(A5/A6) |")
                r(f"|------|----------|-----------------|----------------|-----------------|")
                for t in computed["A组"]:
                    name = t["战队"]
                    sa = promo_counts["A组"][name]["SA卡位赛"] * 100
                    stay = promo_counts["A组"][name]["留在A组"] * 100
                    ab = promo_counts["A组"][name]["AB卡位赛"] * 100
                    r(f"| {name} | 第{t['排名']}名 | {sa:.2f}% | {stay:.2f}% | {ab:.2f}% |")
            r(f"")

        if "B组" in groups:
            r(f"### B组")
            r(f"B组规则: **B1/B2**参加AB卡位赛, **B3-B6**直接淘汰")
            r(f"")
            r(f"| 战队 | 当前排名 | AB卡位赛(B1/B2) | 直接淘汰(B3-B6) |")
            r(f"|------|----------|-----------------|-----------------|")
            for t in computed["B组"]:
                name = t["战队"]
                ab = promo_counts["B组"][name]["AB卡位赛"] * 100
                elim = promo_counts["B组"][name]["直接淘汰"] * 100
                r(f"| {name} | 第{t['排名']}名 | {ab:.2f}% | {elim:.2f}% |")
            r(f"")

    # ---- 关键结论 ----
    r(f"## 十、关键结论")
    r(f"")

    if stage_kind == STAGE_REGULAR_R1:
        for g in groups:
            r(f"### {g}")
            for t in computed[g]:
                name = t["战队"]
                ps = promo_counts[g][name]["S组"] * 100
                pa = promo_counts[g][name]["A组"] * 100
                pb = promo_counts[g][name]["B组"] * 100
                best = max({"S组": ps, "A组": pa, "B组": pb}.items(), key=lambda x: x[1])[0]
                r(f"- **{name}**: S组 {ps:.1f}% | A组 {pa:.1f}% | B组 {pb:.1f}% → 最可能: {best}")
            r("")
    else:
        if "S组" in groups:
            r(f"### S组")
            if stage_kind == STAGE_REGULAR_R3:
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
            if stage_kind == STAGE_REGULAR_R3:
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
    r(f"*动态ELO（v4）：自 2024 春季赛起按四大核心赛事跨届软重置累计（默认 λ=0.75，KPL 回归 1500 / K甲及临时席位回归 1400）；"
      f"按 Map-ELO + Beta-Binomial（ρ=0.05）解析导出 BO5 比分分布，每场以大场胜负 + √N 归一化小局偏差混合结算*")
    r(f"*蒙特卡洛模拟固定使用分析当下的 ELO，不随模拟路径演化*")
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
    try:
        loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f"警告: ELO 快照写入失败，下次报告将无法对比（{exc}）")


if __name__ == "__main__":
    main()
