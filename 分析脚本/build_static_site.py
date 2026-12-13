#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 赛事数据看板静态站点构建脚本（供 GitHub Pages / 静态托管使用）

仅依赖 Python 标准库，直接复用 dashboard_server.py 的计算逻辑，
将全部阶段积分榜、对阵图/交手矩阵与 2024–2027 全历史 ELO 轨迹预生成为静态 JSON，
配合前端内置的同口径 Beta-Binomial 预测器，实现零后端公网访问。

用法：
  python 分析脚本/build_static_site.py [--out dist]
"""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
WEB_DIR = SCRIPT_DIR / "web"
sys.path.insert(0, str(SCRIPT_DIR))

from dashboard_server import (  # noqa: E402
    compute_elo_history_payload,
    compute_stage_detail_payload,
    list_all_stages,
)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def build_static_site(out_dir: Path, show_reports: bool = False) -> Dict[str, Any]:
    """构建完整静态站点到 out_dir。"""
    out_dir = out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)

    assets_dir = out_dir / "assets"
    data_dir = out_dir / "data"
    stages_dir = data_dir / "stages"
    assets_dir.mkdir(parents=True, exist_ok=True)
    stages_dir.mkdir(parents=True, exist_ok=True)

    # 1. 复制静态前端资源（styles.css / app.js）
    for asset_name in ("styles.css", "app.js"):
        src = WEB_DIR / asset_name
        if not src.is_file():
            raise FileNotFoundError(f"缺少前端资源文件：{src}")
        shutil.copy2(src, assets_dir / asset_name)

    # 2. 生成 stages.json 与各阶段明细 JSON（使用纯 ASCII 文件名，避免中文 URL 编码问题）
    raw_stages = list_all_stages()
    sanitized_stages = []
    stage_map: Dict[str, str] = {}

    for idx, st in enumerate(raw_stages):
        clean_item = {k: v for k, v in st.items() if k != "abs_path"}
        sanitized_stages.append(clean_item)

        stage_id = st["id"]
        rel_json = f"./data/stages/s{idx:03d}.json"
        stage_map[stage_id] = rel_json

        detail = compute_stage_detail_payload(stage_id)
        _write_json(stages_dir / f"s{idx:03d}.json", detail)

    _write_json(data_dir / "stages.json", {"stages": sanitized_stages})

    # 3. 生成全历史 ELO 轨迹 JSON
    elo_payload = compute_elo_history_payload()
    _write_json(data_dir / "elo-history.json", elo_payload)

    # 4. 生成静态模式配置脚本
    build_time = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    static_cfg = {
        "enabled": True,
        "showReports": bool(show_reports),
        "buildTime": build_time,
        "stageMap": stage_map,
    }
    cfg_js = (
        "window.__KPL_STATIC__ = "
        + json.dumps(static_cfg, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    (data_dir / "static-config.js").write_text(cfg_js, encoding="utf-8")

    # 5. 生成 index.html（在 app.js 之前注入 static-config.js）
    index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    script_tag = '<script src="./assets/app.js"></script>'
    if script_tag not in index_html:
        raise RuntimeError("index.html 中未找到预期的 app.js 脚本标签")
    injected = (
        '<script src="./data/static-config.js"></script>\n  '
        + script_tag
    )
    (out_dir / "index.html").write_text(
        index_html.replace(script_tag, injected, 1),
        encoding="utf-8",
    )

    # 6. 禁用 GitHub Pages 默认 Jekyll 处理
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "stages_count": len(sanitized_stages),
        "teams_count": len(elo_payload.get("teams", [])),
        "total_matches": elo_payload.get("total_matches", 0),
        "build_time": build_time,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 KPL 赛事数据看板静态站点")
    parser.add_argument(
        "--out",
        default=str(PROJECT_DIR / "dist"),
        help="输出目录（默认项目根目录下的 dist/）",
    )
    args = parser.parse_args()

    summary = build_static_site(Path(args.out), show_reports=False)
    print(
        f"[构建完成] 输出目录: {summary['out_dir']}\n"
        f"  阶段数量: {summary['stages_count']} | "
        f"战队数量: {summary['teams_count']} | "
        f"历史场次: {summary['total_matches']} | "
        f"构建时间: {summary['build_time']}"
    )


if __name__ == "__main__":
    main()
