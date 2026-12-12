"""Typeset the book as a PDF with WeasyPrint, and render the cover image."""

from __future__ import annotations

import io
import shutil
import tempfile
from html import escape
from pathlib import Path

from .book import SOURCE_SITE, Book, collect_ids, essay_section, format_built, resolve

ASSETS = Path(__file__).parent / "assets"


def cover_html(book: Book) -> str:
    first, last = book.years
    return (
        '<div class="cover"><div class="frame"></div>'
        f'<div class="author">{escape(book.author)}</div>'
        f'<div class="title">{escape(book.title)}</div>'
        '<div class="rule"></div><div class="ornament">❦</div>'
        f'<div class="years">{first}–{last}</div>'
        f'<div class="count">{len(book.essays)} essays</div>'
        '<div class="edition">Unofficial reader’s edition</div>'
        "</div>"
    )


def colophon_html(book: Book) -> str:
    return (
        f"<p>All essays © {escape(book.author)}. They are collected here from "
        f'<a href="https://{SOURCE_SITE}/articles.html">{SOURCE_SITE}</a>, where each one '
        "can be read free of charge; a link to the original follows every essay.</p>"
        "<p>This is an unofficial compilation, made for personal reading. It is not "
        "produced, endorsed or sold by the author.</p>"
        f"<p>{len(book.essays)} essays, about {round(book.word_count, -3):,} words. "
        f"Compiled automatically on {format_built(book.built)}.</p>"
    )


def _document(body: str, title: str, author: str = "", description: str = "") -> str:
    meta = f'<meta name="author" content="{escape(author, quote=True)}"/>' if author else ""
    if description:
        meta += f'<meta name="description" content="{escape(description, quote=True)}"/>'
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>'
        f"<title>{escape(title)}</title>{meta}"
        '<link rel="stylesheet" href="pdf.css"/></head>'
        f"<body>{body}</body></html>"
    )


def _workdir(book: Book) -> Path:
    work = Path(tempfile.mkdtemp(prefix="pgbook-pdf-"))
    shutil.copy(ASSETS / "pdf.css", work / "pdf.css")
    shutil.copytree(ASSETS / "fonts", work / "fonts")
    (work / "images").mkdir()
    for image in book.images.values():
        (work / "images" / image.name).write_bytes(image.data)
    return work


def render_cover(book: Book, width: int = 1600) -> bytes:
    """The cover as a JPEG, rendered from the same markup as the PDF cover."""
    import pypdfium2
    from weasyprint import HTML

    work = _workdir(book)
    try:
        pdf_bytes = HTML(string=_document(cover_html(book), "Cover"), base_url=str(work)).write_pdf()
        page = pypdfium2.PdfDocument(pdf_bytes)[0]
        picture = page.render(scale=width / page.get_width()).to_pil().convert("RGB")
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=90, optimize=True)
        return buffer.getvalue()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def book_html(book: Book) -> str:
    ids = collect_ids(book)
    seen: set[str] = set()
    first, last = book.years
    parts = [cover_html(book)]
    parts.append(
        '<section class="front">'
        f'<h1 class="booktitle">{escape(book.title)}</h1>'
        f'<p class="author">{escape(book.author)}</p>'
        f"<p>{first}–{last}</p></section>"
    )
    parts.append(f'<section class="front colophon">{colophon_html(book)}</section>')

    themed = book.by_theme()
    if themed:
        toc = ['<section class="toc" id="themes"><h1>Essays by Theme</h1>']
        for theme, essays in themed:
            toc.append(
                f"<h2>{escape(theme.name, quote=False)}</h2>"
                f'<p class="blurb">{escape(theme.blurb, quote=False)}</p><ol>'
            )
            toc.extend(
                f'<li><a href="#{e.anchor}">{escape(e.title, quote=False)}</a></li>' for e in essays
            )
            toc.append("</ol>")
        toc.append("</section>")
        parts.append("".join(toc))

    toc = ['<section class="toc" id="years"><h1>Essays by Year</h1>']
    for year, essays in book.by_year():
        toc.append(f"<h2>{escape(year)}</h2><ol>")
        toc.extend(
            f'<li><a href="#{e.anchor}">{escape(e.title, quote=False)}</a></li>' for e in essays
        )
        toc.append("</ol>")
    toc.append("</section>")
    parts.append("".join(toc))

    for year, essays in book.by_year():
        for position, essay in enumerate(essays):
            section = essay_section(essay, year if position == 0 else None, book.theme_name(essay))
            parts.append(resolve(section, book, "pdf", ids, seen, "images/"))

    description = f"{len(book.essays)} essays by {book.author}, {first}–{last}."
    return _document("".join(parts), f"{book.title} — {book.author}", book.author, description)


def build_pdf(book: Book, path: Path) -> None:
    from weasyprint import HTML

    work = _workdir(book)
    try:
        HTML(string=book_html(book), base_url=str(work)).write_pdf(str(path))
    finally:
        shutil.rmtree(work, ignore_errors=True)
