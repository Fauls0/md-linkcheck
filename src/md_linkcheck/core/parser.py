"""Markdown 链接与图片解析器。"""

import html
import re
from collections.abc import Iterator
from pathlib import Path

from .models import LinkItem, LinkKind

_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")
_REF_DEF_RE = re.compile(r"^[ ]{0,3}\[(?!\^)([^\]]+)\]:[ \t]*(.+)$")
_AUTOLINK_RE = re.compile(r"<(https?://[^>\s]+)>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<(a|img)\b([^>]*)>", re.IGNORECASE)
_HTML_HREF_RE = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_HTML_SRC_RE = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def _is_escaped(text: str, index: int) -> bool:
    """判断 index 处的字符前面是否有奇数个反斜杠转义。"""
    backslashes = 0
    pos = index - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 1


def _sanitize_line(line: str, in_comment: bool) -> tuple[str, bool]:
    """单趟剥离行内代码与 HTML 注释（支持跨行注释），防止假链接误报。"""
    result: list[str] = []
    n = len(line)
    i = 0

    while i < n:
        if in_comment:
            end = line.find("-->", i)
            if end == -1:
                result.append(" " * (n - i))
                return "".join(result), True
            span_end = end + 3
            result.append(" " * (span_end - i))
            i = span_end
            in_comment = False
            continue

        if line[i] == "\\" and i + 1 < n:
            result.append(line[i : i + 2])
            i += 2
            continue

        if line.startswith("<!--", i):
            end = line.find("-->", i + 4)
            if end == -1:
                result.append(" " * (n - i))
                return "".join(result), True
            span_end = end + 3
            result.append(" " * (span_end - i))
            i = span_end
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

    return "".join(result), False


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


def _parse_ref_definition(line: str) -> str | None:
    """解析引用式链接定义行 `[id]: target "title"`，非定义行返回 None。"""
    match = _REF_DEF_RE.match(line)
    if not match or not match.group(1).strip():
        return None

    rest = match.group(2).strip()
    if not rest:
        return None

    if rest.startswith("<"):
        gt_pos = 1
        while gt_pos < len(rest):
            if rest[gt_pos] == ">" and not _is_escaped(rest, gt_pos):
                break
            gt_pos += 1
        if gt_pos >= len(rest):
            return None
        target = rest[1:gt_pos].strip()
        trailing = rest[gt_pos + 1 :].strip()
        if trailing and trailing[0] not in ('"', "'", "("):
            return None
        return target

    parts = rest.split(maxsplit=1)
    target = parts[0]
    if len(parts) == 2:
        trailing = parts[1].strip()
        if trailing and trailing[0] not in ('"', "'", "("):
            return None
    return target


def _iter_inline_targets(line: str) -> Iterator[tuple[int, str, int, int]]:
    """提取 Markdown 行内链接目标及其 `](...)` 区间 `(pos, target, start, end)`。"""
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
        yield idx, target, idx, close_paren + 1
        search_pos = close_paren + 1


def _iter_line_targets(sanitized: str) -> Iterator[str]:
    """从已清理的单行文本中按从左到右顺序提取所有链接/图片目标。"""
    ref_target = _parse_ref_definition(sanitized)
    if ref_target is not None:
        yield ref_target
        return

    hits: list[tuple[int, str]] = []
    masked_chars = list(sanitized)

    for pos, target, span_start, span_end in _iter_inline_targets(sanitized):
        hits.append((pos, target))
        masked_chars[span_start:span_end] = [" "] * (span_end - span_start)

    masked = "".join(masked_chars)

    for match in _AUTOLINK_RE.finditer(masked):
        hits.append((match.start(), match.group(1)))

    for match in _HTML_TAG_RE.finditer(masked):
        tag = match.group(1).lower()
        attrs = match.group(2)
        attr_re = _HTML_HREF_RE if tag == "a" else _HTML_SRC_RE
        attr_match = attr_re.search(attrs)
        if attr_match is not None:
            raw_val = attr_match.group(1)
            if raw_val is None:
                raw_val = attr_match.group(2)
            if raw_val is not None:
                hits.append((match.start(), html.unescape(raw_val)))

    hits.sort(key=lambda pair: pair[0])
    for _, target in hits:
        yield target


def _classify_and_normalize(raw_target: str) -> tuple[str, LinkKind] | None:
    """过滤非校验目标，区分外链与本地路径，并将协议相对 URL 规范为 https。"""
    target = raw_target.strip()
    if not target or target.startswith("#"):
        return None

    if target.startswith("//") and len(target) > 2 and target[2] != "/":
        return f"https:{target}", LinkKind.EXTERNAL

    lower = target.lower()
    if lower.startswith(("http://", "https://")):
        return target, LinkKind.EXTERNAL

    if _SCHEME_RE.match(target):
        return None

    return target, LinkKind.LOCAL


def _read_text_with_fallback(file_path: Path) -> str:
    """按 UTF-8(含 BOM) → GB18030 → UTF-8 容错替换顺序解码文本。"""
    raw_bytes = file_path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def extract_links(content: str, source_file: Path) -> list[LinkItem]:
    """按行扫描 Markdown 内容并提取所有待校验的链接与图片。"""
    items: list[LinkItem] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False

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

        if not in_comment:
            fence_match = _FENCE_OPEN_RE.match(line)
            if fence_match:
                marker, rest = fence_match.group(1), fence_match.group(2)
                # 反引号围栏的 info string 不能包含反引号（否则属于单行行内代码）
                if not (marker[0] == "`" and "`" in rest):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue

        sanitized, in_comment = _sanitize_line(line, in_comment)
        for raw_target in _iter_line_targets(sanitized):
            classified = _classify_and_normalize(raw_target)
            if classified is not None:
                normalized_target, kind = classified
                items.append(
                    LinkItem(
                        source_file=source_file,
                        line_number=line_number,
                        raw_target=normalized_target,
                        kind=kind,
                    )
                )

    return items


def parse_file(file_path: Path) -> list[LinkItem]:
    """读取指定 Markdown 文件（支持非 UTF-8 编码容错）并提取链接与图片条目。"""
    content = _read_text_with_fallback(file_path)
    return extract_links(content, source_file=file_path)
