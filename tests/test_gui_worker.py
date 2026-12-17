import asyncio
import queue
from pathlib import Path

import httpx
import pytest

from md_linkcheck.core import engine
from md_linkcheck.core.checker import create_http_client
from md_linkcheck.core.models import CheckStatus, ScanConfig
from md_linkcheck.gui.worker import (
    ErrorEvent,
    FinishedEvent,
    ProgressEvent,
    ScanEvent,
    ScanWorker,
)


def _patch_mock_http(
    monkeypatch: pytest.MonkeyPatch,
    handler: object,
) -> None:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]

    def _factory(timeout_seconds: float = 10.0) -> httpx.AsyncClient:
        return create_http_client(
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    monkeypatch.setattr(engine, "create_http_client", _factory)


def _drain_events(worker: ScanWorker) -> list[ScanEvent]:
    collected: list[ScanEvent] = []
    while True:
        try:
            collected.append(worker.events.get_nowait())
        except queue.Empty:
            return collected


def test_gui_worker_emits_progress_and_finished_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "ok.md").write_text("# OK", encoding="utf-8")
    doc = tmp_path / "README.md"
    doc.write_text(
        "[Local](./ok.md)\n[Web](https://example.com/ok)\n",
        encoding="utf-8",
    )

    _patch_mock_http(monkeypatch, lambda request: httpx.Response(200))

    worker = ScanWorker()
    worker.start(ScanConfig(target_path=doc, concurrency=2))
    worker.join(timeout=5.0)

    assert not worker.is_running
    events = _drain_events(worker)
    progress = [e for e in events if isinstance(e, ProgressEvent)]
    finished = [e for e in events if isinstance(e, FinishedEvent)]

    assert [e.completed for e in progress] == [1, 2]
    assert all(e.total == 2 for e in progress)
    assert len(finished) == 1
    assert finished[0].cancelled is False
    assert [r.status for r in finished[0].results] == [CheckStatus.OK, CheckStatus.OK]


def test_gui_worker_cancels_across_threads_via_call_soon_threadsafe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = tmp_path / "many.md"
    doc.write_text(
        "\n".join(f"[Link {i}](https://example.com/{i})" for i in range(1, 10)) + "\n",
        encoding="utf-8",
    )

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.03)
        return httpx.Response(200)

    _patch_mock_http(monkeypatch, slow_handler)

    worker = ScanWorker()
    worker.start(ScanConfig(target_path=doc, concurrency=1))

    # 等待收到第 1 条进度后，从主线程发起跨线程取消
    first_event = worker.events.get(timeout=5.0)
    assert isinstance(first_event, ProgressEvent)
    worker.cancel()
    worker.join(timeout=5.0)

    remaining = _drain_events(worker)
    finished = [e for e in remaining if isinstance(e, FinishedEvent)]
    assert len(finished) == 1
    assert finished[0].cancelled is True
    assert len(finished[0].results) < 9


def test_gui_worker_emits_error_event_on_missing_path(tmp_path: Path) -> None:
    worker = ScanWorker()
    worker.start(ScanConfig(target_path=tmp_path / "does-not-exist"))
    worker.join(timeout=5.0)

    assert not worker.is_running
    events = _drain_events(worker)
    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent)
    assert "不存在" in events[0].message


def test_gui_worker_rejects_concurrent_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = tmp_path / "slow.md"
    doc.write_text("[Slow](https://example.com/slow)\n", encoding="utf-8")

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.15)
        return httpx.Response(200)

    _patch_mock_http(monkeypatch, slow_handler)

    worker = ScanWorker()
    config = ScanConfig(target_path=doc)
    worker.start(config)
    try:
        with pytest.raises(RuntimeError):
            worker.start(config)
    finally:
        worker.cancel()
        worker.join(timeout=5.0)
