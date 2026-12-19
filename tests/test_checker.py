import asyncio
from pathlib import Path

import httpx
import pytest

from md_linkcheck.core import checker
from md_linkcheck.core.checker import (
    PROJECT_URL,
    check_external_link,
    check_link,
    check_local_link,
    create_http_client,
)
from md_linkcheck.core.models import CheckStatus, LinkItem, LinkKind


def _local_item(source_file: Path, target: str) -> LinkItem:
    return LinkItem(
        source_file=source_file,
        line_number=1,
        raw_target=target,
        kind=LinkKind.LOCAL,
    )


def _external_item(url: str) -> LinkItem:
    return LinkItem(
        source_file=Path("README.md"),
        line_number=1,
        raw_target=url,
        kind=LinkKind.EXTERNAL,
    )


def test_local_link_existing_relative_file_and_directory(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    images_dir = tmp_path / "images"
    docs_dir.mkdir()
    images_dir.mkdir()

    source = docs_dir / "index.md"
    source.write_text("# Index", encoding="utf-8")
    (docs_dir / "guide.md").write_text("# Guide", encoding="utf-8")
    (images_dir / "logo.png").write_bytes(b"png")

    assert check_local_link(_local_item(source, "./guide.md")).status is CheckStatus.OK
    assert (
        check_local_link(_local_item(source, "../images/logo.png")).status
        is CheckStatus.OK
    )
    assert check_local_link(_local_item(source, "../images")).status is CheckStatus.OK


def test_local_link_missing_file_is_broken(tmp_path: Path) -> None:
    source = tmp_path / "README.md"
    source.write_text("# Demo", encoding="utf-8")

    result = check_local_link(_local_item(source, "./missing.md"))

    assert result.status is CheckStatus.BROKEN
    assert result.status_code is None
    assert "missing.md" in result.reason


def test_local_link_strips_fragment_and_query(tmp_path: Path) -> None:
    source = tmp_path / "README.md"
    source.write_text("# Demo", encoding="utf-8")
    (tmp_path / "guide.md").write_text("# Guide", encoding="utf-8")

    result = check_local_link(_local_item(source, "guide.md?v=1#install"))

    assert result.status is CheckStatus.OK


def test_local_link_decodes_url_encoded_characters(tmp_path: Path) -> None:
    source = tmp_path / "README.md"
    source.write_text("# Demo", encoding="utf-8")
    (tmp_path / "my doc.md").write_text("# Spaced", encoding="utf-8")
    (tmp_path / "指南.md").write_text("# CN", encoding="utf-8")

    res_space = check_local_link(_local_item(source, "my%20doc.md"))
    res_cn = check_local_link(_local_item(source, "%E6%8C%87%E5%8D%97.md#top"))

    assert res_space.status is CheckStatus.OK
    assert res_cn.status is CheckStatus.OK


def test_external_head_200_succeeds_without_get() -> None:
    seen_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        return httpx.Response(200)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/ok"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.OK
            assert result.status_code == 200
            assert seen_methods == ["HEAD"]

    asyncio.run(run())


@pytest.mark.parametrize("code", [404, 500])
def test_external_http_error_status_is_broken(code: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/bad"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.BROKEN
            assert result.status_code == code
            assert str(code) in result.reason

    asyncio.run(run())


@pytest.mark.parametrize("head_code", [403, 405])
def test_external_head_403_or_405_falls_back_to_get(head_code: int) -> None:
    seen_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        if request.method == "HEAD":
            return httpx.Response(head_code)
        return httpx.Response(200)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/no-head"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.OK
            assert result.status_code == 200
            assert seen_methods == ["HEAD", "GET"]

    asyncio.run(run())


def test_external_head_fallback_get_still_broken() -> None:
    seen_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(404)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/gone"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.BROKEN
            assert result.status_code == 404
            assert seen_methods == ["HEAD", "GET"]

    asyncio.run(run())


def test_external_follows_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(301, headers={"Location": "/new"})
        if request.url.path == "/new":
            return httpx.Response(200)
        return httpx.Response(404)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/old"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.OK
            assert result.status_code == 200

    asyncio.run(run())


def test_external_timeout_and_connect_error_handled_gracefully() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        raise httpx.ConnectError("dns failure", request=request)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            res_timeout = await check_external_link(
                _external_item("https://example.com/timeout"),
                client,
                semaphore,
            )
            res_conn = await check_external_link(
                _external_item("https://example.com/down"),
                client,
                semaphore,
            )
            assert res_timeout.status is CheckStatus.BROKEN
            assert res_timeout.status_code is None
            assert "超时" in res_timeout.reason

            assert res_conn.status is CheckStatus.BROKEN
            assert res_conn.status_code is None
            assert "dns failure" in res_conn.reason

    asyncio.run(run())


def test_external_concurrency_limited_by_semaphore() -> None:
    in_flight = 0
    peak_in_flight = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(2)
        items = [_external_item(f"https://example.com/{i}") for i in range(6)]
        async with create_http_client(transport=transport) as client:
            results = await asyncio.gather(
                *(check_link(item, client, semaphore) for item in items)
            )
            assert len(results) == 6
            assert all(r.status is CheckStatus.OK for r in results)
            assert peak_in_flight == 2

    asyncio.run(run())


def test_http_client_sets_standard_user_agent_with_project_url() -> None:
    async def run() -> None:
        async with create_http_client() as client:
            ua = client.headers.get("user-agent", "")
            assert "md-linkcheck/" in ua
            assert PROJECT_URL in ua

    asyncio.run(run())


def test_external_empty_http_error_message_includes_exception_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("", request=request)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/reset"),
                client,
                semaphore,
            )
            assert result.status is CheckStatus.BROKEN
            assert result.status_code is None
            assert "ReadError" in result.reason

    asyncio.run(run())


def test_external_retries_on_429_with_retry_after_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    recorded_delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200)

    async def fake_sleep(
        delay: float,
        cancel_event: asyncio.Event | None,
    ) -> bool:
        recorded_delays.append(delay)
        return False

    monkeypatch.setattr(checker, "_cancellable_sleep", fake_sleep)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/rate-limited"),
                client,
                semaphore,
                max_retries=2,
                retry_base_delay=1.0,
            )
            assert result.status is CheckStatus.OK
            assert result.status_code == 200
            assert attempts == 2
            assert recorded_delays == [3.0]

    asyncio.run(run())


def test_external_429_exhausting_retries_reports_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    recorded_delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429)

    async def fake_sleep(
        delay: float,
        cancel_event: asyncio.Event | None,
    ) -> bool:
        recorded_delays.append(delay)
        return False

    monkeypatch.setattr(checker, "_cancellable_sleep", fake_sleep)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        async with create_http_client(transport=transport) as client:
            result = await check_external_link(
                _external_item("https://example.com/still-429"),
                client,
                semaphore,
                max_retries=2,
                retry_base_delay=1.0,
            )
            assert result.status is CheckStatus.BROKEN
            assert result.status_code == 429
            assert "限流" in result.reason
            assert attempts == 3
            assert recorded_delays == [1.0, 2.0]

    asyncio.run(run())


def test_external_retry_sleep_wakes_immediately_on_cancel() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "10"})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        semaphore = asyncio.Semaphore(5)
        cancel_event = asyncio.Event()

        async def trigger_cancel() -> None:
            await asyncio.sleep(0.02)
            cancel_event.set()

        async with create_http_client(transport=transport) as client:
            canceller = asyncio.create_task(trigger_cancel())
            result = await asyncio.wait_for(
                check_external_link(
                    _external_item("https://example.com/cancel-retry"),
                    client,
                    semaphore,
                    max_retries=2,
                    retry_base_delay=1.0,
                    cancel_event=cancel_event,
                ),
                timeout=1.0,
            )
            await canceller
            assert result.status is CheckStatus.BROKEN
            assert result.status_code == 429

    asyncio.run(run())


def test_external_per_host_semaphore_limits_single_host_concurrency() -> None:
    in_flight = 0
    peak_in_flight = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        global_sem = asyncio.Semaphore(6)
        host_sem = asyncio.Semaphore(2)
        items = [_external_item(f"https://same.example/{i}") for i in range(6)]
        async with create_http_client(transport=transport) as client:
            results = await asyncio.gather(
                *(
                    check_link(item, client, global_sem, host_semaphore=host_sem)
                    for item in items
                )
            )
            assert all(r.status is CheckStatus.OK for r in results)
            assert peak_in_flight == 2

    asyncio.run(run())


def test_local_link_resolves_root_relative_path_against_root_dir(
    tmp_path: Path,
) -> None:
    docs_dir = tmp_path / "docs" / "sub"
    docs_dir.mkdir(parents=True)
    source = docs_dir / "page.md"
    source.write_text("# Page", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Root", encoding="utf-8")

    ok_res = check_local_link(_local_item(source, "/README.md"), root_dir=tmp_path)
    bad_res = check_local_link(_local_item(source, "/missing.md"), root_dir=tmp_path)

    assert ok_res.status is CheckStatus.OK
    assert bad_res.status is CheckStatus.BROKEN
