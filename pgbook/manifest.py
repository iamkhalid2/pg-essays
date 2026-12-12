"""The manifest records what the last release contained, so a run can tell
whether anything changed. It holds titles and content hashes only, never the
essays themselves."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path

from .book import Book
from .categorise import THEME_BY_ID

# Bump when the parser or the typesetting changes in a way that alters output.
FORMAT_VERSION = 1


@dataclass
class Diff:
    added: list[dict] = field(default_factory=list)
    updated: list[dict] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)
    reformatted: bool = False
    first_build: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.removed or self.reformatted or self.first_build)


def load(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def describe(book: Book) -> dict:
    return {
        "format_version": FORMAT_VERSION,
        "generated": book.built.isoformat(),
        "essay_count": len(book.essays),
        "word_count": book.word_count,
        "essays": [
            {
                "slug": e.slug,
                "title": e.title,
                "date": e.date.strftime("%Y-%m") if e.date else None,
                "theme": book.themes.get(e.slug),
                "words": e.word_count,
                "sha256": e.digest,
            }
            for e in book.essays
        ],
    }


def save(path: Path, manifest: dict) -> None:
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def diff(old: dict | None, new: dict) -> Diff:
    if old is None:
        return Diff(first_build=True)
    result = Diff()
    if old.get("format_version") != new["format_version"]:
        # Hashes from a different parser are not comparable; only the essay
        # list is, so a reformat is reported as such rather than as 200 edits.
        result.reformatted = True
    before = {e["slug"]: e for e in old.get("essays", [])}
    after = {e["slug"]: e for e in new["essays"]}
    result.added = [e for slug, e in after.items() if slug not in before]
    result.removed = [e for slug, e in before.items() if slug not in after]
    if not result.reformatted:
        result.updated = [
            e for slug, e in after.items()
            if slug in before and before[slug].get("sha256") != e["sha256"]
        ]
    return result


def release_notes(change: Diff, manifest: dict, repo: str = "") -> str:
    def line(entry: dict) -> str:
        theme = THEME_BY_ID.get(entry.get("theme") or "")
        suffix = f" — {theme.name}" if theme else ""
        return f"- [{entry['title']}](https://paulgraham.com/{entry['slug']}.html){suffix}"

    lines = [
        f"**{manifest['essay_count']} essays**, about {round(manifest['word_count'], -3):,} words, "
        f"compiled {manifest['generated']}.",
        "",
    ]
    if change.first_build:
        lines.append("First release of the collection.")
    if change.added and not change.first_build:
        lines += ["### New essays", *map(line, change.added), ""]
    if change.updated:
        lines += ["### Revised by the author", *map(line, change.updated), ""]
    if change.removed:
        lines += ["### No longer listed on the site", *(f"- {e['title']}" for e in change.removed), ""]
    if change.reformatted:
        lines += ["Rebuilt with updated formatting.", ""]
    if not change.changed:
        lines += ["Rebuilt on request; no change in the essays.", ""]
    lines += [
        "",
        "Download `paul-graham-essays.epub` for e-readers and phones, or "
        "`paul-graham-essays.pdf` for screens and print.",
        "",
        "_Unofficial compilation. All essays © Paul Graham; originals at "
        "[paulgraham.com](https://paulgraham.com/articles.html)._",
    ]
    return "\n".join(lines) + "\n"


def release_title(change: Diff, manifest: dict) -> str:
    stamp = dt.date.fromisoformat(manifest["generated"]).strftime("%-d %B %Y")
    if change.added and not change.first_build:
        if len(change.added) == 1:
            return f"{change.added[0]['title']} ({stamp})"
        return f"{len(change.added)} new essays ({stamp})"
    return f"{manifest['essay_count']} essays ({stamp})"
