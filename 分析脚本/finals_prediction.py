#!/usr/bin/env python3
"""
KPL年度总决赛（擂台赛）逐场比分预测
"""
import sys
import json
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
from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes
from predictor import pick_outcome, predict_series, series_outcomes
from tournament import rank_arena, single_elim_advancement
from quantitative_analysis import elo_win_prob


def build_elo():
    """ELO链: 第二轮 → 第三轮 → 季后赛 → 擂台赛（合并字典，队伍不因中间缺席丢失）"""
    state = (None, None)  # (ELO字典, 爆冷连击状态)

    def run_stage(filename, state):
        prev_elo, prev_streaks = state
        loader = KPLDataLoader()
        loader.load(DATA_DIR / filename)
        stage_elo = loader.compute_elo_ratings(initial_elo=prev_elo,
                                               initial_streaks=prev_streaks)
        # 合并：缺席本阶段的队伍保留之前ELO
        merged = dict(prev_elo) if prev_elo else {}
        merged.update(stage_elo)
        return merged, loader.last_streaks

    state = run_stage("2026夏季赛_常规赛第二轮.json", state)
    state = run_stage("KPL_2026夏季赛_常规赛第三轮.json", state)
    state = run_stage("KPL_2026夏季赛_季后赛.json", state)

    # 只保留擂台赛参赛的12支队伍（合并字典会带入其他队）
    l = KPLDataLoader()
    l.load(DATA_DIR / "KPL_2026年度总决赛_擂台赛.json")
    valid = set(l.current_data['大师组']['队伍']) | set(l.current_data['精英组']['队伍'])
    state = ({k: v for k, v in state[0].items() if k in valid}, state[1])

    return run_stage("KPL_2026年度总决赛_擂台赛.json", state)[0]


elo = build_elo()


def predict_bo5(t1, t2):
    """BO5比分预测（3胜制）——统一走 predictor 第一层"""
    pred = predict_series(elo.get(t1, 1500), elo.get(t2, 1500), 5)
    outcomes = []
    for o in pred["outcomes"]:
        a, b = o["score"]
        label = f'{t1} {a}:{b} {t2}' if o["winner"] == "a" else f'{t2} {b}:{a} {t1}'
        outcomes.append((label, o["prob"]))
    best_label, best_prob = max(outcomes, key=lambda x: x[1])
    return pred["p_a"], max(pred["p_a"], pred["p_b"]), best_label, best_prob, outcomes


def main():
    with open(DATA_DIR / "KPL_2026年度总决赛_擂台赛.json", 'r', encoding='utf-8') as f:
        data = json.load(f)

    # 与上次输出的 ELO 对比（快照由上次生成报告时写入）
    state_loader = KPLDataLoader(str(DATA_DIR))
    state_loader.load(DATA_DIR / "KPL_2026年度总决赛_擂台赛.json")
    prev_snapshot = state_loader.load_previous_elo()
    prev_elo = prev_snapshot.get('ELO', {})
    prev_label = f"{prev_snapshot.get('数据日期', '')} {prev_snapshot.get('阶段', '')}".strip()

    R = []
    R.append('# KPL 2026年度总决赛 擂台赛 - 逐场比分预测')
    R.append('')
    R.append(f'**报告日期**: {date.today().isoformat()}  ')
    R.append(f'**赛制**: 组外单循环BO5，大师组/精英组独立排名  ')
    R.append(f'**方法**: ELO（常规赛→季后赛→擂台赛继承）  ')
    R.append('')

    # 已完成比赛 + 当前积分榜（本报告只统计擂台赛，突围赛另行处理）
    history = [m for m in data.get('历史比赛结果', []) if m.get('组别') != '突围赛']
    remaining = [m for m in data.get('剩余赛程', []) if m.get('组别') != '突围赛']
    if history:
        R.append('## 已完成比赛与当前积分')
        R.append('')
        R.append('| 日期 | 对阵 | 比分 | 胜者 |')
        R.append('|------|------|------|------|')
        for m in history:
            s1, s2 = map(int, m['比分'].split(':'))
            w = m['队伍1'] if s1 > s2 else m['队伍2']
            R.append(f'| {m["日期"]} | {m["队伍1"]} vs {m["队伍2"]} | {m["比分"]} | {w} |')
        R.append('')

        # 当前积分榜
        masters_list = data['大师组']['队伍'] + data['精英组']['队伍']
        cur_pts = {t: 0 for t in masters_list}
        cur_net = {t: 0 for t in masters_list}
        for m in history:
            t1, t2 = m['队伍1'], m['队伍2']
            s1, s2 = map(int, m['比分'].split(':'))
            winner = t1 if s1 > s2 else t2
            loser = t2 if winner == t1 else t1
            net = abs(s1 - s2)
            cur_pts[winner] += 1
            cur_net[winner] += net
            cur_net[loser] -= net

        for gname, gteams in [('大师组', data['大师组']['队伍']), ('精英组', data['精英组']['队伍'])]:
            R.append(f'**{gname}当前积分**（已赛{len(history)}场）')
            R.append('')
            R.append('| 排名 | 战队 | 积分 | 净胜分 |')
            R.append('|------|------|------|--------|')
            ranked = sorted(gteams, key=lambda t: (-cur_pts[t], -cur_net[t]))
            for i, t in enumerate(ranked, 1):
                R.append(f'| {i} | {t} | {cur_pts[t]} | {cur_net[t]:+d} |')
            R.append('')

    # ELO评分表
    R.append('## 一、ELO评分')
    R.append('')
    R.append('| 队伍 | 组别 | ELO | 较上次 |')
    R.append('|------|------|-----|--------|')
    masters = set(data['大师组']['队伍'])
    for t, e in sorted(elo.items(), key=lambda x: -x[1]):
        g = '大师组' if t in masters else '精英组'
        R.append(f'| {t} | {g} | {e:.0f} | {format_elo_delta(e, prev_elo.get(t))} |')
    R.append('')
    if prev_label:
        R.append(f'> 较上次输出（{prev_label}）：{summarize_elo_changes(elo, prev_elo)}  ')
    else:
        R.append('> 较上次输出：本次没有可对比的历史快照（首次分析或快照已清空）  ')
    R.append('')

    # 逐场预测（按日期分组）
    R.append('## 二、逐场比分预测')
    R.append('')

    # 按日期分组
    by_date = defaultdict(list)
    for m in remaining:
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
    for m in remaining:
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

    # ===== 组内排名预测（蒙特卡洛） =====
    NUM_SIMS = 1_000_000
    masters = list(data['大师组']['队伍'])
    elite = list(data['精英组']['队伍'])

    # 排名统计: {组: {队: {排名: 次数}}}
    rank_counts = {'大师组': {t: defaultdict(int) for t in masters},
                   '精英组': {t: defaultdict(int) for t in elite}}
    # 晋级统计
    advance = {t: defaultdict(int) for t in masters + elite}  # 直接晋级/突围赛/淘汰

    start = time.time()

    # 已完成比赛的固定积分/净胜分（从历史结果计算）
    fixed_points = {t: 0 for t in masters + elite}
    fixed_netscore = {t: 0 for t in masters + elite}
    for m in history:
        t1, t2 = m['队伍1'], m['队伍2']
        s1, s2 = map(int, m['比分'].split(':'))
        winner = t1 if s1 > s2 else t2
        loser = t2 if winner == t1 else t1
        net = abs(s1 - s2)
        fixed_points[winner] += 1
        fixed_netscore[winner] += net
        fixed_netscore[loser] -= net

    # 固定 ELO 下，剩余赛程的比分分布只需算一次（100 万次模拟的热路径）
    remaining_outcomes = [
        series_outcomes(elo.get(m['队伍1'], 1500), elo.get(m['队伍2'], 1500), 5)
        for m in remaining
    ]
    bo1_cache = {}

    for _ in range(NUM_SIMS):
        # 本场积分、净胜分、胜负关系（从已赛结果起始）
        points = dict(fixed_points)
        netscore = dict(fixed_netscore)
        h2h_result = {}  # {(win队伍, 输队伍): True}

        for m, outcomes in zip(remaining, remaining_outcomes):
            t1, t2 = m['队伍1'], m['队伍2']
            side, (m1, m2) = pick_outcome(outcomes)
            winner, loser = (t1, t2) if side == "a" else (t2, t1)
            net = abs(m1 - m2)
            h2h_result[(winner, loser)] = True
            points[winner] += 1
            netscore[winner] += net
            netscore[loser] -= net

        # 组内排名（先积分，后净胜分；同分同净胜按官方加赛规则）
        def bo1_winner(x, y):
            """BO1加赛：按第一层比分模型抽样"""
            outs = bo1_cache.get((x, y))
            if outs is None:
                outs = series_outcomes(elo.get(x, 1500), elo.get(y, 1500), 1)
                bo1_cache[(x, y)] = outs
            side, _ = pick_outcome(outs)
            return x if side == "a" else y

        for gname, gteams in [('大师组', masters), ('精英组', elite)]:
            ranked = rank_arena(gteams, points, netscore, bo1_winner)
            for pos, t in enumerate(ranked, 1):
                rank_counts[gname][t][pos] += 1
                if gname == '大师组':
                    advance[t]['直接晋级' if pos <= 4 else '突围赛'] += 1
                else:
                    if pos <= 1:
                        advance[t]['直接晋级'] += 1
                    elif pos <= 5:
                        advance[t]['突围赛'] += 1
                    else:
                        advance[t]['淘汰'] += 1
    elapsed = time.time() - start

    R.append('')
    R.append('## 四、组内最终排名预测')
    R.append('')
    R.append(f'蒙特卡洛{NUM_SIMS:,}次模拟36场擂台赛结果')
    R.append('')

    for gname in ['大师组', '精英组']:
        gteams = masters if gname == '大师组' else elite
        R.append(f'### {gname} 排名概率')
        R.append('')
        R.append('| 战队 | 第1名 | 第2名 | 第3名 | 第4名 | 第5名 | 第6名 |')
        R.append('|------|-------|-------|-------|-------|-------|-------|')
        # 按最可能名次排序显示
        def avg_rank(t):
            total = sum(r * c for r, c in rank_counts[gname][t].items())
            return total / NUM_SIMS
        for t in sorted(gteams, key=avg_rank):
            cells = []
            for r in range(1, 7):
                p = rank_counts[gname][t][r] / NUM_SIMS * 100
                if p >= 99.95:
                    cells.append(f'**{p:.0f}%**')
                elif p >= 0.05:
                    cells.append(f'{p:.2f}%')
                elif p > 0:
                    cells.append(f'{p:.3f}%')
                else:
                    cells.append('0%')
            R.append(f'| {t} | ' + ' | '.join(cells) + ' |')
        R.append('')

    R.append('### 晋级路径概率')
    R.append('')
    R.append('| 战队 | 组别 | 直接晋级淘汰赛 | 突围赛 | 淘汰 |')
    R.append('|------|------|--------------|--------|------|')
    for t in masters:
        d = advance[t]
        R.append(f'| {t} | 大师组 | {d["直接晋级"]/NUM_SIMS*100:.1f}% | {d["突围赛"]/NUM_SIMS*100:.1f}% | - |')
    for t in elite:
        d = advance[t]
        R.append(f'| {t} | 精英组 | {d["直接晋级"]/NUM_SIMS*100:.1f}% | {d["突围赛"]/NUM_SIMS*100:.1f}% | {d["淘汰"]/NUM_SIMS*100:.1f}% |')
    R.append('')

    # ====== 突围赛（BO7 单败，数据并入本 JSON）======
    playin = []
    for m in data.get('历史比赛结果', []):
        if m.get('组别') == '突围赛':
            playin.append(dict(m, 状态='已结束'))
    for m in data.get('剩余赛程', []):
        if m.get('组别') == '突围赛':
            playin.append(m)
    playin.sort(key=lambda m: (m.get('日期', ''), m.get('时间', '')))

    if playin:
        completed = {}
        for m in playin:
            if m.get('比分'):
                s1, s2 = map(int, m['比分'].split(':'))
                completed[frozenset((m['队伍1'], m['队伍2']))] = m['队伍1'] if s1 > s2 else m['队伍2']
        playin_res = single_elim_advancement(
            [(m['队伍1'], m['队伍2']) for m in playin], elo, 7, completed)

        R.append('## 五、突围赛预测')
        R.append('')
        R.append('BO7 单败，胜者晋级淘汰赛；已完成场次用真实结果。')
        R.append('')
        R.append('| 日期 | 对阵 | 胜率 | 最可能比分 | 状态 |')
        R.append('|------|------|------|-----------|------|')
        for row, m in zip(playin_res['matches'], playin):
            if row['winner']:
                s1, s2 = map(int, m.get('比分', '0:0').split(':'))
                score = f"{s1}:{s2}" if row['winner'] == m['队伍1'] else f"{s2}:{s1}"
                R.append(f'| {m.get("日期","")} | {row["t1"]} vs {row["t2"]} | — | — '
                         f'| 已结束（{row["winner"]} {score} 晋级） |')
            else:
                best = row['best']
                a, b = best['score']
                label = (f'{row["t1"]} {a}:{b} {row["t2"]}' if best['winner'] == 'a'
                         else f'{row["t2"]} {b}:{a} {row["t1"]}')
                R.append(f'| {m.get("日期","")} | {row["t1"]} vs {row["t2"]} '
                         f'| {row["p1"]*100:.0f}% / {row["p2"]*100:.0f}% '
                         f'| {label}（{best["prob"]*100:.0f}%） | {m.get("状态", "未开始")} |')
        R.append('')
        R.append('**晋级概率**')
        R.append('')
        R.append('| 战队 | 晋级概率 |')
        R.append('|------|---------|')
        for t, p in sorted(playin_res['advance'].items(), key=lambda x: -x[1]):
            R.append(f'| {t} | {p*100:.1f}% |')
        R.append('')

    R.append('---')
    R.append(f'*组内排名：先积分后净胜分；同分同净胜按官方加赛规则（2队BO1 / 3队BO1单循环 / 4队抽签分两组BO1）。模拟{NUM_SIMS:,}次，耗时{elapsed:.0f}秒*')

    output = '\n'.join(R)
    out_file = Path(PROJECT_DIR) / '报告' / f'{date.today().strftime("%Y%m%d")}_KPL 2026年度总决赛擂台赛_逐场预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')
    try:
        state_loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f'警告: ELO 快照写入失败，下次报告将无法对比（{exc}）')


if __name__ == "__main__":
    main()
