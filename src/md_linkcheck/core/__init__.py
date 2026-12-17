"""md-linkcheck 纯逻辑核心引擎包。"""

from .checker import (
    check_external_link,
    check_link,
    check_local_link,
    create_http_client,
)
from .engine import ProgressCallback, run_scan
from .models import CheckResult, CheckStatus, LinkItem, LinkKind, ScanConfig
from .parser import extract_links, parse_file

__all__ = [
    "CheckResult",
    "CheckStatus",
    "LinkItem",
    "LinkKind",
    "ProgressCallback",
    "ScanConfig",
    "check_external_link",
    "check_link",
    "check_local_link",
    "create_http_client",
    "extract_links",
    "parse_file",
    "run_scan",
]
