#!/usr/bin/env python3
"""
KPL赛程结果录入工具
可视化界面：选择数据文件、下拉选择队伍、输入比分、自动写入JSON
支持不同阶段的组别结构（一组/二组/三组、S/A/B组、无组别季后赛等）
"""

import json
import sys
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
from datetime import date

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"


class Match录入工具:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("KPL 赛程结果录入")
        self.root.geometry("700x750")
        self.root.resizable(False, False)

        self.data = None
        self.current_file = None
        self.groups = []       # 当前文件的组别列表
        self.all_teams = []    # 所有队伍

        self.build_ui()
        self.scan_files()

    # ===== 数据 =====

    def detect_groups(self):
        """从JSON动态检测组别和队伍"""
        self.groups = []
        self.all_teams = []
        if not self.data:
            return

        # 找所有含"队伍"列表的键作为组别
        GROUP_KEYWORDS = ["组", "小组", "分区", "半区"]
        SKIP_KEYS = {"赛事", "阶段", "数据日期", "赛制说明", "剩余赛程", "历史比赛结果"}

        for key in self.data:
            if key in SKIP_KEYS:
                continue
            val = self.data[key]
            if isinstance(val, dict) and "队伍" in val:
                self.groups.append(key)
                teams = val["队伍"]
                if isinstance(teams, list):
                    for t in teams:
                        name = t if isinstance(t, str) else t.get("战队", "")
                        if name:
                            self.all_teams.append(name)

        # 更新组别下拉
        if self.groups:
            self.combo_group["values"] = self.groups
            self.combo_group.current(0)
            self.group_frame.pack(fill="x", pady=2)
        else:
            self.group_frame.pack_forget()

        # 更新队伍下拉
        self.on_group_change()

    def scan_files(self):
        json_files = sorted(DATA_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        json_files = [f for f in json_files if not f.name.startswith(".")]
        self.file_list = json_files
        names = [f.name for f in json_files]
        self.combo_file["values"] = names
        if names:
            self.combo_file.current(0)
            self.load_selected_file()

    def load_selected_file(self):
        idx = self.combo_file.current()
        if idx < 0 or idx >= len(self.file_list):
            return
        self.current_file = self.file_list[idx]
        with open(self.current_file, 'r', encoding='utf-8') as f:
            self.data = json.load(f)
        self.var_info.set(f"{self.data.get('赛事', '')} {self.data.get('阶段', '')}  |  {self.data.get('数据日期', '')}")
        self.detect_groups()
        self.refresh_display()

    def on_file_change(self, event=None):
        self.load_selected_file()

    def save_data(self):
        with open(self.current_file, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        self._auto_git_commit()

    def _auto_git_commit(self):
        """保存数据后自动提交git（静默，失败不影响使用）"""
        try:
            import subprocess
            fname = self.current_file.name if self.current_file else "数据"
            subprocess.run(
                ["git", "add", "-A"],
                capture_output=True, cwd=str(PROJECT_DIR), timeout=10
            )
            subprocess.run(
                ["git", "commit", "-m", f"更新赛程数据: {fname}"],
                capture_output=True, cwd=str(PROJECT_DIR), timeout=10
            )
        except Exception:
            pass  # git不可用时静默跳过

    # ===== 从API同步赛程 =====
    def sync_schedule(self):
        """从 kplll.online API 同步当前阶段的赛程"""
        if not self.data:
            messagebox.showwarning("提示", "请先选择数据文件")
            return

        current_stage = self.data.get("阶段", "").strip()
        if not current_stage:
            messagebox.showwarning("提示", "当前文件没有阶段信息")
            return

        import urllib.request
        # 根据赛事名自动选择leagueId（支持春季赛/挑战者杯/夏季赛/年度总决赛）
        competition = self.data.get("赛事", "")
        if "年度总决赛" in competition or "年总" in competition:
            default_lid = "20260004"
        elif "挑战者杯" in competition or "挑杯" in competition:
            default_lid = "5"
        elif "春季赛" in competition:
            default_lid = "1"
        else:
            default_lid = "6"  # 夏季赛

        try:
            self.root.config(cursor="watch")
            self.root.update()

            # 先尝试默认leagueId，若阶段不匹配再搜索全部
            all_data = []
            for lid in [default_lid, "1", "3", "4", "5", "20260004"]:
                try:
                    url = f"https://kplll.online/api/matches?leagueId={lid}"
                    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        chunk = json.loads(resp.read().decode('utf-8'))['data']
                    all_data.extend(chunk)
                    # 检查该league是否有当前阶段
                    stages_in = {m.get('stageDesc') for m in chunk}
                    if any(current_stage == s or (s and (current_stage in s or s in current_stage))
                           for s in stages_in if s):
                        break  # 找到了就停
                except Exception:
                    continue

            api_data = all_data
        except Exception as e:
            messagebox.showerror("同步失败", f"无法连接API:\n{e}")
            return
        finally:
            self.root.config(cursor="")

        if not api_data:
            messagebox.showerror("同步失败", "API未返回数据")
            return

        # 检查API中是否有对应阶段
        api_stages = {}
        for m in api_data:
            s = m['stageDesc']
            if s:
                api_stages[s] = api_stages.get(s, 0) + 1

        # 阶段名匹配（当前文件阶段 vs API阶段）
        matched_stage = None
        for s in api_stages:
            if s == current_stage or current_stage in s or s in current_stage:
                matched_stage = s
                break

        if not matched_stage:
            msg = f"API中找不到与当前文件匹配的阶段\n\n当前文件阶段: {current_stage}\nAPI可用阶段: "
            msg += ", ".join(f"{s}({c}场)" for s, c in api_stages.items())
            messagebox.showwarning("阶段不匹配", msg)
            return

        if matched_stage != current_stage:
            if not messagebox.askyesno("阶段近似匹配",
                                       f"当前文件阶段: {current_stage}\n"
                                       f"API阶段: {matched_stage} ({api_stages[matched_stage]}场)\n\n"
                                       f"是否按API阶段同步？"):
                return

        matches = [m for m in api_data if m['stageDesc'] == matched_stage]

        # 构建队伍→组别映射（保留现有文件的队伍）
        team_group = {}
        for g in self.groups:
            for t in self.get_teams_for_group(g):
                team_group[t] = g
        # 补充API中出现的队伍
        for m in matches:
            for t in [m['team1']['name'], m['team2']['name']]:
                if t not in team_group:
                    team_group[t] = "S组"

        # 检查当前文件是否有已录入但API没有的结果（本地优先保护）
        local_history = self.data.get("历史比赛结果", [])
        api_finished = {
            f"{m['startTime'][:10]}|{m['team1']['name']}|{m['team2']['name']}"
            for m in matches if m['status'] == 2
        }
        local_not_in_api = [
            m for m in local_history
            if f"{m.get('日期','')}|{m.get('队伍1','')}|{m.get('队伍2','')}" not in api_finished
        ]

        # 确认同步
        new_history = [m for m in matches if m['status'] == 2]
        new_remaining = [m for m in matches if m['status'] != 2]
        msg = f"将同步 {matched_stage} 的数据:\n\n"
        msg += f"已完成: {len(new_history)}场\n"
        msg += f"未开始/进行中: {len(new_remaining)}场\n"
        if local_not_in_api:
            msg += f"\n⚠ 本地有{len(local_not_in_api)}场API中没有的结果（保留本地）"
        if not messagebox.askyesno("确认同步", msg):
            return

        # 生成新数据
        remaining = []
        history = list(local_not_in_api)  # 保留本地API没有的记录

        for m in matches:
            t1 = m['team1']['name']
            t2 = m['team2']['name']
            group = team_group.get(t1, "S组")
            date_str = m['startTime'][:10]

            if m['status'] == 2:
                history.append({
                    "日期": date_str,
                    "队伍1": t1,
                    "队伍2": t2,
                    "比分": f"{m['team1Wins']}:{m['team2Wins']}",
                    "组别": group
                })
            else:
                remaining.append({
                    "日期": date_str,
                    "时间": m['startTime'][11:16],
                    "组别": group,
                    "队伍1": t1,
                    "队伍2": t2,
                    "状态": "进行中" if m['status'] == 1 else "未开始"
                })

        # 去重（按 日期|队伍1|队伍2）
        seen = set()
        dedup_history = []
        for m in history:
            key = f"{m['日期']}|{m['队伍1']}|{m['队伍2']}"
            if key not in seen:
                seen.add(key)
                dedup_history.append(m)

        # 按日期排序
        remaining.sort(key=lambda m: m['日期'])
        dedup_history.sort(key=lambda m: m['日期'])

        self.data['剩余赛程'] = remaining
        self.data['历史比赛结果'] = dedup_history

        self.save_data()
        self.refresh_display()
        messagebox.showinfo("同步完成",
                            f"已同步 {matched_stage}\n"
                            f"剩余赛程: {len(remaining)}场\n"
                            f"历史结果: {len(dedup_history)}场")

    def new_stage(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("新建阶段数据")
        dialog.geometry("400x200")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        ttk.Label(dialog, text="赛事:").grid(row=0, column=0, padx=10, pady=5, sticky="e")
        var_comp = tk.StringVar(value="KPL 2026夏季赛")
        ttk.Entry(dialog, textvariable=var_comp, width=25).grid(row=0, column=1, padx=5, pady=5)

        ttk.Label(dialog, text="阶段:").grid(row=1, column=0, padx=10, pady=5, sticky="e")
        var_stage = tk.StringVar(value="常规赛第三轮")
        ttk.Entry(dialog, textvariable=var_stage, width=25).grid(row=1, column=1, padx=5, pady=5)

        ttk.Label(dialog, text="文件名:").grid(row=2, column=0, padx=10, pady=5, sticky="e")
        var_fname = tk.StringVar()
        ttk.Entry(dialog, textvariable=var_fname, width=25).grid(row=2, column=1, padx=5, pady=5)

        def auto_filename(*_):
            stage = var_stage.get().strip()
            if stage:
                var_fname.set(f"{stage.replace(' ', '_')}.json")
        var_stage.trace_add("write", auto_filename)
        auto_filename()

        def confirm():
            fname = var_fname.get().strip()
            if not fname:
                messagebox.showwarning("提示", "请输入文件名", parent=dialog)
                return
            if not fname.endswith(".json"):
                fname += ".json"
            template = {
                "赛事": var_comp.get().strip(),
                "阶段": var_stage.get().strip(),
                "数据日期": str(date.today()),
                "赛制说明": {},
                "剩余赛程": [],
                "历史比赛结果": []
            }
            new_file = DATA_DIR / fname
            with open(new_file, 'w', encoding='utf-8') as f:
                json.dump(template, f, ensure_ascii=False, indent=2)
            dialog.destroy()
            self.scan_files()
            for i, fp in enumerate(self.file_list):
                if fp == new_file:
                    self.combo_file.current(i)
                    self.load_selected_file()
                    break

        ttk.Button(dialog, text="创建", command=confirm).grid(row=3, column=0, columnspan=2, pady=15)

    # ===== 卡位赛与第三轮 =====

    def gen_playoffs(self):
        """根据当前积分榜生成卡位赛赛程"""
        if not self.data:
            messagebox.showwarning("提示", "请先选择数据文件")
            return

        # 检测组别
        groups = []
        SKIP = {"赛事", "阶段", "数据日期", "赛制说明", "剩余赛程", "历史比赛结果"}
        for key in self.data:
            if key not in SKIP and isinstance(self.data[key], dict) and "队伍" in self.data[key]:
                groups.append(key)

        if len(groups) < 2:
            messagebox.showwarning("提示", "需要至少2个组别才能生成卡位赛")
            return

        sys.path.insert(0, str(SCRIPT_DIR))
        from data_loader import KPLDataLoader
        loader = KPLDataLoader()
        loader.current_data = self.data
        computed = loader.compute_standings()

        # 确定卡位赛对阵
        s = computed.get("S组", [])
        a = computed.get("A组", [])
        b = computed.get("B组", [])

        playoff_matches = []

        if len(s) >= 6 and len(a) >= 6:
            # SA卡位赛: S5 vs A2, S6 vs A1
            playoff_matches.append({
                "日期": "", "组别": "卡位赛",
                "队伍1": s[4]["战队"], "队伍2": a[1]["战队"],
                "状态": "SA卡位赛1"
            })
            playoff_matches.append({
                "日期": "", "组别": "卡位赛",
                "队伍1": s[5]["战队"], "队伍2": a[0]["战队"],
                "状态": "SA卡位赛2"
            })

        if len(a) >= 6 and len(b) >= 2:
            # AB卡位赛: A5 vs B2, A6 vs B1
            playoff_matches.append({
                "日期": "", "组别": "卡位赛",
                "队伍1": a[4]["战队"], "队伍2": b[1]["战队"],
                "状态": "AB卡位赛1"
            })
            playoff_matches.append({
                "日期": "", "组别": "卡位赛",
                "队伍1": a[5]["战队"], "队伍2": b[0]["战队"],
                "状态": "AB卡位赛2"
            })

        if not playoff_matches:
            messagebox.showinfo("提示", "没有可生成的卡位赛")
            return

        # 检查是否已存在
        existing = [m for m in self.data.get("剩余赛程", []) if m.get("组别") == "卡位赛"]
        if existing:
            if not messagebox.askyesno("提示", f"已有{len(existing)}场卡位赛，是否重新生成？"):
                return
            self.data["剩余赛程"] = [m for m in self.data["剩余赛程"] if m.get("组别") != "卡位赛"]

        self.data["剩余赛程"].extend(playoff_matches)
        self.save_data()
        self.refresh_display()

        desc = "\n".join([f"  {m['状态']}: {m['队伍1']} vs {m['队伍2']}" for m in playoff_matches])
        messagebox.showinfo("已生成卡位赛赛程", desc)

    def gen_round3(self):
        """卡位赛全部结束后，生成第三轮SA组名单和赛程"""
        if not self.data:
            messagebox.showwarning("提示", "请先选择数据文件")
            return

        sys.path.insert(0, str(SCRIPT_DIR))
        from data_loader import KPLDataLoader
        loader = KPLDataLoader()
        loader.current_data = self.data
        computed = loader.compute_standings()

        s = computed.get("S组", [])
        a = computed.get("A组", [])
        b = computed.get("B组", [])

        # 找卡位赛结果
        history = self.data.get("历史比赛结果", [])
        playoff_results = [m for m in history if m.get("组别") == "卡位赛"]

        sa1 = [m for m in playoff_results if "S5" in m.get("状态", "") or
               (m.get("队伍1") == s[4]["战队"] if len(s) >= 5 else False)]
        sa2 = [m for m in playoff_results if "S6" in m.get("状态", "") or
               (m.get("队伍1") == s[5]["战队"] if len(s) >= 6 else False)]

        # 更通用的方式：通过队伍名匹配卡位赛结果
        s5, s6 = s[4]["战队"], s[5]["战队"]
        a1, a2 = a[0]["战队"], a[1]["战队"]
        a5, a6 = a[4]["战队"], a[5]["战队"]
        b1, b2 = b[0]["战队"], b[1]["战队"]

        def find_playoff_result(t1, t2):
            for m in playoff_results:
                teams = {m.get("队伍1", ""), m.get("队伍2", "")}
                if {t1, t2} == teams:
                    scores = m["比分"].split(":")
                    if int(scores[0]) > int(scores[1]):
                        return m["队伍1"], m["队伍2"]
                    else:
                        return m["队伍2"], m["队伍1"]
            return None, None

        sa1_winner, sa1_loser = find_playoff_result(s5, a2)
        sa2_winner, sa2_loser = find_playoff_result(s6, a1)
        ab1_winner, ab1_loser = find_playoff_result(a5, b2)
        ab2_winner, ab2_loser = find_playoff_result(a6, b1)

        if not all([sa1_winner, sa2_winner, ab1_winner, ab2_winner]):
            missing = []
            if not sa1_winner: missing.append(f"SA1: {s5} vs {a2}")
            if not sa2_winner: missing.append(f"SA2: {s6} vs {a1}")
            if not ab1_winner: missing.append(f"AB1: {a5} vs {b2}")
            if not ab2_winner: missing.append(f"AB2: {a6} vs {b1}")
            messagebox.showwarning("卡位赛未完成", f"以下比赛尚未录入：\n" + "\n".join(missing))
            return

        # 确定第三轮名单
        # S组: 前4名 + SA卡位赛2个胜者
        s_round3 = [s[0]["战队"], s[1]["战队"], s[2]["战队"], s[3]["战队"],
                    sa1_winner, sa2_winner]
        # A组: SA卡位赛2个败者 + A3/A4 + AB卡位赛2个胜者
        a_round3 = [sa1_loser, sa2_loser,
                    a[2]["战队"], a[3]["战队"],
                    ab1_winner, ab2_winner]

        # 确认
        msg = "第三轮名单：\n\nS组:\n"
        for t in s_round3:
            msg += f"  {t}\n"
        msg += "\nA组:\n"
        for t in a_round3:
            msg += f"  {t}\n"
        if not messagebox.askyesno("确认生成第三轮", msg):
            return

        # 生成赛程: 2 * C(6,2) = 30场（每组15场单循环BO5）
        def gen_schedule(teams, group):
            matches = []
            for i in range(len(teams)):
                for j in range(i + 1, len(teams)):
                    matches.append({
                        "日期": "", "时间": "", "组别": group,
                        "队伍1": teams[i], "队伍2": teams[j],
                        "状态": "未开始"
                    })
            return matches

        schedule = gen_schedule(s_round3, "S组") + gen_schedule(a_round3, "A组")

        # 混洗赛程（S/A交替）
        import random
        random.shuffle(schedule)

        round3 = {
            "赛事": self.data.get("赛事", "KPL 2026夏季赛"),
            "阶段": "常规赛第三轮",
            "数据日期": str(date.today()),
            "赛制说明": self.data.get("赛制说明", {}),
            "S组": {
                "队伍": s_round3,
                "晋级规则": "前4名直接晋级季后赛"
            },
            "A组": {
                "队伍": a_round3,
                "晋级规则": "后2名淘汰"
            },
            "剩余赛程": schedule,
            "历史比赛结果": []
        }

        fname = f"{self.data.get('赛事', '赛事').replace(' ', '_')}_常规赛第三轮.json"
        out_file = DATA_DIR / fname
        with open(out_file, 'w', encoding='utf-8') as f:
            json.dump(round3, f, ensure_ascii=False, indent=2)

        self.scan_files()
        messagebox.showinfo("成功",
                            f"第三轮数据已生成：\n{out_file.name}\n\n"
                            f"S组: {', '.join(s_round3)}\n"
                            f"A组: {', '.join(a_round3)}\n"
                            f"赛程: {len(schedule)}场")

    # ===== UI =====

    def build_ui(self):
        # 文件选择
        frame_file = ttk.Frame(self.root)
        frame_file.pack(fill="x", padx=10, pady=(10, 2))
        ttk.Label(frame_file, text="数据文件:").pack(side="left")
        self.combo_file = ttk.Combobox(frame_file, width=35, state="readonly")
        self.combo_file.pack(side="left", padx=5)
        self.combo_file.bind("<<ComboboxSelected>>", self.on_file_change)
        ttk.Button(frame_file, text="新建阶段", command=self.new_stage).pack(side="left", padx=5)
        ttk.Button(frame_file, text="同步赛程", command=self.sync_schedule).pack(side="left", padx=5)
        self.var_info = tk.StringVar()
        ttk.Label(frame_file, textvariable=self.var_info, foreground="gray").pack(side="left", padx=10)

        # 录入区
        frame_input = ttk.LabelFrame(self.root, text="录入比赛结果", padding=12)
        frame_input.pack(fill="x", padx=10, pady=5)

        # 日期
        row0 = ttk.Frame(frame_input)
        row0.pack(fill="x", pady=2)
        ttk.Label(row0, text="日期:").pack(side="left")
        self.var_year = tk.StringVar(value=str(date.today().year))
        self.var_month = tk.StringVar(value=str(date.today().month))
        self.var_day = tk.StringVar(value=str(date.today().day))
        ttk.Spinbox(row0, from_=2020, to=2030, width=5,
                     textvariable=self.var_year).pack(side="left", padx=1)
        ttk.Label(row0, text="-").pack(side="left")
        ttk.Spinbox(row0, from_=1, to=12, width=3,
                     textvariable=self.var_month).pack(side="left", padx=1)
        ttk.Label(row0, text="-").pack(side="left")
        ttk.Spinbox(row0, from_=1, to=31, width=3,
                     textvariable=self.var_day).pack(side="left", padx=1)
        ttk.Button(row0, text="今天", width=4, command=self._set_today).pack(side="left", padx=5)

        # 组别（动态显示/隐藏）
        self.group_frame = ttk.Frame(frame_input)
        self.group_frame.pack(fill="x", pady=2)
        ttk.Label(self.group_frame, text="组别:").pack(side="left")
        self.var_group = tk.StringVar()
        self.combo_group = ttk.Combobox(self.group_frame, textvariable=self.var_group, width=10, state="readonly")
        self.combo_group.pack(side="left", padx=5)
        self.combo_group.bind("<<ComboboxSelected>>", self.on_group_change)

        # 赛制
        ttk.Label(self.group_frame, text="赛制:").pack(side="left", padx=(15, 0))
        self.var_format = tk.StringVar(value="BO5")
        self.combo_format = ttk.Combobox(self.group_frame, textvariable=self.var_format,
                                         values=["BO3", "BO5", "BO7", "BO9"], width=6, state="readonly")
        self.combo_format.pack(side="left", padx=5)

        # 队伍1 + 比分
        row1 = ttk.Frame(frame_input)
        row1.pack(fill="x", pady=2)
        ttk.Label(row1, text="队伍1:").pack(side="left")
        self.var_team1 = tk.StringVar()
        self.combo_team1 = ttk.Combobox(row1, textvariable=self.var_team1, width=18)
        self.combo_team1.pack(side="left", padx=5)
        ttk.Label(row1, text="比分:").pack(side="left", padx=(20, 0))
        self.var_score1 = tk.StringVar(value="3")
        ttk.Spinbox(row1, from_=0, to=5, width=3, textvariable=self.var_score1).pack(side="left", padx=2)
        ttk.Label(row1, text=":").pack(side="left")
        self.var_score2 = tk.StringVar(value="0")
        ttk.Spinbox(row1, from_=0, to=5, width=3, textvariable=self.var_score2).pack(side="left", padx=2)

        # 队伍2
        row2 = ttk.Frame(frame_input)
        row2.pack(fill="x", pady=2)
        ttk.Label(row2, text="队伍2:").pack(side="left")
        self.var_team2 = tk.StringVar()
        self.combo_team2 = ttk.Combobox(row2, textvariable=self.var_team2, width=18)
        self.combo_team2.pack(side="left", padx=5)

        # 按钮
        row3 = ttk.Frame(frame_input)
        row3.pack(fill="x", pady=(8, 0))
        ttk.Button(row3, text="录入并保存", command=self.录入比赛).pack(side="left", padx=5)
        ttk.Button(row3, text="撤销最后一条", command=self.撤销最后).pack(side="left", padx=5)

        # 剩余赛程
        frame_remaining = ttk.LabelFrame(self.root, text="剩余赛程（双击快速填入）", padding=8)
        frame_remaining.pack(fill="both", padx=10, pady=5, expand=False)

        search_frame = ttk.Frame(frame_remaining)
        search_frame.pack(fill="x", pady=(0, 4))
        ttk.Label(search_frame, text="搜索:").pack(side="left")
        self.var_search = tk.StringVar()
        self.var_search.trace_add("write", lambda *_: self.filter_remaining())
        ttk.Entry(search_frame, textvariable=self.var_search, width=20).pack(side="left", padx=4)
        ttk.Button(search_frame, text="清空", width=4,
                   command=lambda: self.var_search.set("")).pack(side="left")
        ttk.Button(search_frame, text="批量修改", command=self.batch_edit_remaining).pack(side="left", padx=10)

        self.tree_remaining = ttk.Treeview(frame_remaining,
                                            columns=("日期", "组别", "赛制", "队伍1", "队伍2"),
                                            show="headings", height=5)
        self.sort_remaining_col = None
        self.sort_remaining_reverse = False
        for col, w in [("日期", 14), ("组别", 8), ("赛制", 6), ("队伍1", 18), ("队伍2", 18)]:
            self.tree_remaining.heading(col, text=col,
                                        command=lambda c=col: self.sort_remaining(c))
            self.tree_remaining.column(col, width=w * 7, anchor="center")
        self.tree_remaining.pack(fill="x")
        self.tree_remaining.bind("<Double-1>", self.on_remaining_click)

        # 剩余赛程右键菜单
        self.ctx_remaining = tk.Menu(self.root, tearoff=0)
        self.ctx_remaining.add_command(label="编辑日期", command=self.edit_remaining)
        self.ctx_remaining.add_command(label="删除", command=self.delete_remaining)
        self.tree_remaining.bind("<Button-3>", self.show_ctx_remaining)

        # 历史记录
        frame_history = ttk.LabelFrame(self.root, text="已录入比赛结果", padding=8)
        frame_history.pack(fill="both", padx=10, pady=(5, 10), expand=True)
        self.tree_history = ttk.Treeview(frame_history,
                                          columns=("日期", "组别", "队伍1", "比分", "队伍2"),
                                          show="headings", height=15)
        self.sort_col = None
        self.sort_reverse = False
        for col, w in [("日期", 14), ("组别", 8), ("队伍1", 16), ("比分", 8), ("队伍2", 16)]:
            self.tree_history.heading(col, text=col,
                                      command=lambda c=col: self.sort_history(c))
            self.tree_history.column(col, width=w * 7, anchor="center")
        scrollbar = ttk.Scrollbar(frame_history, orient="vertical", command=self.tree_history.yview)
        self.tree_history.configure(yscrollcommand=scrollbar.set)
        self.tree_history.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree_history.bind("<Double-1>", self.edit_entry)

        # 右键菜单
        self.ctx_menu = tk.Menu(self.root, tearoff=0)
        self.ctx_menu.add_command(label="编辑", command=lambda: self.edit_entry(None))
        self.ctx_menu.add_command(label="删除", command=self.delete_entry)
        self.tree_history.bind("<Button-3>", self.show_ctx_menu)

    # ===== 剩余赛程编辑 =====

    def show_ctx_remaining(self, event):
        row = self.tree_remaining.identify_row(event.y)
        if row:
            self.tree_remaining.selection_set(row)
            self.ctx_remaining.post(event.x_root, event.y_root)

    def _get_selected_remaining(self):
        sel = self.tree_remaining.selection()
        if not sel:
            return None
        vals = self.tree_remaining.item(sel[0])["values"]
        # 列顺序: 日期, 组别, 赛制, 队伍1, 队伍2
        for i, m in enumerate(self.data.get("剩余赛程", [])):
            if (str(m.get("日期", "")) == str(vals[0]) and
                str(m.get("组别", "")) == str(vals[1]) and
                str(m.get("队伍1", "")) == str(vals[3]) and
                str(m.get("队伍2", "")) == str(vals[4])):
                return i, m
        return None

    def edit_remaining(self):
        result = self._get_selected_remaining()
        if not result:
            messagebox.showinfo("提示", "请先选中一条赛程")
            return
        idx, match = result

        dlg = tk.Toplevel(self.root)
        dlg.title("编辑赛程")
        dlg.geometry("300x140")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(dlg, text=f"{match.get('队伍1', '')} vs {match.get('队伍2', '')}",
                  font=("", 11, "bold")).grid(row=0, column=0, columnspan=2, padx=10, pady=8)

        ttk.Label(dlg, text="日期:").grid(row=1, column=0, padx=10, pady=4, sticky="e")
        date_frame = ttk.Frame(dlg)
        date_frame.grid(row=1, column=1, padx=5, pady=4, sticky="w")
        parts = match.get("日期", str(date.today())).split("-")
        dv_y = tk.StringVar(value=parts[0] if len(parts)==3 else str(date.today().year))
        dv_m = tk.StringVar(value=str(int(parts[1])) if len(parts)==3 else str(date.today().month))
        dv_d = tk.StringVar(value=str(int(parts[2])) if len(parts)==3 else str(date.today().day))
        ttk.Spinbox(date_frame, from_=2020, to=2030, width=5, textvariable=dv_y).pack(side="left")
        ttk.Label(date_frame, text="-").pack(side="left")
        ttk.Spinbox(date_frame, from_=1, to=12, width=3, textvariable=dv_m).pack(side="left")
        ttk.Label(date_frame, text="-").pack(side="left")
        ttk.Spinbox(date_frame, from_=1, to=31, width=3, textvariable=dv_d).pack(side="left")

        def save():
            new_dt = f"{dv_y.get()}-{int(dv_m.get()):02d}-{int(dv_d.get()):02d}"
            self.data["剩余赛程"][idx]["日期"] = new_dt
            self.save_data()
            self.refresh_display()
            dlg.destroy()

        ttk.Button(dlg, text="保存", command=save).grid(row=2, column=0, columnspan=2, pady=12)

    def delete_remaining(self):
        result = self._get_selected_remaining()
        if not result:
            messagebox.showinfo("提示", "请先选中一条赛程")
            return
        idx, match = result
        if not messagebox.askyesno("确认删除",
                                    f"删除: {match.get('队伍1', '')} vs {match.get('队伍2', '')}?"):
            return
        self.data["剩余赛程"].pop(idx)
        self.save_data()
        self.refresh_display()

    # ===== 历史记录编辑 =====

    def _get_date(self):
        return f"{self.var_year.get()}-{int(self.var_month.get()):02d}-{int(self.var_day.get()):02d}"

    def _set_date(self, dt_str):
        parts = dt_str.split("-")
        if len(parts) == 3:
            self.var_year.set(parts[0])
            self.var_month.set(str(int(parts[1])))
            self.var_day.set(str(int(parts[2])))

    def _set_today(self):
        today = date.today()
        self.var_year.set(str(today.year))
        self.var_month.set(str(today.month))
        self.var_day.set(str(today.day))

    def get_teams_for_group(self, group):
        if not self.data or not group:
            return self.all_teams
        group_data = self.data.get(group, {})
        teams = group_data.get("队伍", [])
        return [t if isinstance(t, str) else t.get("战队", "") for t in teams]

    def on_group_change(self, event=None):
        group = self.var_group.get()
        if group:
            teams = self.get_teams_for_group(group)
        else:
            teams = self.all_teams
        self.combo_team1["values"] = teams
        self.combo_team2["values"] = teams
        if self.var_team1.get() not in teams:
            self.var_team1.set("")
        if self.var_team2.get() not in teams:
            self.var_team2.set("")

    def on_remaining_click(self, event):
        sel = self.tree_remaining.selection()
        if not sel:
            return
        vals = self.tree_remaining.item(sel[0])["values"]
        self._set_date(vals[0])
        group = vals[1]
        if group and self.groups:
            self.var_group.set(group)
            self.on_group_change()
        fmt = vals[2]
        if fmt:
            self.var_format.set(fmt)
        self.var_team1.set(vals[3])
        self.var_team2.set(vals[4])
        self.var_score1.set("3")
        self.var_score2.set("0")

    def 录入比赛(self):
        if not self.data:
            messagebox.showwarning("提示", "请先选择数据文件")
            return

        t1 = self.var_team1.get().strip()
        t2 = self.var_team2.get().strip()
        s1 = self.var_score1.get().strip()
        s2 = self.var_score2.get().strip()
        dt = self._get_date()
        group = self.var_group.get().strip() if self.groups else ""
        fmt = self.var_format.get().strip() if hasattr(self, 'var_format') else "BO5"

        if not t1 or not t2:
            messagebox.showwarning("提示", "请选择两支队伍")
            return
        if t1 == t2:
            messagebox.showwarning("提示", "两支队伍不能相同")
            return
        if not s1.isdigit() or not s2.isdigit():
            messagebox.showwarning("提示", "比分必须为数字")
            return
        if int(s1) == int(s2):
            messagebox.showwarning("提示", "比赛不能平局")
            return
        s1, s2 = int(s1), int(s2)
        win_needed = {"BO3": 2, "BO5": 3, "BO7": 4, "BO9": 5}.get(fmt, 3)
        if max(s1, s2) < win_needed or max(s1, s2) > 5:
            messagebox.showwarning("提示", f"{fmt}比分不合法（需要{win_needed}胜）")
            return

        score_str = f"{s1}:{s2}"
        winner = t1 if s1 > s2 else t2
        msg = f"{dt}\n{t1} {score_str} {t2}\n胜者: {winner}"
        if group:
            msg = f"{dt} {group}\n{t1} {score_str} {t2}\n胜者: {winner}"
        if not messagebox.askyesno("确认", msg):
            return

        result = {"日期": dt, "队伍1": t1, "队伍2": t2, "比分": score_str}
        if group:
            result["组别"] = group
        if fmt:
            result["赛制"] = fmt
        self.data["历史比赛结果"].append(result)

        self.data["剩余赛程"] = [
            m for m in self.data["剩余赛程"]
            if not (m.get("队伍1") == t1 and m.get("队伍2") == t2 and m.get("日期") == dt)
        ]

        self.save_data()
        self.refresh_display()
        messagebox.showinfo("成功", f"已录入: {t1} {score_str} {t2}")

    def 撤销最后(self):
        if not self.data:
            return
        history = self.data["历史比赛结果"]
        if not history:
            messagebox.showinfo("提示", "没有可撤销的记录")
            return
        last = history[-1]
        if not messagebox.askyesno("确认撤销",
                                    f"撤销: {last['队伍1']} {last['比分']} {last['队伍2']}?"):
            return
        restore = {
            "日期": last["日期"], "时间": "",
            "队伍1": last["队伍1"], "队伍2": last["队伍2"], "状态": "未开始"
        }
        if "组别" in last:
            restore["组别"] = last["组别"]
        if "赛制" in last:
            restore["赛制"] = last["赛制"]
        self.data["剩余赛程"].append(restore)
        history.pop()
        self.save_data()
        self.refresh_display()

    def _get_selected_history_idx(self):
        """获取当前选中的历史记录在self.history_data中的索引"""
        sel = self.tree_history.selection()
        if not sel:
            return None
        vals = self.tree_history.item(sel[0])["values"]
        for i, m in enumerate(self.history_data):
            if (str(m.get("日期", "")) == str(vals[0]) and
                str(m.get("队伍1", "")) == str(vals[2]) and
                str(m.get("比分", "")) == str(vals[3]) and
                str(m.get("队伍2", "")) == str(vals[4])):
                return i
        return None

    def show_ctx_menu(self, event):
        row = self.tree_history.identify_row(event.y)
        if row:
            self.tree_history.selection_set(row)
            self.ctx_menu.post(event.x_root, event.y_root)

    def edit_entry(self, event):
        """双击编辑历史记录"""
        if event:
            row = self.tree_history.identify_row(event.y)
            if not row:
                return  # 双击列标题或空白区域，不触发编辑
            self.tree_history.selection_set(row)

        idx = self._get_selected_history_idx()
        if idx is None:
            messagebox.showinfo("提示", "请先选中一条记录")
            return

        entry = self.history_data[idx]

        # 编辑对话框
        dlg = tk.Toplevel(self.root)
        dlg.title("编辑比赛结果")
        dlg.geometry("350x200")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(dlg, text=f"{entry.get('队伍1', '')} vs {entry.get('队伍2', '')}",
                  font=("", 11, "bold")).grid(row=0, column=0, columnspan=2, padx=10, pady=8)

        ttk.Label(dlg, text="日期:").grid(row=1, column=0, padx=10, pady=4, sticky="e")
        date_frame = ttk.Frame(dlg)
        date_frame.grid(row=1, column=1, padx=5, pady=4, sticky="w")
        parts = entry.get("日期", str(date.today())).split("-")
        dv_y = tk.StringVar(value=parts[0] if len(parts)==3 else str(date.today().year))
        dv_m = tk.StringVar(value=str(int(parts[1])) if len(parts)==3 else str(date.today().month))
        dv_d = tk.StringVar(value=str(int(parts[2])) if len(parts)==3 else str(date.today().day))
        ttk.Spinbox(date_frame, from_=2020, to=2030, width=5, textvariable=dv_y).pack(side="left")
        ttk.Label(date_frame, text="-").pack(side="left")
        ttk.Spinbox(date_frame, from_=1, to=12, width=3, textvariable=dv_m).pack(side="left")
        ttk.Label(date_frame, text="-").pack(side="left")
        ttk.Spinbox(date_frame, from_=1, to=31, width=3, textvariable=dv_d).pack(side="left")

        ttk.Label(dlg, text="比分:").grid(row=2, column=0, padx=10, pady=4, sticky="e")
        score_frame = ttk.Frame(dlg)
        score_frame.grid(row=2, column=1, padx=5, pady=4, sticky="w")
        old_scores = entry.get("比分", "3:0").split(":")
        var_s1 = tk.StringVar(value=old_scores[0])
        var_s2 = tk.StringVar(value=old_scores[1])
        ttk.Spinbox(score_frame, from_=0, to=5, width=3, textvariable=var_s1).pack(side="left")
        ttk.Label(score_frame, text=":").pack(side="left")
        ttk.Spinbox(score_frame, from_=0, to=5, width=3, textvariable=var_s2).pack(side="left")

        def save_edit():
            new_dt = f"{dv_y.get()}-{int(dv_m.get()):02d}-{int(dv_d.get()):02d}"
            new_s1, new_s2 = var_s1.get().strip(), var_s2.get().strip()
            if not new_s1.isdigit() or not new_s2.isdigit() or int(new_s1) == int(new_s2):
                messagebox.showwarning("提示", "比分不合法", parent=dlg)
                return
            if max(int(new_s1), int(new_s2)) < 3:
                messagebox.showwarning("提示", "至少一方达到3分", parent=dlg)
                return

            # 更新原始数据
            for i, m in enumerate(self.data["历史比赛结果"]):
                if (m.get("日期") == entry.get("日期") and
                    m.get("队伍1") == entry.get("队伍1") and
                    m.get("队伍2") == entry.get("队伍2") and
                    m.get("比分") == entry.get("比分")):
                    self.data["历史比赛结果"][i]["日期"] = new_dt
                    self.data["历史比赛结果"][i]["比分"] = f"{new_s1}:{new_s2}"
                    break

            self.save_data()
            self.refresh_display()
            dlg.destroy()

        ttk.Button(dlg, text="保存", command=save_edit).grid(row=3, column=0, columnspan=2, pady=12)

    def delete_entry(self):
        """删除选中的历史记录"""
        idx = self._get_selected_history_idx()
        if idx is None:
            messagebox.showinfo("提示", "请先选中一条记录")
            return

        entry = self.history_data[idx]
        if not messagebox.askyesno("确认删除",
                                    f"删除: {entry['队伍1']} {entry['比分']} {entry['队伍2']}?"):
            return

        # 从原始数据中删除
        for i, m in enumerate(self.data["历史比赛结果"]):
            if (m.get("日期") == entry.get("日期") and
                m.get("队伍1") == entry.get("队伍1") and
                m.get("队伍2") == entry.get("队伍2") and
                m.get("比分") == entry.get("比分")):
                # 还原到剩余赛程
                restore = {"日期": m["日期"], "时间": "", "队伍1": m["队伍1"],
                           "队伍2": m["队伍2"], "状态": "未开始"}
                if "组别" in m:
                    restore["组别"] = m["组别"]
                if "赛制" in m:
                    restore["赛制"] = m["赛制"]
                self.data["剩余赛程"].append(restore)
                self.data["历史比赛结果"].pop(i)
                break

        self.save_data()
        self.refresh_display()

    def sort_remaining(self, col):
        """点击剩余赛程列标题排序"""
        group_order = {g: i for i, g in enumerate(self.groups)} if self.groups else {}
        if self.sort_remaining_col == col:
            self.sort_remaining_reverse = not self.sort_remaining_reverse
        else:
            self.sort_remaining_col = col
            self.sort_remaining_reverse = False

        if col == "组别":
            self.remaining_data.sort(key=lambda m: group_order.get(m.get("组别", ""), 99),
                                     reverse=self.sort_remaining_reverse)
        else:
            self.remaining_data.sort(key=lambda m: m.get(col, ""),
                                     reverse=self.sort_remaining_reverse)
        self._update_remaining_heading()
        self.filter_remaining()

    def _update_remaining_heading(self):
        for c in ["日期", "组别", "赛制", "队伍1", "队伍2"]:
            suffix = ""
            if self.sort_remaining_col == c:
                suffix = " ▼" if self.sort_remaining_reverse else " ▲"
            self.tree_remaining.heading(c, text=c + suffix,
                                        command=lambda col=c: self.sort_remaining(col))

    def filter_remaining(self):
        """按搜索关键词过滤剩余赛程"""
        keyword = self.var_search.get().strip() if hasattr(self, 'var_search') else ""
        self.tree_remaining.delete(*self.tree_remaining.get_children())
        for m in self.remaining_data:
            text = f"{m.get('队伍1', '')} {m.get('队伍2', '')} {m.get('组别', '')}"
            if keyword and keyword not in text:
                continue
            self.tree_remaining.insert("", "end", values=(
                m.get("日期", ""), m.get("组别", ""), m.get("赛制", "BO5"),
                m.get("队伍1", ""), m.get("队伍2", "")))

    def batch_edit_remaining(self):
        """批量修改剩余赛程（组别/赛制/日期）"""
        if not self.remaining_data:
            messagebox.showinfo("提示", "没有剩余赛程")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("批量修改赛程")
        dlg.geometry("340x240")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()

        ttk.Label(dlg, text="按条件筛选要修改的比赛:", font=("", 10, "bold")).grid(
            row=0, column=0, columnspan=2, padx=10, pady=(10, 5), sticky="w")

        # 筛选条件：组别
        ttk.Label(dlg, text="筛选组别:").grid(row=1, column=0, padx=10, pady=3, sticky="e")
        var_filter_group = tk.StringVar(value="全部")
        combo_fg = ttk.Combobox(dlg, textvariable=var_filter_group, width=10,
                                values=["全部"] + self.groups, state="readonly")
        combo_fg.grid(row=1, column=1, padx=5, pady=3, sticky="w")

        # 筛选条件：赛制
        ttk.Label(dlg, text="筛选赛制:").grid(row=2, column=0, padx=10, pady=3, sticky="e")
        var_filter_fmt = tk.StringVar(value="全部")
        combo_ff = ttk.Combobox(dlg, textvariable=var_filter_fmt, width=10,
                                values=["全部", "BO3", "BO5", "BO7", "BO9"], state="readonly")
        combo_ff.grid(row=2, column=1, padx=5, pady=3, sticky="w")

        ttk.Separator(dlg).grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=5)

        ttk.Label(dlg, text="改为:", font=("", 10, "bold")).grid(
            row=4, column=0, columnspan=2, padx=10, pady=3, sticky="w")

        # 新组别
        ttk.Label(dlg, text="组别:").grid(row=5, column=0, padx=10, pady=3, sticky="e")
        var_new_group = tk.StringVar(value="不变")
        combo_ng = ttk.Combobox(dlg, textvariable=var_new_group, width=10,
                                values=["不变"] + self.groups, state="readonly")
        combo_ng.grid(row=5, column=1, padx=5, pady=3, sticky="w")

        # 新赛制
        ttk.Label(dlg, text="赛制:").grid(row=6, column=0, padx=10, pady=3, sticky="e")
        var_new_fmt = tk.StringVar(value="不变")
        combo_nf = ttk.Combobox(dlg, textvariable=var_new_fmt, width=10,
                                values=["不变", "BO3", "BO5", "BO7", "BO9"], state="readonly")
        combo_nf.grid(row=6, column=1, padx=5, pady=3, sticky="w")

        def do_batch():
            filter_group = var_filter_group.get()
            filter_fmt = var_filter_fmt.get()
            new_group = var_new_group.get()
            new_fmt = var_new_fmt.get()

            if new_group == "不变" and new_fmt == "不变":
                messagebox.showwarning("提示", "请选择要修改的字段", parent=dlg)
                return

            count = 0
            for m in self.data.get("剩余赛程", []):
                # 筛选
                if filter_group != "全部" and m.get("组别") != filter_group:
                    continue
                if filter_fmt != "全部" and m.get("赛制", "BO5") != filter_fmt:
                    continue
                # 修改
                if new_group != "不变":
                    m["组别"] = new_group
                if new_fmt != "不变":
                    m["赛制"] = new_fmt
                count += 1

            if count == 0:
                messagebox.showinfo("提示", "没有符合条件的比赛", parent=dlg)
                return

            self.save_data()
            self.refresh_display()
            dlg.destroy()
            messagebox.showinfo("完成", f"已批量修改 {count} 场比赛")

        ttk.Button(dlg, text="执行修改", command=do_batch).grid(
            row=7, column=0, columnspan=2, pady=12)

    def refresh_display(self):
        group_order = {g: i for i, g in enumerate(self.groups)} if self.groups else {}

        # 剩余赛程
        self.remaining_data = sorted(self.data.get("剩余赛程", []),
                                      key=lambda m: (m.get("日期", ""), group_order.get(m.get("组别", ""), 99)))
        self.filter_remaining()

        # 历史记录（默认按时间排序）
        self.history_data = list(self.data.get("历史比赛结果", []))
        self.sort_col = "日期"
        self.sort_reverse = False
        self.history_data.sort(key=lambda m: m.get("日期", ""))
        self._display_history()

    def _display_history(self):
        group_order = {g: i for i, g in enumerate(self.groups)} if self.groups else {}
        for col in ["日期", "组别", "队伍1", "比分", "队伍2"]:
            suffix = ""
            if self.sort_col == col:
                suffix = " ▼" if self.sort_reverse else " ▲"
            self.tree_history.heading(col, text=col + suffix,
                                      command=lambda c=col: self.sort_history(c))

        self.tree_history.delete(*self.tree_history.get_children())
        for m in self.history_data:
            self.tree_history.insert("", "end", values=(
                m.get("日期", ""), m.get("组别", ""),
                m.get("队伍1", ""), m.get("比分", ""), m.get("队伍2", "")))

    def sort_history(self, col):
        group_order = {g: i for i, g in enumerate(self.groups)} if self.groups else {}
        if self.sort_col == col:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_col = col
            self.sort_reverse = False

        if col == "组别":
            self.history_data.sort(key=lambda m: group_order.get(m.get("组别", ""), 99),
                                   reverse=self.sort_reverse)
        else:
            self.history_data.sort(key=lambda m: m.get(col, ""), reverse=self.sort_reverse)
        self._display_history()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = Match录入工具()
    app.run()
