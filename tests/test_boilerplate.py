import pytest

from scrapefold.crawler.boilerplate import strip_repeated_blocks
from scrapefold.html_to_text import html_to_both


@pytest.mark.parametrize(("field", "heading"), [(0, "Overview"), (1, "# Overview")])
def test_navigation_after_unique_title(field: int, heading: str) -> None:
    docs = [
        html_to_both(
            f"<html><head><title>Page {i}</title></head><body>"
            '<nav><p><a href="/">Home</a></p><p><a href="/blog">Blog</a></p></nav>'
            f"<h1>Overview</h1><p>Item {i}.</p><footer>Footer</footer></body></html>",
            base_url="https://example.com/",
        )[field]
        for i in range(3)
    ]
    assert strip_repeated_blocks(docs) == [f"Page {i}\n\n{heading}\n\nItem {i}." for i in range(3)]
    for n in (1, 2):
        assert strip_repeated_blocks(docs[:n]) == docs[:n]


@pytest.mark.parametrize("intro", ["# Heading", "Long " * 40, "Two\nlines"])
def test_no_navigation_skip_inside_content(intro: str) -> None:
    docs = [f"{intro} {i}\n\n[Reference](https://example.com/)\n\nBody {i}" for i in range(3)]
    assert strip_repeated_blocks(docs) == docs


@pytest.mark.parametrize("shared", ["Shared paragraph.", "See [details](https://example.com/)."])
def test_unique_first_paragraph_keeps_shared_content(shared: str) -> None:
    docs = [f"First paragraph {i}.\n\n{shared}\n\nBody {i}" for i in range(3)]
    assert strip_repeated_blocks(docs) == docs


def test_navigation_without_title() -> None:
    docs = [f"[Home](https://example.com/)\n\n# Page {i}\n\nBody {i}" for i in range(3)]
    assert strip_repeated_blocks(docs) == [f"# Page {i}\n\nBody {i}" for i in range(3)]
