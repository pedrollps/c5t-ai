"""After a FAIL: a parameter changed without a source is extrapolated, and the old value is rerun.

The owner's rule (Dec 26, "Send both"): a model that passes only because a parameter moved after the
judge failed it has not been checked. The judge keeps a history of its verdicts in the file named
by ``C5T_JUDGE_HISTORY`` (set by whoever runs the judge, never by the worker's request). When the
same check on the same model failed before and a parameter changed since, in the request's
``params`` or in a delivered Modelica file's parameter declarations, the judge:

- reruns the same check with the old values and records that verdict and its value;
- accepts the change only when ``changes`` in the request names a source or data for it;
- otherwise marks the claim EXTRAPOLATED, and a PASS that the old values don't give becomes
  INDETERMINATE: nothing counts as met on an unsourced change made to get past a FAIL.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_bytes
from c5t.verification.packs.model.hashing import sha256_file

HISTORY_ENV = "C5T_JUDGE_HISTORY"
_DECL = re.compile(
    r"^(?P<head>\s*parameter\s+[\w.]+(?:\([^)]*\))?\s+(?P<name>\w+)\s*(?:\([^)]*\))?\s*=\s*)"
    r"(?P<value>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)",
    re.MULTILINE,
)


def identity(check_id: str, data: Mapping[str, Any]) -> str:
    """The same check on the same model: id, path, model, delivered class and the terms."""
    file = dict(data.get("modelica_file") or {})
    key = {
        "check": check_id,
        "path": data.get("path", ""),
        "model": data.get("model", ""),
        "file": Path(str(file.get("file", ""))).name,
        "terms": data.get("terms"),
    }
    return sha256_bytes(canonical(key))


def declared(text: str) -> dict[str, float]:
    """Numeric parameter declarations of a Modelica file, by name (first one wins)."""
    out: dict[str, float] = {}
    for m in _DECL.finditer(text):
        out.setdefault(m["name"], float(m["value"]))
    return out


def snapshot(data: Mapping[str, Any]) -> dict[str, Any]:
    """The parameter values a run used: request params and the delivered file's declarations."""
    file = dict(data.get("modelica_file") or {})
    path = Path(str(file.get("file", "")))
    text = path.read_text("utf-8") if path.is_file() else ""
    return {
        "params": {str(k): float(v) for k, v in (data.get("params") or {}).items()},
        "declared": declared(text),
        "file_sha256": sha256_file(path) if path.is_file() else None,
    }


def changed(before: Mapping[str, Any], now: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every parameter whose value differs between two snapshots, with where it lives."""
    out = []
    for where in ("params", "declared"):
        old, new = before.get(where, {}), now.get(where, {})
        for name in sorted(set(old) & set(new)):
            if old[name] != new[name]:
                out.append({"param": name, "where": where, "old": old[name], "new": new[name]})
    return out


def justified(data: Mapping[str, Any], name: str) -> bool:
    """True when the request's ``changes`` cite a source or data for this parameter."""
    for entry in data.get("changes") or []:
        if entry.get("param") == name and (entry.get("source") or entry.get("data")):
            return True
    return False


def old_request(data: Mapping[str, Any], diffs: list[dict[str, Any]], folder: Path) -> dict:
    """The same request with every changed parameter set back to its old value."""
    req = copy.deepcopy(dict(data))
    for d in (d for d in diffs if d["where"] == "params"):
        req["params"][d["param"]] = d["old"]
    file_diffs = {d["param"]: d["old"] for d in diffs if d["where"] == "declared"}
    if file_diffs:
        spec = req["modelica_file"]
        text = Path(str(spec["file"])).read_text("utf-8")

        def back(m: re.Match[str]) -> str:
            old = file_diffs.get(m["name"])
            return m.group(0) if old is None else f"{m['head']}{old!r}"

        target = folder / Path(str(spec["file"])).name
        target.write_text(_DECL.sub(back, text), "utf-8", newline="\n")
        spec["file"], spec["sha256"] = str(target), sha256_file(target)
    return req
