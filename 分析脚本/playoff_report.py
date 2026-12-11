#!/usr/bin/env python3
"""
KPL季后赛预测报告生成器 - 双败淘汰赛
从季后赛JSON动态读取赛程：已完成的比赛用真实结果，未完成的用ELO模拟
"""
import sys
import time
from pathlib import Path
from collections import defaultdict
from datetime import date

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
from data_loader import KPLDataLoader, format_elo_delta, summarize_elo_changes
from tournament import extract_playoff_seeds, kpl_playoff_double_elim

NUM_SIMS = 1_000_000
DATA_DIR = PROJECT_DIR / "数据"


def load_context(filepath=None):
    """加载ELO（继承常规赛+季后赛已赛结果）和季后赛JSON"""
    # 季后赛数据
    loader = KPLDataLoader(str(DATA_DIR))
    if filepath is None:
        playoff_files = sorted(DATA_DIR.glob("*季后赛*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not playoff_files:
            raise FileNotFoundError("未找到季后赛JSON")
        filepath = playoff_files[0]
    elo, _ = loader.replay_elo(filepath)
    return elo, loader.current_data, loader


def main(filepath=None):
    elo, data, state_loader = load_context(filepath)

    # 与上次输出的 ELO 对比（快照由上次生成报告时写入）
    prev_snapshot = state_loader.load_previous_elo()
    prev_elo = prev_snapshot.get('ELO', {})
    prev_label = f"{prev_snapshot.get('数据日期', '')} {prev_snapshot.get('阶段', '')}".strip()

    # 已完成比赛的真实结果（按日期排序）
    history = sorted(data.get("历史比赛结果", []), key=lambda m: m.get("日期", ""))
    remaining = sorted(data.get("剩余赛程", []), key=lambda m: (m.get("日期", ""), m.get("时间", "")))

    event_name = data.get("赛事", "KPL")
    stage_name = data.get("阶段", "季后赛")
    wb_seeds, lb_r1_seeds, lb_r2_seeds = extract_playoff_seeds(data)

    print(f"{event_name} {stage_name}预测 - 双败淘汰赛BO7")
    print(f"已完成 {len(history)} 场（用真实结果），剩余 {len(remaining)} 场（模拟）")
    print(f"蒙特卡洛{NUM_SIMS:,}次...")

    # 解析已完成的真实结果（按日期顺序保存为列表，支持重复交手依次消费）
    real = []
    for m in history:
        s1, s2 = m["比分"].split(":")
        winner = m["队伍1"] if int(s1) > int(s2) else m["队伍2"]
        real.append((m["队伍1"], m["队伍2"], winner))

    start = time.time()
    result = kpl_playoff_double_elim(wb_seeds, lb_r1_seeds, lb_r2_seeds, elo, real, NUM_SIMS)
    elapsed = time.time() - start
    champion = defaultdict(int, result["champ"])
    finalist = defaultdict(int, result["finalist"])
    wb_r1 = defaultdict(int, result["wb_r1"])
    lb_round3 = defaultdict(int, result["lb_round3"])
    lb_round2 = defaultdict(int, result["lb_round2"])

    R = []
    R.append(f'# {event_name} {stage_name}预测分析')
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

    R.append('## 一、ELO评分（含常规赛与季后赛已赛结果）')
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
    Path('报告').mkdir(exist_ok=True)
    out_file = Path('报告') / f'{date.today().strftime("%Y%m%d")}_{event_name}{stage_name}_预测.md'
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
    main(*sys.argv[1:])
