"""Regression tests: a test that a verified fix brought in stays (the owner, 13/12, all A).

``.c5t/regression-tests.txt`` lists them, one ``path::name`` or ``path::Class::name`` a line.
A verified fix adds its new test functions to the list by itself. Removing an entry, or deleting
or editing a listed test, is a finding: verify holds the change for the owner's signature, never
refuses it. The list may grow without a signature; scope checks let it through only if no entry
is gone, so it cannot be emptied quietly after a verify.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

from c5t.core.git import run_git

from .intent_model import VerifyResult

__all__ = [
    "REGRESSION_LIST",
    "_list_entries",
    "_list_only_grew",
    "_new_test_ids",
    "_registered",
    "_regression_findings",
]

REGRESSION_LIST: Final[str] = ".c5t/regression-tests.txt"
_HEADER: Final[str] = (
    "# Regression tests (the owner, 13/12): a verified fix adds its new tests here by itself.\n"
    "# Removing or editing one holds the change for their signature.\n"
)
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _show(repo: Path, spec: str) -> str | None:
    done = run_git(["show", spec], cwd=repo, capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else None


def _list_entries(text: str) -> list[str]:
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _list_only_grew(repo: Path, old: str = "HEAD", new: str | None = None) -> bool:
    """True when every entry of the list at ``old`` is still in ``new`` (index, or given text)."""
    before = set(_list_entries(_show(repo, f"{old}:{REGRESSION_LIST}") or ""))
    after = new if new is not None else _show(repo, f":{REGRESSION_LIST}") or ""
    return before <= set(_list_entries(after))


def _tests_in(body: list[ast.stmt], prefix: str = "") -> dict[str, str]:
    return {
        f"{prefix}{node.name}": ast.dump(node)
        for node in body
        if isinstance(node, _FUNCS) and node.name.startswith("test")
    }


def _test_nodes(source: str | None) -> dict[str, str] | None:
    """Test name -> its AST (no positions, so moving a test is not editing it); None if
    unparsable.
    """
    try:
        tree = ast.parse(source or "")
    except SyntaxError:
        return None
    found = _tests_in(tree.body)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            found.update(_tests_in(node.body, f"{node.name}::"))
    return found


def _staged_names(repo: Path, base_sha: str, *flags: str) -> list[str]:
    done = run_git(
        ["diff", "--cached", "--name-only", "--no-renames", *flags, base_sha],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.splitlines() if done.returncode == 0 else []


def _regression_entries(repo: Path, base_sha: str) -> tuple[list[str], set[str]]:
    listed = _list_entries(_show(repo, f"{base_sha}:{REGRESSION_LIST}") or "")
    kept = set(_list_entries(_show(repo, f":{REGRESSION_LIST}") or ""))
    return listed, kept


def _regression_findings(repo: Path, base_sha: str) -> list[str]:
    """Entries of the base's list that the staged tree unlists, deletes or edits."""
    listed, kept = _regression_entries(repo, base_sha)
    findings = [f"{entry} RG-unlisted" for entry in listed if entry not in kept]
    changed = set(_staged_names(repo, base_sha))
    for entry in listed:
        path, _, name = entry.partition("::")
        if path not in changed:
            continue
        new = _test_nodes(_show(repo, f":{path}"))
        if new is None:  # an unparsable file is already an anti-gaming finding
            continue
        old = _test_nodes(_show(repo, f"{base_sha}:{path}")) or {}
        if name not in new:
            findings.append(f"{entry} RG-removed")
        elif name in old and new[name] != old[name]:
            findings.append(f"{entry} RG-changed")
    return findings


def _new_test_ids(repo: Path, base_sha: str) -> list[str]:
    """Test functions the staged tree adds under tests/ (new files or new names in old files)."""
    ids: list[str] = []
    for path in _staged_names(repo, base_sha, "--diff-filter=AM"):
        if not (path.startswith("tests/") and path.endswith(".py")):
            continue
        old = _test_nodes(_show(repo, f"{base_sha}:{path}")) or {}
        new = _test_nodes(_show(repo, f":{path}")) or {}
        ids += [f"{path}::{name}" for name in new if name not in old]
    return ids


def _registered(kind: str, repo: Path, base: str, result: VerifyResult) -> VerifyResult:
    """After a fix's proof passed, list its new tests and stage the list; ``result`` is
    unchanged.
    """
    proven = result.status == "verified" or result.reason == "attestation_false_pass"
    if kind != "fix" or not proven:
        return result
    base_sha = _rev(repo, base)
    target = repo / REGRESSION_LIST
    text = target.read_text(encoding="utf-8") if target.exists() else _HEADER
    known = set(_list_entries(text))
    missing = [entry for entry in _new_test_ids(repo, base_sha) if entry not in known]
    if not missing:
        return result
    target.parent.mkdir(parents=True, exist_ok=True)
    body = text if text.endswith("\n") else text + "\n"
    target.write_text(body + "".join(f"{entry}\n" for entry in missing), encoding="utf-8")
    run_git(["add", REGRESSION_LIST], cwd=repo, capture_output=True, check=True)
    return result


def _rev(repo: Path, ref: str) -> str:
    done = run_git(
        ["rev-parse", "--verify", f"{ref}^{{commit}}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()
