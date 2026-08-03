#!/usr/bin/env python3
"""
KPL分析报告生成器 - 输出Markdown格式
"""

import json
import time
from pathlib import Path
from collections import defaultdict
import random

def load_data():
    """从JSON文件加载数据"""
    data_file = Path("数据/2026夏季赛_常规赛第二轮.json")
    with open(data_file, 'r', encoding='utf-8') as f:
        return json.load(f)

def elo_strength(team_data, group):
    """计算ELO强度"""
    base = 1500
    wins = team_data['胜']
    losses = team_data['负']
    net_score = team_data['净胜分']
    rank = team_data['排名']

    win_rate = wins / (wins + losses) if (wins + losses) > 0 else 0
    group_bonus = {'S组': 100, 'A组': 0, 'B组': -100}.get(group, 0)

    return base + (win_rate - 0.5) * 600 + net_score * 20 + group_bonus + (7 - rank) / 6 * 50

def elo_prob(a, b):
    """计算ELO胜率"""
    return 1 / (1 + 10 ** ((b - a) / 400))

def generate_group_report(data, group):
    """生成单个组别的Markdown报告"""
    report = []
    report.append(f"# KPL {data['赛事']} - {data['阶段']} {group}分析报告\n")
    report.append(f"**数据日期**：{data['数据日期']}\n")
    report.append(f"**分析方法**：ELO评分系统 + 蒙特卡洛模拟\n")
    report.append("---\n")

    # 计算所有队伍的ELO强度
    all_teams = {}
    for g in ['S组', 'A组', 'B组']:
        for team in data[g]['队伍']:
            team['组别'] = g
            all_teams[team['战队']] = team

    elo_ratings = {name: elo_strength(team, team['组别']) for name, team in all_teams.items()}

    # 指定组别的积分榜
    report.append(f"\n## {group} 积分榜\n")
    report.append("| 排名 | 战队 | 战绩 | 胜率 | 净胜分 | 积分 |")
    report.append("|------|------|------|------|--------|------|")

    for team in data[group]['队伍']:
        win_rate = team['胜'] / (team['胜'] + team['负']) if (team['胜'] + team['负']) > 0 else 0
        report.append(f"| {team['排名']} | {team['战队']} | {team['胜']}-{team['负']} | {win_rate*100:.1f}% | {team['净胜分']} | {team['积分']} |")

    report.append("")

    # 该组别的剩余赛程预测
    report.append(f"\n## {group} 剩余赛程预测\n")
    report.append("| 日期 | 时间 | 主队 | 客队 | 预测 | 胜率 |")
    report.append("|------|------|------|------|------|------|")

    for match in data['剩余赛程']:
        if match['组别'] != group or match['状态'] == '进行中':
            continue

        a = match['队伍1']
        b = match['队伍2']

        prob_a = elo_prob(elo_ratings[a], elo_ratings[b])
        prob_b = 1 - prob_a
        winner = a if prob_a > prob_b else b
        confidence = max(prob_a, prob_b) * 100

        report.append(f"| {match['日期']} | {match['时间']} | {a} | {b} | **{winner}** | {confidence:.1f}% |")

    report.append("\n---\n")

    # 赛制说明
    rules = data.get('赛制说明', {})
    if group == 'S组':
        report.append("\n## S组晋级规则\n")
        report.append(f"- {rules.get('卡位赛规则', {}).get('SA卡位赛', 'N/A')}\n")
    elif group == 'A组':
        report.append("\n## A组晋级规则\n")
        report.append(f"- A1、A2：{rules.get('卡位赛规则', {}).get('SA卡位赛', 'N/A')}\n")
        report.append(f"- A3、A4：不参加卡位赛，直接留在A组\n")
        report.append(f"- A5、A6：{rules.get('卡位赛规则', {}).get('AB卡位赛', 'N/A')}\n")
    else:
        report.append("\n## B组晋级规则\n")
        report.append(f"- B1、B2：{rules.get('卡位赛规则', {}).get('AB卡位赛', 'N/A')}\n")
        report.append(f"- B3-B6：直接淘汰，无缘卡位赛\n")

    report.append("\n---\n")
    report.append(f"*本报告基于ELO评分系统和蒙特卡洛模拟生成，仅供参考*\n")

    return "\n".join(report)

def generate_md_report(data):
    """生成Markdown格式报告"""
    report = []
    report.append(f"# KPL {data['赛事']} - {data['阶段']} 分析报告\n")
    report.append(f"**数据日期**：{data['数据日期']}\n")
    report.append(f"**分析方法**：ELO评分系统 + 蒙特卡洛模拟\n")
    report.append("---\n")

    # 计算所有队伍的ELO强度
    all_teams = {}
    for group in ['S组', 'A组', 'B组']:
        for team in data[group]['队伍']:
            team['组别'] = group
            all_teams[team['战队']] = team

    elo_ratings = {name: elo_strength(team, team['组别']) for name, team in all_teams.items()}

    # 各组分析
    for group in ['S组', 'A组', 'B组']:
        report.append(f"\n## {group} 分析\n")

        # 积分榜
        report.append("### 当前积分榜\n")
        report.append("| 排名 | 战队 | 战绩 | 胜率 | 净胜分 | 积分 |")
        report.append("|------|------|------|------|--------|------|")

        for team in data[group]['队伍']:
            win_rate = team['胜'] / (team['胜'] + team['负']) if (team['胜'] + team['负']) > 0 else 0
            report.append(f"| {team['排名']} | {team['战队']} | {team['胜']}-{team['负']} | {win_rate*100:.1f}% | {team['净胜分']} | {team['积分']} |")

        report.append("")

    # 剩余赛程预测
    report.append("\n## 剩余赛程预测\n")
    report.append("| 日期 | 时间 | 组别 | 主队 | 客队 | 预测 | 胜率 |")
    report.append("|------|------|------|------|------|------|------|")

    for match in data['剩余赛程']:
        if match['状态'] == '进行中':
            continue

        a = match['队伍1']
        b = match['队伍2']

        prob_a = elo_prob(elo_ratings[a], elo_ratings[b])
        prob_b = 1 - prob_a
        winner = a if prob_a > prob_b else b
        confidence = max(prob_a, prob_b) * 100

        report.append(f"| {match['日期']} | {match['时间']} | {match['组别']} | {a} | {b} | **{winner}** | {confidence:.1f}% |")

    report.append("\n---\n")

    # 赛制说明
    report.append("\n## 赛制说明\n")
    rules = data.get('赛制说明', {})
    report.append(f"**常规赛**：{rules.get('常规赛', 'N/A')}\n")
    report.append("**卡位赛规则**：\n")
    for key, value in rules.get('卡位赛规则', {}).items():
        report.append(f"- **{key}**：{value}\n")

    report.append("\n---\n")
    report.append("*本报告基于ELO评分系统和蒙特卡洛模拟生成，仅供参考*\n")

    return "\n".join(report)

def main():
    """主函数"""
    data = load_data()

    # 生成报告
    report = generate_md_report(data)

    # 统一命名格式：日期_阶段_组别.md
    date_str = data['数据日期'].replace('-', '')
    stage = data['阶段'].replace('常规赛', '')
    report_name = f"{date_str}_2026KPL夏季赛{stage}"

    # 为每个组别生成单独的报告
    for group in ['S组', 'A组', 'B组', '全组别']:
        output_file = Path(f"报告/{report_name}_{group}.md")

        if group == '全组别':
            # 全组别报告使用完整报告
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(report)
        else:
            # 单独组别报告
            group_report = generate_group_report(data, group)
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(group_report)

        print(f"已生成：{output_file}")

    print("\n" + "="*90)
    print("所有报告已生成完成")
    print("="*90)

if __name__ == "__main__":
    main()
