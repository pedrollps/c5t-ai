"""Pack checks the judge calls: `<check-cmd> <check_id> --input <json>`.

Checks:
  search.find    query the sources, merge duplicates, drop locked ones, write
                 candidates.toml
  search.dedupe  offline: re-merge an existing candidates.toml against sources.toml

Search never gives a verdict. The best a search check returns is INDETERMINATE (it
found leads); FAIL means bad input or a blocked host; SKIPPED means a library is missing.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Callable, Mapping
from importlib import metadata
from pathlib import Path
from typing import Any

from . import candidates_file
from .adapters import ADAPTERS, DEFAULT_SOURCES, library_installed
from .candidate import Candidate
from .dedupe import drop_locked, merge_duplicates
from .hosts import HostNotAllowedError
from .result import OracleResult
from .sources import locked_keys

MAX_LIMIT = 50
NO_VERDICT = "candidates only; search never gives a verdict"
Fetchers = Mapping[str, Callable[[str, int], list[Any]]]


class BadInputError(ValueError):
    """The input JSON does not fit the check."""


def _library_versions() -> dict[str, str]:
    versions = {}
    for module in ADAPTERS.values():
        try:
            versions[module.LIBRARY] = metadata.version(module.LIBRARY)
        except metadata.PackageNotFoundError:
            versions[module.LIBRARY] = "not installed"
    return versions


def _parse_query(data: Mapping[str, Any]) -> str:
    query = data.get("query")
    if not isinstance(query, str) or not query.strip():
        raise BadInputError("query must be a non-empty string")
    return query.strip()


def _parse_sources(data: Mapping[str, Any]) -> list[str]:
    sources = data.get("sources", list(DEFAULT_SOURCES))
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
        raise BadInputError("sources must be a non-empty list of names")
    unknown = [s for s in sources if s not in ADAPTERS]
    if unknown or not sources:
        raise BadInputError(f"sources must be a non-empty list of known names: {unknown}")
    return list(dict.fromkeys(sources))


def _parse_limit(data: Mapping[str, Any]) -> int:
    limit = data.get("limit", 10)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise BadInputError(f"limit must be an integer from 1 to {MAX_LIMIT}")
    return limit


def _parse_find(data: Mapping[str, Any]) -> tuple[str, list[str], int]:
    return _parse_query(data), _parse_sources(data), _parse_limit(data)


def _run_source(
    name: str, query: str, limit: int, fetchers: Fetchers
) -> tuple[list[Candidate], dict[str, Any]]:
    if name not in fetchers and not library_installed(name):
        return [], {"status": "skipped", "reason": f"tool_missing: {ADAPTERS[name].LIBRARY}"}
    try:
        found = ADAPTERS[name].search(query, limit, fetch=fetchers.get(name))
    except HostNotAllowedError:
        raise
    except Exception as exc:  # any library or network error is reported, never hidden
        return [], {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
    return found, {"status": "ok", "hits": len(found)}


def _finish(
    cands: list[Candidate], query: str, data: Mapping[str, Any], evidence: dict[str, Any]
) -> list[Candidate]:
    """Merge, drop locked, write the file, fill evidence. Returns the new candidates."""
    sources_toml = data.get("sources_toml")
    out = data.get("out")
    for name, value in (("sources_toml", sources_toml), ("out", out)):
        if value is not None and not isinstance(value, str):
            raise BadInputError(f"{name} must be a path string")
    try:
        locked = locked_keys(Path(sources_toml) if sources_toml else None)
    except tomllib.TOMLDecodeError as exc:
        raise BadInputError(f"sources_toml is not valid TOML: {exc}") from exc
    new, already = drop_locked(merge_duplicates(cands), locked)
    evidence["already_locked"] = [c.key for c in already]
    evidence["new"] = [c.key for c in new]
    if out:
        text = candidates_file.write(Path(out), new, query)
        evidence["candidates_file"] = str(out)
        evidence["candidates_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    evidence["libraries"] = _library_versions()
    return new


def find(data: Mapping[str, Any], fetchers: Fetchers | None = None) -> OracleResult:
    query, sources, limit = _parse_find(data)
    fetchers = fetchers or {}
    found: list[Candidate] = []
    per_source: dict[str, Any] = {}
    for name in sources:
        hits, per_source[name] = _run_source(name, query, limit, fetchers)
        found += hits
    evidence: dict[str, Any] = {"query": query, "limit": limit, "sources": per_source}
    statuses = {info["status"] for info in per_source.values()}
    if statuses == {"skipped"}:
        missing = ", ".join(info["reason"].split(": ", 1)[1] for info in per_source.values())
        return OracleResult(0, "1", "SKIPPED", f"tool_missing: {missing}", evidence)
    new = _finish(found, query, data, evidence)
    reason = NO_VERDICT
    if statuses - {"ok"}:
        reason += "; some sources did not answer (see evidence.sources)"
    return OracleResult(len(new), "1", "INDETERMINATE", reason, evidence)


def dedupe(data: Mapping[str, Any]) -> OracleResult:
    path = data.get("candidates")
    if not isinstance(path, str) or not Path(path).exists():
        raise BadInputError("candidates must be the path of an existing candidates.toml")
    try:
        query, cands = candidates_file.read(Path(path))
    except (ValueError, TypeError) as exc:  # bad TOML, wrong schema or unknown field
        raise BadInputError(f"candidates file not readable: {exc}") from exc
    evidence: dict[str, Any] = {"query": query, "read": len(cands)}
    new = _finish(cands, query, data, evidence)
    return OracleResult(len(new), "1", "INDETERMINATE", NO_VERDICT, evidence)


CHECK_IDS = ("search.find", "search.dedupe")


def run(check_id: str, data: Mapping[str, Any], fetchers: Fetchers | None = None) -> OracleResult:
    """Run one check. Bad input and blocked hosts are FAIL; nothing here is ever PASS."""
    if check_id not in CHECK_IDS:
        return OracleResult(None, "1", "FAIL", f"unknown check: {check_id}")
    try:
        if check_id == "search.find":
            return find(data, fetchers)
        return dedupe(data)
    except BadInputError as exc:
        return OracleResult(None, "1", "FAIL", f"bad_input: {exc}")
    except HostNotAllowedError as exc:
        return OracleResult(None, "1", "FAIL", f"host_not_allowed: {exc}")
