"""md-linkcheck 命令行外壳（v0.1.0）。"""

import asyncio
import json
from pathlib import Path
from typing import Annotated

import typer

from md_linkcheck.core.engine import run_scan
from md_linkcheck.core.models import CheckResult, CheckStatus, ScanConfig

app = typer.Typer(
    add_completion=False,
    help="递归扫描 Markdown 文件中的外部链接与本地路径/图片，输出精准断链报告。",
)
DEFAULT_TARGET = Path(".")


def _build_json_payload(results: list[CheckResult]) -> dict[str, object]:
    ok_count = sum(1 for r in results if r.status is CheckStatus.OK)
    broken_count = sum(1 for r in results if r.status is CheckStatus.BROKEN)
    skipped_count = sum(1 for r in results if r.status is CheckStatus.SKIPPED)

    return {
        "summary": {
            "total": len(results),
            "ok": ok_count,
            "broken": broken_count,
            "skipped": skipped_count,
        },
        "results": [
            {
                "source_file": str(r.item.source_file),
                "line_number": r.item.line_number,
                "raw_target": r.item.raw_target,
                "kind": str(r.item.kind),
                "status": str(r.status),
                "status_code": r.status_code,
                "reason": r.reason,
            }
            for r in results
        ],
    }


@app.command()
def scan(
    target: Annotated[
        Path,
        typer.Argument(help="要扫描的 Markdown 文件或目录路径。"),
    ] = DEFAULT_TARGET,
    concurrency: Annotated[
        int,
        typer.Option("--concurrency", "-c", min=1, help="外链校验最大总并发数。"),
    ] = 10,
    per_host_concurrency: Annotated[
        int,
        typer.Option(
            "--per-host-concurrency",
            min=1,
            help="单个域名最大并发数（降低触发 HTTP 429 限流风险）。",
        ),
    ] = 3,
    retries: Annotated[
        int,
        typer.Option(
            "--retries",
            min=0,
            help="遇到 HTTP 429/503 限流时的最大退避重试次数。",
        ),
    ] = 2,
    timeout: Annotated[
        float,
        typer.Option("--timeout", "-t", min=0.1, help="单次外链请求超时时间（秒）。"),
    ] = 10.0,
    ignore: Annotated[
        list[str] | None,
        typer.Option(
            "--ignore",
            "-i",
            help="忽略匹配该子串或通配符的链接（可重复指定）。",
        ),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 格式输出完整扫描结果。"),
    ] = False,
) -> None:
    """扫描 Markdown 文档中的链接与图片并校验其有效性。"""
    config = ScanConfig(
        target_path=target,
        concurrency=concurrency,
        timeout_seconds=timeout,
        ignore_patterns=list(ignore) if ignore else [],
        per_host_concurrency=per_host_concurrency,
        max_retries=retries,
    )

    try:
        results = asyncio.run(run_scan(config))
    except FileNotFoundError as exc:
        typer.echo(f"错误: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    broken = [r for r in results if r.status is CheckStatus.BROKEN]
    ok_count = sum(1 for r in results if r.status is CheckStatus.OK)
    skipped_count = sum(1 for r in results if r.status is CheckStatus.SKIPPED)

    if json_output:
        payload = _build_json_payload(results)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if broken:
            typer.echo(f"发现 {len(broken)} 处断链：")
            for r in broken:
                line_ref = f"{r.item.source_file}:{r.item.line_number}"
                typer.echo(f"  [BROKEN] {line_ref} -> {r.item.raw_target} ({r.reason})")
        typer.echo(
            f"扫描完成：共 {len(results)} 条链接"
            f"（通过 {ok_count}，断链 {len(broken)}，跳过 {skipped_count}）"
        )

    if broken:
        raise typer.Exit(code=1)
