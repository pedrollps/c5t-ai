"""Tests for reading a file's job line."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.gate.map.purpose import NoPurpose, read


def _file(tmp_path: Path, text: str, name: str = "a.py") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("text", "job"),
    [
        ('"""Reads the meter log."""\n', "Reads the meter log."),
        ('"""\nReads the meter log.\n\nMore.\n"""\nx = 1\n', "Reads the meter log."),
        ("# Starts the server.\nimport os\n", "Starts the server."),
        ('#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n"""Runs it."""\n', "Runs it."),
        ("#!/usr/bin/env python\n# Runs it.\n", "Runs it."),
    ],
)
def test_job_lines(tmp_path: Path, text: str, job: str) -> None:
    assert read(_file(tmp_path, text)) == job


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("import os\n", "no first line"),
        ('x = 1\n"""late string"""\n', "no first line"),
        ('"""TODO"""\n', "too little"),
        ('"""' + "x" * 130 + '"""\n', "over"),
        ("def (:\n", "not valid Python"),
        ("", "empty file"),
    ],
)
def test_files_without_a_usable_line(tmp_path: Path, text: str, why: str) -> None:
    with pytest.raises(NoPurpose, match=why):
        read(_file(tmp_path, text))


def test_empty_init_needs_no_line(tmp_path: Path) -> None:
    assert read(_file(tmp_path, "", "__init__.py")) == ""


def test_rust_job_line(tmp_path):
    good = tmp_path / "a.rs"
    good.write_text("//! Reads ui.toml.\n//!\n//! More.\nuse x;\n", encoding="utf-8")
    assert read(good) == "Reads ui.toml."
    bad = tmp_path / "b.rs"
    bad.write_text("use x;\n//! late\n", encoding="utf-8")
    with pytest.raises(NoPurpose, match="//! line"):
        read(bad)
    vague = tmp_path / "c.rs"
    vague.write_text("//! utils\n", encoding="utf-8")
    with pytest.raises(NoPurpose, match="too little"):
        read(vague)


@pytest.mark.parametrize(
    "text",
    [
        '"""One line."""\n',
        '# a comment\n\n"""Doc."""\nx = 1\n',
        '"""Two" "parts."""\n',
        "'''Single quotes.\n\n    Indented.\n    '''\n",
        '"""Doc."""  # trailing comment\n',
        '"""Not alone.""".strip()\n',
        'f"""an f-string"""\n',
        'b"""bytes"""\n',
        '("""in brackets""")\n',
        '"""Doc."""; x = 1\n',
        "x = 1\n",
    ],
)
def test_quick_read_gives_what_the_full_parse_gives(text: str) -> None:
    """The top-of-file read either agrees with ast.get_docstring or hands over to it."""
    import ast

    from c5t.verification.gate.map.purpose import _quick_docstring

    quick = _quick_docstring(text)
    assert quick is None or quick == ast.get_docstring(ast.parse(text), clean=True)
