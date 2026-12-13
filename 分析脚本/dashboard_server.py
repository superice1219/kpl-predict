#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 赛事数据看板本地 Web 服务（仅 Python 标准库，零第三方依赖）

功能：
- 提供暗夜电竞风单页前端（分析脚本/web/）
- 实时读取 数据/ 与 数据/历史赛事/，经由 data_loader / elo_engine / predictor 提供：
  1. 实时积分榜与晋级线
  2. 多战队 2024–2027 ELO 折线历史（支持按日期逐场与按届末走势）
  3. 全赛制自适应对阵图（常规赛交手矩阵 + 赛程 / 淘汰赛 Bracket）
  4. 自定义两队胜率与精确比分预测器（BO1/BO3/BO5/BO7/BO9）
  5. 报告中心（一键流式运行 kpl_analyze.py + 在线阅读 报告/*.md）

用法：
  python 分析脚本/dashboard_server.py [--port 8765] [--no-browser]
"""

import argparse
import json
import mimetypes
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
HISTORY_DIR = DATA_DIR / "历史赛事"
REPORT_DIR = PROJECT_DIR / "报告"
WEB_DIR = SCRIPT_DIR / "web"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import (  # noqa: E402
    HISTORY_DIR_NAME,
    KPLDataLoader,
    NON_STANDINGS_KEYS,
    canonical_event_key,
    infer_team_tiers,
)
from elo_engine import (  # noqa: E402
    EVENT_DECAY,
    EloEngine,
    SERIES_RHO,
    TIER_KGL,
    TIER_KPL,
    TIER_OTHER,
    map_win_prob,
)
from kpl_analyze import inspect_stage_file  # noqa: E402
from predictor import predict_series  # noqa: E402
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
    get_regular_promo_rules,
)
from tournament import extract_playoff_seeds  # noqa: E402


# ====== 后台分析任务管理（流式日志，线程安全） ======
_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}


def _start_analyze_job(stage_path: Path) -> str:
    job_id = uuid.uuid4().hex[:10]
    job = {
        "id": job_id,
        "stage_file": stage_path.name,
        "status": "running",
        "exit_code": None,
        "logs": [],
        "reports": [],
        "started_at": time.time(),
        "finished_at": None,
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    def _worker():
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        cmd = [sys.executable, str(SCRIPT_DIR / "kpl_analyze.py"), str(stage_path)]
        try:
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
                with _JOBS_LOCK:
                    job["logs"].append(line)
                    if "报告已保存" in line:
                        raw = line.split("报告已保存", 1)[1].lstrip(":： \t").strip()
                        if raw:
                            name = Path(raw).name
                            if name not in job["reports"]:
                                job["reports"].append(name)
            code = proc.wait()
            with _JOBS_LOCK:
                job["exit_code"] = code
                job["status"] = "done" if code == 0 else "error"
                job["finished_at"] = time.time()
        except Exception as exc:
            with _JOBS_LOCK:
                job["logs"].append(f"[错误] 启动分析失败：{exc}\n")
                job["exit_code"] = 1
                job["status"] = "error"
                job["finished_at"] = time.time()

    threading.Thread(target=_worker, daemon=True).start()
    return job_id


# ====== 阶段枚举与解析 ======
def _stage_id_for_path(p: Path) -> str:
    rel = p.resolve().relative_to(DATA_DIR.resolve())
    return rel.as_posix()


def _resolve_stage_id(stage_id: Optional[str]) -> Path:
    if not stage_id:
        stages = list_all_stages()
        if not stages:
            raise FileNotFoundError("数据目录中未找到任何赛事 JSON")
        return Path(stages[0]["abs_path"])
    candidate = (DATA_DIR / stage_id).resolve()
    if not str(candidate).startswith(str(DATA_DIR.resolve())) or not candidate.is_file():
        raise FileNotFoundError(f"无效的阶段标识：{stage_id}")
    return candidate


def list_all_stages() -> List[Dict[str, Any]]:
    """列出全部可选阶段：当前进行中阶段置顶，随后按时间倒序列出 2024–2026 历史归档。"""
    active: List[Tuple[float, Path]] = []
    if DATA_DIR.exists():
        for p in DATA_DIR.glob("*.json"):
            if not p.name.startswith("."):
                active.append((p.stat().st_mtime, p))
    active.sort(reverse=True)

    history: List[Path] = []
    if HISTORY_DIR.is_dir():
        history = sorted(
            [p for p in HISTORY_DIR.glob("*.json") if not p.name.startswith(".")],
            key=lambda p: p.name,
            reverse=True,
        )

    items: List[Dict[str, Any]] = []
    for _, p in active:
        info = inspect_stage_file(p)
        items.append({
            "id": _stage_id_for_path(p),
            "abs_path": str(p.resolve()),
            "category": "active",
            "event": info["event"],
            "stage": info["stage"],
            "stage_kind": info["stage_kind"],
            "stage_title": info["stage_title"],
            "report_summary": info["report_summary"],
            "done_count": info["done_count"],
            "remaining_count": info["remaining_count"],
            "team_count": info["team_count"],
            "errors": info["errors"],
            "warnings": info["warnings"],
        })
    for p in history:
        info = inspect_stage_file(p)
        items.append({
            "id": _stage_id_for_path(p),
            "abs_path": str(p.resolve()),
            "category": "history",
            "event": info["event"],
            "stage": info["stage"],
            "stage_kind": info["stage_kind"],
            "stage_title": info["stage_title"],
            "report_summary": info["report_summary"],
            "done_count": info["done_count"],
            "remaining_count": info["remaining_count"],
            "team_count": info["team_count"],
            "errors": info["errors"],
            "warnings": info["warnings"],
        })
    return items


# ====== ELO 全历史轨迹计算 ======
SHORT_EVENT_LABELS = {
    "2024:春季赛": "24春",
    "2024:夏季赛": "24夏",
    "2024:年度总决赛": "24年总",
    "2024:挑战者杯": "24挑杯",
    "2025:春季赛": "25春",
    "2025:夏季赛": "25夏",
    "2025:年度总决赛": "25年总",
    "2025:挑战者杯": "25挑杯",
    "2026:春季赛": "26春",
    "2026:挑战者杯": "26挑杯",
    "2026:夏季赛": "26夏",
    "2026:年度总决赛": "26年总",
    "2027:春季赛": "27春",
    "2027:挑战者杯": "27挑杯",
    "2027:夏季赛": "27夏",
    "2027:年度总决赛": "27年总",
}


def compute_elo_history_payload() -> Dict[str, Any]:
    """回放全部历史与现行阶段，输出各战队逐场 ELO 轨迹、届末快照与快捷分组预设。"""
    loader = KPLDataLoader(str(DATA_DIR))
    paths = loader.elo_stage_files(include_history=True)
    eng = EloEngine()
    prev_event: Optional[str] = None
    seen_matches = set()

    # 每支战队的逐场事件轨迹
    series_by_team: Dict[str, List[Dict[str, Any]]] = {}
    event_order: List[str] = []
    event_snapshots: Dict[str, Dict[str, float]] = {}
    event_dates: Dict[str, str] = {}
    presets: Dict[str, List[str]] = {}
    total_matches = 0

    for p in paths:
        data = loader.load(p)
        ev = data.get("赛事", "")
        ev_key = canonical_event_key(ev)
        prev_key = canonical_event_key(prev_event) if prev_event is not None else None

        # 换届软重置节点
        if prev_key is not None and ev_key != prev_key:
            first_dt = ""
            for key in ("历史比赛结果", "剩余赛程"):
                ds = [m.get("日期", "") for m in data.get(key, []) if m.get("日期")]
                if ds:
                    first_dt = min(ds)
                    break
            decay_dt = first_dt or data.get("数据日期", "")
            changes = eng.decay_for_new_event()
            for t, delta in changes.items():
                series_by_team.setdefault(t, []).append({
                    "date": decay_dt,
                    "event": ev_key,
                    "type": "decay",
                    "opp": f"换届软重置(×{eng.event_decay:g})",
                    "score": "",
                    "delta": round(delta, 1),
                    "elo": round(eng.elo[t], 1),
                })
        elif prev_key is None:
            eng.clear_streaks()

        tiers = infer_team_tiers(data)
        seen_t = set()
        for sec in data.values():
            if isinstance(sec, dict) and isinstance(sec.get("队伍"), list):
                seen_t.update(sec["队伍"])
        if isinstance(data.get("参赛队伍"), list):
            seen_t.update(data["参赛队伍"])
        for m in data.get("历史比赛结果", []):
            for k in ("队伍1", "队伍2"):
                if m.get(k):
                    seen_t.add(m[k])

        stage_start_dt = data.get("数据日期", "")
        hist_dates = [m.get("日期", "") for m in data.get("历史比赛结果", []) if m.get("日期")]
        if hist_dates:
            stage_start_dt = min(hist_dates)

        for n in seen_t:
            is_new = n not in eng.elo
            eng.seed(n, tier=tiers.get(n, TIER_KPL))
            if is_new:
                series_by_team.setdefault(n, []).append({
                    "date": stage_start_dt,
                    "event": ev_key,
                    "type": "init",
                    "opp": f"初始分({eng.tiers[n]})",
                    "score": "",
                    "delta": 0.0,
                    "elo": round(eng.elo[n], 1),
                })

        for m in sorted(data.get("历史比赛结果", []), key=lambda x: (x.get("日期", ""), x.get("时间", ""))):
            t1, t2 = m.get("队伍1", ""), m.get("队伍2", "")
            if t1 not in seen_t or t2 not in seen_t:
                continue
            sc = m.get("比分", "")
            if ":" not in sc:
                continue
            s1, s2 = (int(x) for x in sc.split(":"))
            if s1 == s2:
                continue
            pair = (t1, t2, f"{s1}:{s2}") if t1 <= t2 else (t2, t1, f"{s2}:{s1}")
            sig = (ev_key, m.get("日期", ""), pair[0], pair[1], pair[2])
            if sig in seen_matches:
                continue
            seen_matches.add(sig)
            r = eng.settle(t1, t2, s1, s2, m.get("日期", ""), ev, data.get("阶段", ""))
            total_matches += 1
            for side_t, opp_t, my_s, opp_s, delta in (
                (t1, t2, s1, s2, r["d1"]),
                (t2, t1, s2, s1, r["d2"]),
            ):
                series_by_team.setdefault(side_t, []).append({
                    "date": r["date"],
                    "event": ev_key,
                    "type": "match",
                    "opp": opp_t,
                    "score": f"{my_s}:{opp_s}",
                    "win": my_s > opp_s,
                    "delta": round(float(delta), 1),
                    "elo": round(eng.elo[side_t], 1),
                    "upset": bool(r["upset"]),
                })

        prev_event = ev
        if ev_key not in event_order:
            event_order.append(ev_key)
        event_snapshots[ev_key] = {t: round(v, 1) for t, v in eng.elo.items()}
        event_dates[ev_key] = max(hist_dates) if hist_dates else data.get("数据日期", "")

        # 提取当前最新活跃阶段（如 2027 春季赛第一轮）的分组作为快捷预设
        if p.parent.resolve() == DATA_DIR.resolve():
            ev_short = SHORT_EVENT_LABELS.get(ev_key, ev)
            for k, sec in data.items():
                if k not in NON_STANDINGS_KEYS and isinstance(sec, dict) and isinstance(sec.get("队伍"), list):
                    presets[f"{ev_short}·{k}"] = list(sec["队伍"])

    # 汇总所有战队元信息（按当前 ELO 降序）
    teams_meta = []
    for t, val in sorted(eng.elo.items(), key=lambda x: -x[1]):
        pts = series_by_team.get(t, [])
        match_pts = [x for x in pts if x["type"] == "match"]
        elos = [x["elo"] for x in pts] or [round(val, 1)]
        teams_meta.append({
            "name": t,
            "tier": eng.tiers.get(t, TIER_KPL),
            "elo": round(val, 1),
            "matches": len(match_pts),
            "wins": sum(1 for x in match_pts if x.get("win")),
            "peak": max(elos),
            "low": min(elos),
        })

    # 构建快捷预设：Top 5 在最前面
    kpl_top5 = [tm["name"] for tm in teams_meta if tm["tier"] == TIER_KPL][:5]
    ordered_presets = {"当前 Top 5": kpl_top5}
    for k, v in presets.items():
        ordered_presets[k] = v

    event_list = [
        {"key": k, "label": SHORT_EVENT_LABELS.get(k, k), "date": event_dates.get(k, "")}
        for k in event_order
    ]

    return {
        "total_matches": total_matches,
        "event_decay": EVENT_DECAY,
        "series_rho": SERIES_RHO,
        "events": event_list,
        "event_snapshots": event_snapshots,
        "teams": teams_meta,
        "series": series_by_team,
        "presets": ordered_presets,
    }


# ====== 指定阶段的积分榜 + 对阵图 + 赛程 ======
def _default_best_of(stage_kind: str) -> int:
    if stage_kind in (STAGE_SEAT_MATCH, STAGE_PLAYOFF, STAGE_FINALS_KNOCKOUT, STAGE_CHALLENGER_DOUBLE):
        return 7
    return 5


def _build_bracket_data(stage_kind: str, data: Dict[str, Any], elo: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """为淘汰赛 / 卡位赛构造前端可视化对阵树（Bracket）结构。"""
    history = data.get("历史比赛结果", [])
    remaining = data.get("剩余赛程", [])

    def _enrich_match(t1: str, t2: str, bo: int, done_item: Optional[Dict[str, Any]] = None,
                      rem_item: Optional[Dict[str, Any]] = None, title: str = "") -> Dict[str, Any]:
        card: Dict[str, Any] = {
            "title": title,
            "t1": t1 or "待定",
            "t2": t2 or "待定",
            "bo": bo,
            "status": "pending",
            "score": "",
            "date": "",
            "winner": "",
            "p1": None,
            "best_score": "",
        }
        if done_item:
            sc = done_item.get("比分", "")
            s1, s2 = (int(x) for x in sc.split(":")) if ":" in sc else (0, 0)
            card.update({
                "t1": done_item.get("队伍1", t1),
                "t2": done_item.get("队伍2", t2),
                "status": "done",
                "score": sc,
                "date": done_item.get("日期", ""),
                "winner": done_item.get("队伍1", "") if s1 > s2 else done_item.get("队伍2", ""),
            })
        elif rem_item:
            card["date"] = rem_item.get("日期", "")
            card["t1"] = rem_item.get("队伍1", t1) or "待定"
            card["t2"] = rem_item.get("队伍2", t2) or "待定"

        if card["t1"] != "待定" and card["t2"] != "待定":
            pred = predict_series(elo.get(card["t1"], 1500.0), elo.get(card["t2"], 1500.0), bo)
            card["p1"] = round(pred["p_a"] * 100, 1)
            card["best_score"] = pred["best"]["label"]
        return card

    if stage_kind == STAGE_SEAT_MATCH:
        sa_cards, ab_cards = [], []
        for m in history:
            grp = m.get("组别", "")
            c = _enrich_match(m.get("队伍1", ""), m.get("队伍2", ""), 7, done_item=m, title=grp or "卡位赛")
            (ab_cards if "AB" in grp else sa_cards).append(c)
        for m in remaining:
            grp = m.get("组别", "")
            c = _enrich_match(m.get("队伍1", ""), m.get("队伍2", ""), 7, rem_item=m, title=grp or "卡位赛")
            (ab_cards if "AB" in grp else sa_cards).append(c)
        return {
            "mode": "seat_match",
            "columns": [
                {"name": "SA 卡位赛（BO7 单败）", "matches": sa_cards},
                {"name": "AB 卡位赛（BO7 单败）", "matches": ab_cards},
            ],
        }

    if stage_kind in (STAGE_PLAYOFF, STAGE_FINALS_KNOCKOUT, STAGE_CHALLENGER_SINGLE, STAGE_CHALLENGER_DOUBLE):
        # 按组别/轮次字段自动归列展示 Bracket
        cols_map: Dict[str, List[Dict[str, Any]]] = {}
        bo_default = 7 if stage_kind != STAGE_CHALLENGER_SINGLE else 5
        for m in history:
            col = m.get("组别") or m.get("阶段") or "淘汰赛"
            bo = 9 if ("总决赛" in col and stage_kind == STAGE_CHALLENGER_DOUBLE) else bo_default
            cols_map.setdefault(col, []).append(_enrich_match(m.get("队伍1", ""), m.get("队伍2", ""), bo, done_item=m, title=col))
        for m in remaining:
            col = m.get("组别") or m.get("阶段") or "淘汰赛"
            bo = 9 if ("总决赛" in col and stage_kind == STAGE_CHALLENGER_DOUBLE) else bo_default
            cols_map.setdefault(col, []).append(_enrich_match(m.get("队伍1", ""), m.get("队伍2", ""), bo, rem_item=m, title=col))

        # 若季后赛尚无赛程但已填胜者组/败者组名单，自动生成首轮预设对阵
        if not cols_map and stage_kind == STAGE_PLAYOFF:
            try:
                wb, lb1, lb2 = extract_playoff_seeds(data)
                cols_map["胜者组首轮（BO7）"] = [
                    _enrich_match(wb[0], wb[3], 7, title="胜者组 G1"),
                    _enrich_match(wb[1], wb[2], 7, title="胜者组 G2"),
                ]
                cols_map["败者组首轮（BO7）"] = [
                    _enrich_match(lb1[0], lb1[3], 7, title="败者组 G1"),
                    _enrich_match(lb1[1], lb1[2], 7, title="败者组 G2"),
                ]
                cols_map["败者组次轮守擂"] = [
                    _enrich_match(lb2[0], "败者组G1胜者", 7, title="败者组次轮"),
                    _enrich_match(lb2[1], "败者组G2胜者", 7, title="败者组次轮"),
                ]
            except Exception:
                pass

        return {
            "mode": "knockout",
            "columns": [{"name": k, "matches": v} for k, v in cols_map.items()],
        }

    return None


def compute_stage_detail_payload(stage_id: Optional[str]) -> Dict[str, Any]:
    """返回指定阶段的完整视图数据：积分榜、交手矩阵、赛程列表与淘汰赛对阵树。"""
    target_path = _resolve_stage_id(stage_id)
    info = inspect_stage_file(target_path)
    loader = KPLDataLoader(str(DATA_DIR))
    eng = EloEngine()
    ratings, _ = loader.replay_elo(target_path, engine=eng, include_history=True)
    data = loader.load(target_path)

    stage_kind = info["stage_kind"]
    groups = loader.get_standings_groups()
    promo_rules = get_regular_promo_rules(stage_kind, groups) if groups else {}

    # 1. 积分榜（仅当存在积分组时计算）
    standings_out: Dict[str, List[Dict[str, Any]]] = {}
    if groups:
        computed = loader.compute_standings()
        for g in groups:
            rows = []
            for row in computed[g]:
                name = row["战队"]
                total = row["胜"] + row["负"]
                rows.append({
                    "rank": row["排名"],
                    "team": name,
                    "wins": row["胜"],
                    "losses": row["负"],
                    "win_rate": round(row["胜"] / total * 100, 1) if total else None,
                    "net": row["净胜分"],
                    "points": row["积分"],
                    "elo": round(eng.elo.get(name, ratings.get(name, 1500.0)), 1),
                    "tier": eng.tiers.get(name, TIER_KPL),
                    "promo": promo_rules.get(g, {}).get(row["排名"], ""),
                })
            standings_out[g] = rows
    else:
        # 淘汰赛 / 全赛季历史归档：输出参赛战队 ELO 排名总览表
        all_teams = sorted(
            ratings.keys(),
            key=lambda t: -eng.elo.get(t, ratings.get(t, 1500.0)),
        )
        # 顺带统计本文件内的胜负场次
        w_cnt: Dict[str, int] = {t: 0 for t in all_teams}
        l_cnt: Dict[str, int] = {t: 0 for t in all_teams}
        net_cnt: Dict[str, int] = {t: 0 for t in all_teams}
        for m in data.get("历史比赛结果", []):
            t1, t2, sc = m.get("队伍1", ""), m.get("队伍2", ""), m.get("比分", "")
            if ":" not in sc or t1 not in w_cnt or t2 not in w_cnt:
                continue
            s1, s2 = (int(x) for x in sc.split(":"))
            net_cnt[t1] += s1 - s2
            net_cnt[t2] += s2 - s1
            if s1 > s2:
                w_cnt[t1] += 1
                l_cnt[t2] += 1
            elif s2 > s1:
                w_cnt[t2] += 1
                l_cnt[t1] += 1
        rows = []
        for idx, name in enumerate(all_teams, 1):
            tot = w_cnt[name] + l_cnt[name]
            rows.append({
                "rank": idx,
                "team": name,
                "wins": w_cnt[name],
                "losses": l_cnt[name],
                "win_rate": round(w_cnt[name] / tot * 100, 1) if tot else None,
                "net": net_cnt[name],
                "points": w_cnt[name],
                "elo": round(eng.elo.get(name, ratings.get(name, 1500.0)), 1),
                "tier": eng.tiers.get(name, TIER_KPL),
                "promo": eng.tiers.get(name, TIER_KPL),
            })
        standings_out["参赛战队总览"] = rows

    # 2. 交手矩阵（适用于常规赛组内单循环）
    bo_default = _default_best_of(stage_kind)
    matrices: Dict[str, Dict[str, Any]] = {}
    if groups and stage_kind in (STAGE_REGULAR_R1, STAGE_REGULAR_R2, STAGE_REGULAR_R3):
        for g in groups:
            g_teams = [r["team"] for r in standings_out[g]]
            g_set = set(g_teams)
            cells: Dict[str, Dict[str, Any]] = {}
            for m in data.get("历史比赛结果", []):
                t1, t2, sc = m.get("队伍1", ""), m.get("队伍2", ""), m.get("比分", "")
                if t1 in g_set and t2 in g_set and ":" in sc:
                    s1, s2 = (int(x) for x in sc.split(":"))
                    cells[f"{t1}|{t2}"] = {"status": "done", "score": f"{s1}:{s2}", "win": s1 > s2, "date": m.get("日期", "")}
                    cells[f"{t2}|{t1}"] = {"status": "done", "score": f"{s2}:{s1}", "win": s2 > s1, "date": m.get("日期", "")}
            for t1 in g_teams:
                for t2 in g_teams:
                    if t1 == t2 or f"{t1}|{t2}" in cells:
                        continue
                    pred = predict_series(eng.elo.get(t1, 1500.0), eng.elo.get(t2, 1500.0), bo_default)
                    cells[f"{t1}|{t2}"] = {
                        "status": "pending",
                        "prob": round(pred["p_a"] * 100, 1),
                        "best": pred["best"]["label"],
                    }
            matrices[g] = {"teams": g_teams, "cells": cells}

    # 3. 完整赛程列表（已完赛 + 未开赛预测）
    matches_out: List[Dict[str, Any]] = []
    for m in data.get("历史比赛结果", []):
        t1, t2, sc = m.get("队伍1", ""), m.get("队伍2", ""), m.get("比分", "")
        s1, s2 = (int(x) for x in sc.split(":")) if ":" in sc else (0, 0)
        matches_out.append({
            "status": "done",
            "date": m.get("日期", ""),
            "time": m.get("时间", ""),
            "group": m.get("组别", ""),
            "t1": t1,
            "t2": t2,
            "score": sc,
            "winner": t1 if s1 > s2 else (t2 if s2 > s1 else ""),
            "p1": None,
            "best_score": "",
        })
    for m in data.get("剩余赛程", []):
        t1, t2 = m.get("队伍1", ""), m.get("队伍2", "")
        p1 = None
        best_sc = ""
        if t1 and t2 and "待定" not in t1 and "待定" not in t2:
            pred = predict_series(eng.elo.get(t1, 1500.0), eng.elo.get(t2, 1500.0), bo_default)
            p1 = round(pred["p_a"] * 100, 1)
            best_sc = pred["best"]["label"]
        matches_out.append({
            "status": "pending",
            "date": m.get("日期", ""),
            "time": m.get("时间", ""),
            "group": m.get("组别", ""),
            "t1": t1,
            "t2": t2,
            "score": "",
            "winner": "",
            "p1": p1,
            "best_score": best_sc,
        })

    # 4. 淘汰赛 / 卡位赛对阵树
    bracket = _build_bracket_data(stage_kind, data, eng.elo)

    return {
        "id": _stage_id_for_path(target_path),
        "category": "history" if target_path.parent.resolve() == HISTORY_DIR.resolve() else "active",
        "event": info["event"],
        "stage": info["stage"],
        "stage_kind": stage_kind,
        "stage_title": info["stage_title"],
        "report_summary": info["report_summary"],
        "data_date": data.get("数据日期", ""),
        "done_count": info["done_count"],
        "remaining_count": info["remaining_count"],
        "standings": standings_out,
        "matrices": matrices,
        "bracket": bracket,
        "matches": matches_out,
        "best_of": bo_default,
    }


# ====== 自定义两队预测 ======
def compute_head_to_head_predict(team_a: str, team_b: str, best_of: int) -> Dict[str, Any]:
    loader = KPLDataLoader(str(DATA_DIR))
    eng = EloEngine()
    loader.replay_elo(engine=eng, include_history=True)
    ea = eng.elo.get(team_a, 1500.0)
    eb = eng.elo.get(team_b, 1500.0)
    pred = predict_series(ea, eb, best_of)
    q_a = map_win_prob(ea, eb)

    outcomes = []
    for o in pred["outcomes"]:
        sa, sb = o["score"]
        outcomes.append({
            "winner": team_a if o["winner"] == "a" else team_b,
            "winner_side": o["winner"],
            "score": f"{sa}:{sb}",
            "prob": round(o["prob"] * 100, 2),
        })

    return {
        "team_a": team_a,
        "team_b": team_b,
        "elo_a": round(ea, 1),
        "elo_b": round(eb, 1),
        "tier_a": eng.tiers.get(team_a, TIER_KPL),
        "tier_b": eng.tiers.get(team_b, TIER_KPL),
        "best_of": best_of,
        "rho": SERIES_RHO,
        "map_prob_a": round(q_a * 100, 2),
        "map_prob_b": round((1.0 - q_a) * 100, 2),
        "series_prob_a": round(pred["p_a"] * 100, 2),
        "series_prob_b": round(pred["p_b"] * 100, 2),
        "best_label": pred["best"]["label"],
        "best_winner": team_a if pred["best"]["winner"] == "a" else team_b,
        "best_prob": round(pred["best"]["prob"] * 100, 2),
        "outcomes": outcomes,
    }


# ====== 报告列表与读取 ======
def list_reports() -> List[Dict[str, Any]]:
    if not REPORT_DIR.is_dir():
        return []
    files = sorted(
        [p for p in REPORT_DIR.glob("*.md") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out = []
    for p in files:
        st = p.stat()
        out.append({
            "name": p.name,
            "size": st.st_size,
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        })
    return out


def read_report_content(name: str) -> Dict[str, Any]:
    safe = Path(name).name
    target = (REPORT_DIR / safe).resolve()
    if not str(target).startswith(str(REPORT_DIR.resolve())) or not target.is_file():
        raise FileNotFoundError(f"报告不存在：{safe}")
    return {
        "name": target.name,
        "content": target.read_text(encoding="utf-8"),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(target.stat().st_mtime)),
    }


# ====== HTTP 处理器 ======
class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any):
        # 静默常规访问日志，仅保留错误输出，保持控制台整洁
        return

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, filepath: Path):
        if not filepath.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(str(filepath))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        body = filepath.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            if path == "/" or path == "/index.html":
                return self._send_file(WEB_DIR / "index.html")
            if path.startswith("/assets/"):
                rel = path[len("/assets/"):]
                candidate = (WEB_DIR / rel).resolve()
                if not str(candidate).startswith(str(WEB_DIR.resolve())):
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                return self._send_file(candidate)

            if path == "/api/stages":
                return self._send_json({"stages": list_all_stages()})
            if path == "/api/stage-detail":
                stage_id = qs.get("id", [None])[0]
                return self._send_json(compute_stage_detail_payload(stage_id))
            if path == "/api/elo-history":
                return self._send_json(compute_elo_history_payload())
            if path == "/api/predict":
                ta = qs.get("team_a", [""])[0]
                tb = qs.get("team_b", [""])[0]
                bo = int(qs.get("bo", ["5"])[0])
                if not ta or not tb or ta == tb:
                    return self._send_json({"error": "请选择两支不同的战队"}, HTTPStatus.BAD_REQUEST)
                return self._send_json(compute_head_to_head_predict(ta, tb, bo))
            if path == "/api/reports":
                return self._send_json({"reports": list_reports()})
            if path == "/api/report":
                name = qs.get("name", [""])[0]
                return self._send_json(read_report_content(name))
            if path == "/api/analyze/status":
                job_id = qs.get("job_id", [""])[0]
                offset = int(qs.get("offset", ["0"])[0])
                with _JOBS_LOCK:
                    job = _JOBS.get(job_id)
                    if not job:
                        return self._send_json({"error": "任务不存在"}, HTTPStatus.NOT_FOUND)
                    new_logs = job["logs"][offset:]
                    resp = {
                        "id": job["id"],
                        "status": job["status"],
                        "exit_code": job["exit_code"],
                        "offset": offset + len(new_logs),
                        "logs": "".join(new_logs),
                        "reports": list(job["reports"]),
                    }
                return self._send_json(resp)

            self.send_error(HTTPStatus.NOT_FOUND, "Unknown route")
        except FileNotFoundError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": f"服务内部错误：{exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/analyze":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8"))
            stage_id = body.get("stage_id")
            target = _resolve_stage_id(stage_id)
            job_id = _start_analyze_job(target)
            self._send_json({"job_id": job_id, "stage_file": target.name})
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)


def find_available_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def main():
    parser = argparse.ArgumentParser(description="启动 KPL 赛事数据看板本地 Web 服务")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765，占用时自动顺延）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    args = parser.parse_args()

    port = find_available_port(args.port)
    server = ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler)
    url = f"http://127.0.0.1:{port}"
    print("=" * 60)
    print(f"KPL 赛事数据看板已启动：{url}")
    print("按 Ctrl+C 停止服务（关闭本窗口也会停止服务）")
    print("=" * 60)
    sys.stdout.flush()

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n看板服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
