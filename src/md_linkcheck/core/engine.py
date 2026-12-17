"""扫描编排器入口签名（完整实现将在 Phase 5 完成）。"""

import asyncio
from collections.abc import Callable

from .models import CheckResult, ScanConfig

ProgressCallback = Callable[[CheckResult, int, int], None]


async def run_scan(
    config: ScanConfig,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
) -> list[CheckResult]:
    """执行 Markdown 链接扫描。

    Args:
        config: 扫描配置（目标路径、并发上限、超时与忽略规则）。
        on_progress: 可选进度回调，每完成一条校验通知 `(result, completed, total)`。
        cancel_event: 可选取消信号，置位后停止调度新请求并优雅退出。
    """
    raise NotImplementedError("run_scan 将在 Phase 5 实现。")
