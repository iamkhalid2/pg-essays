# Paul Graham's essays, as a book

A program that reads every essay on [paulgraham.com](https://paulgraham.com/articles.html)
and typesets them as an **EPUB** and a **PDF**. A GitHub Actions job checks the site every
day and publishes a new release whenever an essay is added or revised.

**Download:** the latest files are always at

- `releases/latest/download/paul-graham-essays.epub`
- `releases/latest/download/paul-graham-essays.pdf`

under this repository's Releases page.

> Unofficial compilation, made for personal reading. All essays are © Paul Graham and are
> free to read on his site; this project is not produced or endorsed by him. If you are the
> author and would like the releases removed, open an issue and they will be taken down.

## What you get

- Every essay, oldest first, with its date and a link back to the original.
- Real paragraphs, headings, block quotes and code listings rebuilt from the site's
  1990s-style markup.
- Notes linked in both directions: tap a note number to read it, tap the arrow to return.
- Two tables of contents: by year, and **by theme** (see below).
- EPUB: valid EPUB 3 (checked with `epubcheck` on every build), using your reader's own
  fonts and settings.
- PDF: 6 × 9 in pages set in EB Garamond with running heads, page numbers, hyphenation,
  a bookmarked outline and clickable contents.

## Themes

Each essay is assigned one theme by a classifier built into the program
([`pgbook/categorise.py`](pgbook/categorise.py)):

| Theme | Covers |
| --- | --- |
| Programming & Technology | Languages, hackers, software and how it gets built |
| Startups | Starting a company: ideas, cofounders, users and growth |
| Investors & Fundraising | Raising money and how investors think |
| Work & Life | Ambition, what to work on, school, family and how to live |
| Ideas & Writing | Thinking clearly, writing, taste and unfashionable opinions |
| Society & Economy | Wealth, inequality, cities, institutions and public questions |

The classifier scores an essay against a weighted vocabulary for each theme and picks the
highest. It is deterministic and needs no API key, so a new essay is filed automatically by
the daily job. Where it gets one wrong, add a line to [`categories.json`](categories.json)
(`"slug": "theme-id"`); that file always wins.

## How the automation works

[`.github/workflows/build.yml`](.github/workflows/build.yml) runs daily:

1. **Check.** It fetches the index page (one request) and compares the list of essays with
   [`manifest.json`](manifest.json), the record of the last release. Nothing new: it stops.
2. **Weekly deep check.** On Mondays it re-reads every essay and compares content hashes,
   so revisions to old essays are caught too.
3. **Build.** If anything changed it fetches all essays (politely, one at a time), builds
   both files, and validates them: `epubcheck` must pass, and the PDF outline must list
   every essay.
4. **Release.** It publishes a release named after the new essay, with notes listing what
   was added or revised, then commits the updated manifest.

The manifest stores titles and hashes only; the essays themselves are never committed.
A change to the code also triggers a rebuild, and the workflow can be run by hand
(Actions → Build and release → Run workflow) in `check`, `full` or `force` mode.

## Running it yourself

Requires [uv](https://docs.astral.sh/uv/) and the Pango text library.

```bash
# macOS
brew install pango epubcheck
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib

# Debian / Ubuntu
sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 epubcheck
```

```bash
uv sync
uv run pgbook build --cache .cache/http     # writes dist/paul-graham-essays.{epub,pdf}
uv run pgbook build --limit 10              # quick test with the 10 newest essays
uv run pytest                               # tests use synthetic pages, no network
```

## Layout

| File | Purpose |
| --- | --- |
| `pgbook/fetch.py` | Index parsing and rate-limited, retrying, cacheable requests |
| `pgbook/parse.py` | Turns one essay page into clean XHTML with dates and linked notes |
| `pgbook/categorise.py` | Theme classifier |
| `pgbook/book.py` | Ordering, images, shared markup, typographic quotes |
| `pgbook/epub.py`, `pgbook/pdf.py` | The two output formats and the cover |
| `pgbook/manifest.py` | Change detection and release notes |
| `pgbook/assets/` | Stylesheets and fonts (EB Garamond, JetBrains Mono; SIL Open Font License) |

## Licence

The code is MIT licensed (see [LICENSE](LICENSE)). The bundled fonts are under the SIL Open
Font License. The essays belong to their author and are not covered by this licence.
