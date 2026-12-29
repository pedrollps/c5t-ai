"""Open-web search: SearXNG (its own local service) finds pages, trafilatura reads them.

The owner's go (2026-12-25, "Send web search to build too"). SearXNG is AGPL, so it runs as a
separate program on this machine and c5t only talks to it over HTTP (``/search?format=json``
on a loopback address); nothing of it is linked in. On Windows it runs inside WSL, whose
localhost Windows reaches; on Pop it runs natively (``c5t-services.sh start`` on both).
trafilatura (Apache-2.0) turns a page into plain text. A web page ranks below papers and
books: every result says so, and the plan stage lets a web answer back only an EXTRAPOLATED
claim until a stronger source confirms it.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8888"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
RANK = "web: below papers and books; can back only an extrapolated claim"
TIMEOUT_S = 30


class WebError(RuntimeError):
    """SearXNG or trafilatura could not answer (not running, not installed, bad reply)."""


def searxng_url(given: str = "") -> str:
    url = given or os.environ.get("C5T_SEARXNG_URL", "") or DEFAULT_URL
    host = urllib.parse.urlsplit(url).hostname or ""
    if host not in LOOPBACK:
        raise WebError(f"SearXNG must run on this machine (loopback), not {host!r}")
    return url.rstrip("/")


def search(query: str, url: str = "", limit: int = 10) -> list[dict[str, Any]]:
    if not query.strip():
        raise WebError("say what to search for")
    base = searxng_url(url)
    address = f"{base}/search?{urllib.parse.urlencode({'q': query, 'format': 'json'})}"
    try:
        with urllib.request.urlopen(address, timeout=TIMEOUT_S) as answer:  # noqa: S310 (loopback)
            rows = json.loads(answer.read()).get("results", [])
    except (OSError, ValueError) as exc:
        raise WebError(
            f"SearXNG did not answer at {base} ({exc}); start it in WSL or on Pop with "
            "'bash c5t-services.sh start' and keep that window open"
        ) from exc
    return [
        {
            "url": r.get("url", ""),
            "title": r.get("title", ""),
            "snippet": r.get("content", ""),
            "engine": r.get("engine", ""),
            "rank": RANK,
        }
        for r in rows[:limit]
        if r.get("url", "").startswith(("http://", "https://"))
    ]


def read(url: str) -> dict[str, Any]:
    """The page as plain text (trafilatura), with its sha256 so a claim can name what it read."""
    try:
        import trafilatura
    except ImportError as exc:
        raise WebError("trafilatura is not installed") from exc
    page = trafilatura.fetch_url(url)
    text = trafilatura.extract(page) if page else None
    if not text:
        return {"url": url, "text": "", "error": "nothing readable at this address"}
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {"url": url, "text": text, "text_sha256": digest, "chars": len(text)}


def run(query: str, url: str = "", limit: int = 10, read_top: int = 0) -> dict[str, Any]:
    results = search(query, url, limit)
    for row in results[: max(0, read_top)]:
        row["page"] = read(row["url"])
    return {"query": query, "results": results, "rank": RANK}
