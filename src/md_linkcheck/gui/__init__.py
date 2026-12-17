"""md-linkcheck 桌面 GUI 外壳包（v0.2.0）。"""

from .worker import ErrorEvent, FinishedEvent, ProgressEvent, ScanEvent, ScanWorker

__all__ = [
    "ErrorEvent",
    "FinishedEvent",
    "ProgressEvent",
    "ScanEvent",
    "ScanWorker",
]
