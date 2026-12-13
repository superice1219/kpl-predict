#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一键构建并发布 KPL 赛事数据看板到 GitHub Pages（gh-pages 分支）

工作原理：
1. 调用 build_static_site.py 将最新数据与前端打包到临时目录
2. 在独立临时目录中初始化孤立提交，强制推送到 origin 的 gh-pages 分支
3. 全程不切换、不污染当前主分支工作区

用法：
  python 分析脚本/publish_pages.py [--remote origin] [--branch gh-pages]
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from build_static_site import build_static_site  # noqa: E402


def _run_git(args, cwd: Path) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败:\n{proc.stderr or proc.stdout}")
    return proc.stdout.strip()


def publish(remote: str = "origin", branch: str = "gh-pages") -> None:
    remote_url = _run_git(["remote", "get-url", remote], cwd=PROJECT_DIR)
    user_name = _run_git(["config", "user.name"], cwd=PROJECT_DIR) or "KPL Bot"
    user_email = _run_git(["config", "user.email"], cwd=PROJECT_DIR) or "kpl@local"

    tmp_root = Path(tempfile.mkdtemp(prefix="kpl_pages_"))
    try:
        summary = build_static_site(tmp_root, show_reports=False)
        print(
            f"[1/3] 静态构建完成：阶段 {summary['stages_count']} 个，"
            f"战队 {summary['teams_count']} 支，历史场次 {summary['total_matches']} 场"
        )

        _run_git(["init", "-b", branch], cwd=tmp_root)
        _run_git(["config", "user.name", user_name], cwd=tmp_root)
        _run_git(["config", "user.email", user_email], cwd=tmp_root)
        _run_git(["add", "-A"], cwd=tmp_root)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        _run_git(["commit", "-m", f"发布 KPL 公网看板 ({ts})"], cwd=tmp_root)

        print(f"[2/3] 正在推送到 {remote}/{branch} ...")
        _run_git(["push", "--force", remote_url, f"HEAD:refs/heads/{branch}"], cwd=tmp_root)
        print("[3/3] 推送成功！GitHub Pages 将在数十秒内自动生效。")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="一键发布 KPL 看板到 GitHub Pages")
    parser.add_argument("--remote", default="origin", help="Git 远端名称（默认 origin）")
    parser.add_argument("--branch", default="gh-pages", help="发布分支名称（默认 gh-pages）")
    args = parser.parse_args()
    publish(remote=args.remote, branch=args.branch)


if __name__ == "__main__":
    main()
