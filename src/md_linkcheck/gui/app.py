"""md-linkcheck 桌面 GUI 主窗口（基于 CustomTkinter）。"""

from __future__ import annotations

import queue
from pathlib import Path
from tkinter import filedialog, messagebox

from md_linkcheck import __version__
from md_linkcheck.core.models import CheckResult, CheckStatus, ScanConfig
from md_linkcheck.gui.worker import (
    ErrorEvent,
    FinishedEvent,
    ProgressEvent,
    ScanWorker,
)

try:
    import customtkinter as ctk
except ImportError as exc:  # pragma: no cover - 仅在未安装 gui 依赖时触发
    raise ImportError("未安装桌面 GUI 依赖，请先运行: uv sync --extra gui") from exc

_POLL_INTERVAL_MS = 50
_FILTER_ALL = "全部结果"
_FILTER_BROKEN = "仅看断链"
_FILTER_OK = "仅看通过"
_FILTER_SKIPPED = "仅看跳过"


def _format_result_line(result: CheckResult) -> str:
    tag = result.status.value.upper()
    loc = f"{result.item.source_file}:{result.item.line_number}"
    detail = f" ({result.reason})" if result.reason else ""
    if result.status is CheckStatus.OK and result.status_code is not None:
        detail = f" (HTTP {result.status_code})"
    return f"[{tag:7}] {loc} -> {result.item.raw_target}{detail}\n"


class MainWindow(ctk.CTk):  # type: ignore[misc]
    """md-linkcheck 主界面：负责采集参数、驱动后台扫描与实时渲染结果。"""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.title(f"md-linkcheck v{__version__}")
        self.geometry("960x680")
        self.minsize(760, 520)

        self.worker = ScanWorker()
        self._results: list[CheckResult] = []
        self._current_filter = _FILTER_ALL

        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        # 标题栏
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=16, pady=(14, 6), sticky="ew")
        ctk.CTkLabel(
            header,
            text=f"md-linkcheck  v{__version__}",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="递归校验 Markdown 外部链接与本地路径/图片，支持并发限流与中途取消",
            text_color="gray",
        ).pack(anchor="w")

        # 路径选择区
        path_frame = ctk.CTkFrame(self)
        path_frame.grid(row=1, column=0, padx=16, pady=6, sticky="ew")
        path_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(path_frame, text="扫描路径:").grid(
            row=0, column=0, padx=(12, 8), pady=10
        )
        self.path_entry = ctk.CTkEntry(
            path_frame, placeholder_text="请选择 Markdown 文件或文档目录..."
        )
        self.path_entry.grid(row=0, column=1, padx=4, pady=10, sticky="ew")
        self.path_entry.insert(0, str(Path.cwd()))

        ctk.CTkButton(
            path_frame, text="选择目录", width=90, command=self._choose_directory
        ).grid(row=0, column=2, padx=(6, 4), pady=10)
        ctk.CTkButton(
            path_frame, text="选择文件", width=90, command=self._choose_file
        ).grid(row=0, column=3, padx=(4, 12), pady=10)

        # 参数区
        opts_frame = ctk.CTkFrame(self)
        opts_frame.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        opts_frame.grid_columnconfigure(5, weight=1)

        ctk.CTkLabel(opts_frame, text="并发数:").grid(
            row=0, column=0, padx=(12, 6), pady=10
        )
        self.concurrency_entry = ctk.CTkEntry(opts_frame, width=70)
        self.concurrency_entry.insert(0, "10")
        self.concurrency_entry.grid(row=0, column=1, padx=(0, 14), pady=10)

        ctk.CTkLabel(opts_frame, text="超时(秒):").grid(
            row=0, column=2, padx=(0, 6), pady=10
        )
        self.timeout_entry = ctk.CTkEntry(opts_frame, width=70)
        self.timeout_entry.insert(0, "10.0")
        self.timeout_entry.grid(row=0, column=3, padx=(0, 14), pady=10)

        ctk.CTkLabel(opts_frame, text="忽略规则(逗号分隔):").grid(
            row=0, column=4, padx=(0, 6), pady=10
        )
        self.ignore_entry = ctk.CTkEntry(
            opts_frame, placeholder_text="例如: localhost, *.example.com"
        )
        self.ignore_entry.grid(row=0, column=5, padx=(0, 12), pady=10, sticky="ew")

        # 操作与进度区
        ctrl_frame = ctk.CTkFrame(self, fg_color="transparent")
        ctrl_frame.grid(row=3, column=0, padx=16, pady=6, sticky="ew")
        ctrl_frame.grid_columnconfigure(2, weight=1)

        self.start_btn = ctk.CTkButton(
            ctrl_frame, text="开始扫描", width=110, command=self._start_scan
        )
        self.start_btn.grid(row=0, column=0, padx=(0, 8), pady=4)

        self.cancel_btn = ctk.CTkButton(
            ctrl_frame,
            text="取消扫描",
            width=110,
            fg_color="#C94A4A",
            hover_color="#A83838",
            state="disabled",
            command=self._cancel_scan,
        )
        self.cancel_btn.grid(row=0, column=1, padx=(0, 12), pady=4)

        self.filter_seg = ctk.CTkSegmentedButton(
            ctrl_frame,
            values=[_FILTER_ALL, _FILTER_BROKEN, _FILTER_OK, _FILTER_SKIPPED],
            command=self._on_filter_change,
        )
        self.filter_seg.set(_FILTER_ALL)
        self.filter_seg.grid(row=0, column=3, pady=4, sticky="e")

        self.progress_bar = ctk.CTkProgressBar(ctrl_frame)
        self.progress_bar.set(0.0)
        self.progress_bar.grid(row=1, column=0, columnspan=4, pady=(8, 4), sticky="ew")

        self.status_label = ctk.CTkLabel(ctrl_frame, text="就绪", anchor="w")
        self.status_label.grid(row=2, column=0, columnspan=4, sticky="ew")

        # 结果展示区
        self.result_box = ctk.CTkTextbox(
            self,
            font=ctk.CTkFont(family="Consolas", size=13),
            wrap="none",
        )
        self.result_box.grid(row=4, column=0, padx=16, pady=(4, 16), sticky="nsew")
        self.result_box.tag_config("broken", foreground="#E05252")
        self.result_box.tag_config("ok", foreground="#3BA55D")
        self.result_box.tag_config("skipped", foreground="#8E9297")
        self.result_box.configure(state="disabled")

    def _choose_directory(self) -> None:
        selected = filedialog.askdirectory(title="选择要扫描的文档目录")
        if selected:
            self.path_entry.delete(0, "end")
            self.path_entry.insert(0, selected)

    def _choose_file(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择要扫描的 Markdown 文件",
            filetypes=[("Markdown 文件", "*.md"), ("所有文件", "*.*")],
        )
        if selected:
            self.path_entry.delete(0, "end")
            self.path_entry.insert(0, selected)

    def _parse_config(self) -> ScanConfig | None:
        raw_path = self.path_entry.get().strip()
        if not raw_path:
            messagebox.showwarning("参数提示", "请先选择要扫描的文件或目录。")
            return None

        try:
            concurrency = int(self.concurrency_entry.get().strip())
            if concurrency < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning("参数错误", "并发数必须是大于等于 1 的整数。")
            return None

        try:
            timeout = float(self.timeout_entry.get().strip())
            if timeout < 0.1:
                raise ValueError
        except ValueError:
            messagebox.showwarning("参数错误", "超时时间必须是大于等于 0.1 的数字。")
            return None

        raw_ignore = self.ignore_entry.get().strip()
        patterns = [p.strip() for p in raw_ignore.split(",") if p.strip()]

        return ScanConfig(
            target_path=Path(raw_path),
            concurrency=concurrency,
            timeout_seconds=timeout,
            ignore_patterns=patterns,
        )

    def _start_scan(self) -> None:
        config = self._parse_config()
        if config is None:
            return

        self._results = []
        self._clear_result_box()
        self.progress_bar.set(0.0)
        self.status_label.configure(text="正在发现并解析 Markdown 文件...")
        self.start_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")

        self.worker.start(config)
        self.after(_POLL_INTERVAL_MS, self._poll_events)

    def _cancel_scan(self) -> None:
        self.cancel_btn.configure(state="disabled")
        self.status_label.configure(text="正在停止扫描，等待当前请求结束...")
        self.worker.cancel()

    def _matches_filter(self, result: CheckResult) -> bool:
        if self._current_filter == _FILTER_BROKEN:
            return result.status is CheckStatus.BROKEN
        if self._current_filter == _FILTER_OK:
            return result.status is CheckStatus.OK
        if self._current_filter == _FILTER_SKIPPED:
            return result.status is CheckStatus.SKIPPED
        return True

    def _clear_result_box(self) -> None:
        self.result_box.configure(state="normal")
        self.result_box.delete("1.0", "end")
        self.result_box.configure(state="disabled")

    def _append_result_line(self, result: CheckResult) -> None:
        if not self._matches_filter(result):
            return
        self.result_box.configure(state="normal")
        self.result_box.insert("end", _format_result_line(result), result.status.value)
        self.result_box.see("end")
        self.result_box.configure(state="disabled")

    def _rerender_results(self) -> None:
        self.result_box.configure(state="normal")
        self.result_box.delete("1.0", "end")
        for result in self._results:
            if self._matches_filter(result):
                self.result_box.insert(
                    "end", _format_result_line(result), result.status.value
                )
        self.result_box.configure(state="disabled")

    def _on_filter_change(self, value: str) -> None:
        self._current_filter = value
        self._rerender_results()

    def _poll_events(self) -> None:
        finished = False

        for _ in range(50):
            try:
                event = self.worker.events.get_nowait()
            except queue.Empty:
                break

            if isinstance(event, ProgressEvent):
                self._results.append(event.result)
                self._append_result_line(event.result)
                ratio = event.completed / event.total if event.total else 1.0
                self.progress_bar.set(ratio)
                self.status_label.configure(
                    text=f"扫描中：{event.completed} / {event.total}"
                )
            elif isinstance(event, FinishedEvent):
                finished = True
                self._results = event.results
                self._rerender_results()
                ok_count = sum(1 for r in self._results if r.status is CheckStatus.OK)
                broken_count = sum(
                    1 for r in self._results if r.status is CheckStatus.BROKEN
                )
                skipped_count = sum(
                    1 for r in self._results if r.status is CheckStatus.SKIPPED
                )
                if not event.cancelled:
                    self.progress_bar.set(1.0)
                prefix = "扫描已取消" if event.cancelled else "扫描完成"
                summary = (
                    f"{prefix}：共 {len(self._results)} 条链接"
                    f"（通过 {ok_count}，断链 {broken_count}，"
                    f"跳过 {skipped_count}）"
                )
                self.status_label.configure(text=summary)
                self.start_btn.configure(state="normal")
                self.cancel_btn.configure(state="disabled")
                break
            elif isinstance(event, ErrorEvent):
                finished = True
                self.status_label.configure(text=f"扫描失败：{event.message}")
                self.start_btn.configure(state="normal")
                self.cancel_btn.configure(state="disabled")
                messagebox.showerror("扫描失败", event.message)
                break

        if not finished and self.worker.is_running:
            self.after(_POLL_INTERVAL_MS, self._poll_events)

    def _on_close(self) -> None:
        if self.worker.is_running:
            self.worker.cancel()
        self.destroy()


def main() -> None:
    """启动 md-linkcheck 桌面应用程序。"""
    window = MainWindow()
    window.mainloop()
