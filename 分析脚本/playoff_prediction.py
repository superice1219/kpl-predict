#!/usr/bin/env python3
"""
KPL季后赛逐场预测 - 从JSON动态读取赛程
确定对阵 → BO7比分预测；待定对阵 → 双方概率
"""
import sys
import json
import random
import time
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

NUM_SIMS = 1_000_000

# 加载ELO（继承常规赛）
loader = KPLDataLoader()
regular_files = sorted(DATA_DIR.glob("*常规赛第三轮*.json"))
if regular_files:
    loader.load(regular_files[0])
elo = loader.compute_elo_ratings()

# 加载季后赛JSON
playoff_file = sorted(DATA_DIR.glob("*季后赛*.json"))
with open(playoff_file[0], 'r', encoding='utf-8') as f:
    playoff_data = json.load(f)


def w(a, b):
    return random.random() < elo_win_prob(elo.get(a, 1500), elo.get(b, 1500))


def predict_score(t1, t2):
    """BO7比分预测（4胜制）"""
    p1 = elo_win_prob(elo[t1], elo[t2])
    gap = abs(p1 - 0.5)
    if gap > 0.15:
        dist = [0.25, 0.30, 0.25, 0.20]
    elif gap > 0.05:
        dist = [0.15, 0.25, 0.30, 0.30]
    else:
        dist = [0.08, 0.20, 0.32, 0.40]

    scores = ['4:0', '4:1', '4:2', '4:3']
    outcomes = []
    if p1 >= 0.5:
        # t1是优势方: t1赢用scores[i]，t2赢时t1得分的局数=3-i（镜像）
        for i in range(4):
            outcomes.append((f'{t1} {scores[i]} {t2}', dist[i] * p1))
            outcomes.append((f'{t2} {scores[i]} {t1}', dist[i] * (1 - p1)))
    else:
        # t2是优势方
        for i in range(4):
            outcomes.append((f'{t2} {scores[i]} {t1}', dist[i] * (1 - p1)))
            outcomes.append((f'{t1} {scores[i]} {t2}', dist[i] * p1))

    best_label, best_prob = max(outcomes, key=lambda x: x[1])
    winner = t1 if p1 >= 0.5 else t2
    return winner, max(p1, 1 - p1), best_label, best_prob, outcomes


def main():
    remaining = sorted(playoff_data.get("剩余赛程", []),
                       key=lambda m: (m.get("日期", ""), m.get("时间", "")))
    history = playoff_data.get("历史比赛结果", [])

    # 已完成比赛的真实胜者（用于模拟条件）
    real = {}
    for m in history:
        s1, s2 = m["比分"].split(":")
        winner = m["队伍1"] if int(s1) > int(s2) else m["队伍2"]
        real[(m["队伍1"], m["队伍2"])] = winner

    confirmed = [m for m in remaining if m.get("队伍1") and m.get("队伍2")]
    pending = [m for m in remaining if not m.get("队伍1") or not m.get("队伍2")]

    print(f"KPL季后赛逐场预测: 确定{len(confirmed)}场, 待定{len(pending)}场")

    R = []
    R.append('# KPL 2026夏季赛 季后赛逐场预测')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 双败淘汰赛BO7  ')
    R.append(f'**方法**: ELO（继承常规赛第三轮）+ 蒙特卡洛{NUM_SIMS:,}次  ')
    R.append('')

    if history:
        R.append('## 已完成比赛')
        R.append('')
        R.append('| 日期 | 对阵 | 比分 |')
        R.append('|------|------|------|')
        for m in history:
            R.append(f'| {m["日期"]} | {m["队伍1"]} vs {m["队伍2"]} | {m["比分"]} |')
        R.append('')

    # ===== 确定对阵：BO7比分预测 =====
    if confirmed:
        R.append('## 一、确定对阵的比分预测')
        R.append('')
        for m in confirmed:
            t1, t2 = m["队伍1"], m["队伍2"]
            date_s = m.get("日期", "")
            stage = m.get("阶段", m.get("组别", ""))
            time_s = m.get("时间", "")
            winner, p_fav, best_label, best_prob, outcomes = predict_score(t1, t2)
            R.append(f'### {date_s} {time_s} {stage}: {t1} vs {t2}')
            R.append('')
            R.append(f'**预测胜者**: {winner}（{p_fav*100:.1f}%）')
            R.append(f'**最可能比分**: {best_label}（{best_prob*100:.1f}%）')
            R.append('')
            R.append('| 结果 | 概率 |')
            R.append('|------|------|')
            for label, prob in sorted(outcomes, key=lambda x: -x[1]):
                if prob < 0.02:
                    continue
                R.append(f'| {label} | {prob*100:.1f}% |')
            R.append('')

    # ===== 待定对阵：双方概率（蒙特卡洛） =====
    R.append('## 二、待定场次对阵概率')
    R.append('')
    R.append('> 对阵由前序结果决定，列出最可能组合及对应比分预测')
    R.append('')
    stat_events = defaultdict(list)

    start = time.time()
    for _ in range(NUM_SIMS):
        s1, s2, s3, s4 = '重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'
        a1, a2, a3, a4 = '上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'
        s5, s6 = '北京WB', '成都AG超玩会'

        def rw(x, y):
            key = (x, y) if (x, y) in real else (y, x)
            return real.get(key) or (x if w(x, y) else y)

        l1_w = rw(a1, a4)
        l2_w = rw(a2, a3)
        w1_w = rw(s1, s4)
        w1_l = s4 if w1_w == s1 else s1
        w2_w = rw(s2, s3)
        w2_l = s3 if w2_w == s2 else s2
        l3_w = rw(s5, l1_w)
        l4_w = rw(s6, l2_w)
        l5_w = rw(w1_l, l3_w)
        l6_w = rw(w2_l, l4_w)
        wf_w = rw(w1_w, w2_w)
        wf_l = w2_w if wf_w == w1_w else w1_w
        lsf_w = rw(l5_w, l6_w)
        lf_w = rw(wf_l, lsf_w)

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
            # 对阵去重（A vs B = B vs A）
            key = tuple(sorted(c))
            d[key] += 1
        R.append(f'### {event}')
        R.append('')
        R.append('| 对阵 | 概率 | 预测胜者 | 最可能比分 |')
        R.append('|------|------|---------|----------|')
        top = sorted(d.items(), key=lambda x: -x[1])[:4]
        for (a, b), c in top:
            p_match = c / NUM_SIMS * 100
            winner, p_fav, best_label, best_prob, _ = predict_score(a, b)
            R.append(f'| {a} vs {b} | {p_match:.1f}% | {winner}（{p_fav*100:.0f}%） | {best_label}（{best_prob*100:.0f}%） |')
        R.append('')

    R.append('---')
    if pending:
        R.append(f'*模拟{NUM_SIMS:,}次，耗时{elapsed:.0f}秒。已完成比赛用真实结果。*')
    else:
        R.append(f'*ELO比分模型：实力差距大→4:0/4:1概率高，势均力敌→4:3概率高*')

    output = '\n'.join(R)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_KPL 2026夏季赛季后赛_逐场预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')


if __name__ == "__main__":
    main()
