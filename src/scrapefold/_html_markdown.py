"""Render Lexbor nodes with the same Markdown conventions as markdownify."""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

from markdownify import MarkdownConverter
from selectolax.lexbor import LexborHTMLParser, LexborNode

_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_FORMATTED = (
    _HEADINGS
    | {"p", "article", "section", "div", "q", "dd", "dt", "dl", "br", "hr"}
    | {"i", "b", "em", "strong", "del", "s", "kbd", "samp", "code", "pre"}
    | {"blockquote", "table", "caption", "figcaption", "sup", "sub"}
)
_INLINE = _HEADINGS | {"td", "th"}
_BLOCK = (
    _INLINE
    | {"p", "blockquote", "article", "div", "section", "ol", "ul", "li", "dl", "dt", "dd"}
    | {"table", "thead", "tbody", "tfoot", "tr"}
)
_OUTSIDE = _BLOCK | {"pre"}
_NEWLINES = re.compile(r"(?<![ \t\r\n])[ \t\r\n]*[\r\n][ \t\r\n]*")
_SPACES = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n\n\n+")


def _resolver(base_url: str) -> Callable[[str], str]:
    """Reuse the page and origin for fragment and root links on link-heavy pages."""
    page = origin = ""
    try:
        base = urlsplit(base_url)
        if base.scheme in ("http", "https") and base.netloc:
            origin = f"{base.scheme}://{base.netloc}"
            page = base._replace(fragment="").geturl()
    except ValueError:
        pass

    @lru_cache(maxsize=1024)
    def resolve(value: str) -> str:
        if not base_url:
            return value
        if (
            value
            and not value.endswith(("?", "#"))
            and not ("\n" in value or "\r" in value or "\t" in value)
        ):
            if page and value.startswith("#"):
                return page + value
            if "/." not in value:
                if value.startswith(("https://", "http://")):
                    return value
                if origin and value.startswith("/") and not value.startswith("//"):
                    return origin + value
        try:
            url = urljoin(base_url, value)
            if urlsplit(url).scheme in ("http", "https"):
                return url
        except ValueError:
            pass
        return value

    return resolve


def _span(cell: LexborNode) -> int:
    value = cell.attrs.get("colspan") or ""
    if not value.isdecimal():
        return 1
    # Match markdownify's colspan limit without parsing unbounded integers.
    digits = value.lstrip("0")
    return 1000 if len(digits) > 3 else max(1, int(digits or "1"))


def _row(node: LexborNode, text: str) -> str:
    row = f"|{text}\n"
    prev = node.prev
    while prev and (prev.is_text_node or prev.is_comment_node):
        prev = prev.prev
    parent = node.parent
    if prev or not parent:
        return row
    cells = [cell for cell in node.iter() if cell.tag in {"th", "td"}]
    width = sum(map(_span, cells))
    separator = "|" + " --- |" * width + "\n"
    if parent.tag == "thead" or all(cell.tag == "th" for cell in cells):
        return row + separator
    if parent.tag == "tbody" and parent.parent and parent.parent.css_first("thead"):
        return row
    return "|" + "  |" * width + "\n" + separator + row


def _list_item(text: str, marker: str) -> str:
    text = text.strip()
    if not text:
        return "\n"
    if "\n" in text:
        indent = " " * (len(marker) + 1)
        text = re.sub(r"\n(?=.)", "\n" + indent, text)
    return f"{marker} {text}\n"


class _Renderer:
    def __init__(self, base_url: str | None) -> None:
        self.resolve = _resolver(base_url or "")
        converter = MarkdownConverter(heading_style="ATX", bullets="-")
        # Only dispatch tags whose formatters never traverse a BeautifulSoup tree.
        self.convert = converter.get_conv_fn_cached  # type: ignore[attr-defined]

    def _children(self, node: LexborNode, tag: str, context: set[str]) -> str:
        number = 1
        if tag == "ol":
            start = node.attrs.get("start") or ""
            if start.isdecimal() and len(start) < 12:
                number = int(start)

        parts: list[str] = []
        child = node.first_child
        while child is not None:
            following = child.next
            if child.is_text_node:
                part = child.text_content or ""
                if "pre" not in context:
                    if len(part) > 1 and ("\n" in part or "\r" in part):
                        part = _NEWLINES.sub("\n", part)
                    if "  " in part or "\t" in part:
                        part = _SPACES.sub(" ", part)
                if "_noformat" not in context:
                    part = part.replace("*", r"\*").replace("_", r"\_")
                if part and part[0].isspace():
                    prev = child.prev
                    if (prev and prev.tag in _OUTSIDE) or (not prev and tag in _BLOCK):
                        part = part.lstrip(" \t\r\n")
                if (
                    part
                    and part[-1].isspace()
                    and (following.tag in _OUTSIDE if following else tag in _BLOCK)
                ):
                    part = part.rstrip()
            elif tag == "ol" and child.tag == "li":
                part = self.walk(child, context, f"{number}.")
                number += 1
            else:
                part = self.walk(child, context)
            if part:
                parts.append(part)
            child = following
        return "".join(parts)

    def walk(self, node: LexborNode, parents: set[str], marker: str = "-") -> str:
        tag = node.tag or ""
        if tag in {"script", "style", "-comment", "meta", "link", "input", "source"}:
            return ""
        # Template content lives outside the regular child list in Lexbor.
        if tag == "template":
            fragments = node.template_fragments()
            return self.walk(fragments[0], parents) if fragments else ""
        context = parents
        if tag in _INLINE:
            context = parents | {"_inline"}
        elif tag in {"code", "kbd", "samp", "pre"}:
            context = parents | {tag, "_noformat"}
        elif tag == "li":
            context = parents | {"li"}

        text = self._children(node, tag, context)
        if tag == "a":
            if not text or "_noformat" in parents:
                return text
            attrs = node.attrs
            href = attrs.get("href")
            if href is not None or "href" in attrs:
                href = self.resolve(href or "")
            return self.convert(tag)({"href": href, "title": attrs.get("title")}, text, parents)
        if tag == "img":
            image = node.attributes
            alt = image.get("alt") or ""
            if "_inline" in parents:
                return alt
            src = self.resolve(image.get("src") or "") if "src" in image else ""
            title = (image.get("title") or "").replace('"', r"\"")
            if title:
                src += f' "{title}"'
            return f"![{alt}]({src})"
        if tag in {"li", "td", "th", "blockquote"} and "\n\n\n" in text:
            text = _BLANKS.sub("\n\n", text)
        if tag == "li":
            return _list_item(text, marker)
        if tag in {"ul", "ol"}:
            if "li" in parents:
                return "\n" + text.rstrip()
            sibling = node.next
            while sibling and (
                sibling.is_comment_node or (sibling.is_text_node and not sibling.text().strip())
            ):
                sibling = sibling.next
            return "\n\n" + text + ("\n" if sibling and sibling.tag not in {"ul", "ol"} else "")
        if tag in {"td", "th"}:
            return " " + text.strip().replace("\n", " ") + " |" * _span(node)
        if tag == "tr":
            return _row(node, text)
        if tag == "video" and "_inline" not in parents:
            src = node.attrs.get("src") or ""
            if not src and (source := node.css_first("source[src]")):
                src = source.attrs.get("src") or ""
            if poster := node.attrs.get("poster"):
                text = f"![{text}]({poster})"
            return f"[{text}]({src})" if src else text
        if tag in _FORMATTED:
            return self.convert(tag)(node, text, parents)
        return text


def render(html: str, base_url: str | None) -> str:
    if not html or not html.strip():
        return ""
    tree = LexborHTMLParser(html)
    # Syntax highlighting can add a span around every token.
    tree.unwrap_tags(["span"])
    tree.merge_text_nodes()
    root = tree.root
    if root is None:
        return ""
    try:
        return _BLANKS.sub("\n\n", _Renderer(base_url).walk(root, set())).strip()
    except RecursionError:
        # Pathological nesting can exceed Python's stack even for a valid Lexbor tree.
        tree.strip_tags(["script", "style"])
        return tree.text(separator=" ", strip=True)
