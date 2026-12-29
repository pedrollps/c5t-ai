"""Static immutability gate for published migrations.

A migration that reached another machine is a contract: its bytes, its name and
its version number cannot change afterwards. ``c5t.db`` already refuses to
apply a migration whose digest moved, but only once a database exists. This test
reads the repository bytes directly, so drift is caught with no database at all.

Use the same SHA-256 of the file bytes as the database migration runner:
raw file bytes, no decode, no newline normalisation. ``.gitattributes`` pins
``migrations/*.sql`` to ``-text -eol`` precisely so those bytes are stable.

The append-only check requires a local ``main`` branch and a full git object
database; a shallow clone without ``main`` fails closed rather than skipping.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db

MANIFEST_NAME = "MANIFEST.sha256"
NAME_PATTERN = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")
CHECKSUM_PATTERN = re.compile(r"^[0-9a-f]{64}$")

REPO_MIGRATIONS = db.migrations_dir()
REPO_MANIFEST = REPO_MIGRATIONS / MANIFEST_NAME
REPO_ROOT = REPO_MIGRATIONS.parent


def digest(path: Path) -> str:
    """SHA-256 of the raw bytes, exactly as ``c5t.db`` computes it."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_manifest(text: str) -> tuple[dict[str, str], list[str]]:
    """Parse ``<sha256>  <NNN_nome.sql>`` lines into a mapping plus parse errors."""
    entries: dict[str, str] = {}
    errors: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        fields = line.split()
        if len(fields) != 2 or CHECKSUM_PATTERN.fullmatch(fields[0]) is None:
            errors.append(f"linha {number} inválida (esperado '<sha256>  <arquivo>'): {line!r}")
            continue
        checksum, name = fields
        if name in entries:
            errors.append(f"linha {number}: {name} aparece mais de uma vez no manifest")
            continue
        entries[name] = checksum
    return entries, errors


def check_migrations(directory: Path, manifest: Path) -> list[str]:
    """Return every immutability violation; an empty list means the set is intact."""
    if not manifest.is_file():
        return [f"{manifest}: manifest ausente; gere a partir de {directory.name}/*.sql"]

    entries, errors = parse_manifest(manifest.read_text(encoding="utf-8"))
    files = {
        path.name: path
        for path in sorted(directory.iterdir())
        if path.is_file() and path.name.endswith(".sql")
    }

    for name in sorted(entries):
        path = files.get(name)
        if path is None:
            errors.append(
                f"{name}: removida/renomeada (consta no manifest, não consta em {directory.name}/)"
            )
            continue
        actual = digest(path)
        if actual != entries[name]:
            errors.append(f"{name}: editada (sha256 {actual} != manifest {entries[name]})")

    for name in sorted(files):
        if name in entries:
            continue
        errors.append(
            f"{name}: arquivo novo sem linha no manifest; acrescente exatamente: "
            f"{digest(files[name])}  {name}"
        )

    errors.extend(_version_errors(files))
    return errors


def _version_errors(files: dict[str, Path]) -> list[str]:
    errors: list[str] = []
    versions: list[int] = []
    for name in sorted(files):
        if not NAME_PATTERN.match(name):
            errors.append(f"{name}: nome fora do padrão ^\\d{{3}}_[a-z0-9_]+\\.sql$")
            continue
        versions.append(int(name[:3]))

    repeated = sorted({version for version in versions if versions.count(version) > 1})
    if repeated:
        errors.append(f"numeração repetida: {repeated}")
    elif versions != list(range(1, len(versions) + 1)):
        errors.append(
            "numeração não contígua a partir de 001: "
            f"esperado {list(range(1, len(versions) + 1))}, encontrado {versions}"
        )
    return errors


def check_append_only(main_text: str, current_text: str) -> list[str]:
    """Compare the manifest against main; extra lines are allowed, edits are not."""
    main_entries, errors = parse_manifest(main_text)
    current_entries, current_errors = parse_manifest(current_text)
    errors.extend(current_errors)
    for name, expected in sorted(main_entries.items()):
        if current_entries.get(name) != expected:
            errors.append(f"{name}: manifest line changed or removed relative to main")
    return errors


def test_repository_migrations_match_manifest() -> None:
    errors = check_migrations(REPO_MIGRATIONS, REPO_MANIFEST)
    assert errors == [], "migrations publicadas divergiram do manifest:\n" + "\n".join(errors)


def test_manifest_is_append_only_vs_main() -> None:
    """A new commit cannot edit or remove a manifest line already on main."""
    assert (REPO_ROOT / ".git").exists(), "git repository required for the append-only check"
    branch = run_tool(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--verify", "main"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert branch.returncode == 0, f"main branch required: {branch.stderr.strip()}"
    main_manifest = run_tool(
        ["git", "-C", str(REPO_ROOT), "show", "main:migrations/MANIFEST.sha256"],
        capture_output=True,
        text=True,
        check=False,
    )
    if main_manifest.returncode != 0:
        # The first manifest commit is the one that introduces the file. Git
        # spells this absence in two ways depending on whether the path exists
        # in the current worktree. A shallow clone without main fails closed.
        stderr = main_manifest.stderr.lower()
        assert "does not exist" in stderr or "exists on disk, but not in" in stderr, (
            f"could not read main manifest: {main_manifest.stderr.strip()}"
        )
        return
    errors = check_append_only(main_manifest.stdout, REPO_MANIFEST.read_text(encoding="utf-8"))
    assert errors == [], "\n".join(errors)


def test_append_only_detects_changed_or_removed_line() -> None:
    good = f"{'a' * 64}  001_init.sql\n"
    changed = f"{'b' * 64}  001_init.sql\n"
    removed = ""
    assert check_append_only(good, changed)
    assert check_append_only(good, removed)
    assert check_append_only(good, good + f"{'c' * 64}  002_new.sql\n") == []


def test_manifest_matches_db_applied_identity(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(conn)
        rows = dict(conn.execute("SELECT name, sha256 FROM schema_migrations ORDER BY version"))
    finally:
        conn.close()
    entries, errors = parse_manifest(REPO_MANIFEST.read_text(encoding="utf-8"))
    assert errors == [], "\n".join(errors)
    assert rows == entries


def test_name_pattern_matches_db_discovery() -> None:
    discovered = {path.name for path in db._migration_files(None)}  # pyright: ignore[reportPrivateUsage]
    entries, errors = parse_manifest(REPO_MANIFEST.read_text(encoding="utf-8"))
    assert errors == [], "\n".join(errors)
    assert discovered == set(entries)
    assert all(NAME_PATTERN.fullmatch(name) for name in discovered)


# --- violation matrix, each case staged on a copy of the real directory ---------

Mutator = Callable[[Path], None]


def _stage(tmp_path: Path) -> Path:
    target = tmp_path / "migrations"
    shutil.copytree(REPO_MIGRATIONS, target)
    return target


def _rewrite_manifest(directory: Path) -> None:
    """Regenerate the staged manifest from the staged bytes (test scaffolding only)."""
    lines = [f"{digest(path)}  {path.name}" for path in sorted(directory.glob("*.sql"))]
    (directory / MANIFEST_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _flip_one_byte(directory: Path) -> None:
    path = directory / "001_init.sql"
    data = bytearray(path.read_bytes())
    data[0] = ord(" ") if data[0] != ord(" ") else ord(";")
    path.write_bytes(bytes(data))


def _rename(directory: Path) -> None:
    (directory / "003_presence.sql").rename(directory / "003_presence_v2.sql")


def _renumber(directory: Path) -> None:
    (directory / "003_presence.sql").rename(directory / "008_presence.sql")


def _duplicate_number(directory: Path) -> None:
    (directory / "003_presence.sql").rename(directory / "002_presence.sql")
    _rewrite_manifest(directory)


def _gap(directory: Path) -> None:
    (directory / "004_intents.sql").unlink()
    _rewrite_manifest(directory)


def _new_file(directory: Path) -> None:
    (directory / "008_pending_probe.sql").write_bytes(
        b"CREATE TABLE pending_probe (id INTEGER PRIMARY KEY);\n"
    )


def _orphan_line(directory: Path) -> None:
    path = directory / MANIFEST_NAME
    path.write_text(
        path.read_text(encoding="utf-8") + f"{'0' * 64}  099_ghost.sql\n", encoding="utf-8"
    )


VIOLATIONS = [
    pytest.param(_flip_one_byte, ["001_init.sql: editada"], id="edited-one-byte"),
    pytest.param(
        _rename,
        ["003_presence.sql: removida/renomeada", "003_presence_v2.sql: arquivo novo"],
        id="renamed",
    ),
    pytest.param(
        _renumber,
        ["003_presence.sql: removida/renomeada", "008_presence.sql: arquivo novo"],
        id="renumbered",
    ),
    pytest.param(_duplicate_number, ["numeração repetida: [2]"], id="duplicate-number"),
    pytest.param(_gap, ["numeração não contígua a partir de 001"], id="gap"),
    pytest.param(
        _new_file, ["008_pending_probe.sql: arquivo novo sem linha no manifest"], id="new-file"
    ),
    pytest.param(_orphan_line, ["099_ghost.sql: removida/renomeada"], id="orphan-line"),
]


@pytest.mark.parametrize(("mutate", "fragments"), VIOLATIONS)
def test_violation_is_detected(tmp_path: Path, mutate: Mutator, fragments: list[str]) -> None:
    directory = _stage(tmp_path)
    mutate(directory)
    errors = check_migrations(directory, directory / MANIFEST_NAME)
    joined = "\n".join(errors)
    for fragment in fragments:
        assert fragment in joined, f"{fragment!r} ausente em:\n{joined}"


def test_new_file_prints_exact_manifest_line(tmp_path: Path) -> None:
    directory = _stage(tmp_path)
    _new_file(directory)
    expected = f"{digest(directory / '008_pending_probe.sql')}  008_pending_probe.sql"
    errors = check_migrations(directory, directory / MANIFEST_NAME)
    assert any(expected in error for error in errors), "\n".join(errors)


def test_missing_manifest_fails(tmp_path: Path) -> None:
    directory = _stage(tmp_path)
    (directory / MANIFEST_NAME).unlink()
    errors = check_migrations(directory, directory / MANIFEST_NAME)
    assert errors and "manifest ausente" in errors[0]


def test_bad_name_is_rejected(tmp_path: Path) -> None:
    directory = _stage(tmp_path)
    (directory / "003_presence.sql").rename(directory / "003_Presence.sql")
    _rewrite_manifest(directory)
    errors = check_migrations(directory, directory / MANIFEST_NAME)
    assert any("nome fora do padrão" in error for error in errors), "\n".join(errors)
