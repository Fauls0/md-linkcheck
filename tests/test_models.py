import ast
import asyncio
import inspect
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from md_linkcheck.core import (
    CheckResult,
    CheckStatus,
    LinkItem,
    LinkKind,
    ScanConfig,
    run_scan,
)

FORBIDDEN_CORE_IMPORTS = {
    "typer",
    "rich",
    "tkinter",
    "customtkinter",
    "PySide6",
    "PyQt6",
    "PyQt5",
}


def test_enum_string_values() -> None:
    assert LinkKind.EXTERNAL == "external"
    assert LinkKind.LOCAL == "local"
    assert CheckStatus.OK == "ok"
    assert CheckStatus.BROKEN == "broken"
    assert CheckStatus.SKIPPED == "skipped"


def test_link_item_and_check_result_are_frozen() -> None:
    item = LinkItem(
        source_file=Path("docs/guide.md"),
        line_number=12,
        raw_target="https://example.com",
        kind=LinkKind.EXTERNAL,
    )
    result = CheckResult(item=item, status=CheckStatus.OK)

    assert result.status_code is None
    assert result.reason == ""

    with pytest.raises(FrozenInstanceError):
        item.line_number = 99  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        result.status = CheckStatus.BROKEN  # type: ignore[misc]


def test_scan_config_defaults_and_isolated_ignore_patterns() -> None:
    config_a = ScanConfig(target_path=Path("docs"))
    config_b = ScanConfig(target_path=Path("README.md"))

    assert config_a.concurrency == 10
    assert config_a.timeout_seconds == 10.0
    assert config_a.ignore_patterns == []

    config_a.ignore_patterns.append("localhost")
    assert config_b.ignore_patterns == []


def test_run_scan_contract_signature_and_placeholder() -> None:
    assert inspect.iscoroutinefunction(run_scan)

    sig = inspect.signature(run_scan)
    assert list(sig.parameters.keys()) == ["config", "on_progress", "cancel_event"]
    assert sig.parameters["on_progress"].default is None
    assert sig.parameters["cancel_event"].default is None

    with pytest.raises(NotImplementedError):
        asyncio.run(run_scan(ScanConfig(target_path=Path("."))))


def test_core_has_no_ui_or_cli_coupling() -> None:
    root = Path(__file__).resolve().parent.parent
    core_dir = root / "src" / "md_linkcheck" / "core"
    py_files = list(core_dir.rglob("*.py"))
    assert py_files, "core/ 目录下应存在核心模块文件"

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    pkg = alias.name.split(".")[0]
                    assert pkg not in FORBIDDEN_CORE_IMPORTS
            elif isinstance(node, ast.ImportFrom) and node.module:
                pkg = node.module.split(".")[0]
                assert pkg not in FORBIDDEN_CORE_IMPORTS
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id != "print"
                elif (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "sys"
                    and node.func.attr == "exit"
                ):
                    raise AssertionError(f"{py_file.name} 禁止调用 sys.exit()")
