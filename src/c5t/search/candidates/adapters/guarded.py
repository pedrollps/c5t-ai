"""The HTTP client handed to the search libraries: every GET goes through ``base.fetch``.

The libraries (arxiv, habanero, pyalex, semanticscholar) have no byte limit and no host
check of their own. Each adapter swaps the library's HTTP client for a :class:`Guarded`, so
the redirect refusal and the ``max_bytes`` cap stay in one place, ``base.fetch``. A library
that answers without using the client it was given is refused (:func:`guarded_call`).
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from types import ModuleType

from .base import AdapterError, Opener, fetch


class Reply:
    """The part of a requests/httpx response the four libraries read; always a 200."""

    status_code = 200
    headers = {"Content-Type": "application/json"}  # noqa: RUF012 - read only

    def __init__(self, body: bytes) -> None:
        self.content = body

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> object:
        return json.loads(self.content)

    def raise_for_status(self) -> None:
        """``fetch`` has already refused every error status."""


class Guarded:
    """GET-only client bound to one adapter's hosts, opener, timeout and byte limit."""

    def __init__(
        self,
        hosts: frozenset[str],
        *,
        opener: Opener | None,
        timeout: float,
        max_bytes: int,
        check: Callable[[bytes], object] = bytes,
    ) -> None:
        self._hosts, self._opener, self._check = hosts, opener, check
        self._timeout, self._max_bytes = timeout, max_bytes
        self.used = False

    def get(self, url: str, *, params: Mapping[str, str] | str = "", **_ignored: object) -> Reply:
        """The library's own headers, auth and timeout are ignored; ``fetch`` sets them."""
        self.used = True
        parts = urllib.parse.urlsplit(url)
        extra = params if isinstance(params, str) else urllib.parse.urlencode(params)
        pairs = urllib.parse.parse_qsl(f"{parts.query}&{extra}", keep_blank_values=True)
        query = urllib.parse.urlencode(pairs, quote_via=urllib.parse.quote, safe=",")
        body = fetch(
            parts._replace(query=query).geturl(),
            self._hosts,
            opener=self._opener,
            timeout=self._timeout,
            max_bytes=self._max_bytes,
        )
        self._check(body)
        return Reply(body)

    # semanticscholar: ``async with httpx.AsyncClient() as client: await client.request(...)``
    async def __aenter__(self) -> Guarded:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def request(self, method: str, url: str, **kwargs: object) -> Reply:
        if method != "GET":
            raise AdapterError(f"refusing a {method} request to {url!r}")
        return self.get(url, **kwargs)  # type: ignore[arg-type]


@contextmanager
def swapped(module: ModuleType, name: str, stand_in: object) -> Iterator[None]:
    """Replace ``module.name``, the HTTP library a search library calls, for one search.

    shortcut: the swap is process-wide, so two searches of the same source cannot run in two
    threads; add a lock when something calls the adapters from threads.
    """
    original = getattr(module, name)
    setattr(module, name, stand_in)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def guarded_call(name: str, client: Guarded) -> Iterator[None]:
    """Any library error, or a library that went around ``client``, is an AdapterError."""
    try:
        yield
    except AdapterError:
        raise
    except Exception as exc:
        raise AdapterError(f"{name}: {type(exc).__name__}: {exc}"[:300]) from exc
    if not client.used:
        raise AdapterError(f"{name}: the library did not use the guarded client; result refused")
