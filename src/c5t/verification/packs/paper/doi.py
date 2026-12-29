"""DOI metadata resolution (Crossref): title, authors and year, never the paper itself.

Resolution is metadata only: title, authors, year. It never downloads a paper and
never writes the ledger; the caller stores a *candidate* that a human still turns
into a source through ``add`` / ``approve``. The opener is injectable (as in
``eprint.fetch_eprint``), the host is allowlisted on every hop, the body and the
wait are bounded, and any failure raises :class:`DoiError` with nothing recorded.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

CROSSREF_URL = "https://api.crossref.org/works/"
ALLOWED_DOI_HOSTS = frozenset({"api.crossref.org"})
DOI_TIMEOUT_SECONDS = 15.0
MAX_DOI_BYTES = 1024 * 1024


class DoiError(ValueError):
    """The DOI could not be resolved."""


@dataclass(frozen=True)
class DoiMetadata:
    doi: str
    title: str
    authors: tuple[str, ...]
    year: int


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "https" or parts.username or parts.password:
        raise DoiError(f"refusing {url!r}: not https or carries credentials")
    if host not in ALLOWED_DOI_HOSTS:
        raise DoiError(f"refusing {url!r}: host {host!r} is not one of {sorted(ALLOWED_DOI_HOSTS)}")


class _Hop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _first_year(message: dict[str, object]) -> int | None:
    for key in ("issued", "published", "published-print", "published-online"):
        block = message.get(key)
        parts = block.get("date-parts") if isinstance(block, dict) else None
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            year = parts[0][0]
            if isinstance(year, int) and not isinstance(year, bool) and 1000 <= year <= 9999:
                return year
    return None


def _read_crossref(response, doi, max_bytes):
    try:
        final = getattr(response, "geturl", lambda: "")()
        _check_url(final)
        body = response.read(max_bytes + 1)  # type: ignore[attr-defined]
    except OSError as exc:
        raise DoiError(f"doi:{doi}: could not read the answer: {exc}") from exc
    finally:
        closer = getattr(response, "close", None)
        if callable(closer):
            closer()
    if len(body) > max_bytes:
        raise DoiError(f"doi:{doi}: answer is over the {max_bytes}-byte limit")
    return body


def _parse_crossref(body, doi):
    try:
        message = json.loads(body)["message"]
        title = message["title"][0]
        authors = tuple(
            " ".join(p for p in (a.get("given"), a.get("family")) if p) or a["name"]
            for a in message["author"]
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise DoiError(f"doi:{doi}: malformed or incomplete metadata ({exc!r})") from exc
    return message, title, authors


def resolve_doi(
    doi: str,
    *,
    opener: Callable[..., object] | None = None,
    timeout: float = DOI_TIMEOUT_SECONDS,
    max_bytes: int = MAX_DOI_BYTES,
) -> DoiMetadata:
    """Return Crossref metadata for ``doi`` or raise :class:`DoiError` (no guessing)."""
    url = CROSSREF_URL + urllib.parse.quote(doi, safe="/")
    _check_url(url)
    open_url = urllib.request.build_opener(_Hop).open if opener is None else opener
    try:
        response = open_url(url, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise DoiError(f"doi:{doi}: Crossref answered HTTP {exc.code}") from exc
    except OSError as exc:  # URLError and socket timeouts are OSErrors
        raise DoiError(f"doi:{doi}: could not reach Crossref: {exc}") from exc
    body = _read_crossref(response, doi, max_bytes)
    message, title, authors = _parse_crossref(body, doi)
    year = _first_year(message)
    if not isinstance(title, str) or not title.strip() or not authors or year is None:
        raise DoiError(f"doi:{doi}: metadata lacks a title, authors or a year")
    # Report the DOI Crossref answered for, so a caller can catch a mismatch.
    returned = message.get("DOI")
    answered = returned.strip() if isinstance(returned, str) and returned.strip() else doi
    return DoiMetadata(answered, re.sub(r"\s+", " ", title).strip(), authors, year)
