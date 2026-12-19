"""本地路径校验与异步外链校验器。"""

import asyncio
from pathlib import Path
from urllib.parse import unquote

import httpx

from md_linkcheck import __version__

from .models import CheckResult, CheckStatus, LinkItem, LinkKind

PROJECT_URL = "https://github.com/Fauls0/md-linkcheck"
_HEAD_FALLBACK_STATUS_CODES = frozenset({403, 405})
_RETRYABLE_STATUS_CODES = frozenset({429, 503})
_MAX_RETRY_AFTER_SECONDS = 10.0


def create_http_client(
    timeout_seconds: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """创建可复用的异步 HTTP 客户端（支持自动重定向、超时与测试 Mock 注入）。"""
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(timeout_seconds),
        headers={"User-Agent": f"md-linkcheck/{__version__} (+{PROJECT_URL})"},
        transport=transport,
    )


def _format_http_error(exc: httpx.HTTPError) -> str:
    """确保 HTTP 异常原因始终包含异常类名，避免出现空白报错。"""
    exc_name = type(exc).__name__
    detail = str(exc).strip()
    if detail:
        return f"请求失败 ({exc_name}): {detail}"
    return f"请求失败 ({exc_name})"


def _compute_retry_delay(
    response: httpx.Response,
    attempt: int,
    base_delay: float,
) -> float:
    """根据 Retry-After 响应头或指数退避计算下次重试等待秒数。"""
    if base_delay <= 0:
        return 0.0
    retry_after = response.headers.get("Retry-After")
    if retry_after is not None:
        try:
            parsed = float(retry_after.strip())
            if parsed >= 0:
                return min(parsed, _MAX_RETRY_AFTER_SECONDS)
        except ValueError:
            pass
    return min(base_delay * (2**attempt), _MAX_RETRY_AFTER_SECONDS)


async def _cancellable_sleep(
    delay: float,
    cancel_event: asyncio.Event | None,
) -> bool:
    """可被 cancel_event 立即打断的休眠；若因取消而提前返回则为 True。"""
    if delay <= 0:
        return cancel_event is not None and cancel_event.is_set()
    if cancel_event is None:
        await asyncio.sleep(delay)
        return False
    if cancel_event.is_set():
        return True
    try:
        await asyncio.wait_for(cancel_event.wait(), timeout=delay)
        return True
    except TimeoutError:
        return False


def check_local_link(
    item: LinkItem,
    root_dir: Path | None = None,
) -> CheckResult:
    """校验本地路径是否存在；`/` 开头路径在提供 root_dir 时按仓库根解析。"""
    raw = item.raw_target.strip()
    path_part = raw.split("#", 1)[0].split("?", 1)[0]
    decoded = unquote(path_part)

    if not decoded:
        return CheckResult(
            item=item,
            status=CheckStatus.BROKEN,
            reason="空的本地路径",
        )

    if decoded.startswith("/") and root_dir is not None:
        relative_part = decoded.lstrip("/")
        target_path = root_dir / relative_part if relative_part else root_dir
    else:
        target_path = item.source_file.parent / decoded

    try:
        exists = target_path.exists()
    except OSError as exc:
        return CheckResult(
            item=item,
            status=CheckStatus.BROKEN,
            reason=f"本地路径无效: {exc}",
        )

    if exists:
        return CheckResult(item=item, status=CheckStatus.OK)

    return CheckResult(
        item=item,
        status=CheckStatus.BROKEN,
        reason=f"本地文件不存在: {decoded}",
    )


async def _send_probe(
    url: str,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    host_semaphore: asyncio.Semaphore | None,
) -> tuple[int, httpx.Response]:
    """按「先域名锁、再全局锁」顺序发送 HEAD，403/405 时自动降级流式 GET。"""

    async def _do_request() -> tuple[int, httpx.Response]:
        response = await client.head(url)
        status_code = response.status_code
        if status_code in _HEAD_FALLBACK_STATUS_CODES:
            async with client.stream("GET", url) as get_resp:
                return get_resp.status_code, get_resp
        return status_code, response

    if host_semaphore is not None:
        async with host_semaphore:
            async with semaphore:
                return await _do_request()
    async with semaphore:
        return await _do_request()


async def check_external_link(
    item: LinkItem,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    *,
    host_semaphore: asyncio.Semaphore | None = None,
    max_retries: int = 2,
    retry_base_delay: float = 1.0,
    cancel_event: asyncio.Event | None = None,
) -> CheckResult:
    """限流校验外部 HTTP(S) 链接；403/405 降级 GET，429/503 支持退避重试。"""
    status_code = 0

    for attempt in range(max_retries + 1):
        try:
            status_code, response = await _send_probe(
                item.raw_target,
                client,
                semaphore,
                host_semaphore,
            )
        except httpx.TimeoutException:
            return CheckResult(
                item=item,
                status=CheckStatus.BROKEN,
                status_code=None,
                reason="请求超时",
            )
        except httpx.HTTPError as exc:
            return CheckResult(
                item=item,
                status=CheckStatus.BROKEN,
                status_code=None,
                reason=_format_http_error(exc),
            )

        if 200 <= status_code < 400:
            return CheckResult(
                item=item,
                status=CheckStatus.OK,
                status_code=status_code,
            )

        if status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries:
            delay = _compute_retry_delay(response, attempt, retry_base_delay)
            cancelled = await _cancellable_sleep(delay, cancel_event)
            if cancelled:
                break
            continue

        break

    if status_code == 429:
        reason = "HTTP 429 (触发限流，重试后仍失败)"
    else:
        reason = f"HTTP {status_code}"

    return CheckResult(
        item=item,
        status=CheckStatus.BROKEN,
        status_code=status_code,
        reason=reason,
    )


async def check_link(
    item: LinkItem,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    *,
    root_dir: Path | None = None,
    host_semaphore: asyncio.Semaphore | None = None,
    max_retries: int = 2,
    retry_base_delay: float = 1.0,
    cancel_event: asyncio.Event | None = None,
) -> CheckResult:
    """根据链接类型分发至本地路径校验或外链校验。"""
    if item.kind is LinkKind.LOCAL:
        return check_local_link(item, root_dir=root_dir)
    return await check_external_link(
        item,
        client,
        semaphore,
        host_semaphore=host_semaphore,
        max_retries=max_retries,
        retry_base_delay=retry_base_delay,
        cancel_event=cancel_event,
    )
