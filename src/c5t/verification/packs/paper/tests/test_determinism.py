"""Render limits, cross-process determinism, and the no-eval parse path.

Determinism is a claim about *processes*, not calls: hash randomisation is fixed
per interpreter, so two renders in one process prove nothing about the next run.
Each determinism test therefore runs the same work in two fresh interpreters
with different ``PYTHONHASHSEED`` values and compares the digests. No network.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pymupdf
import pytest

from c5t.core.process import run_tool
from c5t.verification.packs.paper import equations, pdf

PACKS = Path(__file__).resolve().parents[2]
SRC = PACKS / "paper"
POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"


def _pdf(width: float = 595, height: float = 842) -> bytes:
    document = pymupdf.open()
    document.new_page(width=width, height=height).insert_text((72, 72), "P = 1/2 rho A v^3")
    try:
        return document.tobytes()
    finally:
        document.close()


def _run_isolated(code: str, seed: str, *args: str) -> str:
    """Run ``code`` in a fresh interpreter importing this worktree's packages."""
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = seed
    env["PYTHONPATH"] = str(PACKS.parents[2])
    completed = run_tool(
        [sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=300,
    )
    return completed.stdout.strip().splitlines()[-1]


class TestPixelCeiling:
    def test_the_limit_is_documented_and_admits_a0(self) -> None:
        a0_at_2x = round(841 / 25.4 * 72 * 2) * round(1189 / 25.4 * 72 * 2)
        assert a0_at_2x < pdf.MAX_RENDER_PIXELS == 40_000_000

    def test_a_legal_page_over_a_tiny_limit_is_refused(self) -> None:
        with pytest.raises(pdf.PdfError, match="over the 1000-pixel limit"):
            pdf.render_page(_pdf(), 1, max_pixels=1000)

    def test_a_legal_page_at_its_exact_area_renders(self) -> None:
        # 100 x 50 pt at 2x is exactly 200 x 100 pixels.
        render = pdf.render_page(_pdf(100, 50), 1, max_pixels=200 * 100)
        assert render.raw.startswith(b"\x89PNG")

    def test_a_huge_mediabox_is_refused_before_rendering(self) -> None:
        # 14400 pt square is 28800 x 28800 = 829 Mpx at 2x: refused from the
        # rect alone, so the test does not allocate the pixmap it guards against.
        with pytest.raises(pdf.PdfError, match="28800x28800"):
            pdf.render_page(_pdf(14400, 14400), 1)


class TestAcrossProcesses:
    def test_the_same_page_renders_to_the_same_png_under_two_hash_seeds(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "paper.pdf"
        source.write_bytes(_pdf())
        code = (
            "import sys, pathlib; from c5t.verification.packs.paper import pdf; "
            "print(pdf.render_page(pathlib.Path(sys.argv[1]).read_bytes(), 1).sha256)"
        )
        first = _run_isolated(code, "0", str(source))
        second = _run_isolated(code, "1", str(source))
        assert re.fullmatch(r"[0-9a-f]{64}", first)
        assert first == second == pdf.render_page(source.read_bytes(), 1).sha256

    def test_the_same_latex_canonicalises_identically_under_two_hash_seeds(self) -> None:
        code = (
            "import sys; from c5t.verification.packs.paper import equations; "
            "print(equations.canonicalise(sys.argv[1]).srepr)"
        )
        first = _run_isolated(code, "0", POWER_TEX)
        second = _run_isolated(code, "1", POWER_TEX)
        assert first.startswith("Equality(")
        assert first == second == equations.canonicalise(POWER_TEX).srepr


class TestNoEvalPath:
    @pytest.mark.parametrize("name", sorted(path.name for path in SRC.glob("*.py")))
    def test_no_source_file_evaluates_strings(self, name: str) -> None:
        code = (SRC / name).read_text(encoding="utf-8")
        for banned in (r"\bsympify\(", r"\bparse_expr\(", r"(?<![.\w])eval\(", r"\bexec\("):
            assert re.search(banned, code) is None, f"{name} calls {banned}"


class TestToolVersions:
    def test_tool_versions_name_the_renderer_the_parser_and_python(self) -> None:
        versions = equations.tool_versions()
        assert list(versions) == sorted(versions)
        assert {"latex2sympy2", "pypdfium2", "python", "sympy"} <= set(versions)
        assert all(isinstance(v, str) and v for v in versions.values())
        assert versions == equations.tool_versions()

    def test_an_absent_distribution_reads_unavailable(self) -> None:
        assert equations._distribution_version("no-such-dist-c5t") == "unavailable"

    def test_the_receipt_carries_text_digests_and_versions(self) -> None:
        srepr = equations.canonicalise(POWER_TEX).srepr
        payload = equations.receipt_payload(
            equation="pdf:1#eq:x",
            approver="A",
            approved_at="2026-01-01T00:00:00Z",
            pdf_sha256="a" * 64,
            page=1,
            png_sha256="b" * 64,
            latex=POWER_TEX,
            sympy_srepr=srepr,
            symbols_sha256="c" * 64,
        )
        assert payload["latex_sha256"] == equations.sha256_bytes(POWER_TEX.encode("utf-8"))
        assert payload["sympy_srepr_sha256"] == equations.canonical_sha256(srepr)
        assert payload["tool_versions"] == equations.tool_versions()
        assert set(equations.REQUIRED_RECEIPT_KEYS) <= set(payload)
