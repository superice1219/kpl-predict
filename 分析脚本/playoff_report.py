#!/usr/bin/env python3
"""
KPL季后赛预测报告生成器 - 双败淘汰赛
从季后赛JSON动态读取赛程：已完成的比赛用真实结果，未完成的用ELO模拟
"""
import sys
import time
import json
import random
from pathlib import Path
from collections import defaultdict
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes
from quantitative_analysis import elo_win_prob

NUM_SIMS = 1_000_000
DATA_DIR = PROJECT_DIR / "数据"


def load_context():
    """加载ELO（继承常规赛+季后赛已赛结果）和季后赛JSON"""
    # 季后赛数据
    playoff_file = sorted(DATA_DIR.glob("*季后赛*.json"))
    if not playoff_file:
        raise FileNotFoundError("未找到季后赛JSON")
    with open(playoff_file[0], 'r', encoding='utf-8') as f:
        playoff_data = json.load(f)

    loader = KPLDataLoader(str(DATA_DIR))
    # 基准ELO从常规赛第三轮继承
    base_streaks = None
    regular_files = sorted(DATA_DIR.glob("*常规赛第三轮*.json"))
    if regular_files:
        loader.load(regular_files[0])
        base_elo = loader.compute_elo_ratings()
        base_streaks = loader.last_streaks
    else:
        base_elo = {}

    # 将季后赛已赛结果加入ELO计算（用季后赛JSON的initial_elo=常规赛ELO）
    loader.load(playoff_file[0])
    elo = loader.compute_elo_ratings(initial_elo=base_elo, initial_streaks=base_streaks)
    return elo, playoff_data, loader


def main():
    elo, data, state_loader = load_context()

    # 与上次输出的 ELO 对比（快照由上次生成报告时写入）
    prev_snapshot = state_loader.load_previous_elo()
    prev_elo = prev_snapshot.get('ELO', {})
    prev_label = f"{prev_snapshot.get('数据日期', '')} {prev_snapshot.get('阶段', '')}".strip()

    # 已完成比赛的真实结果（按日期排序）
    history = sorted(data.get("历史比赛结果", []), key=lambda m: m.get("日期", ""))
    remaining = sorted(data.get("剩余赛程", []), key=lambda m: (m.get("日期", ""), m.get("时间", "")))

    print("KPL季后赛预测 - 双败淘汰赛BO7")
    print(f"已完成 {len(history)} 场（用真实结果），剩余 {len(remaining)} 场（模拟）")
    print(f"蒙特卡洛{NUM_SIMS:,}次...")

    # 解析已完成的真实结果
    # 返回模拟函数所需的中间状态
    real = {}
    for m in history:
        s1, s2 = m["比分"].split(":")
        winner = m["队伍1"] if int(s1) > int(s2) else m["队伍2"]
        real[(m["队伍1"], m["队伍2"])] = winner

    def get_real_or_simulate(t1, t2):
        """有真实结果用真实，否则模拟"""
        if (t1, t2) in real:
            return real[(t1, t2)]
        if (t2, t1) in real:
            return real[(t2, t1)]
        p = elo_win_prob(elo.get(t1, 1500), elo.get(t2, 1500))
        return t1 if random.random() < p else t2

    def simulate():
        """双败淘汰完整模拟（已完成轮次用真实结果）"""
        s1, s2, s3, s4 = '重庆狼队', '广州TTG', '北京JDG', '长沙TES.A'
        a1, a2, a3, a4 = '上海EDG.M', '南通Hero久竞', '济南RW侠', '杭州LGD.NBW'
        s5, s6 = '北京WB', '成都AG超玩会'

        # 败者组第一轮（真实结果自动生效）
        l1_w = get_real_or_simulate(a1, a4)
        l2_w = get_real_or_simulate(a2, a3)
        # 胜者组第一轮
        w1_w = get_real_or_simulate(s1, s4)
        w1_l = s4 if w1_w == s1 else s1
        w2_w = get_real_or_simulate(s2, s3)
        w2_l = s3 if w2_w == s2 else s2
        # 败者组第二轮（S5/S6加入）
        l3_w = get_real_or_simulate(s5, l1_w)
        l4_w = get_real_or_simulate(s6, l2_w)
        # 败者组第三轮
        l5_w = get_real_or_simulate(w1_l, l3_w)
        l6_w = get_real_or_simulate(w2_l, l4_w)
        # 胜者组决赛
        wf_w = get_real_or_simulate(w1_w, w2_w)
        wf_l = w2_w if wf_w == w1_w else w1_w
        # 败者组半决赛
        lsf_w = get_real_or_simulate(l5_w, l6_w)
        # 败者组决赛
        lf_w = get_real_or_simulate(wf_l, lsf_w)
        # 总决赛
        champ = get_real_or_simulate(wf_w, lf_w)
        return {
            'champ': champ, 'wb_final_w': wf_w, 'lb_final_w': lf_w,
            'wb_r1': {w1_w, w2_w},
            'lb_round3': {l5_w, l6_w},
            'lb_round2': {s5, s6, l1_w, l2_w},
            'lb_round1': {a1, a2, a3, a4},
        }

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
    R.append(f'**方法**: ELO + 蒙特卡洛{NUM_SIMS:,}次（已完成{len(history)}场用真实结果）  ')
    R.append('')

    if history:
        R.append('## 已完成比赛（真实结果）')
        R.append('')
        R.append('| 日期 | 对阵 | 比分 | 胜者 |')
        R.append('|------|------|------|------|')
        for m in history:
            s1, s2 = m["比分"].split(":")
            winner = m["队伍1"] if int(s1) > int(s2) else m["队伍2"]
            R.append(f'| {m["日期"]} | {m["队伍1"]} vs {m["队伍2"]} | {m["比分"]} | {winner} |')
        R.append('')

    R.append('## 一、ELO评分（继承常规赛第三轮）')
    R.append('')
    R.append('| 队伍 | ELO | 较上次 |')
    R.append('|------|-----|--------|')
    for team, e in sorted(elo.items(), key=lambda x: -x[1]):
        R.append(f'| {team} | {e:.0f} | {format_elo_delta(e, prev_elo.get(team))} |')
    R.append('')
    if prev_label:
        R.append(f'> 较上次输出（{prev_label}）：{summarize_elo_changes(elo, prev_elo)}  ')
    else:
        R.append('> 较上次输出：本次没有可对比的历史快照（首次分析或快照已清空）  ')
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

    R.append('## 四、胜者组第一轮胜者概率')
    R.append('')
    R.append('| 队伍 | 概率 |')
    R.append('|------|------|')
    for team, cnt in sorted(wb_r1.items(), key=lambda x: -x[1]):
        R.append(f'| {team} | {cnt/NUM_SIMS*100:.1f}% |')
    R.append('')

    R.append('## 五、败者组第三轮胜者概率')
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
    R.append(f'*双败淘汰制：已完成比赛用真实结果，剩余比赛ELO模拟。蒙特卡洛{NUM_SIMS:,}次，耗时{elapsed:.0f}秒*')

    output = '\n'.join(R)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_KPL 2026夏季赛季后赛_预测.md'
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(output)
    print(f'报告已保存: {out_file}')
    try:
        state_loader.save_elo_snapshot(elo)
    except OSError as exc:
        print(f'警告: ELO 快照写入失败，下次报告将无法对比（{exc}）')

    print('\n夺冠概率:')
    for team, cnt in sorted(champion.items(), key=lambda x: -x[1]):
        print(f'  {team}: {cnt/NUM_SIMS*100:.2f}%')


if __name__ == "__main__":
    main()
