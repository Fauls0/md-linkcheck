"""扫描编排器：遍历 Markdown 文件 → 解析 → 过滤与并发校验 → 汇总结果。"""

import asyncio
import fnmatch
import os
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from .checker import check_link, check_local_link, create_http_client
from .models import CheckResult, CheckStatus, LinkItem, LinkKind, ScanConfig
from .parser import parse_file

ProgressCallback = Callable[[CheckResult, int, int], None]

DEFAULT_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        "dist",
        "build",
        ".tox",
        ".pytest_cache",
        ".ruff_cache",
    }
)


def discover_markdown_files(target_path: Path) -> list[Path]:
    """递归发现目标路径下的所有 Markdown 文件，默认跳过无关依赖与缓存目录。"""
    if not target_path.exists():
        raise FileNotFoundError(f"目标路径不存在: {target_path}")

    if target_path.is_file():
        return [target_path]

    md_files: list[Path] = []
    for root, dirnames, filenames in os.walk(target_path):
        dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_IGNORED_DIRS)
        root_path = Path(root)
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() == ".md":
                md_files.append(root_path / filename)

    return md_files


def _detect_root_dir(target_path: Path) -> Path:
    """向上探测含 .git 的仓库根目录；未找到时回退到目标所在目录。"""
    base = target_path if target_path.is_dir() else target_path.parent
    resolved = base.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            return candidate
    return resolved


def _match_ignore_pattern(target: str, patterns: list[str]) -> str | None:
    """判断链接目标是否命中任意忽略规则（支持通配符与子串匹配）。"""
    for pattern in patterns:
        if pattern and (fnmatch.fnmatch(target, pattern) or pattern in target):
            return pattern
    return None


def _normalize_external_cache_key(url: str) -> str:
    """剥离不参与 HTTP 请求的 #锚点，使指向同一资源的链接共享校验结果。"""
    return url.split("#", 1)[0]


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
    if config.concurrency < 1:
        raise ValueError("concurrency 必须大于或等于 1")
    if config.per_host_concurrency < 1:
        raise ValueError("per_host_concurrency 必须大于或等于 1")
    if config.max_retries < 0:
        raise ValueError("max_retries 必须大于或等于 0")

    md_files = discover_markdown_files(config.target_path)
    root_dir = _detect_root_dir(config.target_path)

    all_items: list[LinkItem] = []
    for md_file in md_files:
        if cancel_event is not None and cancel_event.is_set():
            return []
        all_items.extend(parse_file(md_file))

    total = len(all_items)
    if total == 0:
        return []

    semaphore = asyncio.Semaphore(config.concurrency)
    host_semaphores: dict[str, asyncio.Semaphore] = {}
    external_cache: dict[str, asyncio.Future[CheckResult]] = {}
    loop = asyncio.get_running_loop()

    pending = iter(enumerate(all_items))
    indexed_results: list[tuple[int, CheckResult]] = []
    completed = 0

    def _get_host_semaphore(url: str) -> asyncio.Semaphore:
        host = urlsplit(url).netloc.lower() or url
        sem = host_semaphores.get(host)
        if sem is None:
            sem = asyncio.Semaphore(config.per_host_concurrency)
            host_semaphores[host] = sem
        return sem

    async with create_http_client(timeout_seconds=config.timeout_seconds) as client:

        async def _check_with_cache(item: LinkItem) -> CheckResult:
            if item.kind is LinkKind.LOCAL:
                return check_local_link(item, root_dir=root_dir)

            cache_key = _normalize_external_cache_key(item.raw_target)
            existing = external_cache.get(cache_key)
            if existing is not None:
                shared = await existing
                return CheckResult(
                    item=item,
                    status=shared.status,
                    status_code=shared.status_code,
                    reason=shared.reason,
                )

            future: asyncio.Future[CheckResult] = loop.create_future()
            external_cache[cache_key] = future
            try:
                result = await check_link(
                    item,
                    client,
                    semaphore,
                    root_dir=root_dir,
                    host_semaphore=_get_host_semaphore(item.raw_target),
                    max_retries=config.max_retries,
                    cancel_event=cancel_event,
                )
            except BaseException as exc:
                external_cache.pop(cache_key, None)
                if not future.done():
                    future.set_exception(exc)
                raise
            else:
                if not future.done():
                    future.set_result(result)
                return result

        async def worker() -> None:
            nonlocal completed
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    return
                try:
                    idx, item = next(pending)
                except StopIteration:
                    return

                matched = _match_ignore_pattern(
                    item.raw_target,
                    config.ignore_patterns,
                )
                if matched is not None:
                    result = CheckResult(
                        item=item,
                        status=CheckStatus.SKIPPED,
                        reason=f"匹配忽略规则: {matched}",
                    )
                else:
                    result = await _check_with_cache(item)

                indexed_results.append((idx, result))
                completed += 1
                if on_progress is not None:
                    on_progress(result, completed, total)

        worker_count = min(config.concurrency, total)
        await asyncio.gather(*(worker() for _ in range(worker_count)))

    indexed_results.sort(key=lambda pair: pair[0])
    return [result for _, result in indexed_results]
