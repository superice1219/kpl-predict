#!/usr/bin/env python3
"""
测试 kplll.online API - 获取KPL比赛数据
"""
import sys
import json
import urllib.request

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def fetch_matches(league_id=6):
    url = f"https://kplll.online/api/matches?leagueId={league_id}"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))['data']


def main():
    print("=" * 60)
    print("kplll.online API 测试")
    print("=" * 60)

    data = fetch_matches()
    print(f"\n共 {len(data)} 场比赛 (leagueId=6)")

    # 阶段分布
    stages = {}
    for m in data:
        stages[m['stageDesc']] = stages.get(m['stageDesc'], 0) + 1
    print(f"\n阶段分布:")
    for stage, count in stages.items():
        print(f"  {stage}: {count}场")

    # 队伍名单
    teams = {}
    for m in data:
        for t in [m['team1'], m['team2']]:
            tid = t['id']
            if tid not in teams:
                teams[tid] = t['name']
    print(f"\n队伍名单（{len(teams)}支）:")
    for tid, name in sorted(teams.items()):
        print(f"  {tid}: {name}")

    # 各阶段比赛明细（命令行参数指定阶段）
    stage = sys.argv[1] if len(sys.argv) > 1 else None
    if stage:
        matches = [m for m in data if m['stageDesc'] == stage]
        print(f"\n{stage} {len(matches)}场:")
        for m in matches:
            status_map = {0: '未开始', 1: '进行中', 2: '已完成'}
            st = status_map.get(m['status'], str(m['status']))
            name = m['name']
            score = f"({m['team1Wins']}:{m['team2Wins']})" if m['status'] == 2 else ""
            print(f"  {m['id']} {m['startTime'][:10]} BO{m['bo']} {name} {score} [{st}]")


if __name__ == "__main__":
    main()
