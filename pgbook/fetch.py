"""Polite fetching of the essay index, essay pages and images.

Every network request goes through `Fetcher.get`, which waits between
requests, retries transient failures and can keep a local cache on disk so
that repeated local builds do not hit the site again.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

BASE_URL = "https://paulgraham.com/"
INDEX_URL = urljoin(BASE_URL, "articles.html")
USER_AGENT = "pgbook/1.0 (personal ebook builder; one request at a time)"

# Pages linked from the index that are site furniture, not essays.
NOT_ESSAYS = {"index", "articles", "rss", "bio", "faq", "raq", "quo", "books", "ind"}

_SLUG_HREF = re.compile(r"^([A-Za-z0-9_-]+)\.html$")


@dataclass(frozen=True)
class IndexEntry:
    slug: str
    title: str

    @property
    def url(self) -> str:
        return urljoin(BASE_URL, f"{self.slug}.html")


class FetchError(RuntimeError):
    pass


class Fetcher:
    def __init__(
        self,
        cache_dir: Path | None = None,
        delay: float = 0.5,
        retries: int = 4,
        timeout: float = 30.0,
    ) -> None:
        self.cache_dir = cache_dir
        self.delay = delay
        self.retries = retries
        self._last_request = 0.0
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        self.network_requests = 0

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(url.encode()).hexdigest()[:16]
        name = re.sub(r"[^A-Za-z0-9._-]", "_", url.rsplit("/", 1)[-1])[:60] or "page"
        return self.cache_dir / f"{digest}-{name}"

    def get(self, url: str, use_cache: bool = True) -> bytes:
        path = self._cache_path(url)
        if use_cache and path is not None and path.exists():
            return path.read_bytes()

        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            wait = self._last_request + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                self._last_request = time.monotonic()
                self.network_requests += 1
                response = self._client.get(url)
                if response.status_code in (429, 500, 502, 503, 504):
                    raise FetchError(f"HTTP {response.status_code} for {url}")
                if response.status_code != 200:
                    # A hard failure such as 404 will not improve on retry.
                    raise FetchError(f"HTTP {response.status_code} for {url} (not retried)")
                data = response.content
                if path is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                return data
            except (httpx.HTTPError, FetchError) as error:
                last_error = error
                if "not retried" in str(error):
                    break
                time.sleep(min(30.0, 2.0 * 2**attempt))
        raise FetchError(f"could not fetch {url}: {last_error}")


def decode_html(raw: bytes) -> str:
    """The site declares no charset; newer pages are UTF-8, older ones cp1252."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def parse_index(raw: bytes) -> list[IndexEntry]:
    """Return essays in the order the index lists them (newest first).

    The index repeats a few recommended essays at the top; the later, in-order
    occurrence is the one kept so that position still reflects chronology.
    """
    soup = BeautifulSoup(decode_html(raw), "lxml")
    entries: dict[str, IndexEntry] = {}
    for link in soup.find_all("a", href=True):
        match = _SLUG_HREF.match(link["href"].strip())
        if not match:
            continue
        slug = match.group(1)
        if slug.lower() in NOT_ESSAYS:
            continue
        title = " ".join(link.get_text().split())
        if not title:
            continue
        entries.pop(slug, None)
        entries[slug] = IndexEntry(slug=slug, title=title)
    return list(entries.values())


def fetch_index(fetcher: Fetcher, use_cache: bool = False) -> list[IndexEntry]:
    entries = parse_index(fetcher.get(INDEX_URL, use_cache=use_cache))
    if len(entries) < 100:
        raise FetchError(
            f"the index listed only {len(entries)} essays; the page layout has probably changed"
        )
    return entries
