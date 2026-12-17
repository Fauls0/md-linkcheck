"""GUI 后台线程调度器：在独立线程中运行 asyncio 扫描，并通过线程安全队列回传进度。"""

import asyncio
import queue
import threading
from dataclasses import dataclass

from md_linkcheck.core.engine import run_scan
from md_linkcheck.core.models import CheckResult, ScanConfig


@dataclass(frozen=True)
class ProgressEvent:
    """单条链接校验完成后的实时进度事件。"""

    result: CheckResult
    completed: int
    total: int


@dataclass(frozen=True)
class FinishedEvent:
    """整个扫描任务结束事件（正常完成或中途取消）。"""

    results: list[CheckResult]
    cancelled: bool


@dataclass(frozen=True)
class ErrorEvent:
    """扫描过程中发生异常（如路径不存在）时的错误事件。"""

    message: str


ScanEvent = ProgressEvent | FinishedEvent | ErrorEvent


class ScanWorker:
    """管理后台扫描线程与跨线程取消信号，与具体 GUI 框架解耦。"""

    def __init__(self) -> None:
        self.events: queue.Queue[ScanEvent] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cancel_event: asyncio.Event | None = None
        self._cancel_requested = False
        self._running = False

    @property
    def is_running(self) -> bool:
        """当前是否已有扫描任务在后台运行。"""
        with self._lock:
            return self._running

    def start(self, config: ScanConfig) -> None:
        """启动一条后台线程执行异步扫描任务。"""
        with self._lock:
            if self._running:
                raise RuntimeError("已有扫描任务正在运行，请等待完成或先取消。")
            self._running = True
            self._cancel_requested = False

        # 清空上一次任务可能残留的未消费事件
        while True:
            try:
                self.events.get_nowait()
            except queue.Empty:
                break

        thread = threading.Thread(
            target=self._run_in_thread,
            args=(config,),
            name="md-linkcheck-scan-worker",
            daemon=True,
        )
        with self._lock:
            self._thread = thread
        thread.start()

    def cancel(self) -> None:
        """从主线程安全地通知后台 asyncio 事件循环停止调度新请求。"""
        with self._lock:
            self._cancel_requested = True
            loop = self._loop
            cancel_event = self._cancel_event
            if loop is not None and cancel_event is not None and not loop.is_closed():
                loop.call_soon_threadsafe(cancel_event.set)

    def join(self, timeout: float | None = None) -> None:
        """等待后台线程结束（主要用于测试与优雅退出）。"""
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)

    def _run_in_thread(self, config: ScanConfig) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        cancel_event = asyncio.Event()

        with self._lock:
            self._loop = loop
            self._cancel_event = cancel_event
            if self._cancel_requested:
                cancel_event.set()

        def on_progress(result: CheckResult, completed: int, total: int) -> None:
            self.events.put(
                ProgressEvent(result=result, completed=completed, total=total)
            )

        try:
            results = loop.run_until_complete(
                run_scan(
                    config,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.events.put(ErrorEvent(message=str(exc)))
        else:
            self.events.put(
                FinishedEvent(results=results, cancelled=cancel_event.is_set())
            )
        finally:
            with self._lock:
                self._loop = None
                self._cancel_event = None
                self._running = False
            loop.close()
