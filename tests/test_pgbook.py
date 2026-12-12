"""Tests run against synthetic pages that imitate the site's markup, so they
need no network and contain none of the real essays."""

import datetime as dt
import re
import zipfile

from pgbook import manifest as manifest_mod
from pgbook.book import Book, collect_ids, essay_section, order_essays, resolve, smarten
from pgbook.categorise import categorise, classify
from pgbook.fetch import IndexEntry, parse_index
from pgbook.parse import parse_date, parse_essay

PAGE = """<html><head><title>{title}</title></head><body>
<table><tr><td><map name="nav"><area href="index.html"></map><img src="nav.gif" usemap="#nav"></td>
<td><table><tr><td><img src="https://s.example.com/title.gif" alt="{title}"><br><br>
<font size="2" face="verdana">{body}</font></td></tr></table>
<font size="2" face="verdana"><br><br><hr></font></td></tr></table>
<script>var tracker = "noise";</script></body></html>
<!-- served by host123 Sat Dec 12 12:00:00 PST 2026 -->"""

MODERN = PAGE.format(
    title="On Testing",
    body="""March 2021<br /><br />The first paragraph mentions a claim.
<font color=#dddddd>[<a href="#f1n"><font color=#dddddd>1</font></a>]</font>
It continues here.<br /><br />A second paragraph links to <a href="other.html">another essay</a>
and to <a href="missing.html">a page outside the book</a>.<br /><br />
<b>A Section</b><br /><br />Text under the heading. <font color=#dddddd>[<a href="#f2n"><font
color=#dddddd>2</font></a>]</font><br /><br /><br /><br />
<b>Notes</b><br /><br />[<a name="f1n"><font color=#000000>1</font></a>]
The first note.<br /><br />It has a second paragraph.<br /><br />
[<a name="f2n"><font color=#000000>2</font></a>] The second note.<br /><br />
<b>Thanks</b> to the reviewers for reading drafts of this.""",
)

OLD = PAGE.format(
    title="Old Style",
    body="""<table width=100% cellspacing=0><tr><td bgcolor=#ff9922><img src="http://x.example/spacer.gif"
height=15 width=1><font size=2><b>Want to start a startup?</b> Get funded by <a href="http://yc.example/">YC</a>.
</font></td></tr></table><p>
April 2001, rev. April 2003<br><br><i>(An italic preface that spans.<br><br>Two paragraphs.)</i><br><br>
Body text with a plain marker.[1] More text.<br><br>
<blockquote>A quoted passage.<br><br>With two paragraphs.</blockquote>
<xmp>(defun f (x)
  (* x 2))  ; [1] stays literal</xmp>
<ol><li>First item<li>Second item</ol>
<b>Notes</b><br><br>[1] An old-style note.""",
)


def test_index_keeps_essays_and_drops_furniture():
    html = b"""<a href="index.html">Home</a><a href="new.html">Newest</a>
    <a href="top.html">Recommended</a><a href="new.html">Newest</a><a href="top.html">Recommended</a>
    <a href="https://cdn.example/ch1.txt">Chapter 1</a><a href="rss.html">RSS</a>"""
    assert parse_index(html) == [IndexEntry("new", "Newest"), IndexEntry("top", "Recommended")]


def test_modern_essay_structure():
    essay = parse_essay("testing", MODERN, known_slugs={"testing", "other"})
    assert essay.title == "On Testing"
    assert essay.date == dt.date(2021, 3, 1) and essay.date_text == "March 2021"
    assert "March 2021" not in essay.body_html
    assert essay.body_html.count("<p>") == 4  # three paragraphs and the thanks
    assert "<h2>A Section</h2>" in essay.body_html
    assert "tracker" not in essay.body_html and "title.gif" not in essay.body_html
    assert [number for number, _ in essay.notes] == [1, 2]
    assert essay.notes[0][1].count("<p>") == 2
    assert not essay.notes[0][1].startswith("<p>[")
    assert 'href="#e-testing--note1"' in essay.body_html and 'id="e-testing--ref2"' in essay.body_html
    assert "[" not in re.sub(r"<[^>]+>", "", essay.body_html)
    assert 'href="pgbook:other"' in essay.body_html
    assert 'href="https://paulgraham.com/missing.html"' in essay.body_html
    assert essay.body_html.rstrip().endswith("drafts of this.</p>")


def test_old_essay_structure():
    essay = parse_essay("old", OLD)
    assert essay.date == dt.date(2001, 4, 1)
    assert "Want to start a startup" not in essay.body_html
    assert essay.body_html.count("<i>") == 2  # the italic run is split per paragraph
    assert "<blockquote><p>A quoted passage.</p><p>With two paragraphs.</p></blockquote>" in essay.body_html
    assert "<pre><code>(defun f (x)\n  (* x 2))  ; [1] stays literal</code></pre>" in essay.body_html
    assert "<ol><li>First item</li><li>Second item</li></ol>" in essay.body_html
    assert len(essay.notes) == 1 and essay.body_html.count("--note1") == 1


def test_digest_ignores_page_noise_but_sees_edits():
    first = parse_essay("testing", MODERN)
    same = parse_essay("testing", MODERN.replace("host123 Sat Dec 12", "host999 Sun Dec 13"))
    edited = parse_essay("testing", MODERN.replace("continues here", "continues there"))
    assert first.digest == same.digest != edited.digest


def test_dates():
    assert parse_date("January 2005") == dt.date(2005, 1, 1)
    assert parse_date("no date here") is None


def _book():
    a = parse_essay("testing", MODERN, known_slugs={"testing", "old"})
    b = parse_essay("old", OLD, known_slugs={"testing", "old"})
    index = [IndexEntry("testing", "On Testing"), IndexEntry("old", "Old Style")]
    book = Book(essays=order_essays([a, b], index), built=dt.date(2026, 12, 12))
    book.themes = categorise(book.essays)
    return book


def test_order_is_oldest_first_and_undated_follow_neighbours():
    book = _book()
    assert [e.slug for e in book.essays] == ["old", "testing"]
    undated = parse_essay("x", PAGE.format(title="X", body="No dateline, just words. " * 20))
    dated = parse_essay("testing", MODERN)
    index = [IndexEntry("testing", "t"), IndexEntry("x", "x")]
    assert order_essays([dated, undated], index)[0].slug == "x"


def test_resolve_never_leaves_dangling_links():
    book = _book()
    ids = collect_ids(book)
    for mode in ("epub", "pdf"):
        seen: set[str] = set()
        html = "".join(resolve(essay_section(e), book, mode, ids, seen, "img/") for e in book.essays)
        assert "pgbook:" not in html
        found = set(re.findall(r' id="([^"]+)"', html))
        assert len(found) == len(re.findall(r' id="', html)), "duplicate ids"
        for target in re.findall(r'href="#([^"]+)"', html):
            assert target in found


def test_smart_quotes_leave_code_alone():
    out = smarten('<p>"Yes," it\'s <i>"so"</i> -- <code>s = "x"</code></p>')
    assert out == "<p>“Yes,” it’s <i>“so”</i> — <code>s = \"x\"</code></p>"


def test_classifier_and_overrides():
    assert classify("Notes on Lisp", "lisp macros and compilers make programming languages powerful " * 20) == "programming"
    assert classify("Raising", "investors and vcs set the valuation of each funding round " * 20) == "investing"
    assert classify("Growing up", "what kids and parents learn in high school about life and ambition " * 20) == "life"
    book = _book()
    assert categorise(book.essays, {"old": "society"})["old"] == "society"


def test_manifest_diff_and_notes():
    book = _book()
    new = manifest_mod.describe(book)
    assert manifest_mod.diff(None, new).first_build
    assert not manifest_mod.diff(new, new).changed

    older = {**new, "essays": new["essays"][:1]}
    change = manifest_mod.diff(older, new)
    assert [e["slug"] for e in change.added] == ["testing"] and not change.updated
    assert "On Testing" in manifest_mod.release_title(change, new)
    assert "### New essays" in manifest_mod.release_notes(change, new)

    edited = {**new, "essays": [{**new["essays"][0], "sha256": "different"}, new["essays"][1]]}
    assert [e["slug"] for e in manifest_mod.diff(edited, new).updated] == ["old"]

    reformatted = manifest_mod.diff({**edited, "format_version": 0}, new)
    assert reformatted.reformatted and not reformatted.updated


def test_epub_archive_layout(tmp_path):
    from pgbook.epub import build_epub

    book = _book()
    path = tmp_path / "book.epub"
    build_epub(book, path, cover_jpeg=b"\xff\xd8\xff\xd9")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        assert archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/epub+zip"
        assert {"OEBPS/text/old.xhtml", "OEBPS/text/testing.xhtml", "OEBPS/text/themes.xhtml", "OEBPS/text/years.xhtml"} <= set(names)
        opf = archive.read("OEBPS/content.opf").decode()
        assert opf.index('idref="themes"') < opf.index('idref="years"') < opf.index('idref="ch-old"')
        assert opf.index('idref="ch-old"') < opf.index('idref="ch-testing"')
        from xml.dom import minidom

        for name in names:
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                minidom.parseString(archive.read(name))  # every file is well-formed XML
