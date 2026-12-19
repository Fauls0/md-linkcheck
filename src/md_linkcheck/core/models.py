"""核心数据契约与枚举定义。"""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class LinkKind(StrEnum):
    """链接类型：外部 HTTP(S) 链接或本地文档/图片相对路径。"""

    EXTERNAL = "external"
    LOCAL = "local"


class CheckStatus(StrEnum):
    """单条链接的校验状态。"""

    OK = "ok"
    BROKEN = "broken"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class LinkItem:
    """从 Markdown 中提取出的单条链接条目。"""

    source_file: Path
    line_number: int
    raw_target: str
    kind: LinkKind


@dataclass(frozen=True)
class CheckResult:
    """单条链接的校验结果。"""

    item: LinkItem
    status: CheckStatus
    status_code: int | None = None
    reason: str = ""


@dataclass
class ScanConfig:
    """一次扫描任务的配置参数。"""

    target_path: Path
    concurrency: int = 10
    timeout_seconds: float = 10.0
    ignore_patterns: list[str] = field(default_factory=list)
    per_host_concurrency: int = 3
    max_retries: int = 2
