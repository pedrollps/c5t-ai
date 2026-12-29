"""Test oss provenance, including registry rows exist and have source."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "docs" / "governance" / "OSS-REGISTRY.md"
ROOTS = (ROOT / "src" / "c5t", ROOT / "tests")
OSS_PATTERNS = ("oss_*.py", "oss_*.ts", "oss_*.tsx", "oss_*.js")
THIRD_PARTY = re.compile(r"SPDX-License-Identifier|Copyright\s+\(c\)", re.IGNORECASE)


def _rows() -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells or cells[0].lower() == "arquivo" or set(cells[0]) <= {"-", ":"}:
            continue
        path = cells[0].strip("`")
        if not path.startswith(("src/c5t/verification/loop/", "tests/")):
            raise AssertionError(f"registro OSS com caminho inválido: {path}")
        if path in rows:
            raise AssertionError(f"arquivo OSS duplicado no registro: {path}")
        rows[path] = {
            "source": cells[1] if len(cells) > 1 else "",
            "license": cells[2] if len(cells) > 2 else "",
            "adapted": cells[3] if len(cells) > 3 else "",
        }
    return rows


def _oss_files() -> list[Path]:
    files: list[Path] = []
    for root in ROOTS:
        if not root.exists():
            continue
        for pattern in OSS_PATTERNS:
            files.extend(root.rglob(pattern))
    return sorted(set(files))


def test_registry_rows_exist_and_have_source() -> None:
    for path_text, row in _rows().items():
        assert (ROOT / path_text).is_file(), (
            f"registro aponta para arquivo inexistente: {path_text}"
        )
        assert row["source"], f"{path_text}: fonte vazia"
        assert row["license"], f"{path_text}: licença vazia"
        assert row["adapted"], f"{path_text}: adaptação vazia"


def test_oss_files_are_registered_and_not_copyleft() -> None:
    rows = _rows()
    for path in _oss_files():
        rel = path.relative_to(ROOT).as_posix()
        assert rel in rows, f"código OSS sem registro: {rel}"
        license_text = rows[rel]["license"].lower()
        assert "gpl" not in license_text and "agpl" not in license_text, (
            f"{rel}: GPL/AGPL não pode ser código copiado"
        )
        if "mpl" in license_text or "mozilla" in license_text:
            text = path.read_text(encoding="utf-8", errors="replace")
            assert "Mozilla Public License" in text or "MPL-2.0" in text, (
                f"{rel}: cabeçalho MPL-2.0 não preservado"
            )


def test_third_party_header_requires_oss_prefix() -> None:
    for root in ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if path.name.startswith("oss_") or path.name == "test_oss_provenance.py":
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if THIRD_PARTY.search(line):
                    raise AssertionError(
                        f"cabeçalho de terceiro sem prefixo oss_: {path.relative_to(ROOT)}"
                    )
