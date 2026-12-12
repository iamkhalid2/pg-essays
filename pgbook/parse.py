"""Turn one essay page into clean, semantic XHTML.

The site's pages are 1990s-style markup: the essay sits in a <font> tag inside
layout tables, paragraphs are separated by pairs of <br>, headings are bare
<b> lines and footnotes are "[1]" markers. This module rebuilds real
paragraphs, headings, linked notes and a publication date from that.

Links to other essays are written as ``pgbook:slug`` (optionally with
``#fragment``) so that each output format can point them at its own files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .fetch import BASE_URL, decode_html

MONTHS = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]
_DATE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{4})\b")

INTERNAL_SCHEME = "pgbook:"

# Inline tags kept as they are (after renaming old ones).
INLINE = {"a", "b", "i", "em", "strong", "code", "sup", "sub", "img", "u", "s", "small", "big"}
RENAME = {"tt": "code", "strike": "s", "big": "span", "small": "small", "xmp": "pre", "listing": "pre"}
# Wrappers with no meaning of their own: their children are kept.
TRANSPARENT = {"font", "center", "span", "nobr", "div", "tbody", "thead", "tfoot", "html", "body", "form", "p"}
BLOCK = {"blockquote", "pre", "ul", "ol", "dl", "table", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}
DROP = {"script", "style", "map", "noscript", "iframe", "object", "embed", "head", "input", "select", "textarea", "button", "area"}

_PROMO = re.compile(
    r"want to start a startup|get funded by|y combinator is now|"
    r"if you liked this|you'll also like|new:\s|apply for funding",
    re.I,
)
_SPACER_IMG = re.compile(r"spacer|trans_1x1|/dot\.gif|blank\.gif", re.I)
_NOTE_HEADINGS = {"notes", "note", "footnotes", "endnotes"}
_NOTE_START = re.compile(r"^\s*\[\s*(?:<a id=\"[^\"]*\"\s*>)?\s*(\d+)\s*(?:</a>)?\s*\]\s*")
_REF_LINKED = re.compile(r"\[\s*<a href=\"#[^\"]*\"\s*>\s*(\d+)\s*</a>\s*\]")
_REF_PLAIN = re.compile(r"\[(\d{1,3})\]")


@dataclass
class Image:
    url: str
    alt: str


@dataclass
class Essay:
    slug: str
    title: str
    url: str
    date: dt.date | None = None
    date_text: str = ""
    body_html: str = ""
    notes_intro: str = ""
    notes: list[tuple[int, str]] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    word_count: int = 0

    @property
    def anchor(self) -> str:
        return f"e-{self.slug}"

    @property
    def digest(self) -> str:
        payload = "\x1f".join(
            [self.title, self.date_text, self.body_html, self.notes_intro]
            + [f"{number}:{html}" for number, html in self.notes]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ParseError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Locating and cleaning the essay container
# --------------------------------------------------------------------------- #

def _text_len(node: Tag) -> int:
    return len(node.get_text(" ", strip=True))


def _find_container(soup: BeautifulSoup) -> Tag:
    fonts = [
        f for f in soup.find_all("font")
        if (f.get("face") or "").lower().startswith("verdana") and f.get("size") == "2"
    ]
    best = max(fonts, key=_text_len, default=None)
    if best is not None:
        # Unclosed tags make the parser end the <font> early on some pages, so
        # the essay is taken from the table cell that holds it.
        cell = best.find_parent("td")
        if cell is not None and _text_len(cell) >= 200:
            return cell
        if _text_len(best) >= 200:
            return best
    cells = soup.find_all("td")
    best = max(cells, key=_text_len, default=None)
    if best is not None and _text_len(best) >= 200:
        return best
    body = soup.body
    if body is None:
        raise ParseError("page has no body")
    return body


def _is_data_table(table: Tag) -> bool:
    rows = [r for r in table.find_all("tr") if r.find_parent("table") is table]
    multi = [r for r in rows if len(r.find_all(["td", "th"], recursive=False)) >= 2]
    if len(multi) < 2:
        return False
    cells = [c for r in multi for c in r.find_all(["td", "th"], recursive=False)]
    filled = [c for c in cells if c.get_text(strip=True)]
    if len(filled) < 4:
        return False
    return max(len(c.get_text(" ", strip=True)) for c in filled) < 400


def _clean_tree(container: Tag) -> None:
    for comment in container.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in container.find_all(DROP):
        tag.decompose()

    # Innermost tables first, so an unwrapped outer table sees settled content.
    for table in reversed(container.find_all("table")):
        if table.decomposed:
            continue
        text = table.get_text(" ", strip=True)
        if (len(text) < 600 and _PROMO.search(text)) or not text and not table.find("img"):
            table.decompose()
        elif _is_data_table(table):
            table["data-keep"] = "1"
        else:
            # A layout table: keep what its cells hold, as separate paragraphs.
            soup = _soup_of(table)
            for cell in table.find_all(["td", "th"]):
                if cell.find_parent("table") is table:
                    cell.insert_after(soup.new_tag("br"))
                    cell.insert_after(soup.new_tag("br"))
                    cell.unwrap()
            for inner in table.find_all(["tr", "tbody", "thead", "tfoot", "caption"]):
                if inner.find_parent("table") is table:
                    inner.unwrap()
            table.unwrap()


def _soup_of(tag: Tag) -> BeautifulSoup:
    node = tag
    while node.parent is not None:
        node = node.parent
    return node  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# Serialising inline content and rebuilding blocks
# --------------------------------------------------------------------------- #

class _Context:
    def __init__(self, slug: str, title: str, known_slugs: set[str]) -> None:
        self.slug = slug
        self.title = title
        self.known_slugs = known_slugs
        self.images: list[Image] = []

    def anchor_id(self, name: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9_-]", "-", name.strip())
        return f"e-{self.slug}--{safe}"

    def href(self, raw: str) -> str | None:
        raw = re.sub(r"\s+", "", raw)  # some links are broken across lines
        if not raw or raw.lower().startswith(("javascript:", "data:")):
            return None
        if raw.startswith("#"):
            return "#" + self.anchor_id(raw[1:]) if len(raw) > 1 else None
        absolute = urljoin(BASE_URL, raw)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https", "mailto"):
            return None
        host = parts.netloc.lower().removeprefix("www.")
        if host == "paulgraham.com":
            match = re.fullmatch(r"/([A-Za-z0-9_-]+)\.html", parts.path)
            if match and match.group(1) in self.known_slugs:
                target = match.group(1)
                link = INTERNAL_SCHEME + target
                if parts.fragment:
                    safe = re.sub(r"[^A-Za-z0-9_-]", "-", parts.fragment)
                    link += f"#e-{target}--{safe}"
                return link
            return parts._replace(scheme="https").geturl()
        return absolute

    def image(self, tag: Tag) -> str:
        src = (tag.get("src") or "").strip()
        alt = " ".join((tag.get("alt") or "").split())
        if not src or _SPACER_IMG.search(src):
            return ""
        for attr in ("width", "height"):
            value = str(tag.get(attr) or "")
            if value.isdigit() and int(value) <= 4:
                return ""
        # The essay's title is drawn as an image at the top of each page.
        if alt and _norm(alt) == _norm(self.title):
            return ""
        url = urljoin(BASE_URL, src)
        if urlsplit(url).scheme not in ("http", "https"):
            return ""
        self.images.append(Image(url=url, alt=alt))
        return f'<img src="{escape(url, quote=True)}" alt="{escape(alt, quote=True)}"/>'


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _inline(node, ctx: _Context) -> str:
    """Serialise a node that is known to hold only inline content."""
    if isinstance(node, NavigableString):
        return escape(re.sub(r"\s+", " ", str(node)), quote=False)
    name = RENAME.get(node.name, node.name)
    inner = "".join(_inline(child, ctx) for child in node.children)
    if node.name == "br":
        return "<br/>"
    if node.name == "img":
        return ctx.image(node)
    if node.name == "a":
        attrs = ""
        anchor = node.get("name") or node.get("id")
        if anchor:
            attrs += f' id="{ctx.anchor_id(anchor)}"'
        href = ctx.href(node.get("href") or "")
        if href:
            attrs += f' href="{escape(href, quote=True)}"'
        if not attrs:
            return inner
        return f"<a{attrs}>{inner}</a>"
    if name in INLINE and name != "span":
        if not inner.strip() and name != "img":
            return inner
        return f"<{name}>{inner}</{name}>"
    return inner


def _has_break(node: Tag) -> bool:
    """True if an inline element holds a paragraph break or a block."""
    if node.find(list(BLOCK)) is not None:
        return True
    for br in node.find_all("br"):
        sibling = br.next_sibling
        while isinstance(sibling, NavigableString) and not str(sibling).strip():
            sibling = sibling.next_sibling
        if isinstance(sibling, Tag) and sibling.name == "br":
            return True
    return False


def _tokens(node: Tag, ctx: _Context, wrappers: tuple[str, ...] = ()):
    """Flatten content into ('inline', html) / ('br',) / ('block', html) tokens."""
    for child in node.children:
        if isinstance(child, NavigableString):
            if isinstance(child, Comment):
                continue
            yield ("inline", _wrap(_inline(child, ctx), wrappers))
            continue
        name = child.name
        if name in DROP:
            continue
        if name == "br":
            yield ("br",)
        elif name == "table":
            yield ("block", _table(child, ctx))
        elif name in ("pre", "xmp", "listing"):
            code = escape(child.get_text().strip("\n"), quote=False)
            if code.strip():
                yield ("block", f"<pre><code>{code}</code></pre>")
        elif name == "hr":
            yield ("block", "<hr/>")
        elif name == "blockquote":
            inner = "".join(_blocks(child, ctx))
            if inner:
                yield ("block", f"<blockquote>{inner}</blockquote>")
        elif name in ("ul", "ol"):
            items = []
            for li in child.find_all("li"):
                if li.find_parent(["ul", "ol"]) is not child:
                    continue
                inner = "".join(_blocks(li, ctx, lone_paragraph_plain=True))
                if inner:
                    items.append(f"<li>{inner}</li>")
            if items:
                yield ("block", f"<{name}>{''.join(items)}</{name}>")
            else:
                yield from _tokens(child, ctx, wrappers)
        elif name == "li":
            # A stray <li> outside any list.
            yield ("br",)
            yield ("br",)
            yield ("inline", "• ")
            yield from _tokens(child, ctx, wrappers)
            yield ("br",)
            yield ("br",)
        elif name in ("dl", "dt", "dd"):
            yield ("br",)
            yield ("br",)
            yield from _tokens(child, ctx, wrappers)
            yield ("br",)
            yield ("br",)
        elif re.fullmatch(r"h[1-6]", name):
            text = "".join(_inline(c, ctx) for c in child.children).strip()
            if text:
                yield ("block", f"<h2>{text}</h2>")
        elif name == "p":
            yield ("br",)
            yield ("br",)
            yield from _tokens(child, ctx, wrappers)
            yield ("br",)
            yield ("br",)
        elif name in TRANSPARENT:
            yield from _tokens(child, ctx, wrappers)
        elif name in INLINE or name in RENAME:
            if _has_break(child):
                tag = RENAME.get(name, name)
                extra = (tag,) if tag in ("b", "i", "em", "strong", "code", "u") else ()
                yield from _tokens(child, ctx, wrappers + extra)
            else:
                yield ("inline", _wrap(_inline(child, ctx), wrappers))
        else:
            yield from _tokens(child, ctx, wrappers)


def _wrap(html: str, wrappers: tuple[str, ...]) -> str:
    if not html.strip():
        return html
    for tag in reversed(wrappers):
        html = f"<{tag}>{html}</{tag}>"
    return html


def _table(table: Tag, ctx: _Context) -> str:
    rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        cells = []
        for cell in tr.find_all(["td", "th"], recursive=False):
            inner = "".join(_inline(c, ctx) for c in cell.children).strip()
            cells.append(f"<{cell.name}>{inner}</{cell.name}>")
        if cells:
            rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table><tbody>{''.join(rows)}</tbody></table>" if rows else ""


def _tidy(html: str) -> str:
    html = re.sub(r"\s+", " ", html)
    html = re.sub(r"^(?:\s|<br/>)+|(?:\s|<br/>)+$", "", html)
    return html


def _blocks(node: Tag, ctx: _Context, lone_paragraph_plain: bool = False) -> list[str]:
    """Rebuild paragraphs: two or more consecutive <br> end a paragraph."""
    out: list[str] = []
    buffer: list[str] = []
    pending_breaks = 0
    paragraphs = 0

    def flush() -> None:
        nonlocal paragraphs
        html = _tidy("".join(buffer))
        buffer.clear()
        if re.sub(r"<br/>|\s", "", html):
            out.append(f"<p>{html}</p>")
            paragraphs += 1

    for token in _tokens(node, ctx):
        if token[0] == "br":
            pending_breaks += 1
            continue
        if token[0] == "inline":
            if not token[1].strip():
                # Whitespace between two <br> must not hide the pair.
                if buffer and pending_breaks == 0:
                    buffer.append(token[1])
                continue
            if pending_breaks >= 2:
                flush()
            elif pending_breaks == 1 and buffer:
                buffer.append("<br/>")
            pending_breaks = 0
            buffer.append(token[1])
        else:
            flush()
            pending_breaks = 0
            if token[1]:
                out.append(token[1])
    flush()
    if lone_paragraph_plain and len(out) == 1 and paragraphs == 1:
        return [out[0][3:-4]]
    return out


# --------------------------------------------------------------------------- #
# Dates, headings and notes
# --------------------------------------------------------------------------- #

def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def parse_date(text: str) -> dt.date | None:
    match = _DATE.search(text)
    if not match:
        return None
    return dt.date(int(match.group(2)), MONTHS.index(match.group(1)) + 1, 1)


def _extract_date(blocks: list[str]) -> tuple[dt.date | None, str]:
    """Find the dateline among the first few blocks and remove it."""
    for index, block in enumerate(blocks[:6]):
        if not block.startswith("<p>"):
            continue
        text = _plain(block)
        match = _DATE.search(text)
        if not match:
            continue
        if len(text) <= 70 and match.start() <= 12:
            del blocks[index]
            return parse_date(text), text
        # Dateline glued to the first paragraph by a single <br>.
        lead = re.match(r"<p>((?:<[a-z]+>)*[^<]{0,70}?)<br/>", block)
        if lead and _DATE.search(lead.group(1)) and match.start() <= 12:
            dateline = _plain(lead.group(1))
            blocks[index] = "<p>" + block[lead.end():]
            return parse_date(dateline), dateline
    return None, ""


_HEADING = re.compile(r"<p>\s*<(b|strong)>(.{1,90}?)</\1>\s*</p>", re.S)


def _promote_headings(blocks: list[str]) -> list[str]:
    out = []
    for block in blocks:
        match = _HEADING.fullmatch(block)
        if match and "<br/>" not in match.group(2) and not _plain(match.group(2)).endswith((".", ",")):
            out.append(f"<h2>{match.group(2).strip()}</h2>")
        else:
            out.append(block)
    return out


def _split_notes(
    blocks: list[str],
) -> tuple[list[str], str, list[tuple[int, str]], list[str]]:
    """Split blocks into body, notes preamble, numbered notes and what follows."""
    start = None
    for index, block in enumerate(blocks):
        if block.startswith("<h2>") and _plain(block).lower().rstrip(":") in _NOTE_HEADINGS:
            start = index
    if start is None:
        # Some essays have notes with no heading: look for a trailing run of "[n]".
        for index, block in enumerate(blocks):
            if block.startswith("<p>") and _NOTE_START.match(block[3:]):
                number = int(_NOTE_START.match(block[3:]).group(1))
                if number == 1 and index > len(blocks) // 2:
                    start = index - 1
                    break
        if start is None:
            return blocks, "", [], []
        body, rest = blocks[: start + 1], blocks[start + 1:]
    else:
        body, rest = blocks[:start], blocks[start + 1:]

    notes: list[tuple[int, list[str]]] = []
    intro: list[str] = []
    tail: list[str] = []
    for index, block in enumerate(rest):
        match = _NOTE_START.match(block[3:]) if block.startswith("<p>") else None
        if match:
            notes.append((int(match.group(1)), ["<p>" + block[3 + match.end():]]))
            continue
        ends_notes = block.startswith(("<h2>", "<hr/>")) or re.match(
            r"<p>\s*(<b>|<strong>)?\s*Thanks\b", block
        )
        if ends_notes:
            tail = rest[index:]
            break
        if notes:
            notes[-1][1].append(block)
        elif len(intro) < 3:
            # A few lines of preamble may sit between the heading and note 1.
            intro.append(block)
        else:
            return blocks, "", [], []
    if not notes:
        return blocks, "", [], []
    return body, "".join(intro), [(number, "".join(parts)) for number, parts in notes], tail


def _link_references(html: str, slug: str, numbers: set[int], seen: set[int]) -> str:
    def anchor(number: int) -> str:
        ident = ""
        if number not in seen:
            seen.add(number)
            ident = f' id="e-{slug}--ref{number}"'
        return (
            f'<sup class="noteref"><a{ident} href="#e-{slug}--note{number}" '
            f'epub:type="noteref" role="doc-noteref">{number}</a></sup>'
        )

    def linked(match: re.Match) -> str:
        number = int(match.group(1))
        return anchor(number) if number in numbers else f"[{number}]"

    def plain(match: re.Match) -> str:
        number = int(match.group(1))
        return anchor(number) if number in numbers else match.group(0)

    html = _REF_LINKED.sub(linked, html)
    # Plain "[1]" markers, but never inside code or inside a tag.
    pieces = re.split(r"(<pre>.*?</pre>|<code>.*?</code>|<[^>]+>)", html, flags=re.S)
    for index in range(0, len(pieces), 2):
        pieces[index] = _REF_PLAIN.sub(plain, pieces[index])
    html = "".join(pieces)
    return re.sub(r"\s+(<sup class=\"noteref\">)", r"\1", html)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def parse_essay(
    slug: str,
    raw: bytes | str,
    index_title: str = "",
    known_slugs: set[str] | None = None,
) -> Essay:
    html = decode_html(raw) if isinstance(raw, bytes) else raw
    soup = BeautifulSoup(html, "lxml")

    title = index_title
    if soup.title and soup.title.get_text(strip=True):
        title = " ".join(soup.title.get_text().split())
    if not title:
        raise ParseError(f"{slug}: no title")

    container = _find_container(soup)
    _clean_tree(container)
    ctx = _Context(slug, title, known_slugs or set())
    blocks = _blocks(container, ctx)

    date, date_text = _extract_date(blocks)
    blocks = _promote_headings(blocks)
    body, notes_intro, notes, tail = _split_notes(blocks)

    numbers = {number for number, _ in notes}
    seen: set[int] = set()
    body = [_link_references(block, slug, numbers, seen) for block in body]
    # Trailing horizontal rules and empty leftovers add nothing in a book.
    while tail and tail[-1] == "<hr/>":
        tail.pop()
    while body and body[-1] == "<hr/>":
        body.pop()

    essay = Essay(
        slug=slug,
        title=title,
        url=urljoin(BASE_URL, f"{slug}.html"),
        date=date,
        date_text=date_text,
        body_html="".join(body + tail),
        notes_intro=notes_intro,
        notes=notes,
        images=ctx.images,
    )
    essay.word_count = len(_plain(essay.body_html).split()) + sum(
        len(_plain(text).split()) for _, text in notes
    )
    return essay
