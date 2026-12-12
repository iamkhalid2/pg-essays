"""Command line: ``pgbook build`` and ``pgbook update``.

``build``  always produces the EPUB and PDF.
``update`` is what the daily job runs: it looks at the site's index, and only
           fetches everything and rebuilds when something may have changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import time
from pathlib import Path

from . import manifest as manifest_mod
from .book import Book, load_images, order_essays
from .categorise import categorise, load_overrides
from .fetch import Fetcher, IndexEntry, fetch_index
from .parse import Essay, ParseError, parse_essay

EPUB_NAME = "paul-graham-essays.epub"
PDF_NAME = "paul-graham-essays.pdf"
MIN_WORDS = 20


def log(message: str) -> None:
    print(message, flush=True)


class BuildError(RuntimeError):
    pass


def collect(fetcher: Fetcher, index: list[IndexEntry], refresh: bool, overrides: Path | None) -> Book:
    known = {entry.slug for entry in index}
    essays: list[Essay] = []
    problems: list[str] = []
    for number, entry in enumerate(index, 1):
        try:
            essay = parse_essay(entry.slug, fetcher.get(entry.url, use_cache=not refresh), entry.title, known)
        except ParseError as error:
            problems.append(str(error))
            continue
        if essay.word_count < MIN_WORDS:
            problems.append(f"{entry.slug}: only {essay.word_count} words were extracted")
            continue
        essays.append(essay)
        if number % 25 == 0:
            log(f"  {number}/{len(index)} essays read")
    # A handful of odd pages should not stop a release; a broken parser should.
    if len(problems) > max(3, len(index) // 50):
        raise BuildError("too many essays failed to parse:\n  " + "\n  ".join(problems))
    for problem in problems:
        log(f"  skipped: {problem}")

    book = Book(essays=order_essays(essays, index), built=dt.datetime.now(dt.timezone.utc).date())
    book.themes = categorise(book.essays, load_overrides(overrides))
    return book


def produce(book: Book, fetcher: Fetcher, out: Path, formats: set[str]) -> None:
    from .epub import build_epub
    from .pdf import build_pdf, render_cover

    out.mkdir(parents=True, exist_ok=True)
    load_images(book, fetcher, log)
    if "epub" in formats:
        started = time.monotonic()
        build_epub(book, out / EPUB_NAME, render_cover(book))
        log(f"wrote {out / EPUB_NAME} ({time.monotonic() - started:.0f}s)")
    if "pdf" in formats:
        started = time.monotonic()
        log("typesetting the PDF (this takes several minutes)…")
        build_pdf(book, out / PDF_NAME)
        log(f"wrote {out / PDF_NAME} ({time.monotonic() - started:.0f}s)")


def set_outputs(**values: str) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            for key, value in values.items():
                handle.write(f"{key}={value}\n")


def cmd_build(args: argparse.Namespace) -> int:
    with Fetcher(cache_dir=args.cache, delay=args.delay) as fetcher:
        index = fetch_index(fetcher, use_cache=not args.refresh and args.cache is not None)
        if args.limit:
            index = index[: args.limit]
        log(f"{len(index)} essays in the index")
        book = collect(fetcher, index, args.refresh, args.overrides)
        produce(book, fetcher, args.out, set(args.formats.split(",")))
        if args.manifest:
            manifest_mod.save(args.manifest, manifest_mod.describe(book))
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    old = manifest_mod.load(args.manifest)
    with Fetcher(cache_dir=args.cache, delay=args.delay) as fetcher:
        index = fetch_index(fetcher)
        listed = {entry.slug for entry in index}
        recorded = {e["slug"] for e in old["essays"]} if old else set()
        log(f"{len(index)} essays in the index; {len(recorded)} in the last release")

        if old and not args.full and not args.force:
            # Essays the parser skipped last time are not "new" every day.
            unseen = listed - recorded - set(old.get("skipped", []))
            if not unseen and old.get("format_version") == manifest_mod.FORMAT_VERSION:
                log("no new essays; nothing to do")
                set_outputs(changed="false")
                return 0
            log(f"new in the index: {', '.join(sorted(unseen)) or '(format changed)'}")

        if old and len(index) < len(recorded) - 5:
            raise BuildError(
                f"the index shrank from {len(recorded)} to {len(index)} essays; refusing to release"
            )

        book = collect(fetcher, index, refresh=True, overrides=args.overrides)
        new = manifest_mod.describe(book)
        new["skipped"] = sorted(listed - {e.slug for e in book.essays})
        change = manifest_mod.diff(old, new)
        if not change.changed and not args.force:
            log("full check: every essay is unchanged")
            set_outputs(changed="false")
            return 0

        for label, entries in (("added", change.added), ("updated", change.updated), ("removed", change.removed)):
            if entries and not change.first_build:
                log(f"{label}: {', '.join(e['slug'] for e in entries)}")
        produce(book, fetcher, args.out, {"epub", "pdf"})

    manifest_mod.save(args.manifest, new)
    (args.out / "release-notes.md").write_text(manifest_mod.release_notes(change, new), encoding="utf-8")
    set_outputs(
        changed="true",
        title=manifest_mod.release_title(change, new),
        date=new["generated"],
        essay_count=str(new["essay_count"]),
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pgbook", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--out", type=Path, default=Path("dist"), help="output directory")
        p.add_argument("--cache", type=Path, default=None, help="directory for a local page cache")
        p.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
        p.add_argument("--overrides", type=Path, default=Path("categories.json"))

    build = sub.add_parser("build", help="fetch every essay and build the EPUB and PDF")
    common(build)
    build.add_argument("--refresh", action="store_true", help="ignore the page cache")
    build.add_argument("--limit", type=int, default=0, help="only the newest N essays (for testing)")
    build.add_argument("--formats", default="epub,pdf")
    build.add_argument("--manifest", type=Path, default=None, help="also write a manifest here")
    build.set_defaults(run=cmd_build)

    update = sub.add_parser("update", help="rebuild only if the site has something new")
    common(update)
    update.add_argument("--manifest", type=Path, default=Path("manifest.json"))
    update.add_argument("--full", action="store_true", help="re-read every essay to catch revisions")
    update.add_argument("--force", action="store_true", help="build and release even with no change")
    update.set_defaults(run=cmd_update)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except BuildError as error:
        log(f"error: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
