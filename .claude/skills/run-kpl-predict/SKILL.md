---
name: /run-kpl-predict
description: KPL赛事比分预测分析 - 通过战队积分、历史对战、赛制信息预测比赛比分和胜负
---

# KPL比分预测分析Skill

**用途**：分析KPL战队实力对比，预测比赛比分结果（BO5或BO7）

## 分析流程

### 步骤1：确认比赛信息
在开始分析前，必须确认：
- **比赛阶段**：常规赛 / 季后赛 / 挑战者杯 / 年度总决赛
- **赛制**：BO5（五局三胜）还是 BO7（七局四胜）
- **参赛战队**：明确两支队伍

如果用户未明确说明，使用以下工具询问：

```bash
python << 'EOF'
import sys

# 分析流程脚本 - 用于标准化查询格式
def analyze_match_info():
    """确保获取必要的比赛信息"""
    required = {
        "比赛阶段": None,
        "赛制": None,
        "战队A": None,
        "战队B": None
    }

    print("请提供以下信息：")
    print("1. 比赛阶段（常规赛/季后赛/挑战者杯/年度总决赛）")
    print("2. 赛制（BO5/BO7）")
    print("3. 参赛战队（如：武汉eStarPro vs 重庆狼队）")
    return required

if __name__ == "__main__":
    info = analyze_match_info()
EOF
```

### 步骤2：数据收集

收集以下关键数据：

**积分数据**：
- 各队在当前赛季的积分（S/A/B组）
- 胜率、近5场战绩

**历史对战**：
- 近3-5次交手记录
- 主客场优势（如适用）

**队伍状态**：
- 近期表现（连胜/连败）
- 核心选手状态
- 团队配合默契度

### 步骤3：分析计算

**实力评分**（0-100分）：

```python
def calculate_team_strength(team_stats):
    """
    计算战队综合实力评分

    参数：
        team_stats: dict 包含以下数据
            - recent_win_rate: float (0-1)
            - league_ranking: int
            - head_to_head: dict {opponent: win_rate}
            - form: str ('hot'/'cold'/'stable')

    返回：
        strength_score: float (0-100)
    """
    base_score = team_stats['recent_win_rate'] * 40  # 40%权重
    ranking_bonus = max(0, (10 - team_stats['league_ranking'])) * 3  # 30%权重
    h2h_bonus = calculate_h2h_bonus(team_stats['head_to_head']) * 20  # 20%权重
    form_multiplier = get_form_multiplier(team_stats['form']) * 10  # 10%权重

    return min(100, base_score + ranking_bonus + h2h_bonus * form_multiplier)
```

**悬殊分析**：
- 两队实力评分差 > 20：明显悬殊
- 10-20：略有优势
- < 10：势均力敌

### 步骤4：比分预测

基于实力对比和赛制：

**BO5预测模型**：
```python
def predict_bo5_score(team_a_strength, team_b_strength):
    """
    预测BO5比分

    基于ELO评分系统的胜率计算
    """
    strength_diff = team_a_strength - team_b_strength
    expected_win_rate = 1 / (1 + 10 ** (-strength_diff / 40))

    # 预测比分
    if expected_win_rate > 0.7:
        return "3-0", 0.85
    elif expected_win_rate > 0.6:
        return "3-1", 0.65
    elif expected_win_rate > 0.5:
        return "3-2", 0.55
    else:
        return "2-3", 0.45
```

**BO7预测模型**：
```python
def predict_bo7_score(team_a_strength, team_b_strength):
    """
    预测BO7比分
    """
    strength_diff = team_a_strength - team_b_strength
    expected_win_rate = 1 / (1 + 10 ** (-strength_diff / 40))

    if expected_win_rate > 0.7:
        return "4-0", 0.80
    elif expected_win_rate > 0.6:
        return "4-1", 0.60
    elif expected_win_rate > 0.5:
        return "4-2", 0.50
    else:
        return "3-4", 0.40
```

### 步骤5：输出结果

格式化输出包含：

```
====================================
KPL比分预测分析报告
====================================
比赛阶段: [阶段]
赛制: [BO5/BO7]

战队A: [名称]
- 实力评分: [分数]/100
- 近期战绩: [描述]

战队B: [名称]
- 实力评分: [分数]/100
- 近期战绩: [描述]

实力对比: [分析]

预测比分: [X-X]
置信度: [百分比]

关键因素:
1. [因素1]
2. [因素2]
3. [因素3]
====================================
```

## 注意事项

1. **必须明确赛制** - BO5和BO7的预测逻辑不同
2. **动态更新** - 置信度应随数据完整性调整
3. **不确定性声明** - 始终说明预测的局限性
4. **数据时效** - 强调使用最新数据的重要性

## 使用示例

```bash
# 用户询问：武汉eStarPro vs 重庆狼队 比赛预测
# Claude应先询问：
# 1. 什么比赛？（季后赛？常规赛？）
# 2. 赛制是什么？（BO5/BO7）
# 3. 然后使用上述流程进行分析
```
