from pathlib import Path

from md_linkcheck.core.models import LinkItem, LinkKind
from md_linkcheck.core.parser import extract_links, parse_file

SAMPLE_PATH = Path("docs/demo.md")


def test_extracts_external_and_local_links_with_exact_line_numbers() -> None:
    content = (
        "# Title\n"
        "\n"
        "Visit [Example](https://example.com) now.\n"
        "Read [Guide](./guide.md#intro) and [HTTP](HTTP://example.org/test).\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(SAMPLE_PATH, 3, "https://example.com", LinkKind.EXTERNAL),
        LinkItem(SAMPLE_PATH, 4, "./guide.md#intro", LinkKind.LOCAL),
        LinkItem(SAMPLE_PATH, 4, "HTTP://example.org/test", LinkKind.EXTERNAL),
    ]


def test_extracts_local_and_external_images() -> None:
    content = (
        "![Logo](images/logo.png)\n![Remote](https://cdn.example.com/banner.webp)\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(SAMPLE_PATH, 1, "images/logo.png", LinkKind.LOCAL),
        LinkItem(
            SAMPLE_PATH,
            2,
            "https://cdn.example.com/banner.webp",
            LinkKind.EXTERNAL,
        ),
    ]


def test_multiple_links_on_single_line() -> None:
    content = "See [A](a.md), [B](https://b.example), and ![C](c.png)."
    items = extract_links(content, SAMPLE_PATH)

    assert [(i.line_number, i.raw_target, i.kind) for i in items] == [
        (1, "a.md", LinkKind.LOCAL),
        (1, "https://b.example", LinkKind.EXTERNAL),
        (1, "c.png", LinkKind.LOCAL),
    ]


def test_ignores_fenced_code_blocks_and_preserves_line_numbers() -> None:
    content = (
        "Line 1 [real-1](ok1.md)\n"
        "```python\n"
        "url = '[fake-1](https://fake1.example)'\n"
        "```\n"
        "~~~markdown\n"
        "![fake-2](fake2.png)\n"
        "~~~\n"
        "Line 8 [real-2](ok2.md)\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(SAMPLE_PATH, 1, "ok1.md", LinkKind.LOCAL),
        LinkItem(SAMPLE_PATH, 8, "ok2.md", LinkKind.LOCAL),
    ]


def test_ignores_inline_code_but_keeps_real_links_on_same_line() -> None:
    content = (
        "Use `[fake-1](a.md)` and `` `[fake-2](b.md)` `` then [real](ok.md).\n"
        "```[fake-3](c.md)``` and [real-2](https://ok.example)\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(SAMPLE_PATH, 1, "ok.md", LinkKind.LOCAL),
        LinkItem(SAMPLE_PATH, 2, "https://ok.example", LinkKind.EXTERNAL),
    ]


def test_filters_anchors_non_http_schemes_and_empty_targets() -> None:
    content = (
        "[Anchor](#section-1)\n"
        "[Mail](mailto:user@example.com)\n"
        "[Phone](tel:+123456789)\n"
        "[Script](javascript:void(0))\n"
        "[Data](data:text/plain;base64,SGk=)\n"
        "[Empty]()\n"
        "[Blank](   )\n"
    )
    assert extract_links(content, SAMPLE_PATH) == []


def test_handles_urls_with_parentheses() -> None:
    url = "https://en.wikipedia.org/wiki/Python_(programming_language)"
    content = f"Learn [Python]({url}) today."
    items = extract_links(content, SAMPLE_PATH)

    assert items == [LinkItem(SAMPLE_PATH, 1, url, LinkKind.EXTERNAL)]


def test_handles_optional_titles_and_angle_bracket_destinations() -> None:
    content = (
        '[Titled](https://example.com/docs "Official Docs")\n'
        "[Spaced](<docs/my guide.md> 'Local Guide')\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(SAMPLE_PATH, 1, "https://example.com/docs", LinkKind.EXTERNAL),
        LinkItem(SAMPLE_PATH, 2, "docs/my guide.md", LinkKind.LOCAL),
    ]


def test_handles_nested_badge_image_inside_link() -> None:
    content = (
        "[![CI](https://img.shields.io/badge/ci-pass-green.svg)]"
        "(https://github.com/Fauls0/md-linkcheck)\n"
    )
    items = extract_links(content, SAMPLE_PATH)

    assert items == [
        LinkItem(
            SAMPLE_PATH,
            1,
            "https://img.shields.io/badge/ci-pass-green.svg",
            LinkKind.EXTERNAL,
        ),
        LinkItem(
            SAMPLE_PATH,
            1,
            "https://github.com/Fauls0/md-linkcheck",
            LinkKind.EXTERNAL,
        ),
    ]


def test_ignores_unmatched_or_escaped_brackets() -> None:
    content = (
        "not a link](https://ignored.example)\n"
        r"escaped \[link](https://ignored2.example)" + "\n"
        "unclosed [link](https://ignored3.example\n"
    )
    assert extract_links(content, SAMPLE_PATH) == []


def test_parse_file_reads_fixture_end_to_end() -> None:
    fixture = Path(__file__).resolve().parent / "fixtures" / "sample.md"
    items = parse_file(fixture)

    assert [(i.line_number, i.raw_target, i.kind) for i in items] == [
        (3, "https://example.com", LinkKind.EXTERNAL),
        (3, "./guide.md#install", LinkKind.LOCAL),
        (5, "assets/arch.png", LinkKind.LOCAL),
        (
            12,
            "https://en.wikipedia.org/wiki/Python_(programming_language)",
            LinkKind.EXTERNAL,
        ),
    ]
