#!/usr/bin/env python3
"""
KPL数据分析工具 - 基于JSON数据的标准接口
"""

import json
import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple

from elo_engine import (
    EloEngine,
    TIER_KPL,
    TIER_KGL,
    TIER_OTHER,
)

GROUP_BONUS = {'S组': 100, 'A组': 0, 'B组': -100}  # 历史兼容常量（v3 起统一按赛道基线起步）
ELO_SNAPSHOT_VERSION = 4
HISTORY_DIR_NAME = "历史赛事"
EloMatch = Dict[str, object]
EloStage = Tuple[str, str, List[EloMatch]]

# 已知 K甲（KGL）战队名单（含 KPL 临时席位队）：
# 初始分 1400，无论参加 K甲/挑杯 还是持临时席位参加 KPL 正赛，换届均向 1400 回归
KNOWN_KGL_TEAMS = {
    '郑州MTG', 'MD', 'LTG',
    'BOA', 'XYG', '九江TKL', '常山UUG', '无锡TCG', '桐乡情久', '深圳KLG', 'SYG', 'WST',
}

# 非积分榜顶层键（淘汰赛/卡位赛/突围赛/历史归档元数据等不计入积分榜，但 ELO 照常结算）
NON_STANDINGS_KEYS = {
    '赛事', '阶段', '数据日期', '赛制说明', '剩余赛程', '历史比赛结果',
    '突围赛', '卡位赛', 'SA卡位赛', 'AB卡位赛', '单败淘汰赛', '双败淘汰赛', '淘汰赛',
    '参赛赛道', '参赛队伍', '队伍赛道', '来源',
}
# 非积分榜比赛组别标签
NON_STANDINGS_MATCH_GROUPS = {
    '突围赛', '卡位赛', 'SA卡位赛', 'AB卡位赛', '淘汰赛', '单败淘汰赛', '双败淘汰赛', '总决赛',
}


def canonical_event_key(event_name: str) -> str:
    """将同一届赛事的不同写法归一为标准键，用于精准判定换届边界。

    例如 "KPL 2026夏季赛" 与 "2026年KPL夏季赛" 均归一为 "2026:夏季赛"；
    无年份的自定义名称原样返回。
    """
    text = (event_name or "").strip()
    if not text:
        return ""
    m = re.search(r'(20\d{2})', text)
    if not m:
        return text
    year = m.group(1)
    for kind in ('春季赛', '夏季赛', '年度总决赛', '挑战者杯', '世界冠军杯'):
        if kind in text:
            return f"{year}:{kind}"
    return text


def infer_team_tiers(data: Dict[str, Any]) -> Dict[str, str]:
    """推断当前数据文件中各参赛队伍的赛道层级（KPL / K甲 / 其他）。"""
    explicit = data.get('队伍赛道')
    explicit_map = explicit if isinstance(explicit, dict) else {}

    event_name = data.get('赛事', '')
    is_challenger = '挑战者杯' in event_name

    teams: Set[str] = set()
    for section in data.values():
        if isinstance(section, dict) and isinstance(section.get('队伍'), list):
            teams.update(section['队伍'])
    if isinstance(data.get('参赛队伍'), list):
        teams.update(data['参赛队伍'])
    for m in data.get('历史比赛结果', []):
        if m.get('队伍1'):
            teams.add(m['队伍1'])
        if m.get('队伍2'):
            teams.add(m['队伍2'])

    tiers: Dict[str, str] = {}
    for t in teams:
        if t in explicit_map:
            tiers[t] = explicit_map[t]
        elif t in KNOWN_KGL_TEAMS:
            # K甲及持 KPL 临时席位的 K甲战队：统一按 K甲 基线（1400）起步与换届回归
            tiers[t] = TIER_KGL
        elif not is_challenger:
            tiers[t] = TIER_KPL
        else:
            tiers[t] = TIER_OTHER
    return tiers


class KPLDataLoader:
    """KPL数据加载器"""

    def __init__(self, data_dir: str = "数据"):
        self.data_dir = Path(data_dir)
        self.current_data = None

    def load_latest(self) -> Dict[str, Any]:
        """加载最新的赛事数据（优先 数据/ 根目录进行中阶段，若无则回退至 数据/历史赛事/ 最新归档）"""
        json_files = [f for f in self.data_dir.glob("*.json") if not f.name.startswith(".")]
        if not json_files:
            history_dir = self.data_dir / HISTORY_DIR_NAME
            if history_dir.is_dir():
                json_files = sorted(
                    [f for f in history_dir.glob("*.json") if not f.name.startswith(".")],
                    key=lambda f: f.name,
                )
                if json_files:
                    return self.load(json_files[-1])
            raise FileNotFoundError(f"在 {self.data_dir} 目录中未找到JSON数据文件")

        latest_file = max(json_files, key=lambda f: f.stat().st_mtime)
        return self.load(latest_file)

    def load(self, filepath: Any) -> Dict[str, Any]:
        """加载指定的JSON数据文件"""
        with open(filepath, 'r', encoding='utf-8') as f:
            self.current_data = json.load(f)
        return self.current_data

    def get_group_teams(self, group: str) -> List[str]:
        """获取指定组别的队伍名单"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        return self.current_data.get(group, {}).get('队伍', [])

    def get_standings_groups(self) -> List[str]:
        """动态识别当前数据中参与积分榜计算的组别键"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        return [
            k for k in self.current_data
            if k not in NON_STANDINGS_KEYS
            and isinstance(self.current_data[k], dict)
            and '队伍' in self.current_data[k]
        ]

    def get_team_group(self, team_name: str) -> Optional[str]:
        """获取指定战队的组别（动态适配任意组别结构）"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        for key, section in self.current_data.items():
            if isinstance(section, dict) and isinstance(section.get('队伍'), list):
                if team_name in section['队伍']:
                    return key
        return None

    def get_remaining_matches(self) -> List[Dict[str, Any]]:
        """获取剩余赛程"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        return self.current_data.get('剩余赛程', [])

    def get_match_history(self) -> List[Dict[str, Any]]:
        """获取历史比赛结果"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        return self.current_data.get('历史比赛结果', [])

    def get_rules(self) -> Dict[str, Any]:
        """获取赛制规则"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        return self.current_data.get('赛制说明', {})

    # ====== 从比赛结果自动计算积分榜 ======
    def compute_standings(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        从历史比赛结果自动计算各组积分、净胜分、排名。
        不依赖JSON中手填的积分字段，保证数据一致性。
        排序规则: 积分 → 净胜分 → 胜负关系(两两)
        """
        if not self.current_data:
            raise ValueError("请先加载数据")

        groups = self.get_standings_groups()

        # 1. 队伍→组别映射（来自各组队伍列表，不依赖比赛的组别标签）
        team_group = {}
        for g in groups:
            for name in self.current_data[g]['队伍']:
                team_group[name] = g

        # 初始化
        stats = {}   # {战队: {胜, 负, 净胜分, 积分}}
        h2h = {}     # {(组别, 胜者, 负者): 次数}
        for g in groups:
            for name in self.current_data[g]['队伍']:
                stats[name] = {'胜': 0, '负': 0, '净胜分': 0, '积分': 0}

        # 2. 计算战绩 + 记录胜负关系

        for m in self.current_data['历史比赛结果']:
            if m.get('组别') in NON_STANDINGS_MATCH_GROUPS:
                continue  # 淘汰赛/卡位赛不计积分榜
            home, away = m['队伍1'], m['队伍2']
            g_h = team_group.get(home)
            g_a = team_group.get(away)
            if not g_h or not g_a or g_h != g_a:
                continue  # 跳过跨组比赛

            scores = m['比分'].split(':')
            hs, as_ = int(scores[0]), int(scores[1])
            group = g_h

            for team in [home, away]:
                if team not in stats:
                    stats[team] = {'胜': 0, '负': 0, '净胜分': 0, '积分': 0}

            if hs > as_:
                winner, loser = home, away
            else:
                winner, loser = away, home

            stats[winner]['胜'] += 1
            stats[winner]['积分'] += 1
            stats[loser]['负'] += 1
            stats[home]['净胜分'] += hs - as_
            stats[away]['净胜分'] += as_ - hs

            h2h[(group, winner, loser)] = h2h.get((group, winner, loser), 0) + 1

        # 3. 各组排序：积分 → 净胜分 → 胜负关系
        result = {}
        for g in groups:
            team_names = list(self.current_data[g]['队伍'])
            # 基本排序
            team_names.sort(key=lambda n: (-stats[n]['积分'], -stats[n]['净胜分']))

            # 处理并列：两两胜负关系
            ranked = []
            i = 0
            while i < len(team_names):
                j = i + 1
                while j < len(team_names) \
                      and stats[team_names[j]]['积分'] == stats[team_names[i]]['积分'] \
                      and stats[team_names[j]]['净胜分'] == stats[team_names[i]]['净胜分']:
                    j += 1

                block = team_names[i:j]
                if len(block) == 2:
                    a, b = block
                    a_wins = h2h.get((g, a, b), 0)
                    b_wins = h2h.get((g, b, a), 0)
                    if b_wins > a_wins:
                        block = [b, a]
                elif len(block) > 2:
                    # 多人并列：按组内战绩 → 净胜分
                    within = {n: 0 for n in block}
                    for a in block:
                        for b in block:
                            if a != b:
                                within[a] += h2h.get((g, a, b), 0)
                    # JSON中的队伍顺序作为3+人并列的最终tiebreaker
                    order = {name: i for i, name in enumerate(self.current_data[g]['队伍'])}
                    block.sort(key=lambda n: (-within[n], -stats[n]['净胜分'], order.get(n, 99)))

                ranked.extend(block)
                i = j

            # 构建输出格式
            result[g] = []
            for rank, name in enumerate(ranked, 1):
                s = stats[name]
                result[g].append({
                    '排名': rank,
                    '战队': name,
                    '胜': s['胜'],
                    '负': s['负'],
                    '净胜分': s['净胜分'],
                    '积分': s['积分'],
                })

        return result

    def get_computed_standings(self, group: str) -> List[Dict[str, Any]]:
        """获取计算后的指定组别积分榜"""
        standings = self.compute_standings()
        return standings[group]

    def compute_elo_ratings(self, initial_elo: Dict[str, float] = None,
                            initial_streaks: Dict[str, Any] = None) -> Dict[str, float]:
        """
        从比赛历史逐场更新ELO评分（逐局得分率口径，公式见 elo_engine.py）。

        不看输赢，只看实际小局得分相对预期小局胜率的偏差：
        优势方 3:0 加分、3:1 约零变动、3:2 减分，劣势方对称；爆冷连击达到门槛后放大。

        initial_elo: 继承上一阶段的ELO（跨阶段使用）
        initial_streaks: 继承上一阶段的爆冷连击状态（带赛事名）；赛事不同会自动清零
        本阶段结束后的连击状态存于 self.last_streaks，供下一阶段继续继承
        """
        if not self.current_data:
            raise ValueError("请先加载数据")

        streaks = initial_streaks or {}
        engine = EloEngine(elo=initial_elo, streaks=streaks.get('队伍'))
        ratings, _ = self._settle_elo_stage(engine, streaks.get('赛事'))
        return ratings

    def elo_stage_files(self, *extra_files: Any, include_history: bool = True) -> List[Path]:
        """按首场比赛日期排列全部阶段（自动前置 数据/历史赛事/ 归档），尚无赛程时使用数据日期。"""
        history_paths: Set[Path] = set()
        history_dir = self.data_dir / HISTORY_DIR_NAME
        if include_history and history_dir.is_dir():
            history_paths = {
                p.resolve() for p in history_dir.glob('*.json') if not p.name.startswith('.')
            }
        root_paths = {
            p.resolve() for p in self.data_dir.glob('*.json') if not p.name.startswith('.')
        }
        explicit = [Path(p).resolve() for p in extra_files if p is not None]
        explicit_set = set(explicit)

        reader = KPLDataLoader(self.data_dir)
        ordered_history = sorted(
            history_paths.difference(explicit_set),
            key=lambda p: (p.name, p.stat().st_mtime_ns, str(p)),
        )
        ordered_root = sorted(
            root_paths.difference(explicit_set),
            key=lambda p: (p.stat().st_mtime_ns, str(p)),
        )
        stages = {}
        # 优先级：历史归档 < 数据/ 根目录 < 显式指定文件；同 (标准赛事键, 阶段) 高优先级覆盖低优先级。
        for path in ordered_history + ordered_root + explicit:
            data = reader.load(path)
            ev_key = canonical_event_key(data.get('赛事', ''))
            stage_name = data.get('阶段', '')
            identity = (ev_key, stage_name) if (ev_key and stage_name) else path
            stages[identity] = (path, data)

        def order(entry):
            path, data = entry
            dates = [m['日期'] for key in ('历史比赛结果', '剩余赛程')
                     for m in data.get(key, []) if m.get('日期')]
            data_date = data.get('数据日期', '')
            is_root = 0 if path in history_paths else 1
            return min(dates, default=data_date), data_date, is_root, path.name, str(path)

        return [path for path, _ in sorted(stages.values(), key=order)]

    def replay_elo(self, filepath: Any = None, *, previous_file: Any = None,
                   engine: Optional[EloEngine] = None,
                   include_history: bool = True) -> Tuple[Dict[str, float], List[EloStage]]:
        """回放到指定阶段，返回该阶段队伍评分与逐阶段结算明细；缺省回放所有阶段。

        默认 include_history=True，自动从 数据/历史赛事/（2024年起）按届回放并跨届软重置，
        再无缝衔接 数据/ 下的当前阶段（同赛事内不衰减，且按场次自动去重）。
        """
        paths = self.elo_stage_files(previous_file, filepath, include_history=include_history)
        if filepath is not None:
            paths = paths[:paths.index(Path(filepath).resolve()) + 1]

        engine = engine if engine is not None else EloEngine()
        event = None
        ratings = {}
        stages = []
        seen_matches: Set[Tuple[str, str, str, str, str]] = set()
        for path in paths:
            data = self.load(path)
            ratings, rows = self._settle_elo_stage(engine, event, seen_matches=seen_matches)
            event = data.get('赛事', '')
            stages.append((event, data.get('阶段', ''), rows))
        return ratings, stages

    def _settle_elo_stage(self, engine: EloEngine, previous_event: Optional[str],
                          seen_matches: Optional[Set[Tuple[str, str, str, str, str]]] = None
                          ) -> Tuple[Dict[str, float], List[EloMatch]]:
        event = self.current_data.get('赛事', '')
        stage = self.current_data.get('阶段', '')
        ev_key = canonical_event_key(event)
        prev_key = canonical_event_key(previous_event) if previous_event is not None else None

        if prev_key is not None and ev_key != prev_key:
            # 换届边界：KPL 与 K甲 全部已登记队伍向各自基线收缩，其他赛道不收缩，并清空连击
            engine.decay_for_new_event()
        elif prev_key is None:
            engine.clear_streaks()

        # 收集本阶段所有参赛队伍并识别赛道层级（KPL 1500 / K甲 1400 / 其他 1300）
        inferred_tiers = infer_team_tiers(self.current_data)
        teams: List[str] = []
        seen_teams: Set[str] = set()
        for section in self.current_data.values():
            if isinstance(section, dict) and isinstance(section.get('队伍'), list):
                for name in section['队伍']:
                    if name not in seen_teams:
                        seen_teams.add(name)
                        teams.append(name)
        if isinstance(self.current_data.get('参赛队伍'), list):
            for name in self.current_data['参赛队伍']:
                if name not in seen_teams:
                    seen_teams.add(name)
                    teams.append(name)
        for m in self.current_data.get('历史比赛结果', []):
            for key in ('队伍1', '队伍2'):
                name = m.get(key, '')
                if name and name not in seen_teams:
                    seen_teams.add(name)
                    teams.append(name)

        for name in teams:
            tier = inferred_tiers.get(name, TIER_KPL)
            # 若引擎中该队早已以更高赛道登记（如 KPL 队伍参加挑战者杯），seed 会自动保留 KPL
            engine.seed(name, tier=tier)

        rows = []
        for m in sorted(self.current_data.get('历史比赛结果', []),
                        key=lambda m: (m.get('日期', ''), m.get('时间', ''))):
            t1, t2 = m.get('队伍1', ''), m.get('队伍2', '')
            if t1 not in seen_teams or t2 not in seen_teams:
                continue

            score_str = m.get('比分', '')
            if ':' not in score_str:
                continue
            scores = score_str.split(':')
            s1, s2 = int(scores[0]), int(scores[1])
            if s1 == s2:
                continue

            # 跨文件场次去重（规范化双方顺序，避免主客队互换导致的重复结算）
            if seen_matches is not None:
                pair_sig = (t1, t2, f"{s1}:{s2}") if t1 <= t2 else (t2, t1, f"{s2}:{s1}")
                match_sig = (ev_key, m.get('日期', ''), pair_sig[0], pair_sig[1], pair_sig[2])
                if match_sig in seen_matches:
                    continue
                seen_matches.add(match_sig)

            rows.append(engine.settle(t1, t2, s1, s2, m.get('日期', ''), event, stage))

        # 只保留仍有连击的队伍，避免跨阶段传递无用状态
        self.last_streaks = {
            '赛事': event,
            '队伍': {t: list(v) for t, v in engine.streaks.items() if v != [0, 0]},
        }
        return {name: engine.elo[name] for name in teams}, rows

    # ====== 上次输出的 ELO 快照（报告里做"较上次"对比） ======
    def load_previous_elo(self) -> Dict[str, Any]:
        """读取上次输出保存的 ELO 快照；没有或文件损坏时返回空字典"""
        try:
            with open(self.data_dir / '.ELO快照.json', 'r', encoding='utf-8') as f:
                payload = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(payload, dict) or not isinstance(payload.get('ELO'), dict):
            return {}
        if payload.get('评分版本') != ELO_SNAPSHOT_VERSION:
            return {}
        return payload

    def save_elo_snapshot(self, elo: Dict[str, float]):
        """保存本次输出的 ELO，供下次报告对比"""
        if not self.current_data:
            raise ValueError("请先加载数据")
        matches = self.current_data.get('历史比赛结果', [])
        latest = max((m.get('日期', '') for m in matches), default='')
        payload = {
            '评分版本': ELO_SNAPSHOT_VERSION,
            '数据日期': latest or self.current_data.get('数据日期', ''),
            '赛事': self.current_data.get('赛事', ''),
            '阶段': self.current_data.get('阶段', ''),
            '分析日期': date.today().isoformat(),
            'ELO': {t: round(v, 1) for t, v in elo.items()},
        }
        with open(self.data_dir / '.ELO快照.json', 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def get_h2h_records(self) -> Dict[str, Dict]:
        """获取各组的胜负关系记录"""
        if not self.current_data:
            raise ValueError("请先加载数据")

        groups = self.get_standings_groups()
        team_group = {}
        for g in groups:
            for name in self.current_data[g]['队伍']:
                team_group[name] = g

        h2h = {g: {} for g in groups}
        for m in self.current_data['历史比赛结果']:
            if m.get('组别') in NON_STANDINGS_MATCH_GROUPS:
                continue  # 淘汰赛/卡位赛不计积分榜与胜负关系
            home, away = m['队伍1'], m['队伍2']
            g_h = team_group.get(home)
            g_a = team_group.get(away)
            if not g_h or not g_a or g_h != g_a:
                continue
            scores = m['比分'].split(':')
            hs, as_ = int(scores[0]), int(scores[1])
            if hs > as_:
                h2h[g_h][(home, away)] = h2h[g_h].get((home, away), 0) + 1
            else:
                h2h[g_a][(away, home)] = h2h[g_a].get((away, home), 0) + 1

        return h2h

    def print_group_standings(self, group: str):
        """打印指定组别的积分榜（自动计算）"""
        standings = self.compute_standings()[group]

        print(f"\n{group} 积分榜：")
        print(f"{'排名':<6} {'战队':<18} {'战绩':<10} {'胜率':<10} {'净胜分':<10} {'积分':<8}")
        print('-' * 62)

        for team in standings:
            total = team['胜'] + team['负']
            win_rate = team['胜'] / total if total > 0 else 0
            print(f"#{team['排名']:<5} {team['战队']:<18} {team['胜']}W-{team['负']}L{'':<4} "
                  f"{win_rate*100:.1f}%{'':<5} {team['净胜分']:<+10} {team['积分']}")

    def print_all_standings(self):
        """打印所有积分组别的积分榜（动态识别组别）"""
        for group in self.get_standings_groups():
            self.print_group_standings(group)

    def print_remaining_matches(self):
        """打印剩余赛程"""
        matches = self.get_remaining_matches()

        print(f"\n剩余赛程：")
        print(f"{'日期':<12} {'时间':<8} {'组别':<8} {'主队':<18} {'客队':<18} {'状态':<10}")
        print('-' * 74)

        for match in matches:
            print(f"{match['日期']:<12} {match['时间']:<8} {match['组别']:<8} "
                  f"{match['队伍1']:<18} {match['队伍2']:<18} {match['状态']:<10}")


def format_elo_delta(current: float, previous: Optional[float]) -> str:
    """报告里的"较上次"单元格：无历史为 —，四舍五入到整数后为 0 时显示 0"""
    if previous is None:
        return '—'
    d = round(current - previous)
    return f"{d:+d}" if d else '0'


def summarize_elo_changes(elo: Dict[str, float], prev_elo: Dict[str, float]) -> str:
    """生成"较上次输出"的一行摘要；没有共同队伍时返回空串"""
    diffs = {t: round(elo[t] - prev_elo[t]) for t in elo if t in prev_elo}
    if not diffs:
        return ''
    up = sum(1 for d in diffs.values() if d > 0)
    down = sum(1 for d in diffs.values() if d < 0)
    best = max(diffs.items(), key=lambda x: x[1])
    worst = min(diffs.items(), key=lambda x: x[1])
    if best[1] == 0 and worst[1] == 0:
        return f"全部 {len(diffs)} 队 ELO 未变"
    parts = []
    if best[1] > 0:
        parts.append(f"最大上升 {best[0]} {best[1]:+.0f}")
    if worst[1] < 0:
        parts.append(f"最大下降 {worst[0]} {worst[1]:+.0f}")
    return (f"上升 {up} / 下降 {down} / 持平 {len(diffs) - up - down}；"
            + "，".join(parts))


def main():
    """主函数 - 演示数据加载器的使用"""
    loader = KPLDataLoader()

    try:
        data = loader.load_latest()
        print("="*90)
        print(f"已加载数据：{data['赛事']} - {data['阶段']}")
        print(f"数据日期：{data['数据日期']}")
        print("="*90)

        # 打印所有积分榜
        loader.print_all_standings()

        # 打印剩余赛程
        loader.print_remaining_matches()

        # 打印赛制规则
        rules = loader.get_rules()
        print(f"\n赛制说明：")
        print(f"  常规赛：{rules.get('常规赛', 'N/A')}")
        print(f"  卡位赛规则：")
        for key, value in rules.get('卡位赛规则', {}).items():
            print(f"    {key}: {value}")

    except Exception as e:
        print(f"错误：{e}")


if __name__ == "__main__":
    main()
