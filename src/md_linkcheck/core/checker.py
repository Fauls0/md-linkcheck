"""本地路径校验与异步外链校验器。"""

import asyncio
from urllib.parse import unquote

import httpx

from md_linkcheck import __version__

from .models import CheckResult, CheckStatus, LinkItem, LinkKind

_HEAD_FALLBACK_STATUS_CODES = frozenset({403, 405})


def create_http_client(
    timeout_seconds: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """创建可复用的异步 HTTP 客户端（支持自动重定向、超时与测试 Mock 注入）。"""
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(timeout_seconds),
        headers={"User-Agent": f"md-linkcheck/{__version__}"},
        transport=transport,
    )


def check_local_link(item: LinkItem) -> CheckResult:
    """校验相对于当前 Markdown 文件所在目录的本地路径是否存在。"""
    raw = item.raw_target.strip()
    path_part = raw.split("#", 1)[0].split("?", 1)[0]
    decoded = unquote(path_part)

    if not decoded:
        return CheckResult(
            item=item,
            status=CheckStatus.BROKEN,
            reason="空的本地路径",
        )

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


async def check_external_link(
    item: LinkItem,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
) -> CheckResult:
    """通过异步信号量限流校验外部 HTTP(S) 链接，403/405 时自动降级 GET。"""
    async with semaphore:
        try:
            response = await client.head(item.raw_target)
            status_code = response.status_code

            if status_code in _HEAD_FALLBACK_STATUS_CODES:
                async with client.stream("GET", item.raw_target) as get_resp:
                    status_code = get_resp.status_code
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
                reason=f"请求失败: {exc}",
            )

    if 200 <= status_code < 400:
        return CheckResult(
            item=item,
            status=CheckStatus.OK,
            status_code=status_code,
        )

    return CheckResult(
        item=item,
        status=CheckStatus.BROKEN,
        status_code=status_code,
        reason=f"HTTP {status_code}",
    )


async def check_link(
    item: LinkItem,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
) -> CheckResult:
    """根据链接类型分发至本地路径校验或外链校验。"""
    if item.kind is LinkKind.LOCAL:
        return check_local_link(item)
    return await check_external_link(item, client, semaphore)
