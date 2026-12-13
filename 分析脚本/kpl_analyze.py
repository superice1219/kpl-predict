#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 免智能体阶段分析入口（自动检测赛段 + 前置数据体检 + 流式输出报告）

用法：
  python 分析脚本/kpl_analyze.py                      # 自动分析 数据/ 下最新阶段 JSON
  python 分析脚本/kpl_analyze.py <数据JSON路径>       # 分析指定阶段 JSON
  python 分析脚本/kpl_analyze.py <路径> --auto-commit # 分析完成后仅提交 数据/ 改动
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
SNAPSHOT_FILE = DATA_DIR / ".分析快照.json"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KPLDataLoader, NON_STANDINGS_KEYS  # noqa: E402
from season_rules import (  # noqa: E402
    STAGE_CHALLENGER_DOUBLE,
    STAGE_CHALLENGER_SINGLE,
    STAGE_FINALS_ARENA,
    STAGE_FINALS_KNOCKOUT,
    STAGE_PLAYOFF,
    STAGE_REGULAR_R1,
    STAGE_REGULAR_R2,
    STAGE_REGULAR_R3,
    STAGE_SEAT_MATCH,
    identify_stage_kind,
)

# 赛段类型 → (中文说明, 报告内容简介, [(执行提示, 脚本名, 是否传--stage)])
STAGE_SPECS: Dict[str, Tuple[str, str, List[Tuple[str, str, bool]]]] = {
    STAGE_REGULAR_R1: (
        "常规赛第一轮 · 3组单循环 BO5",
        "组内排名与 S/A/B 分组概率报告",
        [("运行常规赛第一轮排名与 S/A/B 概率分析...", "quantitative_analysis.py", True)],
    ),
    STAGE_REGULAR_R2: (
        "常规赛第二轮 · S/A/B 单循环 BO5",
        "组内排名与卡位赛/淘汰概率报告",
        [("运行常规赛第二轮排名与卡位赛去向分析...", "quantitative_analysis.py", True)],
    ),
    STAGE_REGULAR_R3: (
        "常规赛第三轮 · S/A 单循环 BO5",
        "组内排名与胜败者组晋级概率报告",
        [("运行常规赛第三轮排名与季后赛席位分析...", "quantitative_analysis.py", True)],
    ),
    STAGE_SEAT_MATCH: (
        "卡位赛 · SA/AB 单场 BO7 单败",
        "SA/AB 卡位赛比分与留组/晋级概率报告",
        [("运行卡位赛（SA/AB BO7）预测引擎...", "seat_match_prediction.py", False)],
    ),
    STAGE_PLAYOFF: (
        "季后赛 · 10队双败淘汰 BO7",
        "双败晋级/夺冠概率 + 逐场比分预测（2份报告）",
        [
            ("运行 10 队双败淘汰晋级与夺冠概率模拟...", "playoff_report.py", False),
            ("运行季后赛逐场比分与待定对阵概率模拟...", "playoff_prediction.py", False),
        ],
    ),
    STAGE_CHALLENGER_SINGLE: (
        "挑战者杯单败淘汰赛 · 32→16 BO5 / 16→8 BO7",
        "多轮单败晋级与八强概率报告",
        [("运行挑战者杯多轮单败淘汰模拟...", "challenger_cup_prediction.py", False)],
    ),
    STAGE_CHALLENGER_DOUBLE: (
        "挑战者杯双败淘汰赛 · 8队BO7 + 总决赛BO9",
        "8队双败夺冠概率与 BO9 比分预测报告",
        [("运行挑战者杯 8 队双败（含总决赛 BO9）模拟...", "challenger_cup_prediction.py", False)],
    ),
    STAGE_FINALS_ARENA: (
        "年度总决赛擂台赛 · 大师/精英跨组 BO5 + 突围赛",
        "组内排名、直通与突围赛晋级概率报告",
        [("运行年度总决赛擂台赛与突围赛模拟...", "finals_prediction.py", False)],
    ),
    STAGE_FINALS_KNOCKOUT: (
        "年度总决赛淘汰赛 · 8队双败淘汰 BO7",
        "8队双败淘汰赛夺冠与晋级概率报告",
        [("运行年度总决赛 8 队双败淘汰模拟...", "knockout_prediction.py", False)],
    ),
}


def load_snapshot() -> Dict[str, Any]:
    if not SNAPSHOT_FILE.exists():
        return {"已分析比赛": []}
    try:
        with open(SNAPSHOT_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"已分析比赛": []}


def save_snapshot(history: List[Dict[str, Any]], data_file: str):
    with open(SNAPSHOT_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "已分析比赛": history,
                "分析日期": str(date.today()),
                "数据文件": data_file,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )


def match_key(m: Dict[str, Any]) -> str:
    return f"{m.get('日期', '')}|{m.get('队伍1', '')}|{m.get('队伍2', '')}"


def inspect_stage_file(filepath: Path) -> Dict[str, Any]:
    """只读检查阶段 JSON：自动识别赛段类型、统计场次并执行前置数据体检。"""
    info: Dict[str, Any] = {
        "path": filepath,
        "event": "?",
        "stage": "?",
        "stage_kind": "",
        "stage_title": "未识别赛段",
        "report_summary": "",
        "engines": [],
        "done_count": 0,
        "remaining_count": 0,
        "team_count": 0,
        "errors": [],
        "warnings": [],
        "data": None,
    }
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        info["errors"].append(f"无法读取或解析 JSON：{exc}")
        return info

    if not isinstance(data, dict):
        info["errors"].append("JSON 顶层必须为对象（dict）")
        return info

    event = str(data.get("赛事", "") or "").strip()
    stage = str(data.get("阶段", "") or "").strip()
    stage_kind = identify_stage_kind(event, stage, data)
    title, summary, engines = STAGE_SPECS.get(stage_kind, STAGE_SPECS[STAGE_REGULAR_R2])

    history = data.get("历史比赛结果", [])
    remaining = data.get("剩余赛程", [])
    if not isinstance(history, list):
        info["errors"].append("字段「历史比赛结果」格式异常，应为列表")
        history = []
    if not isinstance(remaining, list):
        info["errors"].append("字段「剩余赛程」格式异常，应为列表")
        remaining = []

    # 收集队伍与基础合法性检查
    teams = set()
    for sec in data.values():
        if isinstance(sec, dict) and isinstance(sec.get("队伍"), list):
            teams.update(sec["队伍"])
    if isinstance(data.get("参赛队伍"), list):
        teams.update(data["参赛队伍"])

    bad_scores = []
    for idx, m in enumerate(history, 1):
        sc = str(m.get("比分", ""))
        parts = sc.split(":")
        if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
            bad_scores.append(f"第{idx}场({m.get('队伍1', '?')} vs {m.get('队伍2', '?')}: {sc})")

    if stage == "全赛季":
        info["warnings"].append("该文件为合并全赛季历史归档，适合 ELO 回放，不建议直接做单阶段预测")
    if not teams:
        info["errors"].append("未检测到任何参赛队伍名单，无法执行分析")
    if bad_scores:
        info["errors"].append("存在格式异常的比分记录：" + "、".join(bad_scores[:3]))
    if not remaining and history:
        info["warnings"].append("本阶段无剩余赛程（全部已完赛），将输出终局统计/复盘报告")
    if not remaining and not history:
        info["warnings"].append("本阶段暂无赛程与历史赛果，请先录入或同步赛程")

    info.update(
        {
            "event": event or filepath.stem,
            "stage": stage or "未命名阶段",
            "stage_kind": stage_kind,
            "stage_title": title,
            "report_summary": summary,
            "engines": engines,
            "done_count": len(history),
            "remaining_count": len(remaining),
            "team_count": len(teams),
            "data": data,
        }
    )
    return info


def _stream_run(cmd: List[str], env: Dict[str, str]) -> Tuple[int, List[str]]:
    """以流式方式执行子分析脚本，实时输出日志并提取所有「报告已保存」路径。"""
    saved_reports: List[str] = []
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(PROJECT_DIR),
        env=env,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        if "报告已保存" in line:
            part = line.split("报告已保存", 1)[1].lstrip(":： \t").strip()
            if part:
                saved_reports.append(part)
    code = proc.wait()
    return code, saved_reports


def main():
    parser = argparse.ArgumentParser(description="KPL 免智能体阶段分析工具（自动识别赛段并输出报告）")
    parser.add_argument("stage_file", nargs="?", help="目标阶段 JSON 路径（缺省自动取 数据/ 最新文件）")
    parser.add_argument("--auto-commit", action="store_true", help="分析成功后自动 git commit 数据/ 目录变更")
    args = parser.parse_args()

    json_files = [p.resolve() for p in DATA_DIR.glob("*.json") if not p.name.startswith(".")]
    if args.stage_file:
        data_file = Path(args.stage_file).resolve()
        if not data_file.exists():
            print(f"[错误] 找不到指定的数据文件：{data_file}")
            sys.exit(1)
    else:
        if not json_files:
            print("[提示] 数据/ 根目录暂无进行中的赛事阶段 JSON（历史赛事已归档于 数据/历史赛事/）。")
            print("       请先通过录入工具或 sync_matches.py 创建新阶段文件。")
            sys.exit(1)
        data_file = max(json_files, key=lambda p: p.stat().st_mtime)

    # 1. 自动识别赛段 + 前置数据体检
    info = inspect_stage_file(data_file)
    print("=" * 64)
    print(f"KPL 阶段分析 - {info['event']} {info['stage']}")
    print(f"数据文件: {data_file.name}")
    print(f"自动识别: {info['stage_title']}")
    print(f"预计产出: {info['report_summary']}")
    print(f"赛程进度: 已完赛 {info['done_count']} 场 | 剩余 {info['remaining_count']} 场 | 参赛 {info['team_count']} 队")
    print("=" * 64)

    for w in info["warnings"]:
        print(f"[提示] {w}")
    if info["errors"]:
        for e in info["errors"]:
            print(f"[数据体检失败] {e}")
        sys.exit(1)

    data = info["data"]
    snapshot = load_snapshot()
    current_history = data.get("历史比赛结果", [])
    old_keys = {match_key(m) for m in snapshot.get("已分析比赛", [])}
    new_matches = [m for m in current_history if match_key(m) not in old_keys]

    # 构建队伍→组别映射（动态检测任意含"队伍"的组别键）
    groups = [
        k for k in data
        if k not in NON_STANDINGS_KEYS and isinstance(data[k], dict) and "队伍" in data[k]
    ]
    team_group = {name: g for g in groups for name in data[g]["队伍"]}

    if new_matches:
        affected = set()
        print(f"\n检测到 {len(new_matches)} 场新增比赛结果：")
        for m in new_matches:
            g = team_group.get(m.get("队伍1", ""), m.get("组别", "?"))
            affected.add(g)
            print(f"  {m.get('日期', '')} {m.get('队伍1', '')} {m.get('比分', '')} {m.get('队伍2', '')} ({g})")
        print(f"受影响组别: {', '.join(sorted(affected))}")
    else:
        print("\n无新增比赛结果，将按当前最新赛程刷新分析报告。")

    # 2. 按识别出的赛段顺序流式执行对应分析引擎
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    all_reports: List[str] = []
    for idx, (msg, script_name, use_stage_flag) in enumerate(info["engines"], 1):
        print(f"\n[{idx}/{len(info['engines'])}] {msg}")
        sys.stdout.flush()
        script = SCRIPT_DIR / script_name
        cmd = [sys.executable, str(script)]
        if use_stage_flag:
            cmd.append("--stage")
        cmd.append(str(data_file))
        code, saved = _stream_run(cmd, env)
        if code != 0:
            print(f"\n[错误] 引擎 {script_name} 执行失败（退出码 {code}），快照未更新。")
            sys.exit(code)
        all_reports.extend(saved)

    # 3. 更新快照并汇总本次生成的全部报告
    save_snapshot(current_history, data_file.name)
    print("\n" + "-" * 64)
    if all_reports:
        print(f"本次共生成 {len(all_reports)} 份报告：")
        for rpt in all_reports:
            print(f"  报告已保存: {rpt}")
    print("分析完成，快照已更新。")

    # 4. 可选：仅提交 数据/ 目录（默认关闭，避免误提交未完成的代码改动）
    if args.auto_commit:
        try:
            subprocess.run(["git", "add", "数据"], capture_output=True, cwd=str(PROJECT_DIR), timeout=10)
            subprocess.run(
                ["git", "commit", "-m", f"分析更新: {info['stage']} ({data_file.name})"],
                capture_output=True,
                cwd=str(PROJECT_DIR),
                timeout=10,
            )
            print("已自动提交 数据/ 目录变更。")
        except Exception as exc:
            print(f"[提示] 自动提交跳过：{exc}")


if __name__ == "__main__":
    main()
