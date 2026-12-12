"""Assign each essay one theme.

The classifier is a weighted vocabulary model: every theme has a list of
characteristic terms, and an essay's score for a theme is the sum, over those
terms, of ``weight * log(1 + occurrences per 1000 words)``. Terms in the title
count extra. The highest score wins.

It is deliberately deterministic and needs no network or API key, so the daily
build gives the same answer every time. Where it is wrong, add the essay to
``categories.json`` (slug -> theme id), which always takes precedence.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .parse import Essay

TITLE_BONUS = 4.0


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    blurb: str
    terms: dict[str, float]


THEMES: list[Theme] = [
    Theme(
        "programming",
        "Programming & Technology",
        "Languages, hackers, software and how it gets built.",
        {
            r"lisp": 3.0, r"programming": 2.0, r"programmers?": 2.0, r"hackers?": 2.0,
            r"hacking": 2.0, r"languages?": 1.2, r"code": 1.5, r"software": 1.5,
            r"macros?": 2.5, r"compilers?": 2.5, r"interpreters?": 2.5, r"syntax": 2.0,
            r"python": 2.0, r"perl": 2.0, r"java": 2.0, r"c\+\+": 2.5, r"fortran": 2.0,
            r"spam": 2.5, r"filters?": 1.5, r"filtering": 1.5, r"bayesian": 2.5,
            r"algorithms?": 2.0, r"bugs?": 1.5, r"servers?": 1.5, r"web-based": 2.0,
            r"open source": 2.0, r"operating systems?": 2.0, r"object-oriented": 2.5,
            r"source code": 2.0, r"arc": 1.5, r"unix": 2.0, r"desktop": 1.5,
            r"browsers?": 1.5, r"libraries": 1.5, r"abstractions?": 1.5, r"hardware": 1.0,
            r"computers?": 1.0, r"data structures?": 2.0, r"recursion": 2.0, r"tokens?": 1.5,
        },
    ),
    Theme(
        "startups",
        "Startups",
        "Starting a company: ideas, cofounders, users and growth.",
        {
            r"startups?": 2.2, r"founders?": 2.5, r"cofounders?": 2.5, r"y combinator": 2.0,
            r"yc": 1.5, r"users?": 1.5, r"growth": 1.5, r"launch(?:ed|ing)?": 1.5,
            r"products?": 1.0, r"customers?": 1.5, r"acquirers?": 2.0, r"acquisitions?": 1.5,
            r"hir(?:e|ing)": 1.5, r"competitors?": 1.5, r"markets?": 0.8, r"ramen": 2.0,
            r"schleps?": 2.0, r"revenues?": 1.5, r"profitable": 1.5, r"viaweb": 1.0,
            r"airbnb": 1.5, r"employees?": 1.0, r"big compan(?:y|ies)": 1.2, r"ceo": 1.2,
        },
    ),
    Theme(
        "investing",
        "Investors & Fundraising",
        "Raising money and how investors think.",
        {
            r"investors?": 3.0, r"fundraising": 3.0, r"rais(?:e|ing) money": 2.5,
            r"vcs?": 2.5, r"venture": 2.0, r"angels?": 2.5, r"valuations?": 3.0,
            r"funding": 2.0, r"series a": 3.0, r"rounds?": 1.5, r"equity": 2.0,
            r"term sheets?": 3.0, r"convertible": 2.5, r"dilution": 3.0, r"deals?": 1.5,
            r"invest(?:ing|ments?|ed)?": 2.0, r"funds?": 1.2, r"returns?": 1.0,
            r"ipos?": 1.5, r"partners?": 1.0,
        },
    ),
    Theme(
        "life",
        "Work & Life",
        "Ambition, what to work on, school, family and how to live.",
        {
            r"life": 1.5, r"lives": 1.2, r"ambitious": 2.0, r"ambition": 2.0, r"kids": 2.0,
            r"children": 1.5, r"parents?": 2.0, r"high school": 2.0, r"college": 1.5,
            r"careers?": 2.0, r"love": 1.5, r"happy": 1.5, r"happiness": 2.0,
            r"procrastinat\w+": 3.0, r"curiosity": 2.0, r"curious": 1.5, r"great work": 2.5,
            r"jobs?": 0.8, r"friends?": 1.0, r"grow up": 2.0, r"adults?": 1.5,
            r"nerds?": 2.0, r"popular(?:ity)?": 1.5, r"students?": 1.0, r"grades?": 2.0,
            r"teachers?": 1.5, r"advice": 1.5, r"morale": 2.0, r"determination": 2.0,
            r"talent": 1.5, r"genius": 2.0, r"earnest(?:ness)?": 2.0, r"prestige": 2.0,
            r"interested": 1.0, r"distract\w+": 2.0, r"addict\w+": 2.0, r"young": 1.0,
            r"twenties": 1.5, r"mother": 1.5, r"father": 1.5, r"school": 1.0,
        },
    ),
    Theme(
        "ideas",
        "Ideas & Writing",
        "Thinking clearly, writing, taste and unfashionable opinions.",
        {
            r"essays?": 2.5, r"writing": 2.5, r"writers?": 2.0, r"write": 1.5,
            r"truth": 1.5, r"philosophy": 2.5, r"philosophers?": 2.5, r"arguments?": 1.5,
            r"disagree\w*": 2.5, r"heres(?:y|ies)": 3.0, r"heretical": 3.0,
            r"orthodox(?:y|ies)?": 2.5, r"conformis\w+": 2.5, r"taboos?": 2.5,
            r"fashions?": 1.5, r"taste": 2.0, r"beauty": 2.0, r"beautiful": 1.5,
            r"design(?:ers?|s)?": 1.5, r"paint(?:ing|ers?|ings)": 1.5, r"readers?": 2.0,
            r"sentences?": 2.0, r"words?": 0.8, r"wisdom": 2.0, r"wise": 1.5,
            r"intelligence": 1.5, r"opinions?": 1.5, r"identity": 1.5, r"novelty": 1.5,
            r"questions?": 0.8, r"ideas?": 0.6, r"discover(?:y|ies)?": 1.0,
            r"knowledge": 1.0, r"aristotle": 2.0, r"lies": 1.5, r"mistaken": 1.0,
        },
    ),
    Theme(
        "society",
        "Society & Economy",
        "Wealth, inequality, cities, institutions and public questions.",
        {
            r"wealth": 2.5, r"rich": 2.0, r"poor": 1.5, r"inequality": 3.0, r"tax(?:es)?": 2.5,
            r"governments?": 2.0, r"econom(?:y|ic|ics|ies)": 2.0, r"politic\w+": 2.0,
            r"cit(?:y|ies)": 2.0, r"silicon valley": 1.8, r"immigra\w+": 2.5,
            r"patents?": 2.5, r"unions?": 2.5, r"corporations?": 1.5, r"americans?": 1.5,
            r"america": 1.5, r"countr(?:y|ies)": 1.5, r"laws?": 1.5, r"society": 2.0,
            r"incomes?": 2.5, r"century": 1.0, r"industr(?:y|ies|ial)": 1.0,
            r"journalists?": 1.5, r"press": 1.2, r"copyright": 2.0, r"censor\w+": 2.0,
            r"universit(?:y|ies)": 1.2, r"middle class": 2.0, r"technology hubs?": 2.0,
            r"labels?": 1.0, r"record": 0.8, r"newspapers?": 1.5, r"publishers?": 1.5,
        },
    ),
]

THEME_BY_ID = {theme.id: theme for theme in THEMES}
_COMPILED = {
    theme.id: [(re.compile(rf"(?<![\w-]){term}(?![\w-])"), weight) for term, weight in theme.terms.items()]
    for theme in THEMES
}
_TAGS = re.compile(r"<pre>.*?</pre>|<[^>]+>", re.S)


def essay_text(essay: Essay) -> str:
    html = essay.body_html + " ".join(text for _, text in essay.notes)
    return re.sub(r"\s+", " ", _TAGS.sub(" ", html)).lower()


def scores(title: str, text: str) -> dict[str, float]:
    words = max(len(text.split()), 150)
    title = title.lower()
    result = {}
    for theme in THEMES:
        total = 0.0
        for pattern, weight in _COMPILED[theme.id]:
            hits = len(pattern.findall(text))
            if hits:
                total += weight * math.log1p(hits * 1000 / words)
            if pattern.search(title):
                total += weight * TITLE_BONUS
        result[theme.id] = round(total, 3)
    return result


def classify(title: str, text: str) -> str:
    ranked = scores(title, text)
    return max(THEMES, key=lambda theme: ranked[theme.id]).id


def load_overrides(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    overrides = json.loads(path.read_text(encoding="utf-8"))
    unknown = {value for key, value in overrides.items() if not key.startswith("_")} - set(THEME_BY_ID)
    if unknown:
        raise ValueError(f"{path}: unknown theme id(s) {sorted(unknown)}; valid: {sorted(THEME_BY_ID)}")
    return {key: value for key, value in overrides.items() if not key.startswith("_")}


def categorise(essays: list[Essay], overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Return slug -> theme id for every essay."""
    overrides = overrides or {}
    return {
        essay.slug: overrides.get(essay.slug) or classify(essay.title, essay_text(essay))
        for essay in essays
    }
