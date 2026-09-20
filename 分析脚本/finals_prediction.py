#!/usr/bin/env python3
"""
KPL年度总决赛（擂台赛）逐场比分预测
"""
import sys
import json
from pathlib import Path
from collections import defaultdict
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
sys.path.insert(0, str(SCRIPT_DIR))
from data_loader import KPLDataLoader
from quantitative_analysis import elo_win_prob


def build_elo():
    """ELO链: 常规赛第三轮 → 季后赛 → 擂台赛"""
    l1 = KPLDataLoader()
    l1.load(DATA_DIR / "KPL_2026夏季赛_常规赛第三轮.json")
    elo = l1.compute_elo_ratings()

    l2 = KPLDataLoader()
    l2.load(DATA_DIR / "KPL_2026夏季赛_季后赛.json")
    elo = l2.compute_elo_ratings(initial_elo=elo)

    l3 = KPLDataLoader()
    l3.load(DATA_DIR / "KPL_2026年度总决赛_擂台赛.json")
    elo = l3.compute_elo_ratings(initial_elo=elo)
    return elo


elo = build_elo()


def predict_bo5(t1, t2):
    """BO5比分预测（3胜制）"""
    p1 = elo_win_prob(elo.get(t1, 1500), elo.get(t2, 1500))
    gap = abs(p1 - 0.5)
    if gap > 0.15:
        dist = [0.38, 0.40, 0.22]
    elif gap > 0.05:
        dist = [0.28, 0.40, 0.32]
    else:
        dist = [0.22, 0.37, 0.41]

    scores = ['3:0', '3:1', '3:2']
    outcomes = []
    if p1 >= 0.5:
        for i in range(3):
            outcomes.append((f'{t1} {scores[i]} {t2}', dist[i] * p1))
            outcomes.append((f'{t2} {scores[i]} {t1}', dist[i] * (1 - p1)))
    else:
        for i in range(3):
            outcomes.append((f'{t2} {scores[i]} {t1}', dist[i] * (1 - p1)))
            outcomes.append((f'{t1} {scores[i]} {t2}', dist[i] * p1))
    best_label, best_prob = max(outcomes, key=lambda x: x[1])
    return p1, max(p1, 1 - p1), best_label, best_prob, outcomes


def main():
    with open(DATA_DIR / "KPL_2026年度总决赛_擂台赛.json", 'r', encoding='utf-8') as f:
        data = json.load(f)

    R = []
    R.append('# KPL 2026年度总决赛 擂台赛 - 逐场比分预测')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 组外单循环BO5，大师组/精英组独立排名  ')
    R.append(f'**方法**: ELO（常规赛→季后赛→擂台赛继承）  ')
    R.append('')

    # ELO评分表
    R.append('## 一、ELO评分')
    R.append('')
    R.append('| 队伍 | 组别 | ELO |')
    R.append('|------|------|-----|')
    masters = set(data['大师组']['队伍'])
    for t, e in sorted(elo.items(), key=lambda x: -x[1]):
        g = '大师组' if t in masters else '精英组'
        R.append(f'| {t} | {g} | {e:.0f} |')
    R.append('')

    # 逐场预测（按日期分组）
    R.append('## 二、逐场比分预测')
    R.append('')

    # 按日期分组
    by_date = defaultdict(list)
    for m in data['剩余赛程']:
        by_date[m['日期']].append(m)

    for d in sorted(by_date.keys()):
        R.append(f'### {d}')
        R.append('')
        R.append('| 对阵 | 预测胜者 | 胜率 | 最可能比分 |')
        R.append('|------|---------|------|----------|')
        for m in by_date[d]:
            t1, t2 = m['队伍1'], m['队伍2']
            p1, p_fav, best_label, best_prob, _ = predict_bo5(t1, t2)
            winner = t1 if p1 >= 0.5 else t2
            R.append(f'| {t1} vs {t2} | {winner} | {p_fav*100:.0f}% | {best_label}（{best_prob*100:.0f}%） |')
        R.append('')

    # 重点场次详解
    R.append('## 三、焦点场次详解')
    R.append('')
    # 找实力最接近和最悬殊的
    matchups = []
    for m in data['剩余赛程']:
        t1, t2 = m['队伍1'], m['队伍2']
        p1 = elo_win_prob(elo.get(t1, 1500), elo.get(t2, 1500))
        matchups.append((abs(p1 - 0.5), m, p1))
    matchups.sort()

    # 最势均力敌的3场
    R.append('### 最势均力敌')
    for _, m, p1 in matchups[:3]:
        t1, t2 = m['队伍1'], m['队伍2']
        _, _, best_label, best_prob, outcomes = predict_bo5(t1, t2)
        R.append(f'**{m["日期"]} {t1} vs {t2}**（{max(p1,1-p1)*100:.0f}% / {min(p1,1-p1)*100:.0f}%）')
        R.append('')
        R.append('| 结果 | 概率 |')
        R.append('|------|------|')
        for label, prob in sorted(outcomes, key=lambda x: -x[1]):
            if prob > 0.03:
                R.append(f'| {label} | {prob*100:.1f}% |')
        R.append('')

    # 最悬殊的2场
    R.append('### 实力悬殊')
    for _, m, p1 in matchups[-2:]:
        t1, t2 = m['队伍1'], m['队伍2']
        _, _, best_label, best_prob, outcomes = predict_bo5(t1, t2)
        R.append(f'**{m["日期"]} {t1} vs {t2}**（{max(p1,1-p1)*100:.0f}% / {min(p1,1-p1)*100:.0f}%）')
        R.append('')
        R.append('| 结果 | 概率 |')
        R.append('|------|------|')
        for label, prob in sorted(outcomes, key=lambda x: -x[1]):
            if prob > 0.03:
                R.append(f'| {label} | {prob*100:.1f}% |')
        R.append('')

    R.append('---')
    R.append('*BO5比分模型：实力差距大→3:0概率高，势均力敌→3:2概率高*')

    output = '\n'.join(R)
    out_file = Path(PROJECT_DIR) / '报告' / f'{date.today().strftime("%Y%m%d")}_KPL 2026年度总决赛擂台赛_逐场预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')


if __name__ == "__main__":
    main()
