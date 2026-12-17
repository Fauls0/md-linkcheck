import asyncio
import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from md_linkcheck.cli import app
from md_linkcheck.core import engine
from md_linkcheck.core.checker import create_http_client
from md_linkcheck.core.engine import discover_markdown_files, run_scan
from md_linkcheck.core.models import CheckResult, CheckStatus, ScanConfig

runner = CliRunner()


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


def test_discover_markdown_files_skips_default_ignored_dirs(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Root", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("# Guide", encoding="utf-8")
    (docs / "notes.txt").write_text("ignored txt", encoding="utf-8")

    for ignored in (".git", "node_modules", ".venv"):
        d = tmp_path / ignored
        d.mkdir()
        (d / "README.md").write_text("# Should ignore", encoding="utf-8")

    found = discover_markdown_files(tmp_path)
    assert found == [tmp_path / "README.md", docs / "guide.md"]


def test_run_scan_single_file_and_missing_path_raises(tmp_path: Path) -> None:
    doc = tmp_path / "only.md"
    (tmp_path / "ok.md").write_text("# OK", encoding="utf-8")
    doc.write_text("Read [OK](./ok.md)\n", encoding="utf-8")

    results = asyncio.run(run_scan(ScanConfig(target_path=doc)))
    assert len(results) == 1
    assert results[0].status is CheckStatus.OK

    with pytest.raises(FileNotFoundError):
        asyncio.run(run_scan(ScanConfig(target_path=tmp_path / "does-not-exist")))


def test_run_scan_end_to_end_local_and_mocked_external(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "good.md").write_text("# Good", encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text(
        "# Project\n"
        "[Good Local](./good.md)\n"
        "[Bad Local](./missing.png)\n"
        "[Good Web](https://example.com/ok)\n"
        "[Bad Web](https://example.com/404)\n",
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200)
        return httpx.Response(404)

    _patch_mock_http(monkeypatch, handler)

    results = asyncio.run(run_scan(ScanConfig(target_path=tmp_path)))

    summary = [(r.item.line_number, r.item.raw_target, r.status) for r in results]
    assert summary == [
        (2, "./good.md", CheckStatus.OK),
        (3, "./missing.png", CheckStatus.BROKEN),
        (4, "https://example.com/ok", CheckStatus.OK),
        (5, "https://example.com/404", CheckStatus.BROKEN),
    ]
    assert results[3].status_code == 404


def test_run_scan_ignore_patterns_skip_without_network_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_urls: list[str] = []
    readme = tmp_path / "README.md"
    readme.write_text(
        "[Localhost](http://localhost:8000/docs)\n"
        "[Internal](https://internal.corp/secret)\n"
        "[Public](https://example.com/ok)\n",
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200)

    _patch_mock_http(monkeypatch, handler)

    config = ScanConfig(
        target_path=readme,
        ignore_patterns=["localhost", "https://internal.corp/*"],
    )
    results = asyncio.run(run_scan(config))

    assert [r.status for r in results] == [
        CheckStatus.SKIPPED,
        CheckStatus.SKIPPED,
        CheckStatus.OK,
    ]
    assert requested_urls == ["https://example.com/ok"]


def test_run_scan_on_progress_callback_invoked_for_every_item(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(
        "[A](https://example.com/1)\n"
        "[B](https://example.com/2)\n"
        "[C](https://example.com/3)\n",
        encoding="utf-8",
    )

    _patch_mock_http(monkeypatch, lambda request: httpx.Response(200))

    events: list[tuple[str, int, int]] = []

    def on_progress(result: CheckResult, completed: int, total: int) -> None:
        events.append((result.item.raw_target, completed, total))

    results = asyncio.run(
        run_scan(ScanConfig(target_path=readme, concurrency=2), on_progress=on_progress)
    )

    assert len(results) == 3
    assert len(events) == 3
    assert [completed for _, completed, _ in events] == [1, 2, 3]
    assert all(total == 3 for _, _, total in events)


def test_run_scan_cancel_event_stops_scheduling_new_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readme = tmp_path / "README.md"
    lines = [f"[Link {i}](https://example.com/{i})" for i in range(1, 9)]
    readme.write_text("\n".join(lines) + "\n", encoding="utf-8")

    requested_count = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requested_count
        requested_count += 1
        await asyncio.sleep(0.01)
        return httpx.Response(200)

    _patch_mock_http(monkeypatch, handler)

    async def run() -> list[CheckResult]:
        cancel_event = asyncio.Event()

        def on_progress(result: CheckResult, completed: int, total: int) -> None:
            if completed >= 2:
                cancel_event.set()

        return await run_scan(
            ScanConfig(target_path=readme, concurrency=1),
            on_progress=on_progress,
            cancel_event=cancel_event,
        )

    results = asyncio.run(run())
    assert len(results) == 2
    assert requested_count == 2


def test_cli_exit_codes_and_broken_link_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "ok.md").write_text("# OK", encoding="utf-8")
    good_doc = tmp_path / "good.md"
    good_doc.write_text("See [OK](./ok.md)\n", encoding="utf-8")

    bad_doc = tmp_path / "bad.md"
    bad_doc.write_text(
        "# Header\nSee [Broken](./missing.md)\nSee [Dead](https://example.com/dead)\n",
        encoding="utf-8",
    )

    _patch_mock_http(monkeypatch, lambda request: httpx.Response(404))

    res_ok = runner.invoke(app, [str(good_doc)])
    assert res_ok.exit_code == 0
    assert "断链 0" in res_ok.stdout

    res_bad = runner.invoke(app, [str(bad_doc)])
    assert res_bad.exit_code == 1
    assert f"{bad_doc}:2" in res_bad.stdout
    assert "./missing.md" in res_bad.stdout
    assert f"{bad_doc}:3" in res_bad.stdout
    assert "https://example.com/dead" in res_bad.stdout
    assert "HTTP 404" in res_bad.stdout


def test_cli_json_output_ignore_option_and_missing_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = tmp_path / "doc.md"
    doc.write_text(
        "[SkipMe](http://localhost:3000)\n[Live](https://example.com/ok)\n",
        encoding="utf-8",
    )

    _patch_mock_http(monkeypatch, lambda request: httpx.Response(200))

    res = runner.invoke(
        app,
        [str(doc), "--ignore", "localhost", "--concurrency", "4", "--json"],
    )
    assert res.exit_code == 0
    data = json.loads(res.stdout)
    assert data["summary"] == {"total": 2, "ok": 1, "broken": 0, "skipped": 1}
    assert len(data["results"]) == 2
    assert data["results"][0]["status"] == "skipped"
    assert data["results"][1]["status"] == "ok"

    res_missing = runner.invoke(app, [str(tmp_path / "nope.md")])
    assert res_missing.exit_code == 2
