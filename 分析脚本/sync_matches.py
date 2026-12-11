#!/usr/bin/env python3
"""
KPL赛程同步工具 - 从 kplll.online API 拉取比赛数据生成JSON（支持全年四大赛事）
用法: python 分析脚本/sync_matches.py [阶段名] [--event 赛事名] [--league-id ID]
示例: python 分析脚本/sync_matches.py "常规赛第三轮"
      python 分析脚本/sync_matches.py "单败淘汰赛" --event "2026王者荣耀挑战者杯"
      python 分析脚本/sync_matches.py "常规赛第一轮" --event "KPL 2026春季赛"
"""

import argparse
import sys
import json
import urllib.request
from pathlib import Path

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
sys.path.insert(0, str(SCRIPT_DIR))

from season_rules import (  # noqa: E402
    DEFAULT_LEAGUE_IDS,
    build_stage_template,
    identify_event_type,
)

API_BASE_URL = "https://kplll.online/api/matches?leagueId={league_id}"
DEFAULT_EVENT = "KPL 2026夏季赛"

STAGES = [
    "常规赛第一轮", "常规赛第二轮", "卡位赛", "SA卡位赛", "AB卡位赛",
    "常规赛第三轮", "季后赛",
    "单败淘汰赛", "双败淘汰赛",
    "擂台赛", "突围赛", "淘汰赛",
]


def fetch_api(league_id: str):
    """从API获取指定赛事的比赛数据"""
    url = API_BASE_URL.format(league_id=league_id)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))['data']


def build_template(stage: str, event_name: str = DEFAULT_EVENT):
    """按赛事与阶段生成标准JSON模板（统一委托 season_rules）"""
    return build_stage_template(event_name, stage)


def main():
    parser = argparse.ArgumentParser(description="KPL赛程同步工具（支持春季赛/挑战者杯/夏季赛/年度总决赛）")
    parser.add_argument("stage", nargs="?", help="阶段名（如 常规赛第一轮 / 卡位赛 / 单败淘汰赛 / 擂台赛）")
    parser.add_argument("--event", default=DEFAULT_EVENT, help="赛事名称（默认 KPL 2026夏季赛）")
    parser.add_argument("--league-id", default=None, help="覆盖 kplll.online leagueId")
    args = parser.parse_args()

    stage = args.stage
    event_name = args.event
    event_type = identify_event_type(event_name)
    league_id = args.league_id or DEFAULT_LEAGUE_IDS.get(event_type, "6")

    print("=" * 60)
    print(f"KPL赛程同步 - {event_name} (leagueId={league_id})")
    print("=" * 60)

    # 获取API数据
    print("获取API数据...")
    api_data = fetch_api(league_id)

    # 列出所有阶段
    stages = {}
    for m in api_data:
        s = m['stageDesc']
        if s:
            stages[s] = stages.get(s, 0) + 1
    print(f"API中共 {len(api_data)} 场比赛:")
    for s, c in stages.items():
        print(f"  {s}: {c}场")

    # 选择阶段
    if not stage:
        print("\n可用阶段: " + "、".join(stages.keys()))
        stage = sys.argv[1] if len(sys.argv) > 1 else None
        if not stage:
            print("用法: python sync_matches.py \"阶段名\"")
            return

    if stage not in stages:
        print(f"错误: 阶段 \"{stage}\" 不存在")
        return

    matches = [m for m in api_data if m['stageDesc'] == stage]
    print(f"\n同步 {stage} ({len(matches)}场)")

    # 构建JSON
    result = build_template(stage, event_name)

    # 队伍名单 + 组别映射
    team_group = {}
    for g in ['S组', 'A组', 'B组']:
        if g in result:
            for t in result[g]['队伍']:
                team_group[t] = g

    # 从现有JSON继承队伍分组（如果存在）
    existing_files = sorted(DATA_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    for ef in existing_files:
        if ef.name.startswith("."):
            continue
        try:
            with open(ef, 'r', encoding='utf-8') as f:
                old = json.load(f)
            for g in ['S组', 'A组', 'B组']:
                if g in old and '队伍' in old[g]:
                    for t in old[g]['队伍']:
                        if t not in team_group:
                            team_group[t] = g
            break  # 只继承最新一个文件
        except Exception:
            continue

    # 处理比赛
    remaining = []
    history = []

    for m in matches:
        t1 = m['team1']['name']
        t2 = m['team2']['name']
        group = team_group.get(t1) or team_group.get(t2) or "S组"
        date_str = m['startTime'][:10]
        time_str = m['startTime'][11:16]

        if m['status'] == 2:
            history.append({
                "日期": date_str,
                "队伍1": t1,
                "队伍2": t2,
                "比分": f"{m['team1Wins']}:{m['team2Wins']}",
                "组别": group
            })
        else:
            status = "进行中" if m['status'] == 1 else "未开始"
            remaining.append({
                "日期": date_str,
                "时间": time_str,
                "组别": group,
                "队伍1": t1,
                "队伍2": t2,
                "状态": status
            })

    # 收集队伍名单（该阶段所有队伍）
    teams = set()
    for m in matches:
        teams.add(m['team1']['name'])
        teams.add(m['team2']['name'])

    for g in ['S组', 'A组', 'B组']:
        if g in result:
            result[g]['队伍'] = [t for t in teams if team_group.get(t) == g]
            # 补充无法分组的队伍
            for t in teams:
                if team_group.get(t) == g and t not in result[g]['队伍']:
                    result[g]['队伍'].append(t)

    # 排序（按日期）
    remaining.sort(key=lambda m: m['日期'])
    history.sort(key=lambda m: m['日期'])

    result['剩余赛程'] = remaining
    result['历史比赛结果'] = history

    # 保存
    safe_event = event_name.replace(" ", "_")
    fname = f"{safe_event}_{stage}.json"
    out_file = DATA_DIR / fname
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\n已生成: {out_file}")
    print(f"剩余赛程: {len(remaining)}场 | 历史结果: {len(history)}场")
    for g in ['S组', 'A组', 'B组']:
        if g in result:
            print(f"{g}: {result[g]['队伍']}")


if __name__ == "__main__":
    main()
