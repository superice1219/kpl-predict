#!/usr/bin/env python3
"""
KPL季后赛预测报告生成器 - 双败淘汰赛
"""
import sys
import time
import random
from pathlib import Path
from collections import defaultdict
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_loader import KPLDataLoader
from quantitative_analysis import elo_win_prob

NUM_SIMS = 1_000_000

loader = KPLDataLoader()
loader.load('数据/KPL_2026夏季赛_常规赛第三轮.json')
elo = loader.compute_elo_ratings()


def sample_winner(a, b):
    p = elo_win_prob(elo[a], elo[b])
    return random.random() < p


def simulate():
    """双败淘汰完整模拟"""
    s1, s2, s3, s4 = '重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'
    a1, a2, a3, a4 = '上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'
    s5, s6 = '北京WB', '成都AG超玩会'

    # 败者组第一轮
    l1_w = a1 if sample_winner(a1, a4) else a4
    l2_w = a2 if sample_winner(a2, a3) else a3
    # 胜者组第一轮
    w1_w = s1 if sample_winner(s1, s4) else s4
    w1_l = s4 if w1_w == s1 else s1
    w2_w = s2 if sample_winner(s2, s3) else s3
    w2_l = s3 if w2_w == s2 else s2
    # 败者组第二轮（S5/S6加入）
    l3_w = s5 if sample_winner(s5, l1_w) else l1_w
    l4_w = s6 if sample_winner(s6, l2_w) else l2_w
    # 败者组第三轮（胜者组第一轮败者加入）
    l5_w = w1_l if sample_winner(w1_l, l3_w) else l3_w
    l6_w = w2_l if sample_winner(w2_l, l4_w) else l4_w
    # 胜者组决赛
    wf_w = w1_w if sample_winner(w1_w, w2_w) else w2_w
    wf_l = w2_w if wf_w == w1_w else w1_w
    # 败者组半决赛（#10 9/5）
    lsf_w = l5_w if sample_winner(l5_w, l6_w) else l6_w
    # 败者组决赛（#11 9/6，胜者组决赛败者加入）
    lf_w = wf_l if sample_winner(wf_l, lsf_w) else lsf_w
    # 总决赛（#9胜者 vs #11胜者）
    champ = wf_w if sample_winner(wf_w, lf_w) else lf_w
    return {
        'champ': champ, 'wb_final_w': wf_w, 'lb_final_w': lf_w,
        'wb_r1': {w1_w, w2_w},                    # 胜者组第一轮胜者
        'lb_round3': {l5_w, l6_w},               # 败者组第三轮胜者(前8)
        'lb_round2': {s5, s6, l1_w, l2_w},       # 败者组第二轮
        'lb_round1': {a1, a2, a3, a4},           # 败者组第一轮
    }


def main():
    print("KPL季后赛预测 - 双败淘汰赛BO7")
    print(f"蒙特卡洛{NUM_SIMS:,}次...")

    champion = defaultdict(int)
    finalist = defaultdict(int)
    wb_r1 = defaultdict(int)
    lb_round3 = defaultdict(int)
    lb_round2 = defaultdict(int)

    start = time.time()
    for _ in range(NUM_SIMS):
        r = simulate()
        champion[r['champ']] += 1
        finalist[r['wb_final_w']] += 1
        finalist[r['lb_final_w']] += 1
        for t in r['wb_r1']:
            wb_r1[t] += 1
        for t in r['lb_round3']:
            lb_round3[t] += 1
        for t in r['lb_round2']:
            lb_round2[t] += 1
    elapsed = time.time() - start

    R = []
    R.append('# KPL 2026夏季赛 季后赛预测分析')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 双败淘汰赛BO7  ')
    R.append(f'**方法**: ELO（继承第三轮）+ 蒙特卡洛{NUM_SIMS:,}次  ')
    R.append('')
    R.append('**对阵结构**:')
    R.append('- 胜者组: S1/S4、S2/S3 第一轮，胜者进胜者组决赛，败者掉败者组第三轮')
    R.append('- 胜者组决赛(9/4): 胜者直进总决赛，败者掉败者组决赛')
    R.append('- 败者组: A1-A4 第一轮，S5/S6 第二轮加入，败者组第三轮→半决赛→决赛')
    R.append('- 败者组决赛(9/6): 胜者进总决赛 vs 胜者组决赛胜者')
    R.append('')
    R.append('## 一、ELO评分（继承第三轮）')
    R.append('')
    R.append('| 队伍 | ELO |')
    R.append('|------|-----|')
    for team, e in sorted(elo.items(), key=lambda x: -x[1]):
        R.append(f'| {team} | {e:.0f} |')
    R.append('')

    R.append('## 二、夺冠概率')
    R.append('')
    R.append('| 队伍 | 夺冠概率 |')
    R.append('|------|---------|')
    for team, cnt in sorted(champion.items(), key=lambda x: -x[1]):
        p = cnt / NUM_SIMS * 100
        R.append(f'| **{team}** | **{p:.1f}%** |' if p > 10 else f'| {team} | {p:.1f}% |')
    R.append('')

    R.append('## 三、进入总决赛概率')
    R.append('')
    R.append('| 队伍 | 进决赛概率 |')
    R.append('|------|----------|')
    for team, cnt in sorted(finalist.items(), key=lambda x: -x[1]):
        p = cnt / NUM_SIMS * 100
        R.append(f'| {team} | {p:.1f}% |')
    R.append('')

    R.append('## 四、胜者组第一轮胜者概率（进入胜者组决赛）')
    R.append('')
    R.append('| 队伍 | 概率 |')
    R.append('|------|------|')
    for team, cnt in sorted(wb_r1.items(), key=lambda x: -x[1]):
        R.append(f'| {team} | {cnt/NUM_SIMS*100:.1f}% |')
    R.append('')

    R.append('## 五、败者组第三轮概率（保底前8）')
    R.append('')
    R.append('| 队伍 | 概率 |')
    R.append('|------|------|')
    for team, cnt in sorted(lb_round3.items(), key=lambda x: -x[1]):
        R.append(f'| {team} | {cnt/NUM_SIMS*100:.1f}% |')
    R.append('')

    R.append('## 六、关键结论')
    R.append('')
    R.append('### 夺冠热门')
    for team, cnt in sorted(champion.items(), key=lambda x: -x[1]):
        p = cnt / NUM_SIMS * 100
        if p > 10:
            R.append(f'- **{team}**: 夺冠 {p:.1f}%')
    R.append('')
    R.append('### 黑马')
    for team, cnt in sorted(champion.items(), key=lambda x: -x[1]):
        p = cnt / NUM_SIMS * 100
        if 1 <= p <= 10:
            R.append(f'- {team}: 夺冠 {p:.1f}%')
    R.append('')
    R.append('---')
    R.append(f'*双败淘汰制模拟，总决赛BO7。蒙特卡洛{NUM_SIMS:,}次，耗时{elapsed:.0f}秒*')

    output = '\n'.join(R)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_KPL 2026夏季赛季后赛_预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')

    print('\n夺冠概率:')
    for team, cnt in sorted(champion.items(), key=lambda x: -x[1]):
        print(f'  {team}: {cnt/NUM_SIMS*100:.2f}%')


if __name__ == "__main__":
    main()
