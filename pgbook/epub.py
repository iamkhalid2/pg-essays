"""Write the book as an EPUB 3 file (with an EPUB 2 table of contents for
older readers). The archive is built by hand so every byte is under control
and the result is reproducible."""

from __future__ import annotations

import uuid
import zipfile
from html import escape
from pathlib import Path

from .book import SOURCE_SITE, Book, collect_ids, essay_section, resolve
from .pdf import ASSETS, colophon_html

_NS = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
BOOK_ID = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://{SOURCE_SITE}/articles.html#pgbook"))


def _page(title: str, body: str, body_class: str = "", css: str = "../css/book.css") -> str:
    attr = f' class="{body_class}"' if body_class else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html {_NS} lang="en" xml:lang="en"><head><meta charset="utf-8"/>'
        f"<title>{escape(title, quote=False)}</title>"
        f'<link rel="stylesheet" type="text/css" href="{css}"/></head>'
        f"<body{attr}>{body}</body></html>\n"
    )


def _nav(book: Book) -> str:
    """The reader's own contents panel. Reading systems require it to follow
    reading order, so it lists the two index pages first and then the essays
    year by year; the theme index itself is a page at the front of the book."""
    items = ['<li><a href="text/title.xhtml">Title Page</a></li>']
    if book.themes:
        items.append('<li><a href="text/themes.xhtml">Essays by Theme</a></li>')
    items.append('<li><a href="text/years.xhtml">Essays by Year</a></li>')
    for year, essays in book.by_year():
        links = "".join(
            f'<li><a href="text/{e.slug}.xhtml">{escape(e.title, quote=False)}</a></li>' for e in essays
        )
        items.append(f"<li><span>{escape(year)}</span><ol>{links}</ol></li>")
    items.append('<li><a href="text/colophon.xhtml">About This Edition</a></li>')
    first = book.essays[0].slug
    index = "text/themes.xhtml" if book.themes else "text/years.xhtml"
    body = (
        f'<nav epub:type="toc" id="toc" role="doc-toc"><h1>Contents</h1><ol>{"".join(items)}</ol></nav>'
        '<nav epub:type="landmarks" id="landmarks" hidden="hidden"><h2>Landmarks</h2><ol>'
        '<li><a epub:type="cover" href="text/cover.xhtml">Cover</a></li>'
        f'<li><a epub:type="toc" href="{index}">Contents</a></li>'
        f'<li><a epub:type="bodymatter" href="text/{first}.xhtml">Start of Essays</a></li>'
        "</ol></nav>"
    )
    return _page("Contents", body, css="css/book.css")


def _ncx(book: Book) -> str:
    # Entries that share a target must share a play order, so each file gets
    # one number the first time it is mentioned.
    orders: dict[str, int] = {}
    count = 0

    def point(label: str, src: str, children: str = "") -> str:
        nonlocal count
        count += 1
        order = orders.setdefault(src, len(orders) + 1)
        return (
            f'<navPoint id="np{count}" playOrder="{order}"><navLabel><text>{escape(label, quote=False)}'
            f'</text></navLabel><content src="{src}"/>{children}</navPoint>'
        )

    points = [point("Title Page", "text/title.xhtml")]
    if book.themes:
        points.append(point("Essays by Theme", "text/themes.xhtml"))
    points.append(point("Essays by Year", "text/years.xhtml"))
    for year, essays in book.by_year():
        orders.setdefault(f"text/{essays[0].slug}.xhtml", len(orders) + 1)
        children = "".join(point(e.title, f"text/{e.slug}.xhtml") for e in essays)
        points.append(point(year, f"text/{essays[0].slug}.xhtml", children))
    points.append(point("About This Edition", "text/colophon.xhtml"))
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="en"><head>'
        f'<meta name="dtb:uid" content="{BOOK_ID}"/><meta name="dtb:depth" content="2"/>'
        '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>'
        f"<docTitle><text>{escape(book.title)}</text></docTitle>"
        f'<navMap>{"".join(points)}</navMap></ncx>\n'
    )


def _themes_page(book: Book) -> str:
    parts = ['<section class="themes"><h1>Essays by Theme</h1>']
    for theme, essays in book.by_theme():
        links = "".join(
            f'<li><a href="{e.slug}.xhtml">{escape(e.title, quote=False)}</a></li>' for e in essays
        )
        parts.append(
            f"<section><h2>{escape(theme.name, quote=False)}</h2>"
            f'<p class="blurb">{escape(theme.blurb, quote=False)}</p><ol>{links}</ol></section>'
        )
    parts.append("</section>")
    return _page("Essays by Theme", "".join(parts))


def _years_page(book: Book) -> str:
    parts = ['<section class="themes"><h1>Essays by Year</h1>']
    for year, essays in book.by_year():
        links = "".join(
            f'<li><a href="{e.slug}.xhtml">{escape(e.title, quote=False)}</a></li>' for e in essays
        )
        parts.append(f"<section><h2>{escape(year)}</h2><ol>{links}</ol></section>")
    parts.append("</section>")
    return _page("Essays by Year", "".join(parts))


def _opf(book: Book, manifest: list[tuple[str, str, str, str]], spine: list[str]) -> str:
    first, last = book.years
    items = "".join(
        f'<item id="{ident}" href="{href}" media-type="{media}"{f" properties=\"{props}\"" if props else ""}/>'
        for ident, href, media, props in manifest
    )
    refs = "".join(f'<itemref idref="{ident}"/>' for ident in spine)
    description = f"{len(book.essays)} essays by {book.author}, {first}–{last}, collected from {SOURCE_SITE}."
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" xml:lang="en">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="pub-id">{BOOK_ID}</dc:identifier>'
        f"<dc:title>{escape(book.title)}</dc:title>"
        f'<dc:creator id="creator">{escape(book.author)}</dc:creator>'
        '<meta refines="#creator" property="role" scheme="marc:relators">aut</meta>'
        "<dc:language>en</dc:language>"
        f"<dc:date>{book.built.isoformat()}</dc:date>"
        f"<dc:source>https://{SOURCE_SITE}/articles.html</dc:source>"
        f"<dc:description>{escape(description)}</dc:description>"
        f'<meta property="dcterms:modified">{book.built.isoformat()}T00:00:00Z</meta>'
        '<meta name="cover" content="cover-image"/>'
        f'</metadata><manifest>{items}</manifest><spine toc="ncx">{refs}</spine></package>\n'
    )


def build_epub(book: Book, path: Path, cover_jpeg: bytes) -> None:
    ids = collect_ids(book)
    seen: set[str] = set()
    files: list[tuple[str, bytes]] = []
    manifest: list[tuple[str, str, str, str]] = [
        ("nav", "nav.xhtml", "application/xhtml+xml", "nav"),
        ("ncx", "toc.ncx", "application/x-dtbncx+xml", ""),
        ("css", "css/book.css", "text/css", ""),
        ("cover-image", "images/cover.jpg", "image/jpeg", "cover-image"),
        ("cover", "text/cover.xhtml", "application/xhtml+xml", ""),
        ("title", "text/title.xhtml", "application/xhtml+xml", ""),
    ]
    spine = ["cover", "title"]
    index_pages = []
    if book.themes:
        index_pages.append(("themes", _themes_page(book)))
    index_pages.append(("years", _years_page(book)))
    for ident, _ in index_pages:
        manifest.append((ident, f"text/{ident}.xhtml", "application/xhtml+xml", ""))
        spine.append(ident)

    first, last = book.years
    files.append(("css/book.css", (ASSETS / "epub.css").read_bytes()))
    files.append(("images/cover.jpg", cover_jpeg))
    files.append((
        "text/cover.xhtml",
        _page("Cover", '<img src="../images/cover.jpg" alt="Cover: Essays by Paul Graham"/>', "cover").encode(),
    ))
    files.append((
        "text/title.xhtml",
        _page(
            book.title,
            f'<section class="front" epub:type="titlepage"><h1>{escape(book.title)}</h1>'
            f'<p class="author">{escape(book.author)}</p><p>{first}–{last}</p></section>',
        ).encode(),
    ))

    for ident, page in index_pages:
        files.append((f"text/{ident}.xhtml", page.encode()))
    for essay in book.essays:
        section = resolve(
            essay_section(essay, theme=book.theme_name(essay)), book, "epub", ids, seen, "../images/"
        )
        files.append((f"text/{essay.slug}.xhtml", _page(essay.title, section).encode()))
        manifest.append((f"ch-{essay.slug}", f"text/{essay.slug}.xhtml", "application/xhtml+xml", ""))
        spine.append(f"ch-{essay.slug}")

    files.append((
        "text/colophon.xhtml",
        _page(
            "About This Edition",
            f'<section class="front" epub:type="colophon"><h2>About This Edition</h2>{colophon_html(book)}</section>',
        ).encode(),
    ))
    manifest.append(("colophon", "text/colophon.xhtml", "application/xhtml+xml", ""))
    spine.append("colophon")

    for image in sorted(book.images.values(), key=lambda i: i.name):
        files.append((f"images/{image.name}", image.data))
        manifest.append((image.name.replace(".", "-"), f"images/{image.name}", image.media_type, ""))

    files.append(("nav.xhtml", _nav(book).encode()))
    files.append(("toc.ncx", _ncx(book).encode()))
    files.append(("content.opf", _opf(book, manifest, spine).encode()))

    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>\n"
    )
    stamp = (book.built.year, book.built.month, book.built.day, 0, 0, 0)
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("mimetype", stamp)
        archive.writestr(info, "application/epub+zip", zipfile.ZIP_STORED)
        entries = [("META-INF/container.xml", container.encode())]
        entries += [(f"OEBPS/{name}", data) for name, data in files]
        for name, data in entries:
            info = zipfile.ZipInfo(name, stamp)
            info.external_attr = 0o644 << 16
            archive.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=9)
