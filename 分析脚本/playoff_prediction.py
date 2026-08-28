#!/usr/bin/env python3
"""
KPL季后赛逐场预测 - 首轮比分预测 + 待定场次对阵概率
"""
import sys
import random
import time
from pathlib import Path
from collections import defaultdict
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_loader import KPLDataLoader
from quantitative_analysis import elo_win_prob, get_match_outcomes

NUM_SIMS = 500_000

loader = KPLDataLoader()
loader.load('数据/KPL_2026夏季赛_常规赛第三轮.json')
elo = loader.compute_elo_ratings()


def w(a, b):
    return random.random() < elo_win_prob(elo[a], elo[b])


def predict_score(t1, t2):
    """预测单场比分分布（BO7: 4胜制）"""
    p1 = elo_win_prob(elo[t1], elo[t2])
    # BO7比分分布按实力差距动态分配
    gap = abs(p1 - 0.5)
    if gap > 0.15:
        dist = [0.25, 0.30, 0.25, 0.20]
    elif gap > 0.05:
        dist = [0.15, 0.25, 0.30, 0.30]
    else:
        dist = [0.08, 0.20, 0.32, 0.40]

    outcomes = []
    scores_fav = ['4:0', '4:1', '4:2', '4:3']
    scores_dog = ['0:4', '1:4', '2:4', '3:4']
    fav = t1 if p1 >= 0.5 else t2
    dog = t2 if p1 >= 0.5 else t1
    p_fav = max(p1, 1 - p1)
    for i in range(4):
        outcomes.append((f'{fav} {scores_fav[i]} {dog}', dist[i] * p_fav))
        outcomes.append((f'{dog} {scores_dog[i]} {fav}', dist[i] * (1 - p_fav)))

    best_label, best_prob = max(outcomes, key=lambda x: x[1])
    return fav, p_fav, best_label, best_prob, outcomes


def main():
    print("KPL季后赛逐场预测...")

    R = []
    R.append('# KPL 2026夏季赛 季后赛逐场预测')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 双败淘汰赛BO7（模拟中统一按BO7胜负判断，比分预测展示概率分布）  ')
    R.append(f'**方法**: ELO（继承第三轮）+ 蒙特卡洛{NUM_SIMS:,}次  ')
    R.append('')

    # ===== 第一轮比分预测 =====
    R.append('## 一、第一轮预测')
    R.append('')

    first_round = [
        ('8/27', '败者组第一轮', '上海EDG.M', '杭州LGD.NBW'),
        ('8/28', '败者组第一轮', '南通Hero久竞', '济南RW侠'),
        ('8/29', '胜者组第一轮', '重庆狼队', '长沙TES.A'),
        ('8/30', '胜者组第一轮', '广州TTG', '北京JDG'),
    ]

    for date_s, stage, t1, t2 in first_round:
        winner, p_fav, best_label, best_prob, outcomes = predict_score(t1, t2)
        R.append(f'### {date_s} {stage}: {t1} vs {t2}')
        R.append('')
        R.append(f'**预测胜者**: {winner}（{p_fav*100:.1f}%）')
        R.append(f'**最可能比分**: {best_label}（{best_prob*100:.1f}%）')
        R.append('')
        R.append('| 结果 | 概率 |')
        R.append('|------|------|')
        for label, prob in outcomes:
            if prob < 0.02:
                continue
            R.append(f'| {label} | {prob*100:.1f}% |')
        R.append('')

    # ===== 待定场次对阵概率 =====
    R.append('## 二、待定场次对阵概率')
    R.append('')
    R.append('> 后续场次的对阵由之前结果决定，以下列出最可能的对阵组合')
    R.append('')

    stats = {
        '8/31 败者组第二轮': ('北京WB', None),
        '9/1 败者组第二轮': ('成都AG超玩会', None),
        '9/2 败者组第三轮': (None, None),
        '9/3 败者组第三轮': (None, None),
        '9/4 胜者组决赛': (None, None),
        '9/5 败者组半决赛': (None, None),
        '9/6 败者组决赛': (None, None),
        '9/7 总决赛': (None, None),
    }
    stat_events = defaultdict(list)

    start = time.time()
    for _ in range(NUM_SIMS):
        s1, s2, s3, s4 = '重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'
        a1, a2, a3, a4 = '上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'
        s5, s6 = '北京WB', '成都AG超玩会'

        l1_w = a1 if w(a1, a4) else a4
        l2_w = a2 if w(a2, a3) else a3
        w1_w = s1 if w(s1, s4) else s4
        w1_l = s4 if w1_w == s1 else s1
        w2_w = s2 if w(s2, s3) else s3
        w2_l = s3 if w2_w == s2 else s2
        l3_w = s5 if w(s5, l1_w) else l1_w
        l4_w = s6 if w(s6, l2_w) else l2_w
        l5_w = w1_l if w(w1_l, l3_w) else l3_w
        l6_w = w2_l if w(w2_l, l4_w) else l4_w
        wf_w = w1_w if w(w1_w, w2_w) else w2_w
        wf_l = w2_w if wf_w == w1_w else w1_w
        lsf_w = l5_w if w(l5_w, l6_w) else l6_w
        lf_w = wf_l if w(wf_l, lsf_w) else lsf_w

        stat_events['8/31 败者组第二轮'].append((s5, l1_w))
        stat_events['9/1 败者组第二轮'].append((s6, l2_w))
        stat_events['9/2 败者组第三轮'].append((w1_l, l3_w))
        stat_events['9/3 败者组第三轮'].append((w2_l, l4_w))
        stat_events['9/4 胜者组决赛'].append((w1_w, w2_w))
        stat_events['9/5 败者组半决赛'].append((l5_w, l6_w))
        stat_events['9/6 败者组决赛'].append((wf_l, lsf_w))
        stat_events['9/7 总决赛'].append((wf_w, lf_w))
    elapsed = time.time() - start

    for event, combos in stat_events.items():
        d = defaultdict(int)
        for c in combos:
            d[c] += 1
        R.append(f'### {event}')
        R.append('')
        R.append('| 对阵 | 概率 |')
        R.append('|------|------|')
        top = sorted(d.items(), key=lambda x: -x[1])[:5]
        for (a, b), c in top:
            R.append(f'| {a} vs {b} | {c/NUM_SIMS*100:.1f}% |')
        R.append('')

    R.append(f'---')
    R.append(f'*模拟{NUM_SIMS:,}次，耗时{elapsed:.0f}秒。待定场次双方由前序结果决定。*')

    output = '\n'.join(R)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_KPL 2026夏季赛季后赛_逐场预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')


if __name__ == "__main__":
    main()
