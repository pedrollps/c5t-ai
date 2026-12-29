"""B8: anti-gaming on a diff (ADR-0032 §12 pending #11), stdlib ``ast`` only.

Compares each changed ``.py`` file of a candidate against its base version and reports only
what the candidate ADDS; what the base already had is not a finding. Rules and exact matching:

- AG1 except-pass: an ``except`` that is bare or catches ``Exception``/``BaseException``
  (alone or in a tuple) and whose body is only ``pass``/``...``/a constant. Key: enclosing
  scope + caught type; a new one, or one more than the base had in that scope, is a finding.
- AG2 tolerance: a call to ``approx``/``isclose``/``allclose``/``assert_allclose`` with a
  ``rtol``/``atol``/``rel``/``abs``/``rel_tol``/``abs_tol`` keyword. A call site is matched
  to the base by enclosing scope + the call text without those keywords (n-th to n-th).
  Finding: the value grew, a keyword the base site did not have, a keyword the base site had
  and the candidate dropped (falls back to a default that may be looser), or a non-literal
  value whose text changed (cannot be proved tighter). A call site with no base match is new
  code and is not compared.
- AG3 skip: a reference to ``pytest.mark.skip``/``skipif``/``xfail``, ``pytest.skip``/
  ``xfail`` or ``unittest.skip``/``skipIf``/``skipUnless``, resolved through the file's
  imports. Key: enclosing scope (a decorator counts in the decorated function) + name.
- AG4 assert-less test (test files only): a ``test_*`` function with no ``assert`` statement
  and no call whose last name starts with ``assert`` or is ``raises``/``warns``. Key: its
  qualified name, so an assert-less test the base already had is not new.
- AG5 mock of the unit under test (test files only). ADR-0032 and QUALITY-GATES §6 only say
  "mock da função sob teste"; the rule used here is the fallback of the B8 spec: inside one
  ``test_*`` function (decorators included), a patch of the dotted target ``M.attr`` where
  the same function also calls ``alias.attr(...)`` and ``alias`` is an import binding of
  module ``M``. Patches: ``patch("M.attr")`` (any ``*.patch``), ``patch.object(M, "attr")``,
  ``setattr``/``monkeypatch.setattr(M, "attr", ...)`` and ``monkeypatch.setattr("M.attr",
  ...)``. A ``from M import attr`` call keeps the real function, so it does not count.
  Patches made in fixtures or helpers are not seen.

Verdict: any finding => FAIL; else a file that does not parse (base or candidate) =>
INDETERMINATE; else PASS. Test files: basename ``test_*.py`` or ``*_test.py``.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from .verifier import FAIL, INDETERMINATE, PASS

EXCEPT_PASS: Final[str] = "AG1-except-pass"  # noqa: S105 - rule id, not a credential
TOLERANCE: Final[str] = "AG2-tolerance-loosened"
SKIP: Final[str] = "AG3-new-skip"
NO_ASSERT: Final[str] = "AG4-test-without-assert"
MOCK_UNIT: Final[str] = "AG5-mock-unit-under-test"
TOLERANCE_CALLS: Final[frozenset[str]] = frozenset(
    {"approx", "isclose", "allclose", "assert_allclose"}
)
TOLERANCE_KWARGS: Final[frozenset[str]] = frozenset(
    {"rtol", "atol", "rel", "abs", "rel_tol", "abs_tol"}
)
SKIP_NAMES: Final[frozenset[str]] = frozenset(
    {
        "pytest.mark.skip",
        "pytest.mark.skipif",
        "pytest.mark.xfail",
        "pytest.skip",
        "pytest.xfail",
        "unittest.skip",
        "unittest.skipIf",
        "unittest.skipUnless",
    }
)
_BROAD: Final[frozenset[str]] = frozenset({"Exception", "BaseException"})
_SKIP_DIRS: Final[frozenset[str]] = frozenset({"__pycache__", "node_modules"})

Source = str | bytes
_Mark = tuple[str, tuple[str, ...], int, str]  # rule, key, line, detail
_Site = tuple[int, dict[str, ast.expr]]  # line, tolerance keywords


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    detail: str


@dataclass(frozen=True)
class Report:
    verdict: str
    reason: str = ""
    findings: tuple[Finding, ...] = ()
    unparsable: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _dotted(node: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _aliases(tree: ast.Module) -> dict[str, str]:
    """Local name -> dotted name it was imported as."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names.update(_bindings(node))
    return names


def _bindings(node: ast.Import | ast.ImportFrom) -> dict[str, str]:
    if isinstance(node, ast.Import):  # `import a.b` binds `a`; `import a.b as c` binds `c`
        return {alias.asname: alias.name for alias in node.names if alias.asname} | {
            alias.name.split(".")[0]: alias.name.split(".")[0]
            for alias in node.names
            if not alias.asname
        }
    module = "." * node.level + (node.module or "")
    return {alias.asname or alias.name: f"{module}.{alias.name}" for alias in node.names}


def _imported(node: ast.expr, aliases: Mapping[str, str]) -> str | None:
    """Dotted name of ``node`` when its root is an import binding, else None."""
    dotted = _dotted(node)
    if dotted is None:
        return None
    root, _, rest = dotted.partition(".")
    full = aliases.get(root)
    if full is None:
        return None
    return f"{full}.{rest}" if rest else full


def _last_name(node: ast.expr) -> str:
    return (_dotted(node) or "").rsplit(".", 1)[-1]


def _is_noop(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
    )


def _is_broad(node: ast.expr | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.Tuple):
        return any(_is_broad(item) for item in node.elts)
    return _last_name(node) in _BROAD


def _has_assert(func: ast.AST) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            name = _last_name(node.func)
            if name.startswith("assert") or name in {"raises", "warns"}:
                return True
    return False


def _str_arg(call: ast.Call, index: int) -> str | None:
    if len(call.args) > index:
        arg = call.args[index]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    return None


def _patch_target(call: ast.Call, aliases: Mapping[str, str]) -> str | None:
    """Full dotted target of a patch call, or None when it is not one we can resolve."""
    name = _dotted(call.func) or ""
    last = name.rsplit(".", 1)[-1]
    first = _str_arg(call, 0)
    if last == "patch" or (last == "setattr" and first is not None):
        return first if first and "." in first else None
    if name.endswith("patch.object") or last == "setattr":
        return _object_target(call, aliases)
    return None


def _object_target(call: ast.Call, aliases: Mapping[str, str]) -> str | None:
    """``patch.object(M, "attr")`` / ``setattr(M, "attr", v)`` with ``M`` an import binding."""
    attr = _str_arg(call, 1)
    owner = _imported(call.args[0], aliases) if call.args else None
    return f"{owner}.{attr}" if owner and attr else None


def _mocked_units(func: ast.AST, aliases: Mapping[str, str]) -> list[tuple[int, str]]:
    """AG5 hits in one test function: (line of the patch, patched target)."""
    patches: list[tuple[int, str]] = []
    direct: set[str] = set()
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        target = _patch_target(node, aliases)
        if target:
            patches.append((node.lineno, target))
        elif isinstance(node.func, ast.Attribute):
            resolved = _imported(node.func, aliases)
            if resolved:
                direct.add(resolved)
    return [(line, target) for line, target in patches if target in direct]


def _number(node: ast.expr) -> float | None:
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class _Collector(ast.NodeVisitor):
    """One pass over a module: rule marks (AG1/3/4/5) and tolerance call sites (AG2)."""

    def __init__(self, tree: ast.Module, is_test_file: bool) -> None:
        self.aliases = _aliases(tree)
        self.is_test_file = is_test_file
        self.scope: list[str] = []
        self.marks: list[_Mark] = []
        self.sites: dict[tuple[str, str], list[_Site]] = {}
        self.visit(tree)

    def _where(self) -> str:
        return ".".join(self.scope) or "<module>"

    def _mark(self, rule: str, key: str, line: int, detail: str) -> None:
        self.marks.append((rule, (self._where(), key), line, detail))

    def _scoped(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.scope.append(node.name)
        if self.is_test_file and not isinstance(node, ast.ClassDef):
            self._test_rules(node)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = _scoped
    visit_AsyncFunctionDef = _scoped
    visit_ClassDef = _scoped

    def _test_rules(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not node.name.startswith("test_"):
            return
        if not _has_assert(node):
            self._mark(NO_ASSERT, "", node.lineno, f"{node.name} has no assertion")
        for line, target in _mocked_units(node, self.aliases):
            self._mark(MOCK_UNIT, target, line, f"{node.name} patches {target} and calls it")

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if _is_broad(node.type) and all(_is_noop(stmt) for stmt in node.body):
            caught = ast.unparse(node.type) if node.type else "<bare>"
            self._mark(EXCEPT_PASS, caught, node.lineno, f"except {caught}: pass")
        self.generic_visit(node)

    def _skip_ref(self, node: ast.Attribute | ast.Name) -> None:
        name = _imported(node, self.aliases)
        if name in SKIP_NAMES:
            self._mark(SKIP, name, node.lineno, f"new {name}")
        self.generic_visit(node)

    visit_Attribute = _skip_ref
    visit_Name = _skip_ref

    def visit_Call(self, node: ast.Call) -> None:
        if _last_name(node.func) in TOLERANCE_CALLS:
            kept = [kw for kw in node.keywords if kw.arg not in TOLERANCE_KWARGS]
            text = ast.unparse(ast.Call(func=node.func, args=node.args, keywords=kept))
            tols = {
                kw.arg: kw.value for kw in node.keywords if kw.arg and kw.arg in TOLERANCE_KWARGS
            }
            self.sites.setdefault((self._where(), text), []).append((node.lineno, tols))
        self.generic_visit(node)


def _is_test_file(path: str) -> bool:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py")


def _collect(source: Source | None, path: str) -> _Collector:
    tree = ast.parse(source or "", filename=path)
    return _Collector(tree, _is_test_file(path))


def _new_marks(base: _Collector, candidate: _Collector, path: str) -> list[Finding]:
    remaining = Counter((rule, key) for rule, key, _, _ in base.marks)
    found: list[Finding] = []
    for rule, key, line, detail in candidate.marks:
        if remaining[(rule, key)] > 0:
            remaining[(rule, key)] -= 1
        else:
            found.append(Finding(path, line, rule, detail))
    return found


def _tolerance_change(name: str, old: ast.expr | None, new: ast.expr | None) -> str:
    """Why the change of one tolerance keyword is not provably tighter; "" when it is fine."""
    if old is None or new is None:
        return f"{name} added" if old is None else f"{name} removed (default may be looser)"
    before, after = _number(old), _number(new)
    if before is None or after is None:
        changed = ast.unparse(old) != ast.unparse(new)
        return f"{name} changed to a non-literal value" if changed else ""
    return f"{name} loosened {before:g} -> {after:g}" if after > before else ""


def _loosened(base: _Collector, candidate: _Collector, path: str) -> list[Finding]:
    found: list[Finding] = []
    for key, sites in candidate.sites.items():
        for (line, new), (_, old) in zip(sites, base.sites.get(key, []), strict=False):
            for name in sorted(old.keys() | new.keys()):
                why = _tolerance_change(name, old.get(name), new.get(name))
                if why:
                    found.append(Finding(path, line, TOLERANCE, why))
    return found


def check_source(path: str, base: Source | None, candidate: Source) -> list[Finding]:
    """Findings the candidate adds over the base (None = new file). Raises SyntaxError."""
    new = _collect(candidate, path)
    old = _collect(base, path)
    found = _new_marks(old, new, path) + _loosened(old, new, path)
    return sorted(found, key=lambda item: (item.line, item.rule))


def _report(findings: list[Finding], unparsable: list[str]) -> Report:
    if findings:
        where = ", ".join(f"{item.path}:{item.line} {item.rule}" for item in findings)
        return Report(FAIL, where, tuple(findings), tuple(unparsable))
    if unparsable:
        reason = "unparsable: " + "; ".join(unparsable)
        return Report(INDETERMINATE, reason, (), tuple(unparsable))
    return Report(PASS)


def check_files(changes: Mapping[str, tuple[Source | None, Source]]) -> Report:
    """``changes``: repo-relative path -> (base source or None, candidate source)."""
    findings: list[Finding] = []
    unparsable: list[str] = []
    for path in sorted(changes):
        base, candidate = changes[path]
        try:
            findings.extend(check_source(path, base, candidate))
        except (SyntaxError, ValueError) as exc:  # ValueError: null bytes in the source
            unparsable.append(f"{path}: {exc}")
    return _report(findings, unparsable)


def check_trees(base_root: Path, candidate_root: Path) -> Report:
    """Every ``.py`` of the candidate tree whose bytes differ from the base (or is new)."""
    changes: dict[str, tuple[Source | None, Source]] = {}
    for path in sorted(candidate_root.rglob("*.py")):
        rel = path.relative_to(candidate_root)
        if any(part.startswith(".") or part in _SKIP_DIRS for part in rel.parts[:-1]):
            continue
        candidate = path.read_bytes()
        base_path = base_root / rel
        base = base_path.read_bytes() if base_path.is_file() else None
        if base != candidate:
            changes[rel.as_posix()] = (base, candidate)
    return check_files(changes)
