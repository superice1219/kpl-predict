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
    json_files = sorted(DATA_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    json_files = [f for f in json_files if not f.name.startswith(".")]
    if not json_files:
        print("未找到数据文件")
        return

    # 支持指定阶段：argv[1] 为 JSON 路径，缺省分析最新文件
    # 注意统一 resolve，避免 argv 相对路径与 glob 绝对路径比较不相等
    if len(sys.argv) > 1:
        data_file = Path(sys.argv[1]).resolve()
        json_files = [f.resolve() for f in json_files]
        if data_file not in json_files:
            print(f"指定的数据文件不在 数据/ 目录: {data_file}")
            return
    else:
        data_file = json_files[0]
    with open(data_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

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
    SKIP_KEYS = {"赛事", "阶段", "数据日期", "赛制说明", "剩余赛程", "历史比赛结果", "突围赛"}
    groups = [k for k in data if k not in SKIP_KEYS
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

    # 分派分析脚本：
    # - 季后赛/双败淘汰 → playoff_report.py
    # - 擂台赛/年度总决赛 → finals_prediction.py
    # - 其他（常规赛）→ quantitative_analysis.py
    stage = data.get("阶段", "")
    competition = data.get("赛事", "")
    is_playoff = "季后赛" in stage
    is_knockout = "淘汰赛" in stage and "年度总决赛" in competition
    is_finals = ("年度总决赛" in competition or "擂台赛" in stage) and not is_knockout

    import os
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    if is_knockout:
        print("检测到年度总决赛淘汰赛，使用 8 队双败淘汰模拟...")
        script = SCRIPT_DIR / "knockout_prediction.py"
    elif is_finals:
        print("检测到年度总决赛（擂台赛），使用组内排名模拟...")
        script = SCRIPT_DIR / "finals_prediction.py"
    elif is_playoff:
        print("检测到淘汰赛制，使用双败淘汰模拟...")
        script = SCRIPT_DIR / "playoff_report.py"
    else:
        script = SCRIPT_DIR / "quantitative_analysis.py"
    cmd = [sys.executable, str(script)]
    if not is_playoff and not is_finals and not is_knockout:
        idx = json_files.index(data_file)
        if idx + 1 < len(json_files):
            cmd.append(str(json_files[idx + 1]))  # 上一阶段数据文件（ELO继承）
        if data_file != json_files[0]:
            cmd.append(str(data_file))  # 指定分析对象（缺省为最新文件）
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
