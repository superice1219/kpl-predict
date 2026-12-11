#!/usr/bin/env python3
"""
KPL增量分析工具
检测JSON数据变化 → 报告受影响组别 → 生成分析报告
"""

import json
import sys
import subprocess
from pathlib import Path
from datetime import date

from data_loader import KPLDataLoader, NON_STANDINGS_KEYS
from season_rules import (
    STAGE_CHALLENGER_DOUBLE,
    STAGE_CHALLENGER_SINGLE,
    STAGE_FINALS_ARENA,
    STAGE_FINALS_KNOCKOUT,
    STAGE_PLAYOFF,
    STAGE_SEAT_MATCH,
    identify_stage_kind,
)

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
SNAPSHOT_FILE = DATA_DIR / ".分析快照.json"
GROUPS = ["S组", "A组", "B组"]


def load_snapshot():
    if not SNAPSHOT_FILE.exists():
        return {"已分析比赛": []}
    with open(SNAPSHOT_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_snapshot(history, data_file):
    with open(SNAPSHOT_FILE, 'w', encoding='utf-8') as f:
        json.dump({
            "已分析比赛": history,
            "分析日期": str(date.today()),
            "数据文件": data_file
        }, f, ensure_ascii=False, indent=2)


def match_key(m):
    return f"{m['日期']}|{m['队伍1']}|{m['队伍2']}"


def main():
    # 找最新JSON
    loader = KPLDataLoader(DATA_DIR)
    json_files = [p.resolve() for p in DATA_DIR.glob("*.json") if not p.name.startswith(".")]
    if not json_files:
        print("未找到数据文件")
        return

    # 支持指定阶段：argv[1] 为 JSON 路径，缺省分析最新文件
    if len(sys.argv) > 1:
        data_file = Path(sys.argv[1]).resolve()
        if data_file not in json_files:
            print(f"指定的数据文件不在 数据/ 目录: {data_file}")
            return
    else:
        data_file = max(json_files, key=lambda p: p.stat().st_mtime)
    data = loader.load(data_file)

    # 对比变化
    snapshot = load_snapshot()
    current_history = data.get("历史比赛结果", [])
    old_keys = {match_key(m) for m in snapshot.get("已分析比赛", [])}
    new_matches = [m for m in current_history if match_key(m) not in old_keys]

    print(f"{'='*60}")
    print(f"KPL 增量分析 - {data.get('赛事', '')} {data.get('阶段', '')}")
    print(f"数据文件: {data_file.name}")
    print(f"{'='*60}")

    # 构建队伍→组别映射（动态检测任意含"队伍"的组别键）
    groups = [k for k in data if k not in NON_STANDINGS_KEYS
              and isinstance(data[k], dict) and "队伍" in data[k]]
    team_group = {}
    for g in groups:
        for name in data[g]["队伍"]:
            team_group[name] = g

    if new_matches:
        affected = set()
        print(f"\n检测到 {len(new_matches)} 场新增比赛结果：")
        for m in new_matches:
            g = team_group.get(m["队伍1"], "?")
            affected.add(g)
            print(f"  {m['日期']} {m['队伍1']} {m['比分']} {m['队伍2']} ({g})")
        print(f"\n受影响组别: {', '.join(sorted(affected))}")
    else:
        print("\n无新增比赛结果。")

    remaining = data.get("剩余赛程", [])
    if remaining:
        print(f"\n剩余 {len(remaining)} 场比赛，生成分析报告...")
    else:
        print(f"\n所有比赛已完成。")

    # 按全年四大赛事阶段类型自动分派分析脚本：
    # - 春/夏季赛 常规赛第一/二/三轮 → quantitative_analysis.py
    # - 春/夏季赛 卡位赛（SA/AB BO7） → seat_match_prediction.py
    # - 春/夏季赛 季后赛（10队双败 BO7）→ playoff_report.py
    # - 挑战者杯 单败淘汰赛 / 双败淘汰赛（含 BO9 总决赛）→ challenger_cup_prediction.py
    # - 年度总决赛 擂台赛（含突围赛）→ finals_prediction.py
    # - 年度总决赛 淘汰赛（8队双败 BO7）→ knockout_prediction.py
    stage = data.get("阶段", "")
    competition = data.get("赛事", "")
    stage_kind = identify_stage_kind(competition, stage, data)

    import os
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    dispatch = {
        STAGE_FINALS_KNOCKOUT: ("检测到年度总决赛淘汰赛，使用 8 队双败淘汰模拟...", "knockout_prediction.py"),
        STAGE_FINALS_ARENA: ("检测到年度总决赛（擂台赛/突围赛），使用组内排名与突围赛模拟...", "finals_prediction.py"),
        STAGE_PLAYOFF: ("检测到春/夏季赛季后赛，使用 10 队双败淘汰模拟...", "playoff_report.py"),
        STAGE_SEAT_MATCH: ("检测到卡位赛（SA/AB BO7），使用卡位赛预测引擎...", "seat_match_prediction.py"),
        STAGE_CHALLENGER_SINGLE: ("检测到挑战者杯单败淘汰赛（BO5/BO7），使用多轮单败模拟...", "challenger_cup_prediction.py"),
        STAGE_CHALLENGER_DOUBLE: ("检测到挑战者杯双败淘汰赛（BO7+总决赛BO9），使用 8 队双败模拟...", "challenger_cup_prediction.py"),
    }
    if stage_kind in dispatch:
        msg, script_name = dispatch[stage_kind]
        print(msg)
        script = SCRIPT_DIR / script_name
    else:
        script = SCRIPT_DIR / "quantitative_analysis.py"
    cmd = [sys.executable, str(script)]
    if script.name == "quantitative_analysis.py":
        cmd.append("--stage")
    cmd.append(str(data_file))
    result = subprocess.run(
        cmd,
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        cwd=str(PROJECT_DIR), env=env
    )

    if result.returncode == 0:
        # 提取报告保存路径
        for line in result.stdout.split('\n'):
            if '报告已保存' in line:
                print(f"\n{line.strip()}")
                break
        print("\n分析完成！")
    else:
        print(f"\n分析脚本报错：\n{result.stderr}")
        sys.exit(1)  # 失败不更新快照，下次重试仍能检测到这些比赛

    # 保存快照
    save_snapshot(current_history, data_file.name)
    print("快照已更新。")

    # 自动提交git
    try:
        subprocess.run(["git", "add", "-A"],
                       capture_output=True, cwd=str(PROJECT_DIR), timeout=10)
        subprocess.run(["git", "commit", "-m", f"分析更新: {data.get('阶段', '')} ({data_file.name})"],
                       capture_output=True, cwd=str(PROJECT_DIR), timeout=10)
    except Exception:
        pass


if __name__ == "__main__":
    main()
