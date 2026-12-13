#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 全年赛程安排与赛事机制配置中心

集中维护 KPL 全年四大核心赛事（2026 十周年版标准体系）的赛程安排、阶段结构、
赛制口径、晋级规则以及年度总决赛晋级积分体系，供数据加载、模板生成、增量调度
与各预测脚本统一引用，避免硬编码散落各处。

全年四大赛事顺序（2026 赛制改革后）：
1. KPL春季赛（1月 – 4月）：18 队常规赛三轮（BO5）+ 卡位赛（BO7）+ 10 队双败季后赛（BO7）
2. 王者荣耀挑战者杯（4月 – 5月）：32 队跨赛道，单败淘汰（32进16 BO5 + 16进8 BO7，含挑战者的祝福）
   + 8 强双败淘汰（BO7）+ 总决赛（BO9），成绩首次纳入 KPL 年总积分体系
3. KPL夏季赛（6月 – 9月）：同春季赛完整五阶段（常规赛三轮 + 卡位赛 + 10 队双败季后赛 BO7）
4. KPL年度总决赛（10月 – 11月）：全年年总积分前 12 名参赛（1-6 大师组、7-12 精英组），
   擂台赛（组外单循环 BO5，含大师轮换）→ 突围赛（6 队 BO7 单败，高顺位选对手）
   → 淘汰赛（8 队 BO7 双败，大师组前 2 种子签位）+ 总决赛（BO7）
"""

from copy import deepcopy
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ====== 赛事类型常量 ======
EVENT_SPRING = "spring"              # KPL 春季赛
EVENT_CHALLENGER = "challenger_cup"  # 王者荣耀挑战者杯（挑杯）
EVENT_SUMMER = "summer"              # KPL 夏季赛
EVENT_ANNUAL_FINALS = "annual_finals"  # KPL 年度总决赛（年总）

# ====== 阶段分析类型常量（用于 kpl_analyze 自动分派） ======
STAGE_REGULAR_R1 = "regular_r1"          # 常规赛第一轮（3组抽签单循环 BO5 → 划分 S/A/B）
STAGE_REGULAR_R2 = "regular_r2"          # 常规赛第二轮（S/A/B 单循环 BO5 → 卡位赛/淘汰）
STAGE_SEAT_MATCH = "seat_match"          # 卡位赛（SA/AB 卡位赛 BO7 单败）
STAGE_REGULAR_R3 = "regular_r3"          # 常规赛第三轮（S/A 单循环 BO5 → 季后赛10强）
STAGE_PLAYOFF = "playoff"                # 春/夏季赛季后赛（10队双败淘汰 BO7）
STAGE_CHALLENGER_SINGLE = "challenger_single"  # 挑战者杯单败淘汰赛（32→16 BO5, 16→8 BO7）
STAGE_CHALLENGER_DOUBLE = "challenger_double"  # 挑战者杯双败淘汰赛（8队 BO7 + 总决赛 BO9）
STAGE_FINALS_ARENA = "finals_arena"      # 年度总决赛擂台赛（含突围赛）
STAGE_FINALS_KNOCKOUT = "finals_knockout"  # 年度总决赛淘汰赛（8队双败 BO7）


# ====== 2026 KPL 全年四大赛事赛程与机制总表 ======
ANNUAL_CALENDAR_2026: List[Dict[str, Any]] = [
    {
        "order": 1,
        "event_type": EVENT_SPRING,
        "name": "KPL 2026春季赛",
        "short_name": "春季赛",
        "start_date": "2026-01-14",
        "end_date": "2026-04-11",
        "team_count": 18,
        "counts_for_annual_points": True,
        "stages": [
            {
                "name": "常规赛第一轮",
                "kind": STAGE_REGULAR_R1,
                "start_date": "2026-01-14",
                "end_date": "2026-01-28",
                "best_of": 5,
                "format": "18队分档抽签分3组（一组/二组/三组，每组6队），组内单循环BO5（全局BP）",
                "advancement": "各组1-2名→第二轮S组；3-4名→第二轮A组；5-6名→第二轮B组；积分清零",
            },
            {
                "name": "常规赛第二轮",
                "kind": STAGE_REGULAR_R2,
                "start_date": "2026-02-04",
                "end_date": "2026-03-01",
                "best_of": 5,
                "format": "S/A/B三组各自组内单循环BO5（全局BP），积分清零",
                "advancement": "S1-S4留S组；S5/S6 vs A2/A1打SA卡位赛；A3-A4留A组；A5/A6 vs B2/B1打AB卡位赛；B3-B6淘汰",
            },
            {
                "name": "卡位赛",
                "kind": STAGE_SEAT_MATCH,
                "start_date": "2026-03-03",
                "end_date": "2026-03-04",
                "best_of": 7,
                "format": "SA卡位赛（S5 vs A2, S6 vs A1）与AB卡位赛（A5 vs B2, A6 vs B1），单场BO7（全局BP+巅峰对决）",
                "advancement": "SA胜者进第三轮S组、败者进A组；AB胜者留A组、败者直接淘汰（第13-14名）",
            },
            {
                "name": "常规赛第三轮",
                "kind": STAGE_REGULAR_R3,
                "start_date": "2026-03-07",
                "end_date": "2026-03-22",
                "best_of": 5,
                "format": "S/A两组组内单循环BO5（全局BP），积分清零（此时无B组）",
                "advancement": "S1-S4进季后赛胜者组；S5-S6与A1-A4进季后赛败者组；A5-A6淘汰（第11-12名）",
            },
            {
                "name": "季后赛",
                "kind": STAGE_PLAYOFF,
                "start_date": "2026-03-26",
                "end_date": "2026-04-11",
                "best_of": 7,
                "final_best_of": 7,
                "format": "10队双败淘汰BO7（全局BP+巅峰对决）：胜者组S1-S4，败者组首轮A1-A4、次轮S5/S6加入",
                "advancement": "胜者组冠军 vs 败者组冠军会师总决赛（BO7），决出春季赛总冠军及1-10名",
            },
        ],
    },
    {
        "order": 2,
        "event_type": EVENT_CHALLENGER,
        "name": "2026王者荣耀挑战者杯",
        "short_name": "挑战者杯",
        "start_date": "2026-04-25",
        "end_date": "2026-05-23",
        "team_count": 32,
        "counts_for_annual_points": True,
        "special_rules": {
            "赛道构成": "32支战队：中国赛区一级赛道21支（18 KPL + 3 KGL）、二级赛道2支（青训+全国大赛专业）、三级赛道6支（职工+高校+4主播）、全球赛区3支（印尼IKL/菲律宾PKL/马来西亚MKL）",
            "种子规则": "当季KPL春季赛冠亚军作为固定种子分列单败淘汰赛不同半区，其余队伍抽签落位",
            "挑战者的祝福": "仅在单败淘汰赛跨级赛道对局触发：低级别战队跨1级可二选一（天命英雄 / 重置英雄池），跨2级及以上可各用一次",
            "年总积分": "2026年起挑战者杯成绩正式纳入KPL年度总决赛晋级积分体系（仅KPL战队计分）",
        },
        "stages": [
            {
                "name": "单败淘汰赛",
                "kind": STAGE_CHALLENGER_SINGLE,
                "start_date": "2026-04-25",
                "end_date": "2026-05-03",
                "round_best_ofs": [5, 7],
                "best_of": 5,
                "format": "32进16（BO5单败）→ 16进8（BO7单败），全局BP，跨级对局适用「挑战者的祝福」",
                "advancement": "两轮单败决出8强晋级双败淘汰赛，其余24队淘汰",
            },
            {
                "name": "双败淘汰赛",
                "kind": STAGE_CHALLENGER_DOUBLE,
                "start_date": "2026-05-08",
                "end_date": "2026-05-23",
                "best_of": 7,
                "final_best_of": 9,
                "format": "8强重新抽签进行BO7双败淘汰（全局BP+巅峰对决）；总决赛采用BO9（九局五胜制，第9局巅峰对决）",
                "advancement": "胜者组冠军 vs 败者组冠军会师BO9总决赛，决出挑战者杯冠军及1-8名",
            },
        ],
    },
    {
        "order": 3,
        "event_type": EVENT_SUMMER,
        "name": "KPL 2026夏季赛",
        "short_name": "夏季赛",
        "start_date": "2026-06-17",
        "end_date": "2026-09-12",
        "team_count": 18,
        "counts_for_annual_points": True,
        "stages": [
            {
                "name": "常规赛第一轮",
                "kind": STAGE_REGULAR_R1,
                "start_date": "2026-06-17",
                "end_date": "2026-07-05",
                "best_of": 5,
                "format": "18队分档抽签分3组（一组/二组/三组，每组6队），组内单循环BO5（全局BP）",
                "advancement": "各组1-2名→第二轮S组；3-4名→第二轮A组；5-6名→第二轮B组；积分清零",
            },
            {
                "name": "常规赛第二轮",
                "kind": STAGE_REGULAR_R2,
                "start_date": "2026-07-09",
                "end_date": "2026-07-26",
                "best_of": 5,
                "format": "S/A/B三组各自组内单循环BO5（全局BP），积分清零",
                "advancement": "S1-S4留S组；S5/S6 vs A2/A1打SA卡位赛；A3-A4留A组；A5/A6 vs B2/B1打AB卡位赛；B3-B6淘汰",
            },
            {
                "name": "卡位赛",
                "kind": STAGE_SEAT_MATCH,
                "start_date": "2026-07-27",
                "end_date": "2026-07-28",
                "best_of": 7,
                "format": "SA卡位赛（S5 vs A2, S6 vs A1）与AB卡位赛（A5 vs B2, A6 vs B1），单场BO7（全局BP+巅峰对决）",
                "advancement": "SA胜者进第三轮S组、败者进A组；AB胜者留A组、败者直接淘汰（第13-14名）",
            },
            {
                "name": "常规赛第三轮",
                "kind": STAGE_REGULAR_R3,
                "start_date": "2026-07-30",
                "end_date": "2026-08-23",
                "best_of": 5,
                "format": "S/A两组组内单循环BO5（全局BP），积分清零（此时无B组）",
                "advancement": "S1-S4进季后赛胜者组；S5-S6与A1-A4进季后赛败者组；A5-A6淘汰（第11-12名）",
            },
            {
                "name": "季后赛",
                "kind": STAGE_PLAYOFF,
                "start_date": "2026-08-27",
                "end_date": "2026-09-12",
                "best_of": 7,
                "final_best_of": 7,
                "format": "10队双败淘汰BO7（全局BP+巅峰对决）：胜者组S1-S4，败者组首轮A1-A4、次轮S5/S6加入",
                "advancement": "胜者组冠军 vs 败者组冠军会师总决赛（BO7），决出夏季赛总冠军及年总最终入围排名",
            },
        ],
    },
    {
        "order": 4,
        "event_type": EVENT_ANNUAL_FINALS,
        "name": "KPL 2026年度总决赛",
        "short_name": "年度总决赛",
        "start_date": "2026-10-02",
        "end_date": "2026-11-14",
        "team_count": 12,
        "counts_for_annual_points": False,
        "special_rules": {
            "参赛资格": "春季赛 + 挑战者杯 + 夏季赛累计年总积分前12名晋级；积分相同时比较夏季赛排名",
            "初始分组": "年总积分1-6名进入大师组，7-12名进入精英组",
            "大师轮换": "擂台赛中大师组每场BO5其7人大名单所有选手须至少登场1小局（精英组无此限制）",
            "加赛规则": "擂台赛同分同净胜时：2队BO1、3队BO1单循环、4队抽签分两组BO1",
        },
        "stages": [
            {
                "name": "擂台赛",
                "kind": STAGE_FINALS_ARENA,
                "start_date": "2026-10-02",
                "end_date": "2026-10-18",
                "best_of": 5,
                "format": "12队分大师组/精英组，组外单循环BO5（共36场），两组独立排名，含大师轮换规则",
                "advancement": "大师组前4名 + 精英组第1名直进淘汰赛；大师组5-6名 + 精英组2-5名进突围赛；精英组第6名淘汰",
            },
            {
                "name": "突围赛",
                "kind": STAGE_FINALS_ARENA,  # 仓库约定：突围赛数据并入擂台赛 JSON
                "start_date": "2026-10-20",
                "end_date": "2026-10-22",
                "best_of": 7,
                "format": "6队BO7单败（全局BP+巅峰对决），高顺位队伍依次挑选对手（共3场）",
                "advancement": "3支胜者晋级淘汰赛，3支败者淘汰",
            },
            {
                "name": "淘汰赛",
                "kind": STAGE_FINALS_KNOCKOUT,
                "start_date": "2026-10-27",
                "end_date": "2026-11-14",
                "best_of": 7,
                "final_best_of": 7,
                "format": "8队双败淘汰BO7（全局BP+巅峰对决），抽签对阵（大师组前2名拥有种子签位）",
                "advancement": "胜者组冠军 vs 败者组冠军会师总决赛（BO7），争夺圣龙杯",
            },
        ],
    },
]


# ====== 2026 年度总决赛晋级积分表 ======
# 键为赛事类型，值为 {名次: 积分}；超出范围（如13-18名或挑杯7名及以后）记 0 分。
# 规则来源：2026 KPL 十周年赛事体系（春季赛 + 挑战者杯 + 夏季赛）
ANNUAL_POINTS_TABLE: Dict[str, Dict[int, int]] = {
    EVENT_SPRING: {
        1: 100, 2: 80, 3: 60, 4: 60,
        5: 40, 6: 40, 7: 20, 8: 20,
        9: 10, 10: 10, 11: 5, 12: 5,
    },
    EVENT_CHALLENGER: {
        1: 85, 2: 60, 3: 40, 4: 20,
        5: 10, 6: 10,
    },
    EVENT_SUMMER: {
        1: 120, 2: 100, 3: 80, 4: 80,
        5: 50, 6: 50, 7: 30, 8: 30,
        9: 20, 10: 20, 11: 10, 12: 10,
    },
}


# ====== 常规赛各轮晋级标签映射 ======
REGULAR_PROMO_RULES: Dict[str, Dict[str, Dict[int, str]]] = {
    STAGE_REGULAR_R1: {
        # 第一轮任意小组（一组/二组/三组、Group 1/2/3）规则完全一致
        "*": {1: "S组", 2: "S组", 3: "A组", 4: "A组", 5: "B组", 6: "B组"},
    },
    STAGE_REGULAR_R2: {
        "S组": {1: "直接晋级", 2: "直接晋级", 3: "直接晋级", 4: "直接晋级",
                5: "SA卡位赛", 6: "SA卡位赛"},
        "A组": {1: "SA卡位赛", 2: "SA卡位赛", 3: "留在A组", 4: "留在A组",
                5: "AB卡位赛", 6: "AB卡位赛"},
        "B组": {1: "AB卡位赛", 2: "AB卡位赛", 3: "直接淘汰", 4: "直接淘汰",
                5: "直接淘汰", 6: "直接淘汰"},
    },
    STAGE_REGULAR_R3: {
        "S组": {1: "胜者组", 2: "胜者组", 3: "胜者组", 4: "胜者组",
                5: "败者组", 6: "败者组"},
        "A组": {1: "败者组", 2: "败者组", 3: "败者组", 4: "败者组",
                5: "淘汰", 6: "淘汰"},
    },
}


# ====== kplll.online 默认 leagueId 映射 ======
DEFAULT_LEAGUE_IDS: Dict[str, str] = {
    EVENT_SPRING: "1",
    EVENT_CHALLENGER: "5",
    EVENT_SUMMER: "6",
    EVENT_ANNUAL_FINALS: "20260004",
}


# ====== 赛事与阶段识别 ======
def identify_event_type(event_name: str) -> str:
    """根据 JSON 的「赛事」名称识别赛事类型常量"""
    name = event_name or ""
    if "挑战者杯" in name or "挑杯" in name or "HCC" in name.upper():
        return EVENT_CHALLENGER
    if "年度总决赛" in name or "年总" in name:
        return EVENT_ANNUAL_FINALS
    if "春季赛" in name:
        return EVENT_SPRING
    if "夏季赛" in name:
        return EVENT_SUMMER
    return EVENT_SUMMER


def identify_stage_kind(event_name: str, stage_name: str,
                        data: Optional[Dict[str, Any]] = None) -> str:
    """根据赛事名、阶段名（及可选 JSON 结构）判定分析类型，供 kpl_analyze 分派"""
    event_type = identify_event_type(event_name)
    stage = (stage_name or "").strip()

    if event_type == EVENT_CHALLENGER:
        if "双败" in stage or "8强" in stage or "八强" in stage or "总决赛" in stage:
            return STAGE_CHALLENGER_DOUBLE
        if data and "双败淘汰赛" in data:
            return STAGE_CHALLENGER_DOUBLE
        return STAGE_CHALLENGER_SINGLE

    if event_type == EVENT_ANNUAL_FINALS:
        if "淘汰赛" in stage:
            return STAGE_FINALS_KNOCKOUT
        return STAGE_FINALS_ARENA

    # 春季赛 / 夏季赛
    if "季后赛" in stage:
        return STAGE_PLAYOFF
    if "卡位赛" in stage:
        return STAGE_SEAT_MATCH
    if "第三轮" in stage or "第三阶段" in stage:
        return STAGE_REGULAR_R3
    if "第一轮" in stage or "第一阶段" in stage:
        return STAGE_REGULAR_R1
    if "第二轮" in stage or "第二阶段" in stage:
        return STAGE_REGULAR_R2

    # 兜底：结合 JSON 结构特征自动嗅探，避免阶段命名不规范时误判
    if data:
        if "双败淘汰赛" in data:
            return STAGE_CHALLENGER_DOUBLE
        if "单败淘汰赛" in data:
            return STAGE_CHALLENGER_SINGLE
        if "大师组" in data or "精英组" in data or "突围赛" in data:
            return STAGE_FINALS_ARENA
        if "淘汰赛" in data and "胜者组" not in data:
            return STAGE_FINALS_KNOCKOUT
        if any(k in data for k in ("一组", "二组", "三组", "Group 1", "Group 2", "Group 3")):
            return STAGE_REGULAR_R1
        if "卡位赛" in data or "SA卡位赛" in data or "AB卡位赛" in data:
            return STAGE_SEAT_MATCH
        if "胜者组" in data and "败者组" in data:
            return STAGE_PLAYOFF
        if "S组" in data and "A组" in data and "B组" not in data:
            return STAGE_REGULAR_R3
    return STAGE_REGULAR_R2


def get_regular_promo_rules(stage_kind: str, groups: Sequence[str]) -> Dict[str, Dict[int, str]]:
    """返回常规赛指定阶段、指定组别列表对应的 {组别: {排名: 晋级标签}} 映射"""
    base = REGULAR_PROMO_RULES.get(stage_kind, REGULAR_PROMO_RULES[STAGE_REGULAR_R2])
    if "*" in base:
        return {g: dict(base["*"]) for g in groups}
    return {g: dict(base[g]) for g in groups if g in base}


# ====== 年度总决赛积分计算 ======
def get_annual_points(event_type: str, rank: int) -> int:
    """查询单赛事指定名次对应的 2026 年度总决赛晋级积分（13名以后或未知赛事返回 0）"""
    if rank <= 0:
        raise ValueError(f"名次必须为正整数: {rank}")
    return ANNUAL_POINTS_TABLE.get(event_type, {}).get(rank, 0)


def compute_annual_finals_standings(
    spring_ranks: Optional[Dict[str, int]] = None,
    challenger_ranks: Optional[Dict[str, int]] = None,
    summer_ranks: Optional[Dict[str, int]] = None,
    kpl_teams: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """计算 2026 KPL 年度总决赛晋级积分总榜与大师组/精英组分组。

    参数：
        spring_ranks: {战队名: 春季赛最终名次}
        challenger_ranks: {战队名: 挑战者杯最终名次}（仅统计 KPL 战队，非 KPL 队可通过 kpl_teams 过滤）
        summer_ranks: {战队名: 夏季赛最终名次}
        kpl_teams: 可选 KPL 18 支战队名单；若传入则只统计名单内队伍，自动排除挑战者杯非 KPL 赛道队伍

    排序规则：
        总积分降序 → 夏季赛名次升序（同分优先比夏季赛排名）→ 春季赛名次升序 → 挑战者杯名次升序 → 队名
    分组规则：
        1-6 名 → 大师组；7-12 名 → 精英组；13 名及以后 → 未晋级
    """
    spring_ranks = spring_ranks or {}
    challenger_ranks = challenger_ranks or {}
    summer_ranks = summer_ranks or {}

    if kpl_teams is not None:
        teams = list(dict.fromkeys(kpl_teams))
    else:
        teams = list(dict.fromkeys(
            list(spring_ranks.keys()) + list(summer_ranks.keys()) + list(challenger_ranks.keys())
        ))

    rows = []
    for team in teams:
        r_sp = spring_ranks.get(team)
        r_ch = challenger_ranks.get(team)
        r_su = summer_ranks.get(team)
        p_sp = get_annual_points(EVENT_SPRING, r_sp) if r_sp else 0
        p_ch = get_annual_points(EVENT_CHALLENGER, r_ch) if r_ch else 0
        p_su = get_annual_points(EVENT_SUMMER, r_su) if r_su else 0
        rows.append({
            "战队": team,
            "春季赛名次": r_sp,
            "春季赛积分": p_sp,
            "挑战者杯名次": r_ch,
            "挑战者杯积分": p_ch,
            "夏季赛名次": r_su,
            "夏季赛积分": p_su,
            "总积分": p_sp + p_ch + p_su,
        })

    # 官方同分规则：总积分相同时优先比较夏季赛排名（名次数字越小越高）
    rows.sort(key=lambda r: (
        -r["总积分"],
        r["夏季赛名次"] if r["夏季赛名次"] is not None else 999,
        r["春季赛名次"] if r["春季赛名次"] is not None else 999,
        r["挑战者杯名次"] if r["挑战者杯名次"] is not None else 999,
        r["战队"],
    ))

    for idx, row in enumerate(rows, 1):
        row["排名"] = idx
        if idx <= 6:
            row["年总分组"] = "大师组"
        elif idx <= 12:
            row["年总分组"] = "精英组"
        else:
            row["年总分组"] = "未晋级"
    return rows


# ====== 阶段 JSON 模板生成器（供 sync_matches / 新赛季开档复用） ======
_STAGE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    STAGE_REGULAR_R1: {
        "赛制说明": {
            "常规赛": "18队分档抽签分为3组（每组6队），组内单循环BO5（全局BP），积分排名",
            "第一轮规则": {
                "各组1-2名": "晋级第二轮S组",
                "各组3-4名": "进入第二轮A组",
                "各组5-6名": "落入第二轮B组",
            },
        },
        "一组": {"队伍": [], "晋级规则": "1-2名进S组，3-4名进A组，5-6名进B组"},
        "二组": {"队伍": [], "晋级规则": "1-2名进S组，3-4名进A组，5-6名进B组"},
        "三组": {"队伍": [], "晋级规则": "1-2名进S组，3-4名进A组，5-6名进B组"},
    },
    STAGE_REGULAR_R2: {
        "赛制说明": {
            "常规赛": "组内单循环BO5（全局BP），积分排名",
            "卡位赛规则": {
                "SA卡位赛": "A组前2名 vs S组后2名（S5 vs A2, S6 vs A1），BO7单败",
                "AB卡位赛": "A组后2名 vs B组前2名（A5 vs B2, A6 vs B1），BO7单败",
                "B组淘汰": "B组3-6名直接淘汰，无缘卡位赛",
            },
        },
        "S组": {"队伍": [], "晋级规则": "前4名直接晋级第三轮S组，5-6名参加SA卡位赛"},
        "A组": {"队伍": [], "晋级规则": "1-2名参加SA卡位赛，3-4名留在A组，5-6名参加AB卡位赛"},
        "B组": {"队伍": [], "晋级规则": "1-2名参加AB卡位赛，3-6名直接淘汰"},
    },
    STAGE_SEAT_MATCH: {
        "赛制说明": {
            "赛制": "单场BO7单败淘汰（全局BP+巅峰对决）",
            "SA卡位赛": "S5 vs A2、S6 vs A1；胜者进入第三轮S组，败者进入第三轮A组",
            "AB卡位赛": "A5 vs B2、A6 vs B1；胜者留在第三轮A组，败者直接淘汰（第13-14名）",
        },
        "SA卡位赛": {"队伍": [], "对阵": [], "晋级规则": "胜者进S组，败者进A组"},
        "AB卡位赛": {"队伍": [], "对阵": [], "晋级规则": "胜者留A组，败者淘汰"},
    },
    STAGE_REGULAR_R3: {
        "赛制说明": {
            "常规赛": "组内单循环BO5（全局BP），积分排名",
            "第三轮规则": {
                "S组前4名": "进入季后赛胜者组",
                "S组后2名_A组前4名": "进入季后赛败者组",
                "A组后2名": "直接淘汰（第11-12名）",
            },
        },
        "S组": {"队伍": [], "晋级规则": "前4名进入季后赛胜者组，后2名进入败者组"},
        "A组": {"队伍": [], "晋级规则": "前4名进入季后赛败者组，后2名直接淘汰"},
    },
    STAGE_PLAYOFF: {
        "赛制说明": {
            "赛制": "10队双败淘汰赛BO7（全局BP+巅峰对决）",
            "胜者组": "S1-S4（首轮 S1 vs S4, S2 vs S3），败者掉败者组第三轮",
            "败者组": "首轮 A1 vs A4, A2 vs A3；次轮 S5/S6 加入；败者组冠军进总决赛",
            "决赛": "胜者组冠军 vs 败者组冠军，BO7",
        },
        "胜者组": {"队伍": [], "晋级规则": "按 S1, S2, S3, S4 顺序排列"},
        "败者组": {"队伍": [], "晋级规则": "按 A1, A2, A3, A4, S5, S6 顺序排列"},
    },
    STAGE_CHALLENGER_SINGLE: {
        "赛制说明": {
            "赛制": "32队两轮单败淘汰：32进16采用BO5，16进8采用BO7（全局BP）",
            "种子规则": "当季KPL春季赛冠亚军分列不同半区，其余抽签落位",
            "挑战者的祝福": "单败跨级赛道对局适用：跨1级二选一（天命英雄/重置英雄池），跨2级及以上各用一次",
            "晋级规则": "两轮单败决出8强晋级双败淘汰赛",
        },
        "单败淘汰赛": {
            "队伍": [],
            "首轮对阵": [],
            "轮次赛制": [5, 7],
            "晋级规则": "32进16（BO5）→ 16进8（BO7），前8名进入双败淘汰赛",
        },
    },
    STAGE_CHALLENGER_DOUBLE: {
        "赛制说明": {
            "赛制": "8队双败淘汰，胜败组全程BO7（全局BP+巅峰对决），总决赛采用BO9（第9局巅峰对决）",
            "年总积分": "冠军85、亚军60、季军40、殿军20、5-6名10（仅KPL战队计分）",
        },
        "双败淘汰赛": {
            "队伍": [],
            "首轮对阵": [],
            "常规赛制": 7,
            "总决赛赛制": 9,
            "晋级规则": "8队双败淘汰，总决赛BO9决出挑战者杯冠军",
        },
    },
    STAGE_FINALS_ARENA: {
        "赛制说明": {
            "擂台赛": "12支队伍分为大师组（年总积分1-6）、精英组（7-12），组外单循环BO5，两组独立排名",
            "大师轮换": "大师组每场BO5其7人大名单所有选手须至少登场1小局",
            "晋级规则": {
                "大师组前4名": "直接晋级淘汰赛",
                "精英组第1名": "直接晋级淘汰赛",
                "大师组5-6名_精英组2-5名": "进入突围赛",
                "淘汰": "精英组第6名淘汰",
            },
            "突围赛": "高顺位队伍依次挑选对手，BO7单败，胜者进淘汰赛",
            "淘汰赛": "抽签对阵，大师组前2名种子签位，全程BO7双败淘汰",
        },
        "大师组": {"队伍": [], "晋级规则": "前4名直接进淘汰赛，5-6名进突围赛"},
        "精英组": {"队伍": [], "晋级规则": "第1名直接进淘汰赛，2-5名进突围赛，第6名淘汰"},
    },
    STAGE_FINALS_KNOCKOUT: {
        "赛制说明": {
            "淘汰赛": "8队双败淘汰，全程BO7（全局BP+巅峰对决）；大师组前2名种子签位",
            "总决赛": "胜者组冠军 vs 败者组冠军，单场BO7",
            "参赛资格": "擂台赛大师组前4名 + 精英组第1名 + 突围赛3个胜者",
        },
        "淘汰赛": {
            "队伍": [],
            "首轮对阵": [],
            "晋级规则": "双败淘汰，冠军为年度总冠军",
        },
    },
}


def build_stage_template(event_name: str, stage_name: str) -> Dict[str, Any]:
    """根据赛事名称和阶段名称生成标准 JSON 数据模板"""
    kind = identify_stage_kind(event_name, stage_name)
    template: Dict[str, Any] = {
        "赛事": event_name,
        "阶段": stage_name,
        "数据日期": str(date.today()),
        "赛制说明": {},
        "剩余赛程": [],
        "历史比赛结果": [],
    }
    if kind in _STAGE_TEMPLATES:
        template.update(deepcopy(_STAGE_TEMPLATES[kind]))
    return template


def format_annual_calendar_markdown(calendar: Optional[Sequence[Dict[str, Any]]] = None) -> str:
    """将全年赛程安排与积分规则渲染为 Markdown 摘要（供报告或命令行查看）"""
    cal = calendar or ANNUAL_CALENDAR_2026
    lines = ["# KPL 2026 全年赛程安排与赛制机制总览", ""]
    lines.append("## 一、全年四大赛事时间轴")
    lines.append("")
    lines.append("| 顺序 | 赛事 | 时间 | 规模 | 计入年总积分 |")
    lines.append("|------|------|------|------|--------------|")
    for ev in cal:
        lines.append(
            f"| {ev['order']} | {ev['name']} | {ev['start_date']} ~ {ev['end_date']} "
            f"| {ev['team_count']} 队 | {'是' if ev['counts_for_annual_points'] else '收官正赛'} |"
        )
    lines.append("")
    lines.append("## 二、各赛事阶段与赛制")
    lines.append("")
    for ev in cal:
        lines.append(f"### {ev['order']}. {ev['name']}（{ev['start_date']} ~ {ev['end_date']}）")
        lines.append("")
        lines.append("| 阶段 | 时间 | 赛制 | 晋级/淘汰规则 |")
        lines.append("|------|------|------|---------------|")
        for st in ev["stages"]:
            bo_str = ("BO" + "/BO".join(map(str, st["round_best_ofs"]))
                      if "round_best_ofs" in st
                      else (f"BO{st['best_of']}/决赛BO{st['final_best_of']}"
                            if st.get("final_best_of") and st["final_best_of"] != st["best_of"]
                            else f"BO{st['best_of']}"))
            lines.append(
                f"| {st['name']} | {st['start_date']} ~ {st['end_date']} | {bo_str}：{st['format']} | {st['advancement']} |"
            )
        lines.append("")
        if ev.get("special_rules"):
            for k, v in ev["special_rules"].items():
                lines.append(f"- **{k}**：{v}")
            lines.append("")

    lines.append("## 三、年度总决赛晋级积分表（2026 新规）")
    lines.append("")
    lines.append("| 名次 | 春季赛 | 挑战者杯 | 夏季赛 |")
    lines.append("|------|--------|----------|--------|")
    rank_labels = [
        ("冠军", 1), ("亚军", 2), ("季军", 3), ("殿军", 4),
        ("5-6名", 5), ("7-8名", 7), ("9-10名", 9), ("11-12名", 11), ("13-18名", 13),
    ]
    for label, r in rank_labels:
        lines.append(
            f"| {label} | {get_annual_points(EVENT_SPRING, r)} "
            f"| {get_annual_points(EVENT_CHALLENGER, r)} "
            f"| {get_annual_points(EVENT_SUMMER, r)} |"
        )
    lines.append("")
    lines.append("> 同分规则：全年总积分相同时，优先比较**夏季赛**最终排名；前 6 名进大师组，7-12 名进精英组。")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(format_annual_calendar_markdown())
