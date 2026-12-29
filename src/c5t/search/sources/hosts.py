"""Host allowlist.

Two lists: the API hosts search may call, and the hosts a candidate's links may point
at. Search never downloads anything itself; links outside the allowlist are dropped so
nothing downstream is pointed at an unknown site by a search hit.
"""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit

API_HOSTS = frozenset(
    {
        "export.arxiv.org",
        "api.crossref.org",
        "api.openalex.org",
        "api.semanticscholar.org",
    }
)

LINK_HOSTS = frozenset(
    {
        "arxiv.org",
        "export.arxiv.org",
        "doi.org",
        "openalex.org",
        "www.semanticscholar.org",
    }
)


class HostNotAllowedError(ValueError):
    """Raised when an API base URL is not https or its host is not on the allowlist."""


def host_of(url: str) -> str | None:
    """Lowercase host of an https URL, or None for anything else."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname:
        return None
    if parts.username or parts.password or parts.port not in (None, 443):
        return None
    return parts.hostname.lower()


def require_api_host(url: str, allowed: Iterable[str] = API_HOSTS) -> str:
    """Return the host of an API base URL, or raise if it is not allowed."""
    host = host_of(url.replace("{}", ""))
    if host is None or host not in set(allowed):
        raise HostNotAllowedError(f"API host not allowed: {url!r}")
    return host


def keep_link(url: str | None, allowed: Iterable[str] = LINK_HOSTS) -> str | None:
    """Return the link when its host is allowed, otherwise None."""
    if not url:
        return None
    host = host_of(url)
    return url.strip() if host is not None and host in set(allowed) else None
