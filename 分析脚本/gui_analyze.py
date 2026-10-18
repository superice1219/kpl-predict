#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 阶段分析工具：可视化选择赛事阶段，调用增量分析生成 Markdown 报告"""
import os
import json
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
REPORT_DIR = PROJECT_DIR / "报告"
ANALYZE = SCRIPT_DIR / "kpl_analyze.py"


def stage_label(json_path: Path) -> str:
    """从 JSON 读取赛事/阶段作为下拉框显示文本"""
    try:
        with open(json_path, encoding='utf-8') as f:
            data = json.load(f)
        return f"{data.get('赛事', '?')} {data.get('阶段', '?')}  ({json_path.name})"
    except (OSError, ValueError):
        return json_path.name


class StageAnalyzer:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("KPL 阶段分析")
        root.geometry("860x560")
        self._running = False
        self._proc = None
        self.json_files = []
        self._build()
        self.refresh_stages()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(side="top", fill="x")

        ttk.Label(top, text="选择阶段：").pack(side="left")
        self.stage_var = tk.StringVar()
        self.combo = ttk.Combobox(top, textvariable=self.stage_var, state="readonly", width=52)
        self.combo.pack(side="left", padx=(4, 8))

        self.btn_run = ttk.Button(top, text="开始分析", command=self.run_analysis)
        self.btn_run.pack(side="left")
        ttk.Button(top, text="刷新阶段", command=self.refresh_stages).pack(side="left", padx=(4, 0))
        ttk.Button(top, text="打开报告文件夹", command=self.open_report_dir).pack(side="left", padx=(4, 0))

        # 日志区（实时输出）
        self.log = tk.Text(self.root, font=("Consolas", 10), state="disabled")
        scroll = ttk.Scrollbar(self.root, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="top", fill="both", expand=True, padx=(8, 0), pady=(0, 8))

    def refresh_stages(self):
        self.combo.configure(state="disabled")
        self.combo["values"] = []
        self.json_files = []
        if DATA_DIR.exists():
            files = []
            for p in DATA_DIR.glob("*.json"):
                if p.name.startswith("."):
                    continue
                try:
                    files.append((p.stat().st_mtime, p))
                except OSError:
                    continue  # 文件在枚举间隙被删除
            files.sort(reverse=True)
            self.json_files = [p for _, p in files]
        values = [stage_label(p) for p in self.json_files]
        self.combo["values"] = values
        if values:
            self.combo.current(0)  # 默认最新阶段
            self.combo.configure(state="readonly")

    def open_report_dir(self):
        if REPORT_DIR.exists():
            os.startfile(REPORT_DIR)

    # ---- 运行分析（工作线程，逐行实时回传日志）----

    def run_analysis(self):
        if self._running:
            return
        idx = self.combo.current()
        if idx < 0 or idx >= len(self.json_files):
            self._emit_log("未选择阶段。\n")
            return
        self._running = True
        self.btn_run.configure(state="disabled")
        target = self.json_files[idx]
        self._emit_log("=== 分析阶段: %s ===\n" % target.name)
        try:
            threading.Thread(target=self._run_analysis, args=(target,), daemon=True).start()
        except RuntimeError:
            self._running = False
            self.btn_run.configure(state="normal")

    def _emit_log(self, text):
        """线程安全：调度到主线程写日志；窗口已关闭时静默忽略"""
        def _append():
            try:
                self.log.configure(state="normal")
                self.log.insert("end", text)
                self.log.see("end")
                self.log.configure(state="disabled")
            except tk.TclError:
                pass
        try:
            self.root.after(0, _append)
        except RuntimeError:
            pass

    def _run_analysis(self, target: Path):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        try:
            proc = subprocess.Popen(
                [sys.executable, str(ANALYZE), str(target)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                env=env, cwd=str(PROJECT_DIR), bufsize=1,
            )
            self._proc = proc
            for line in proc.stdout:
                self._emit_log(line)
            code = proc.wait()
            self._finish(code)
        except Exception as exc:  # 进程创建失败等异常路径，确保按钮复位
            self._finish(1, "[错误] %s\n" % exc)

    def on_close(self):
        """关闭窗口：若分析仍在运行，先终止子进程避免半途状态"""
        if self._running and self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self.root.destroy()

    def _finish(self, code, extra=""):
        def _done():
            try:
                if extra:
                    self.log_write_extra(extra)
                self.log.configure(state="normal")
                self.log.insert("end", "\n=== 完成，退出码 %d ===\n" % code)
                self.log.see("end")
                self.log.configure(state="disabled")
            except tk.TclError:
                return
            self.btn_run.configure(state="normal")
            self._running = False
        try:
            self.root.after(0, _done)
        except RuntimeError:
            pass  # 窗口已关闭

    def log_write_extra(self, text):
        self.log.insert("end", text)


if __name__ == "__main__":
    root = tk.Tk()
    StageAnalyzer(root)
    root.mainloop()
