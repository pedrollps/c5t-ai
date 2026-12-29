"""A tiny on-disk queue for research requests. The Search never executes them."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

from .brief import render_brief

__all__ = ["list_requests", "new_request"]

_SAFE = re.compile(r"[^a-z0-9]+")


def _slug(topic: str) -> str:
    slug = _SAFE.sub("-", topic.lower()).strip("-")[:48]
    digest = hashlib.sha256(topic.encode("utf-8")).hexdigest()[:8]
    return f"REQ-{slug or 'research'}-{digest}"


def new_request(
    root: Path,
    topic: str,
    *,
    why: str = "",
    must: Sequence[str] = (),
    avoid: Sequence[str] = (),
) -> Path:
    """Create a request Markdown file; deterministic for the same topic/inputs."""
    directory = root / ".c5t" / "research"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_slug(topic)}.md"
    path.write_text(render_brief(topic, why=why, must=must, avoid=avoid), encoding="utf-8")
    return path


def list_requests(root: Path) -> list[Path]:
    directory = root / ".c5t" / "research"
    return sorted(directory.glob("REQ-*.md")) if directory.exists() else []
