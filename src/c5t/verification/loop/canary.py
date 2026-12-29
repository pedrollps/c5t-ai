"""Canary decoys for the intent hook (ADR-0029).

A canary is a tripwire: when a read, write or shell command names a decoy path,
the hook denies the action at once and records one event. Every comparison in
this module is string-only -- a decoy is never opened, listed or required to
exist, so a canary path may be unreadable on purpose. Paths are folded with
lexical normalization only (``os.path.abspath``/``normpath``); nothing opens,
stats or resolves the decoy.

Paths come from ``C5T_CANARY_PATHS`` (``os.pathsep`` separated); events go
to ``C5T_CANARY_LOG`` (default ``~/.c5t/canary-events.jsonl``). The
real notification channel is pending: ``NullNotifier`` only remembers the
event so nothing here talks to WhatsApp, Telegram or any URL.

Write/Edit whose *content* cites the decoy path is denied too; that is
intentional. Known limits: a ``cd X && cat relative`` chain, ``$HOME`` when the
variable is undefined on Windows, 8.3 short names, junctions/symlinks,
``file://`` URLs and paths assembled at runtime are not resolved.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

from . import intent

_EVENT_NAME = "canary_touched"
_REASON = "canary path referenced"
_MAX_EVENT_PATH = 1024

# Split shell strings on whitespace and the metacharacters that can glue a path
# to another token. ":" is deliberately not a separator: it would break the
# "C:/..." drive prefix.
_TOKEN_SPLIT = re.compile(r"[\s;|&<>(){}`\"'=,]+")
_QUOTED = re.compile(r"\"([^\"]*)\"|'([^']*)'")


class CanaryConfigError(ValueError):
    """A canary configuration value that cannot be used safely."""


class Notifier(Protocol):
    """Sink for a canary event, e.g. a chat bot. Real channels are pending."""

    def notify(self, event: dict[str, object]) -> None: ...


class NullNotifier:
    """No-op notifier: keeps the last event, never sends it anywhere."""

    def __init__(self) -> None:
        self.pending: dict[str, object] | None = None

    def notify(self, event: dict[str, object]) -> None:
        self.pending = event


@dataclass(frozen=True)
class Decision:
    """A denial: the reason shown by the hook and the event that was recorded."""

    reason: str
    event: dict[str, object]


def is_canary(value: str, roots: tuple[Path, ...] | None = None) -> bool:
    """True when ``value`` is a canary root or lives under one (string-only)."""
    return _candidate_matches(value, _resolve_roots(roots))


def check(
    payload: dict[str, object],
    *,
    roots: tuple[Path, ...] | None = None,
    notifier: Notifier | None = None,
    sink: Callable[[dict[str, object]], None] | None = None,
) -> Decision | None:
    """Return a denial when the payload names a canary path, else ``None``.

    A failing notifier or sink never weakens the decision: the denial is
    returned regardless. A malformed root (relative) raises; the CLI catches it
    and fails closed.
    """
    resolved = _resolve_roots(roots)
    if not resolved:
        return None
    hit = _find_hit(payload, resolved)
    if hit is None:
        return None
    event = _build_event(payload, hit)
    _deliver(notifier, sink, event)
    return Decision(reason=_REASON, event=event)


def _env_roots() -> tuple[Path, ...]:
    raw = os.environ.get("C5T_CANARY_PATHS", "")
    return tuple(Path(part.strip()) for part in raw.split(os.pathsep) if part.strip())


def _normalize(value: str) -> str | None:
    """Fold one path or token to a comparable form without requiring existence."""
    text = value.strip().strip("\"'")
    if not text:
        return None
    try:
        expanded = os.path.expandvars(os.path.expanduser(text))
    except (OSError, ValueError, RuntimeError):
        expanded = text
    unified = expanded.replace("\\", "/")
    try:
        resolved = os.path.normpath(os.path.abspath(unified))
    except (OSError, ValueError, RuntimeError):
        resolved = unified
    cleaned = resolved.replace("\\", "/").casefold()
    if len(cleaned) > 1:
        cleaned = cleaned.rstrip("/")
    return cleaned


def _resolve_roots(roots: tuple[Path, ...] | None) -> tuple[str, ...]:
    items = _env_roots() if roots is None else roots
    resolved: list[str] = []
    for item in items:
        expanded = os.path.expandvars(os.path.expanduser(str(item)))
        if not Path(expanded).is_absolute():
            raise CanaryConfigError("C5T_CANARY_PATHS has relative root")
        root = _normalize(expanded)
        if root and root.strip("/") and not root.endswith(":"):
            resolved.append(root)
    return tuple(resolved)


def _has_wildcard(value: str) -> bool:
    return any(char in value for char in "*?[")


def _wildcard_hits(candidate: str, root: str) -> bool:
    """True when a glob pattern can name the root or a path below it."""
    base = root.rsplit("/", 1)[-1]
    if fnmatch.fnmatchcase(base, candidate):
        return True
    parts = candidate.split("/")
    if len(parts) >= 2 and fnmatch.fnmatchcase(base, parts[0]):
        return True
    suffix = candidate.rsplit("/", 1)[-1]
    if _has_wildcard(suffix):
        suffix = "__canary_probe__"
    return fnmatch.fnmatchcase(f"{root}/{suffix}", candidate)


def _matches(candidate: str, root: str) -> bool:
    if candidate == root or candidate.startswith(root + "/"):
        return True
    return _has_wildcard(candidate) and _wildcard_hits(candidate, root)


def _find_hit(payload: dict[str, object], roots: tuple[str, ...]) -> str | None:
    for candidate in _payload_paths(payload):
        if _candidate_matches(candidate, roots):
            return candidate
    for text in _payload_strings(payload):
        for candidate in _string_candidates(text):
            if _candidate_matches(candidate, roots):
                return candidate
    return None


def _candidate_matches(candidate: str, roots: tuple[str, ...]) -> bool:
    normalized = _normalize(candidate)
    if normalized is not None and any(_matches(normalized, root) for root in roots):
        return True
    # A relative glob such as ``c5t-d*`` is meaningful against the root's
    # basename even though ``abspath`` would otherwise anchor it to the cwd.
    text = candidate.strip().strip("\"'")
    if not text:
        return False
    try:
        expanded = os.path.expandvars(os.path.expanduser(text))
    except (OSError, ValueError, RuntimeError):
        expanded = text
    relative = expanded.replace("\\", "/").casefold().lstrip("./")
    return any(_wildcard_hits(relative, root) for root in roots)


def _payload_paths(payload: dict[str, object]) -> tuple[str, ...]:
    try:
        return intent.extract_paths(payload)
    except intent.IntentValidationError:
        return ()


def _payload_strings(payload: dict[str, object]) -> tuple[str, ...]:
    found: list[str] = []
    _walk_strings(payload, found, depth=0)
    return tuple(found)


def _walk_strings(value: object, out: list[str], depth: int) -> None:
    if depth > 8:
        return
    if isinstance(value, str):
        out.append(value)
        return
    if isinstance(value, dict):
        mapping = cast("dict[object, object]", value)
        for item in mapping.values():
            _walk_strings(item, out, depth + 1)
        return
    if isinstance(value, (list, tuple)):
        sequence = cast("list[object] | tuple[object, ...]", value)
        for item in sequence:
            _walk_strings(item, out, depth + 1)


def _string_candidates(text: str) -> Iterator[str]:
    stripped = text.strip()
    if stripped:
        yield stripped
    for match in _QUOTED.finditer(text):
        quoted = match.group(1) or match.group(2)
        if quoted.strip():
            yield quoted
    for token in _TOKEN_SPLIT.split(text):
        if token.strip():
            yield token


def _payload_tool(payload: dict[str, object]) -> str | None:
    for key in ("tool_name", "tool"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    nested = payload.get("input")
    if isinstance(nested, dict):
        value = cast("dict[object, object]", nested).get("tool")
        if isinstance(value, str) and value:
            return value
    return None


def _payload_intent(payload: dict[str, object]) -> str | None:
    for key in ("intent", "intent_id", "trailer"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    nested = payload.get("input")
    if isinstance(nested, dict):
        for key in ("intent", "intent_id", "trailer"):
            value = cast("dict[object, object]", nested).get(key)
            if isinstance(value, str) and value:
                return value
    return None


def _build_event(payload: dict[str, object], candidate: str) -> dict[str, object]:
    text = candidate.strip()
    shown = text if len(text) <= _MAX_EVENT_PATH else text[:_MAX_EVENT_PATH] + "..."
    return {
        "event": _EVENT_NAME,
        "tool": _payload_tool(payload),
        "path": shown,
        "ts": datetime.now(UTC).isoformat(),
        "intent": _payload_intent(payload),
        "reason": _REASON,
    }


def _log_path() -> Path:
    override = os.environ.get("C5T_CANARY_LOG")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".c5t" / "canary-events.jsonl"


def _default_sink(event: dict[str, object]) -> None:
    target = _log_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def _deliver(
    notifier: Notifier | None,
    sink: Callable[[dict[str, object]], None] | None,
    event: dict[str, object],
) -> None:
    if notifier is not None:
        try:
            notifier.notify(event)
        except Exception as exc:  # noqa: BLE001 - fail closed; the decision still denies
            print(f"canary notifier failed: {type(exc).__name__}", file=sys.stderr)
    writer = sink or _default_sink
    try:
        writer(event)
    except Exception as exc:  # noqa: BLE001 - a broken log must not reopen the gate
        print(f"canary sink failed: {type(exc).__name__}", file=sys.stderr)
