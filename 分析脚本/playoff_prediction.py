#!/usr/bin/env python3
"""
KPL季后赛逐场预测 - 从JSON动态读取赛程
确定对阵 → BO7比分预测；待定对阵 → 双方概率
"""
import sys
import random
import time
from pathlib import Path
from collections import defaultdict, deque
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
from elo_engine import series_win_prob
from playoff_report import load_context
from predictor import predict_series
from tournament import extract_playoff_seeds

NUM_SIMS = 1_000_000


def _make_win_fn(elo):
    def w(a, b):
        return random.random() < series_win_prob(elo.get(a, 1500), elo.get(b, 1500), best_of=7)
    return w


def predict_score(t1, t2, elo):
    """BO7比分预测（4胜制）——统一走 predictor 第一层"""
    pred = predict_series(elo.get(t1, 1500), elo.get(t2, 1500), 7)
    outcomes = []
    for o in pred["outcomes"]:
        a, b = o["score"]
        label = f'{t1} {a}:{b} {t2}' if o["winner"] == "a" else f'{t2} {b}:{a} {t1}'
        outcomes.append((label, o["prob"]))
    winner = t1 if pred["p_a"] >= 0.5 else t2
    p_fav = max(pred["p_a"], pred["p_b"])
    best_label, best_prob = max(outcomes, key=lambda x: x[1])
    return winner, p_fav, best_label, best_prob, outcomes


def main(filepath=None):
    elo, playoff_data, _ = load_context(filepath)
    event_name = playoff_data.get("赛事", "KPL")
    stage_name = playoff_data.get("阶段", "季后赛")
    wb_seeds, lb_r1_seeds, lb_r2_seeds = extract_playoff_seeds(playoff_data)
    w = _make_win_fn(elo)

    remaining = sorted(playoff_data.get("剩余赛程", []),
                       key=lambda m: (m.get("日期", ""), m.get("时间", "")))
    history = sorted(playoff_data.get("历史比赛结果", []), key=lambda m: m.get("日期", ""))

    # 已完成比赛的真实胜者（按日期顺序保存，支持重复交手依次消费）
    real_items = []
    for m in history:
        s1, s2 = m["比分"].split(":")
        winner = m["队伍1"] if int(s1) > int(s2) else m["队伍2"]
        real_items.append((m["队伍1"], m["队伍2"], winner))

    confirmed = [m for m in remaining if m.get("队伍1") and m.get("队伍2")]
    pending = [m for m in remaining if not m.get("队伍1") or not m.get("队伍2")]

    print(f"{event_name} {stage_name}逐场预测: 确定{len(confirmed)}场, 待定{len(pending)}场")

    R = []
    R.append(f'# {event_name} {stage_name}逐场预测')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 双败淘汰赛BO7  ')
    R.append(f'**方法**: ELO（含常规赛与季后赛已赛结果）+ 蒙特卡洛{NUM_SIMS:,}次  ')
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
            winner, p_fav, best_label, best_prob, outcomes = predict_score(t1, t2, elo)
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
    s1, s2, s3, s4 = wb_seeds
    a1, a2, a3, a4 = lb_r1_seeds
    s5, s6 = lb_r2_seeds
    for _ in range(NUM_SIMS):
        queues = defaultdict(deque)
        for x, y, win in real_items:
            queues[frozenset((x, y))].append(win)

        def rw(x, y):
            q = queues.get(frozenset((x, y)))
            if q:
                return q.popleft()
            return x if w(x, y) else y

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

        stat_events['败者组第二轮（S6半区）'].append((s6, l2_w))
        stat_events['败者组第三轮（上半区）'].append((w1_l, l3_w))
        stat_events['败者组第三轮（下半区）'].append((w2_l, l4_w))
        stat_events['胜者组决赛'].append((w1_w, w2_w))
        stat_events['败者组半决赛'].append((l5_w, l6_w))
        stat_events['败者组决赛'].append((wf_l, lsf_w))
        stat_events['总决赛'].append((wf_w, lf_w))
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
            winner, p_fav, best_label, best_prob, _ = predict_score(a, b, elo)
            R.append(f'| {a} vs {b} | {p_match:.1f}% | {winner}（{p_fav*100:.0f}%） | {best_label}（{best_prob*100:.0f}%） |')
        R.append('')

    R.append('---')
    if pending:
        R.append(f'*模拟{NUM_SIMS:,}次，耗时{elapsed:.0f}秒。已完成比赛用真实结果。*')
    else:
        R.append(f'*ELO比分模型：实力差距大→4:0/4:1概率高，势均力敌→4:3概率高*')

    output = '\n'.join(R)
    Path('报告').mkdir(exist_ok=True)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_{event_name}{stage_name}_逐场预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')


if __name__ == "__main__":
    main(*sys.argv[1:])
