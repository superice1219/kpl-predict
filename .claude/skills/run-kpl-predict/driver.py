#!/usr/bin/env python3
"""
KPL比分预测分析器

用于通过战队数据进行实力分析和比分预测
"""

from dataclasses import dataclass
from typing import Dict, List, Optional
from enum import Enum
import json

class MatchStage(Enum):
    """比赛阶段"""
    REGULAR_SEASON = "常规赛"
    PLAYOFFS = "季后赛"
    CHALLENGER_CUP = "挑战者杯"
    ANNUAL_FINALS = "年度总决赛"

class TournamentFormat(Enum):
    """赛制"""
    BO5 = "BO5"
    BO7 = "BO7"

@dataclass
class TeamStats:
    """战队统计数据"""
    name: str
    league_group: str  # S组/A组/B组
    recent_win_rate: float  # 近期胜率 (0-1)
    league_ranking: int  # 联赛排名
    recent_form: str  # hot/cold/stable
    head_to_head: Dict[str, float]  # 对手历史胜率
    total_matches: int  # 总比赛场次
    wins: int  # 胜场数
    losses: int  # 负场数

class KPLMatchPredictor:
    """KPL比赛预测器"""

    def __init__(self):
        self.teams: Dict[str, TeamStats] = {}

    def add_team(self, stats: TeamStats):
        """添加战队数据"""
        self.teams[stats.name] = stats

    def calculate_strength(self, team: TeamStats) -> float:
        """
        计算战队综合实力评分 (0-100分)

        基于以下权重：
        - 近期胜率: 40%
        - 联赛排名: 30%
        - 历史对战: 20%
        - 近期状态: 10%
        """
        # 基础分 - 近期胜率
        base_score = team.recent_win_rate * 40

        # 排名加分 - 排名越高加分越多
        ranking_bonus = max(0, (10 - team.league_ranking)) * 3

        # 历史对战加分
        h2h_bonus = 0
        if team.head_to_head:
            avg_h2h = sum(team.head_to_head.values()) / len(team.head_to_head)
            h2h_bonus = avg_h2h * 20

        # 状态乘数
        form_multiplier = {
            'hot': 1.2,
            'cold': 0.8,
            'stable': 1.0
        }.get(team.recent_form, 1.0)

        # 组别基础分
        group_bonus = {
            'S组': 10,
            'A组': 5,
            'B组': 0
        }.get(team.league_group, 0)

        total = (base_score + ranking_bonus + h2h_bonus * form_multiplier + group_bonus)
        return min(100, total)

    def calculate_win_probability(self, team_a_strength: float, team_b_strength: float) -> float:
        """
        使用ELO评分系统计算胜率

        返回队伍A的预期胜率
        """
        strength_diff = team_a_strength - team_b_strength
        return 1 / (1 + 10 ** (-strength_diff / 40))

    def predict_bo5(self, team_a_strength: float, team_b_strength: float) -> tuple:
        """
        预测BO5比分

        返回: (预测比分, 置信度)
        """
        win_prob = self.calculate_win_probability(team_a_strength, team_b_strength)

        if win_prob > 0.70:
            return ("3-0", 0.85)
        elif win_prob > 0.60:
            return ("3-1", 0.65)
        elif win_prob > 0.50:
            return ("3-2", 0.55)
        elif win_prob > 0.40:
            return ("2-3", 0.50)
        elif win_prob > 0.30:
            return ("1-3", 0.60)
        else:
            return ("0-3", 0.80)

    def predict_bo7(self, team_a_strength: float, team_b_strength: float) -> tuple:
        """
        预测BO7比分

        返回: (预测比分, 置信度)
        """
        win_prob = self.calculate_win_probability(team_a_strength, team_b_strength)

        if win_prob > 0.70:
            return ("4-0", 0.80)
        elif win_prob > 0.60:
            return ("4-1", 0.60)
        elif win_prob > 0.50:
            return ("4-2", 0.50)
        elif win_prob > 0.40:
            return ("3-4", 0.45)
        elif win_prob > 0.30:
            return ("2-4", 0.55)
        else:
            return ("0-4", 0.75)

    def analyze_match(
        self,
        team_a_name: str,
        team_b_name: str,
        match_stage: MatchStage,
        format: TournamentFormat
    ) -> dict:
        """
        完整分析一场比赛

        返回分析报告
        """
        # 获取战队数据
        team_a = self.teams.get(team_a_name)
        team_b = self.teams.get(team_b_name)

        if not team_a or not team_b:
            missing = []
            if not team_a:
                missing.append(team_a_name)
            if not team_b:
                missing.append(team_b_name)
            raise ValueError(f"缺少战队数据: {', '.join(missing)}")

        # 计算实力评分
        strength_a = self.calculate_strength(team_a)
        strength_b = self.calculate_strength(team_b)

        # 预测比分
        if format == TournamentFormat.BO5:
            predicted_score, confidence = self.predict_bo5(strength_a, strength_b)
        else:
            predicted_score, confidence = self.predict_bo7(strength_a, strength_b)

        # 构建报告
        report = {
            "比赛信息": {
                "阶段": match_stage.value,
                "赛制": format.value,
                "对阵": f"{team_a_name} vs {team_b_name}"
            },
            "战队分析": {
                team_a_name: {
                    "实力评分": round(strength_a, 2),
                    "分组": team_a.league_group,
                    "近期胜率": f"{team_a.recent_win_rate * 100:.1f}%",
                    "近期状态": team_a.recent_form,
                    "总战绩": f"{team_a.wins}胜 {team_a.losses}负"
                },
                team_b_name: {
                    "实力评分": round(strength_b, 2),
                    "分组": team_b.league_group,
                    "近期胜率": f"{team_b.recent_win_rate * 100:.1f}%",
                    "近期状态": team_b.recent_form,
                    "总战绩": f"{team_b.wins}胜 {team_b.losses}负"
                }
            },
            "实力对比": {
                "评分差": round(abs(strength_a - strength_b), 2),
                "优势方": team_a_name if strength_a > strength_b else team_b_name,
                "预测胜率": f"{self.calculate_win_probability(strength_a, strength_b) * 100:.1f}%"
            },
            "比分预测": {
                "预测结果": predicted_score,
                "置信度": f"{confidence * 100:.1f}%",
                "预测依据": "基于ELO评分系统和近期表现"
            },
            "关键因素": self._identify_key_factors(team_a, team_b, strength_a, strength_b)
        }

        return report

    def _identify_key_factors(self, team_a: TeamStats, team_b: TeamStats,
                              strength_a: float, strength_b: float) -> List[str]:
        """识别影响比赛的关键因素"""
        factors = []

        # 分组差异
        group_order = {'S组': 3, 'A组': 2, 'B组': 1}
        if group_order.get(team_a.league_group, 0) > group_order.get(team_b.league_group, 0):
            factors.append(f"{team_a.name}处于更高分组({team_a.league_group})")
        elif group_order.get(team_b.league_group, 0) > group_order.get(team_a.league_group, 0):
            factors.append(f"{team_b.name}处于更高分组({team_b.league_group})")

        # 状态差异
        if team_a.recent_form == 'hot' and team_b.recent_form != 'hot':
            factors.append(f"{team_a.name}近期状态火热")
        elif team_b.recent_form == 'hot' and team_a.recent_form != 'hot':
            factors.append(f"{team_b.name}近期状态火热")

        # 实力差距
        strength_diff = abs(strength_a - strength_b)
        if strength_diff > 20:
            factors.append(f"两队实力差距较大（差{strength_diff:.1f}分）")
        elif strength_diff < 5:
            factors.append("两队实力接近，比赛充满悬念")

        # 胜率差异
        if team_a.recent_win_rate > team_b.recent_win_rate + 0.1:
            factors.append(f"{team_a.name}近期胜率明显更高")
        elif team_b.recent_win_rate > team_a.recent_win_rate + 0.1:
            factors.append(f"{team_b.name}近期胜率明显更高")

        return factors

def format_report(report: dict) -> str:
    """格式化输出报告"""
    lines = []
    lines.append("=" * 50)
    lines.append("KPL比分预测分析报告")
    lines.append("=" * 50)

    # 比赛信息
    info = report["比赛信息"]
    lines.append(f"\n比赛阶段: {info['阶段']}")
    lines.append(f"赛制: {info['赛制']}")
    lines.append(f"对阵: {info['对阵']}")

    # 战队分析
    lines.append("\n--- 战队分析 ---")
    for team_name, stats in report["战队分析"].items():
        lines.append(f"\n【{team_name}】")
        lines.append(f"  实力评分: {stats['实力评分']}/100")
        lines.append(f"  分组: {stats['分组']}")
        lines.append(f"  近期胜率: {stats['近期胜率']}")
        lines.append(f"  近期状态: {stats['近期状态']}")
        lines.append(f"  总战绩: {stats['总战绩']}")

    # 实力对比
    lines.append("\n--- 实力对比 ---")
    comparison = report["实力对比"]
    lines.append(f"评分差: {comparison['评分差']}")
    lines.append(f"优势方: {comparison['优势方']}")
    lines.append(f"预测胜率: {comparison['预测胜率']}")

    # 比分预测
    lines.append("\n--- 比分预测 ---")
    prediction = report["比分预测"]
    lines.append(f"预测结果: {prediction['预测结果']}")
    lines.append(f"置信度: {prediction['置信度']}")
    lines.append(f"预测依据: {prediction['预测依据']}")

    # 关键因素
    lines.append("\n--- 关键因素 ---")
    for i, factor in enumerate(report["关键因素"], 1):
        lines.append(f"{i}. {factor}")

    lines.append("\n" + "=" * 50)
    lines.append("注: 预测仅供参考，实际比赛结果受多种因素影响")
    lines.append("=" * 50)

    return "\n".join(lines)


if __name__ == "__main__":
    # 示例用法
    predictor = KPLMatchPredictor()

    # 添加示例战队数据（实际使用时从外部数据源获取）
    predictor.add_team(TeamStats(
        name="武汉eStarPro",
        league_group="S组",
        recent_win_rate=0.75,
        league_ranking=1,
        recent_form="hot",
        head_to_head={"重庆狼队": 0.6},
        total_matches=20,
        wins=15,
        losses=5
    ))

    predictor.add_team(TeamStats(
        name="重庆狼队",
        league_group="S组",
        recent_win_rate=0.65,
        league_ranking=2,
        recent_form="stable",
        head_to_head={"武汉eStarPro": 0.4},
        total_matches=20,
        wins=13,
        losses=7
    ))

    # 分析比赛
    report = predictor.analyze_match(
        team_a_name="武汉eStarPro",
        team_b_name="重庆狼队",
        match_stage=MatchStage.PLAYOFFS,
        format=TournamentFormat.BO5
    )

    print(format_report(report))
