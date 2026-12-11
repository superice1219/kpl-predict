#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KPL 历史赛事同步工具（2024 年起）

从 kplll.online API 拉取 2024–2026 四大赛事（春季赛/夏季赛/年度总决赛/挑战者杯）
已完赛对阵结果，按届归档到 数据/历史赛事/，供 ELO 跨届软重置引擎回放使用。

特点：
- 不修改 数据/ 根目录中已有的阶段文件，不干扰 kpl_analyze.py 增量分析流程
- 自动为 2026 夏季赛补齐 数据/ 中缺失的常规赛第一轮与卡位赛（同赛事名无缝衔接，按场次去重）
- 自动标注挑战者杯各队赛道层级（KPL / K甲 / 其他），确保跨届收缩规则精确执行

用法：
  python 分析脚本/sync_history.py
  python 分析脚本/sync_history.py --cache-dir <本地缓存目录>
"""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
HISTORY_DIR = DATA_DIR / "历史赛事"
sys.path.insert(0, str(SCRIPT_DIR))

from data_loader import KNOWN_KGL_TEAMS, canonical_event_key  # noqa: E402
from elo_engine import TIER_KGL, TIER_KPL, TIER_OTHER  # noqa: E402

API_BASE_URL = "https://kplll.online/api/matches?leagueId={league_id}"

# 2024–2026 四大赛事历史归档清单（按时间先后排列）
# (文件前缀, league_id, 标准赛事名, 阶段名, 是否为当前根目录赛事的前置补齐)
HISTORY_LEAGUES: List[Tuple[str, str, str, str, bool]] = [
    ("2024_01_KPL_2024春季赛", "20240001", "KPL 2024春季赛", "全赛季", False),
    ("2024_02_KPL_2024夏季赛", "20240002", "KPL 2024夏季赛", "全赛季", False),
    ("2024_03_KPL_2024年度总决赛", "20240003", "KPL 2024年度总决赛", "全赛季", False),
    ("2024_04_2024王者荣耀挑战者杯", "20240004", "2024王者荣耀挑战者杯", "全赛季", False),
    ("2025_01_KPL_2025春季赛", "20250001", "KPL 2025春季赛", "全赛季", False),
    ("2025_02_KPL_2025夏季赛", "20250002", "KPL 2025夏季赛", "全赛季", False),
    ("2025_03_KPL_2025年度总决赛", "4", "KPL 2025年度总决赛", "全赛季", False),
    ("2025_04_2025王者荣耀挑战者杯", "3", "2025王者荣耀挑战者杯", "全赛季", False),
    ("2026_01_KPL_2026春季赛", "1", "KPL 2026春季赛", "全赛季", False),
    ("2026_02_2026王者荣耀挑战者杯", "5", "2026王者荣耀挑战者杯", "全赛季", False),
    ("2026_03_KPL_2026夏季赛", "6", "KPL 2026夏季赛", "全赛季", False),
    ("2026_04_KPL_2026年度总决赛", "20260004", "KPL 2026年度总决赛", "全赛季", False),
]


def fetch_league_matches(league_id: str, cache_dir: Optional[Path] = None,
                         retries: int = 4, timeout: int = 25) -> List[Dict[str, Any]]:
    """从本地缓存或 kplll.online API 获取指定赛事的比赛列表（带重试）。"""
    if cache_dir is not None:
        cache_file = cache_dir / f"{league_id}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

    url = API_BASE_URL.format(league_id=league_id)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))["data"]
            if cache_dir is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                (cache_dir / f"{league_id}.json").write_text(
                    json.dumps(data, ensure_ascii=False), encoding="utf-8"
                )
            return data
        except Exception as err:
            last_err = err
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"拉取 leagueId={league_id} 失败: {last_err}")


def load_root_match_signatures(data_dir: Path) -> Dict[str, Set[Tuple[str, str, str, str]]]:
    """收集 数据/ 根目录中已有 JSON 的赛果签名，按标准赛事键分组，用于前置补齐去重。"""
    sigs_by_event: Dict[str, Set[Tuple[str, str, str, str]]] = {}
    for p in data_dir.glob("*.json"):
        if p.name.startswith("."):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        ev_key = canonical_event_key(data.get("赛事", ""))
        if not ev_key:
            continue
        bucket = sigs_by_event.setdefault(ev_key, set())
        for m in data.get("历史比赛结果", []):
            t1, t2 = m.get("队伍1", ""), m.get("队伍2", "")
            score = m.get("比分", "")
            if not (t1 and t2 and ":" in score):
                continue
            s1, s2 = score.split(":", 1)
            pair = (t1, t2, f"{s1}:{s2}") if t1 <= t2 else (t2, t1, f"{s2}:{s1}")
            bucket.add((m.get("日期", ""), pair[0], pair[1], pair[2]))
    return sigs_by_event


def convert_matches(raw_matches: List[Dict[str, Any]],
                    exclude_sigs: Optional[Set[Tuple[str, str, str, str]]] = None
                    ) -> List[Dict[str, Any]]:
    """将 API 原始赛果转换为项目标准 历史比赛结果 格式，按日期时间排序。"""
    rows: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str, str, str]] = set()
    for m in raw_matches:
        if m.get("status") != 2:
            continue
        t1_obj, t2_obj = m.get("team1"), m.get("team2")
        if not t1_obj or not t2_obj:
            continue
        w1, w2 = m.get("team1Wins"), m.get("team2Wins")
        if w1 is None or w2 is None or w1 == w2:
            continue
        t1, t2 = t1_obj["name"], t2_obj["name"]
        start = m.get("startTime") or ""
        date_str = start[:10]
        time_str = start[11:16] if len(start) >= 16 else ""
        score_str = f"{int(w1)}:{int(w2)}"

        pair = (t1, t2, f"{int(w1)}:{int(w2)}") if t1 <= t2 else (t2, t1, f"{int(w2)}:{int(w1)}")
        sig = (date_str, pair[0], pair[1], pair[2])
        if exclude_sigs and sig in exclude_sigs:
            continue
        if sig in seen:
            continue
        seen.add(sig)

        rows.append({
            "日期": date_str,
            "时间": time_str,
            "队伍1": t1,
            "队伍2": t2,
            "比分": score_str,
            "组别": (m.get("stageDesc") or "历史赛果").strip() or "历史赛果",
        })

    rows.sort(key=lambda r: (r["日期"], r["时间"], r["队伍1"], r["队伍2"]))
    return rows


def sync_all_history(data_dir: Path = DATA_DIR, cache_dir: Optional[Path] = None) -> List[Path]:
    """同步 2024–2026 历史赛事到 数据/历史赛事/ 目录。"""
    history_dir = data_dir / "历史赛事"
    history_dir.mkdir(parents=True, exist_ok=True)
    root_sigs = load_root_match_signatures(data_dir)

    seen_kpl_teams: Set[str] = set()
    written: List[Path] = []

    for prefix, league_id, event_name, stage_name, is_patch in HISTORY_LEAGUES:
        raw = fetch_league_matches(league_id, cache_dir=cache_dir)
        ev_key = canonical_event_key(event_name)
        exclude = root_sigs.get(ev_key) if is_patch else None
        matches = convert_matches(raw, exclude_sigs=exclude)
        if not matches:
            print(f"[跳过] {event_name} ({stage_name}): 无待归档赛果")
            continue

        teams = sorted({m["队伍1"] for m in matches} | {m["队伍2"] for m in matches})
        is_challenger = "挑战者杯" in event_name
        if not is_challenger:
            team_tiers = {
                t: (TIER_KGL if t in KNOWN_KGL_TEAMS else TIER_KPL)
                for t in teams
            }
            seen_kpl_teams.update(t for t, tr in team_tiers.items() if tr == TIER_KPL)
        else:
            team_tiers = {}
            for t in teams:
                if t in KNOWN_KGL_TEAMS:
                    team_tiers[t] = TIER_KGL
                elif t in seen_kpl_teams:
                    team_tiers[t] = TIER_KPL
                else:
                    team_tiers[t] = TIER_OTHER

        payload = {
            "赛事": event_name,
            "阶段": stage_name,
            "数据日期": matches[-1]["日期"],
            "来源": f"kplll.online (leagueId={league_id})",
            "参赛队伍": teams,
            "队伍赛道": team_tiers,
            "历史比赛结果": matches,
            "剩余赛程": [],
        }

        out_path = history_dir / f"{prefix}.json"
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(out_path)

        tier_counts = {
            TIER_KPL: sum(1 for v in team_tiers.values() if v == TIER_KPL),
            TIER_KGL: sum(1 for v in team_tiers.values() if v == TIER_KGL),
            TIER_OTHER: sum(1 for v in team_tiers.values() if v == TIER_OTHER),
        }
        print(
            f"[写入] {out_path.name}: {len(matches)}场 | {len(teams)}队 "
            f"(KPL={tier_counts[TIER_KPL]}, K甲={tier_counts[TIER_KGL]}, 其他={tier_counts[TIER_OTHER]}) | "
            f"{matches[0]['日期']} ~ {matches[-1]['日期']}"
        )

    return written


def main():
    parser = argparse.ArgumentParser(description="同步 2024–2026 KPL 历史赛事数据到 数据/历史赛事/")
    parser.add_argument("--data-dir", default=str(DATA_DIR), help="数据根目录（默认 数据/）")
    parser.add_argument("--cache-dir", default=None, help="可选 API 本地缓存目录")
    args = parser.parse_args()

    cache_path = Path(args.cache_dir) if args.cache_dir else None
    written = sync_all_history(Path(args.data_dir), cache_dir=cache_path)
    print(f"\n同步完成，共写入 {len(written)} 个历史赛事文件。")


if __name__ == "__main__":
    main()
