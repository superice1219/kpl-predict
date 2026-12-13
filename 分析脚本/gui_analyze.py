#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KPL 免智能体阶段分析工具（极简 GUI）：自动识别赛段、实时日志、一键打开报告"""

import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import List, Optional

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "数据"
REPORT_DIR = PROJECT_DIR / "报告"
ANALYZE = SCRIPT_DIR / "kpl_analyze.py"
sys.path.insert(0, str(SCRIPT_DIR))

from kpl_analyze import inspect_stage_file  # noqa: E402


def stage_label(json_path: Path) -> str:
    """从 JSON 读取赛事/阶段作为下拉框显示文本"""
    info = inspect_stage_file(json_path)
    if info["data"] is None:
        return json_path.name
    return f"{info['event']} {info['stage']}  ({json_path.name})"


class StageAnalyzer:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("KPL 阶段分析（自动识别赛段）")
        root.geometry("900x580")
        self._running = False
        self._proc: Optional[subprocess.Popen] = None
        self.json_files: List[Path] = []
        self.last_reports: List[Path] = []
        self._build()
        self.refresh_stages()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build(self):
        top = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        top.pack(side="top", fill="x")

        ttk.Label(top, text="选择阶段：").pack(side="left")
        self.stage_var = tk.StringVar()
        self.combo = ttk.Combobox(top, textvariable=self.stage_var, state="readonly", width=48)
        self.combo.pack(side="left", padx=(4, 8))
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self._update_preview())

        self.btn_run = ttk.Button(top, text="开始分析", command=self.run_analysis)
        self.btn_run.pack(side="left")
        ttk.Button(top, text="刷新", command=self.refresh_stages).pack(side="left", padx=(4, 0))
        self.btn_open_report = ttk.Button(
            top, text="打开报告", command=self.open_latest_report, state="disabled"
        )
        self.btn_open_report.pack(side="left", padx=(4, 0))
        ttk.Button(top, text="报告目录", command=self.open_report_dir).pack(side="left", padx=(4, 0))

        # 紧凑单行识别预览条（选中阶段立即展示自动识别结果）
        preview_bar = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        preview_bar.pack(side="top", fill="x")
        self.preview_var = tk.StringVar(value="请选择阶段 JSON")
        self.preview_label = ttk.Label(
            preview_bar, textvariable=self.preview_var, foreground="#444444"
        )
        self.preview_label.pack(side="left", fill="x", expand=True)

        # 日志区（流式实时输出）
        body = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        body.pack(side="top", fill="both", expand=True)
        self.log = tk.Text(body, font=("Consolas", 10), state="disabled", wrap="word")
        scroll = ttk.Scrollbar(body, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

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
                    continue
            files.sort(reverse=True)
            self.json_files = [p for _, p in files]
        values = [stage_label(p) for p in self.json_files]
        self.combo["values"] = values
        if values:
            self.combo.current(0)
            self.combo.configure(state="readonly")
        self._update_preview()

    def _update_preview(self):
        idx = self.combo.current()
        if idx < 0 or idx >= len(self.json_files):
            self.preview_var.set("数据/ 目录暂无进行中的阶段 JSON（请先通过录入工具或同步脚本添加）")
            self.preview_label.configure(foreground="#b45309")
            return
        info = inspect_stage_file(self.json_files[idx])
        if info["errors"]:
            self.preview_var.set(f"[数据异常] {info['errors'][0]}")
            self.preview_label.configure(foreground="#b91c1c")
            return
        text = (
            f"自动识别：{info['stage_title']}  |  "
            f"已完赛 {info['done_count']} 场 / 剩余 {info['remaining_count']} 场  |  "
            f"将输出：{info['report_summary']}"
        )
        self.preview_var.set(text)
        self.preview_label.configure(foreground="#1d4ed8")

    def open_report_dir(self):
        REPORT_DIR.mkdir(exist_ok=True)
        os.startfile(REPORT_DIR)

    def open_latest_report(self):
        for rpt in self.last_reports:
            if rpt.exists():
                os.startfile(rpt)
                return
        self.open_report_dir()

    # ---- 运行分析（工作线程，逐行流式回传日志）----

    def run_analysis(self):
        if self._running:
            return
        idx = self.combo.current()
        if idx < 0 or idx >= len(self.json_files):
            self._emit_log("未选择阶段。\n")
            return
        self._running = True
        self.last_reports = []
        self.btn_run.configure(state="disabled")
        self.btn_open_report.configure(state="disabled")
        target = self.json_files[idx]
        self._clear_log()
        self._emit_log(f"=== 开始分析: {target.name} ===\n")
        try:
            threading.Thread(target=self._run_analysis, args=(target,), daemon=True).start()
        except RuntimeError as exc:
            self._finish(1, f"[错误] 无法启动分析线程：{exc}\n")

    def _clear_log(self):
        try:
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")
        except tk.TclError:
            pass

    def _emit_log(self, text: str):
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
        found_reports: List[Path] = []
        try:
            proc = subprocess.Popen(
                [sys.executable, str(ANALYZE), str(target)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                cwd=str(PROJECT_DIR),
                bufsize=1,
            )
            self._proc = proc
            assert proc.stdout is not None
            for line in proc.stdout:
                self._emit_log(line)
                if "报告已保存" in line:
                    raw = line.split("报告已保存", 1)[1].lstrip(":： \t").strip()
                    if raw:
                        p = Path(raw)
                        if not p.is_absolute():
                            p = PROJECT_DIR / p
                        if p not in found_reports:
                            found_reports.append(p)
            code = proc.wait()
            self._finish(code, reports=found_reports)
        except Exception as exc:
            self._finish(1, extra=f"[错误] {exc}\n")

    def on_close(self):
        """关闭窗口：若分析仍在运行，先终止子进程避免半途状态"""
        if self._running and self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self.root.destroy()

    def _finish(self, code: int, extra: str = "", reports: Optional[List[Path]] = None):
        def _done():
            try:
                self.log.configure(state="normal")
                if extra:
                    self.log.insert("end", extra)
                status = "成功" if code == 0 else f"失败（退出码 {code}）"
                self.log.insert("end", f"\n=== 分析结束：{status} ===\n")
                self.log.see("end")
                self.log.configure(state="disabled")
            except tk.TclError:
                return
            self.last_reports = [p for p in (reports or []) if p.exists()]
            if self.last_reports:
                self.btn_open_report.configure(state="normal")
            self.btn_run.configure(state="normal")
            self._running = False
            self._proc = None
        try:
            self.root.after(0, _done)
        except RuntimeError:
            pass


if __name__ == "__main__":
    root = tk.Tk()
    StageAnalyzer(root)
    root.mainloop()
