"""Assemble parsed essays into a book: ordering, images and shared HTML."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import re
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlsplit

from PIL import Image as PILImage

from .fetch import Fetcher, FetchError, IndexEntry
from .parse import INTERNAL_SCHEME, Essay

BOOK_TITLE = "Essays"
BOOK_AUTHOR = "Paul Graham"
SOURCE_SITE = "paulgraham.com"

_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_IMG = re.compile(r'<img src="([^"]*)" alt="([^"]*)"/>')
_MEDIA = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "GIF": ("gif", "image/gif")}


@dataclass
class BookImage:
    name: str
    media_type: str
    data: bytes


@dataclass
class Book:
    essays: list[Essay]
    built: dt.date
    images: dict[str, BookImage] = field(default_factory=dict)  # keyed by source URL
    themes: dict[str, str] = field(default_factory=dict)  # slug -> theme id

    @property
    def title(self) -> str:
        return BOOK_TITLE

    @property
    def author(self) -> str:
        return BOOK_AUTHOR

    @property
    def years(self) -> tuple[int, int]:
        dated = [e.date.year for e in self.essays if e.date]
        return (min(dated), max(dated)) if dated else (self.built.year, self.built.year)

    @property
    def word_count(self) -> int:
        return sum(e.word_count for e in self.essays)

    def by_theme(self) -> list[tuple["Theme", list[Essay]]]:
        from .categorise import THEMES

        return [
            (theme, [e for e in self.essays if self.themes.get(e.slug) == theme.id])
            for theme in THEMES
            if any(self.themes.get(e.slug) == theme.id for e in self.essays)
        ]

    def theme_name(self, essay: Essay) -> str:
        from .categorise import THEME_BY_ID

        theme = THEME_BY_ID.get(self.themes.get(essay.slug, ""))
        return theme.name if theme else ""

    def by_year(self) -> list[tuple[str, list[Essay]]]:
        groups: list[tuple[str, list[Essay]]] = []
        for essay in self.essays:
            label = str(essay.date.year) if essay.date else "Undated"
            if not groups or groups[-1][0] != label:
                groups.append((label, []))
            groups[-1][1].append(essay)
        return groups


def order_essays(essays: list[Essay], index: list[IndexEntry]) -> list[Essay]:
    """Oldest first. The index lists newest first, which breaks ties and
    places the few undated essays next to their neighbours."""
    position = {entry.slug: i for i, entry in enumerate(reversed(index))}
    ordered = sorted(essays, key=lambda e: position.get(e.slug, len(position)))
    last = dt.date.min
    keys: dict[str, tuple[dt.date, int]] = {}
    for essay in ordered:
        if essay.date:
            last = essay.date
        elif last != dt.date.min:
            essay.date = last
        keys[essay.slug] = (essay.date or dt.date.min, position.get(essay.slug, 0))
    return sorted(ordered, key=lambda e: keys[e.slug])


def load_images(book: Book, fetcher: Fetcher, log=print) -> None:
    """Download each essay's images. Tiny decorative ones and any that fail
    to load are dropped from the text rather than breaking the build."""
    for essay in book.essays:
        for image in essay.images:
            key = _strip_query(image.url)
            if key in book.images:
                continue
            try:
                data = fetcher.get(image.url)
                with PILImage.open(io.BytesIO(data)) as picture:
                    picture.load()
                    if max(picture.size) < 48:
                        continue
                    if picture.format in _MEDIA and not getattr(picture, "is_animated", False):
                        extension, media_type = _MEDIA[picture.format]
                    else:
                        picture.seek(0)
                        buffer = io.BytesIO()
                        picture.convert("RGBA").save(buffer, "PNG")
                        data, extension, media_type = buffer.getvalue(), "png", "image/png"
            except (FetchError, OSError, ValueError) as error:
                log(f"  image skipped ({essay.slug}): {error}")
                continue
            name = f"img-{hashlib.sha256(key.encode()).hexdigest()[:12]}.{extension}"
            book.images[key] = BookImage(name=name, media_type=media_type, data=data)


def _strip_query(url: str) -> str:
    return urlsplit(url)._replace(query="", fragment="").geturl()


# --------------------------------------------------------------------------- #
# Shared essay markup
# --------------------------------------------------------------------------- #

def essay_section(essay: Essay, year_mark: str | None = None, theme: str = "") -> str:
    """One essay as a <section>, with internal links still unresolved."""
    parts = [
        f'<section class="essay" id="{essay.anchor}" epub:type="chapter" role="doc-chapter">'
    ]
    if year_mark:
        parts.append(f'<div class="yearmark">{escape(year_mark)}</div>')
    parts.append("<header>")
    parts.append(f"<h1>{escape(essay.title, quote=False)}</h1>")
    dateline = escape(essay.date_text, quote=False)
    if theme:
        dateline += (" · " if dateline else "") + f'<span class="theme">{escape(theme, quote=False)}</span>'
    if dateline:
        parts.append(f'<p class="dateline">{dateline}</p>')
    parts.append("</header>")
    parts.append(f'<div class="body">{essay.body_html}</div>')
    if essay.notes:
        referenced = set(re.findall(rf'id="e-{re.escape(essay.slug)}--ref(\d+)"', essay.body_html))
        parts.append(
            '<section class="notes" epub:type="endnotes" role="doc-endnotes"><h2>Notes</h2>'
        )
        parts.append(essay.notes_intro)
        parts.append("<ol>")
        for number, html in essay.notes:
            if str(number) in referenced:
                back = (
                    f' <a class="backlink" href="#e-{essay.slug}--ref{number}" '
                    f'role="doc-backlink" title="Back to text">↑</a>'
                )
                html = html[:-4] + back + "</p>" if html.endswith("</p>") else html + f"<p>{back}</p>"
            parts.append(f'<li id="e-{essay.slug}--note{number}" value="{number}">{html}</li>')
        parts.append("</ol></section>")
    host_path = f"{SOURCE_SITE}/{essay.slug}.html"
    parts.append(f'<p class="source"><a href="{escape(essay.url, quote=True)}">{host_path}</a></p>')
    parts.append("</section>")
    return "".join(parts)


def resolve(html: str, book: Book, mode: str, ids: set[str], seen_ids: set[str], image_prefix: str) -> str:
    """Point internal links and images at their place in one output format.

    mode "epub": each essay is its own file. mode "pdf": one document.
    Links whose target does not exist lose their fragment (or their href), and
    repeated ids are dropped, so the output always validates.
    """
    slugs = {essay.slug for essay in book.essays}

    def link(match: re.Match) -> str:
        target = match.group(1)
        slug, _, fragment = target.partition("#")
        if slug not in slugs:
            return f'href="https://{SOURCE_SITE}/{slug}.html"'
        if mode == "epub":
            return f'href="{slug}.xhtml{"#" + fragment if fragment in ids else ""}"'
        return f'href="#{fragment if fragment in ids else "e-" + slug}"'

    html = re.sub(rf'href="{re.escape(INTERNAL_SCHEME)}([^"]*)"', link, html)

    def local(match: re.Match) -> str:
        return match.group(0) if match.group(1) in ids else ""

    html = re.sub(r' href="#([^"]*)"', local, html)

    def ident(match: re.Match) -> str:
        if match.group(1) in seen_ids:
            return ""
        seen_ids.add(match.group(1))
        return match.group(0)

    html = re.sub(r' id="([^"]*)"', ident, html)

    def image(match: re.Match) -> str:
        found = book.images.get(_strip_query(match.group(1).replace("&amp;", "&")))
        if found is None:
            return ""
        return f'<img src="{image_prefix}{found.name}" alt="{match.group(2)}"/>'

    html = _IMG.sub(image, html)
    html = re.sub(r"<p>\s*</p>", "", html)
    return smarten(_XML_INVALID.sub("", html))


_SEGMENTS = re.compile(r"(<[^>]+>)")
_INLINE_TAG = re.compile(r"</?(?:a|b|i|em|strong|sup|sub|u|s|small|span)\b")
_OPENS_QUOTE = " \t\n\u00a0([{\u2014\u2013-/\u201c\u2018"


def smarten(html: str) -> str:
    """Typographic quotes and dashes in running text, never in code or tags."""
    pieces = _SEGMENTS.split(html)
    verbatim = 0
    previous = " "
    for index, piece in enumerate(pieces):
        if index % 2:
            if re.match(r"<(pre|code)\b", piece):
                verbatim += 1
            elif re.match(r"</(pre|code)>", piece):
                verbatim = max(0, verbatim - 1)
            elif not _INLINE_TAG.match(piece):
                previous = " "  # a block boundary starts a fresh context
            continue
        if not piece or verbatim:
            continue
        out = []
        for position, char in enumerate(piece):
            following = piece[position + 1] if position + 1 < len(piece) else " "
            if char == '"':
                char = "\u201c" if previous in _OPENS_QUOTE else "\u201d"
            elif char == "'":
                opening = previous in _OPENS_QUOTE and following.isalpha()
                char = "\u2018" if opening else "\u2019"
            out.append(char)
            previous = char
        pieces[index] = "".join(out).replace("--", "\u2014")
    return "".join(pieces)


def collect_ids(book: Book) -> set[str]:
    ids: set[str] = set()
    for essay in book.essays:
        ids.update(re.findall(r' id="([^"]*)"', essay_section(essay)))
    return ids


def format_built(date: dt.date) -> str:
    return f"{date.day} {date.strftime('%B %Y')}"
