#!/usr/bin/env python3
"""
Git自动提交工具 - 数据变更后自动提交
"""

import subprocess
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


def auto_commit(message, paths=None):
    """自动提交变更到git。paths=None时提交所有变更。"""
    try:
        # 检查是否有变更
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, encoding='utf-8',
            cwd=str(PROJECT_DIR), errors='replace'
        )
        changes = [l for l in result.stdout.split('\n') if l.strip()]
        if not changes:
            return False  # 无变更，不提交

        # 暂存
        if paths:
            subprocess.run(["git", "add"] + paths,
                           capture_output=True, cwd=str(PROJECT_DIR))
        else:
            subprocess.run(["git", "add", "-A"],
                           capture_output=True, cwd=str(PROJECT_DIR))

        # 提交
        result = subprocess.run(
            ["git", "commit", "-m", message],
            capture_output=True, text=True, encoding='utf-8',
            cwd=str(PROJECT_DIR), errors='replace'
        )
        if result.returncode == 0:
            return True
        return False
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    msg = sys.argv[1] if len(sys.argv) > 1 else "自动提交"
    committed = auto_commit(msg)
    print("已提交" if committed else "无变更或提交失败")
