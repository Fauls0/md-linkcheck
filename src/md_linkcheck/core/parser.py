"""Markdown 链接与图片解析器。"""

import re
from collections.abc import Iterator
from pathlib import Path

from .models import LinkItem, LinkKind

_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")


def _is_escaped(text: str, index: int) -> bool:
    """判断 index 处的字符前面是否有奇数个反斜杠转义。"""
    backslashes = 0
    pos = index - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 1


def _strip_inline_code(line: str) -> str:
    """将行内代码片段（单反引号或多反引号）替换为空格，防止假链接误报。"""
    result: list[str] = []
    n = len(line)
    i = 0

    while i < n:
        if line[i] == "\\" and i + 1 < n:
            result.append(line[i : i + 2])
            i += 2
            continue

        if line[i] == "`":
            tick_end = i
            while tick_end < n and line[tick_end] == "`":
                tick_end += 1
            tick_len = tick_end - i

            # 查找长度完全相等的闭合反引号序列
            search = tick_end
            close_pos = -1
            while search < n:
                if line[search] == "`":
                    run_end = search
                    while run_end < n and line[run_end] == "`":
                        run_end += 1
                    if run_end - search == tick_len:
                        close_pos = search
                        break
                    search = run_end
                else:
                    search += 1

            if close_pos != -1:
                span_end = close_pos + tick_len
                result.append(" " * (span_end - i))
                i = span_end
            else:
                result.append(line[i:tick_end])
                i = tick_end
            continue

        result.append(line[i])
        i += 1

    return "".join(result)


def _has_matching_open_bracket(line: str, close_idx: int) -> bool:
    """检查 close_idx 处的 `]` 之前是否存在与之配对的未转义 `[`。"""
    if _is_escaped(line, close_idx):
        return False

    depth = 1
    pos = close_idx - 1
    while pos >= 0:
        ch = line[pos]
        if ch == "]" and not _is_escaped(line, pos):
            depth += 1
        elif ch == "[" and not _is_escaped(line, pos):
            depth -= 1
            if depth == 0:
                return True
        pos -= 1
    return False


def _parse_destination(line: str, start: int) -> tuple[str, int] | None:
    """从 `](` 之后的位置提取链接目标与闭合 `)` 下标。"""
    n = len(line)
    pos = start
    while pos < n and line[pos] in (" ", "\t"):
        pos += 1

    if pos >= n:
        return None

    # 尖括号包裹的目标，如 [doc](<docs/my guide.md> "title")
    if line[pos] == "<":
        gt_pos = pos + 1
        while gt_pos < n:
            if line[gt_pos] == ">" and not _is_escaped(line, gt_pos):
                break
            gt_pos += 1
        if gt_pos >= n:
            return None

        target = line[pos + 1 : gt_pos].strip()
        close_paren = line.find(")", gt_pos + 1)
        if close_paren == -1:
            return None
        return target, close_paren

    # 普通目标：使用括号配对计数支持含括号 URL（如维基百科）
    depth = 1
    in_quote: str | None = None
    cur = pos

    while cur < n:
        ch = line[cur]
        if ch == "\\" and cur + 1 < n:
            cur += 2
            continue

        if in_quote is not None:
            if ch == in_quote:
                in_quote = None
            cur += 1
            continue

        if ch in ('"', "'") and cur > pos and line[cur - 1] in (" ", "\t"):
            in_quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                inner = line[pos:cur].strip()
                target = inner.split(maxsplit=1)[0] if inner else ""
                return target, cur
        cur += 1

    return None


def _iter_raw_targets(line: str) -> Iterator[str]:
    """从已剔除行内代码的单行文本中依次提取所有链接/图片目标。"""
    search_pos = 0
    while True:
        idx = line.find("](", search_pos)
        if idx == -1:
            break

        if not _has_matching_open_bracket(line, idx):
            search_pos = idx + 2
            continue

        parsed = _parse_destination(line, idx + 2)
        if parsed is None:
            search_pos = idx + 2
            continue

        target, close_paren = parsed
        yield target
        search_pos = close_paren + 1


def _classify_target(raw_target: str) -> LinkKind | None:
    """过滤非校验目标并区分外链与本地相对路径。"""
    target = raw_target.strip()
    if not target or target.startswith("#"):
        return None

    lower = target.lower()
    if lower.startswith(("http://", "https://")):
        return LinkKind.EXTERNAL

    if _SCHEME_RE.match(target):
        return None

    return LinkKind.LOCAL


def extract_links(content: str, source_file: Path) -> list[LinkItem]:
    """按行扫描 Markdown 内容并提取所有待校验的链接与图片。"""
    items: list[LinkItem] = []
    fence_char: str | None = None
    fence_len = 0

    for line_number, line in enumerate(content.splitlines(), start=1):
        if fence_char is not None:
            stripped = line.lstrip(" ")
            indent = len(line) - len(stripped)
            if (
                indent <= 3
                and stripped.startswith(fence_char * fence_len)
                and stripped.rstrip(" \t").strip(fence_char) == ""
            ):
                fence_char = None
                fence_len = 0
            continue

        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            marker, rest = fence_match.group(1), fence_match.group(2)
            # 反引号围栏的 info string 不能包含反引号（否则属于单行行内代码）
            if not (marker[0] == "`" and "`" in rest):
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        sanitized = _strip_inline_code(line)
        for raw_target in _iter_raw_targets(sanitized):
            kind = _classify_target(raw_target)
            if kind is not None:
                items.append(
                    LinkItem(
                        source_file=source_file,
                        line_number=line_number,
                        raw_target=raw_target,
                        kind=kind,
                    )
                )

    return items


def parse_file(file_path: Path) -> list[LinkItem]:
    """读取指定 Markdown 文件并提取其中的链接与图片条目。"""
    content = file_path.read_text(encoding="utf-8")
    return extract_links(content, source_file=file_path)
