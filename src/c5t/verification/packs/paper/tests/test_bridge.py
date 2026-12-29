"""Paper -> phys bridge: export a locked equation as an EquationSpec, check it in phys.

The whole chain runs on a corpus built in ``tmp_path``: add a PDF, write a symbol
table with ident/domain/assumptions, describe and approve the equation, export
the spec, then hand it to ``c5t.verification.packs.phys.check_equation_spec``. No network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import confirming_tty

from c5t.core.process import run_tool
from c5t.verification.packs.common import Status, validate_equation_spec
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main

POWER_TEX = r"\frac{1}{2} \rho A v^{3}"

ROW = '[[symbol]]\nname = "{name}"\nunit = "{unit}"\ndescription = "d"\n{extra}\n'
SPEC_ROWS = {
    "P": 'ident = "P_out"\ndomain = [0, 1e7]\nassumptions = ["real"]\n',
    "Q": 'ident = "Q_out"\ndomain = [0, 1e7]\nassumptions = ["real"]\n',
    "rho": 'ident = "rho_air"\ndomain = [0.5, 2.0]\nassumptions = ["positive"]\n',
    "A": 'ident = "A_disc"\ndomain = [1, 100]\nassumptions = ["positive"]\n',
    "v": 'ident = "v_wind"\ndomain = [0.5, 25.0]\nassumptions = ["real", "nonnegative"]\n',
}
UNITS = {"P": "W", "Q": "W", "rho": "kg/m^3", "A": "m^2", "v": "m/s"}
CONTROLS = {"rtol": 1e-9, "atol": 1e-12, "seed": 7, "n_points": 16, "allow_numeric": False}


def _table(rows: dict[str, str]) -> str:
    return "".join(ROW.format(name=n, unit=UNITS[n], extra=rows.get(n, "")) for n in UNITS)


def _pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "P = 1/2 rho A v^3")
    try:
        return document.tobytes()
    finally:
        document.close()


def _lock(tmp_path: Path, rows: dict[str, str], latex: str = POWER_TEX) -> Path:
    root = tmp_path / "corpus"
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(_pdf())
    base = ["--root", str(root), "--id", "pdf:betz"]
    assert main(["add", *base, "--pdf", str(paper), "--page", "1"]) == EXIT_OK
    (root / "papers" / "pdf_betz" / "symbols.toml").write_text(_table(rows), encoding="utf-8")
    eq = [*base, "--label", "eq:power"]
    assert main(["equation", *eq, "--latex", latex, "--page", "1"]) == EXIT_OK
    stdin = confirming_tty(latex)
    assert main(["approve", *eq, "--approver", "Owner"], stdin=stdin) == EXIT_OK
    return root


def _export(root: Path, out: Path | None = None) -> int:
    args = ["export-spec", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"]
    return main(args + (["--out", str(out)] if out else []))


def _spec_for(tmp_path: Path, latex: str) -> dict:
    tmp_path.mkdir(exist_ok=True)
    root = _lock(tmp_path, SPEC_ROWS, latex=latex)
    out = tmp_path / "spec.json"
    assert _export(root, out) == EXIT_OK
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.fixture
def spec(tmp_path: Path) -> dict:
    root = _lock(tmp_path, SPEC_ROWS)
    out = tmp_path / "spec.json"
    assert _export(root, out) == EXIT_OK
    return json.loads(out.read_text(encoding="utf-8"))


class TestExport:
    def test_the_spec_is_valid_and_renamed(self, spec: dict) -> None:
        assert validate_equation_spec(spec) == []
        assert spec["schema"] == "c5t.equation/2"
        assert spec["target"] is None
        assert spec["expr"] == "A_disc*rho_air*v_wind**3/2"
        assert spec["symbols"]["rho_air"] == {
            "domain": [0.5, 2.0],
            "assumptions": ["positive"],
            "unit": "kg/m^3",
        }
        assert spec["symbols"]["A_disc"]["domain"] == [1.0, 100.0]
        assert spec["source"]["ledger_id"] == "pdf:betz#eq:power"

    def test_stdout_export_matches_the_file(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS)
        assert _export(root, tmp_path / "a.json") == EXIT_OK
        capsys.readouterr()
        assert _export(root) == EXIT_OK
        assert json.loads(capsys.readouterr().out) == json.loads(
            (tmp_path / "a.json").read_text(encoding="utf-8")
        )

    def test_approval_displays_the_spec_fields(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _lock(tmp_path, SPEC_ROWS)
        assert "ident rho_air  domain [0.5, 2.0]" in capsys.readouterr().out

    def test_a_colliding_ident_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rows = SPEC_ROWS | {"A": 'ident = "E"\ndomain = [1, 100]\nassumptions = ["positive"]\n'}
        root = _lock(tmp_path, rows)
        capsys.readouterr()
        assert _export(root) == EXIT_ERROR
        assert "ident 'E' is a reserved name" in capsys.readouterr().err

    def test_a_symbol_without_a_domain_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, {k: v for k, v in SPEC_ROWS.items() if k != "v"})
        capsys.readouterr()
        assert _export(root) == EXIT_ERROR
        assert "'v' has no ident/domain/assumptions" in capsys.readouterr().err

    def test_a_documents_latex_exports_in_the_locked_terms(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """--latex: another copy of the equation, renamed with the locked table (FX-WRITE)."""
        root = _lock(tmp_path, SPEC_ROWS)
        capsys.readouterr()
        assert _export(root) == EXIT_OK
        locked = json.loads(capsys.readouterr().out)
        assert main(["export-spec", "--root", str(root), "--id", "pdf:betz", "--label",
                     "eq:power", "--latex", r"0.5 \rho v^{3} A"]) == EXIT_OK  # fmt: skip
        copy = json.loads(capsys.readouterr().out)
        assert copy["expr"] == locked["expr"] == "A_disc*rho_air*v_wind**3/2"
        assert copy["source"]["ledger_id"] == locked["source"]["ledger_id"]
        assert copy["source"]["latex_sha256"] != locked["source"]["latex_sha256"]

    def test_a_documents_latex_with_an_undeclared_symbol_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS)
        capsys.readouterr()
        assert main(["export-spec", "--root", str(root), "--id", "pdf:betz", "--label",
                     "eq:power", "--latex", r"\rho A w^{3}"]) == EXIT_ERROR  # fmt: skip
        assert "w" in capsys.readouterr().err

    def test_latex_does_not_stand_in_for_a_missing_lock(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS)
        capsys.readouterr()
        assert main(["export-spec", "--root", str(root), "--id", "pdf:betz", "--label",
                     "eq:none", "--latex", POWER_TEX]) == EXIT_ERROR  # fmt: skip
        assert "is not locked" in capsys.readouterr().err

    def test_an_equation_exports_its_resolved_rhs(self, tmp_path: Path) -> None:
        spec = _spec_for(tmp_path, r"P = \frac{1}{2} \rho A v^{3}")
        assert spec["target"] == "P_out"
        assert spec["expr"] == "A_disc*rho_air*v_wind**3/2"
        assert "P_out" in spec["symbols"]
        assert validate_equation_spec(spec) == []

    def test_a_reversed_equation_is_the_same_spec(self, tmp_path: Path) -> None:
        a = _spec_for(tmp_path / "a", r"P = \frac{1}{2} \rho A v^{3}")
        b = _spec_for(tmp_path / "b", r"\frac{1}{2} \rho A v^{3} = P")
        for spec in (a, b):
            del spec["source"]["latex_sha256"]
        assert a == b

    def test_a_function_lhs_is_refused_as_implicit(self, tmp_path: Path, capsys) -> None:
        root = _lock(tmp_path, SPEC_ROWS, latex="P(P) = Q(P)")
        capsys.readouterr()
        assert _export(root) == EXIT_ERROR
        assert "implicit_equation" in capsys.readouterr().err

    def test_the_same_symbol_on_both_sides_is_target_in_expr(self, tmp_path: Path, capsys) -> None:
        root = _lock(tmp_path, SPEC_ROWS, latex="P = P")
        capsys.readouterr()
        assert _export(root) == EXIT_ERROR
        assert "target_in_expr" in capsys.readouterr().err

    def test_rename_is_simultaneous_not_sequential(self, tmp_path: Path) -> None:
        rows = SPEC_ROWS | {
            "P": 'ident = "Q_out"\ndomain = [0, 1e7]\nassumptions = ["real"]\n',
            "Q": 'ident = "P_out"\ndomain = [0, 1e7]\nassumptions = ["real"]\n',
        }
        root = _lock(tmp_path, rows, latex="P = Q")
        out = tmp_path / "spec.json"
        assert _export(root, out) == EXIT_OK
        spec = json.loads(out.read_text(encoding="utf-8"))
        assert (spec["target"], spec["expr"]) == ("Q_out", "P_out")

    def test_an_alias_exports_the_lhs_as_target(self, tmp_path: Path) -> None:
        spec = _spec_for(tmp_path, "P = Q")
        assert (spec["target"], spec["expr"]) == ("P_out", "Q_out")

    def test_a_zero_rhs_is_valid(self, tmp_path: Path) -> None:
        spec = _spec_for(tmp_path, "P = 0")
        assert (spec["target"], spec["expr"]) == ("P_out", "0")
        assert validate_equation_spec(spec) == []

    @pytest.mark.parametrize(
        ("latex", "code"),
        [
            ("P = P + Q", "target_in_expr"),
            (r"P^{2} + Q^{2} = A^{2}", "implicit_equation"),
            ("0 = P + Q", "implicit_equation"),
            (r"\frac{d P}{d Q} = A", "derivative_lhs_unsupported"),
        ],
    )
    def test_unresolvable_relations_are_refused_by_code(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], latex: str, code: str
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS, latex=latex)
        capsys.readouterr()
        assert _export(root) == EXIT_ERROR
        assert code in capsys.readouterr().err

    def test_the_export_is_identical_across_processes(self, tmp_path: Path) -> None:
        root = _lock(tmp_path, SPEC_ROWS, latex=r"P = \frac{1}{2} \rho A v^{3}")
        args = ["export-spec", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"]
        code = (
            "import sys;from c5t.verification.packs.paper.cli import "
            "main;sys.exit(main(sys.argv[1:]))"
        )
        runs = [
            run_tool([sys.executable, "-c", code, *args], capture_output=True, check=True)
            for _ in range(2)
        ]
        assert runs[0].stdout == runs[1].stdout
        assert json.loads(runs[0].stdout)["target"] == "P_out"

    def test_an_unlocked_equation_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS)
        args = ["export-spec", "--root", str(root), "--id", "pdf:betz", "--label", "eq:none"]
        assert main(args) == EXIT_ERROR
        assert "is not locked" in capsys.readouterr().err

    def test_a_tampered_table_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _lock(tmp_path, SPEC_ROWS)
        table = root / "papers" / "pdf_betz" / "symbols.toml"
        table.write_text(table.read_text(encoding="utf-8").replace("2.0]", "3.0]"), "utf-8")
        assert _export(root) == EXIT_ERROR
        assert "does not verify" in capsys.readouterr().err


class TestSymbolTableSpecKeys:
    @pytest.mark.parametrize(
        ("extra", "fragment"),
        [
            ('ident = "rho_air"\n', "must give all of ident, domain, assumptions"),
            ('ident = "rho_air"\ndomain = [2.0, 1.0]\nassumptions = []\n', "lo < hi"),
            ('ident = "rho_air"\ndomain = [0, inf]\nassumptions = []\n', "finite"),
            ('ident = "rho air"\ndomain = [0, 1]\nassumptions = []\n', "ident must match"),
            ('ident = "rho_air"\ndomain = [0, 1]\nassumptions = ["big"]\n', "unknown assumption"),
            ('ident = "A_disc"\ndomain = [0, 1]\nassumptions = []\n', "used twice"),
        ],
    )
    def test_bad_spec_keys_are_refused_at_equation(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: str, fragment: str
    ) -> None:
        root = tmp_path / "corpus"
        paper = tmp_path / "paper.pdf"
        paper.write_bytes(_pdf())
        base = ["--root", str(root), "--id", "pdf:betz"]
        assert main(["add", *base, "--pdf", str(paper), "--page", "1"]) == EXIT_OK
        rows = {"A": SPEC_ROWS["A"], "rho": extra}
        (root / "papers" / "pdf_betz" / "symbols.toml").write_text(_table(rows), encoding="utf-8")
        capsys.readouterr()
        args = ["equation", *base, "--label", "eq:p", "--latex", POWER_TEX, "--page", "1"]
        assert main(args) == EXIT_ERROR
        assert fragment in capsys.readouterr().err


_phys = __import__("c5t.verification.packs.phys")
needs_phys_spec = pytest.mark.skipif(
    not hasattr(_phys, "check_equation_spec"), reason="this phys lacks check_equation_spec"
)


@needs_phys_spec
class TestPhysConsumer:
    def test_exported_symbols_are_assumption_free(self, spec: dict) -> None:
        import sympy

        expr = sympy.sympify(
            spec["expr"], locals={name: sympy.Symbol(name) for name in spec["symbols"]}
        )
        assert all(symbol == sympy.Symbol(symbol.name) for symbol in expr.free_symbols)

    def test_a_matching_code_expression_passes(self, spec: dict) -> None:
        result = _phys.check_equation_spec(spec, "0.5*rho_air*A_disc*v_wind**3", **CONTROLS)
        assert result.check == _phys.SPEC_CHECK_ID
        assert result.status is Status.PASS, result.reason
        assert result.evidence["ledger_id"] == "pdf:betz#eq:power"
        assert result.evidence["roundtrip"]["ok"] is True
        assert result.evidence["equivalence"]["method"].startswith("symbolic:")

    def test_a_tampered_expr_is_a_roundtrip_mismatch(self, spec: dict) -> None:
        spec["expr"] = "A_disc*rho_air*v_wind**2/2"
        result = _phys.check_equation_spec(spec, "0.5*rho_air*A_disc*v_wind**2", **CONTROLS)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "spec_roundtrip_mismatch"
        assert result.evidence["roundtrip"]["ok"] is False
        assert "equivalence" not in result.evidence

    def test_an_unparsable_expr_is_a_roundtrip_mismatch(self, spec: dict) -> None:
        spec["expr"] = "A_disc*undeclared"
        result = _phys.check_equation_spec(spec, "A_disc", **CONTROLS)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "spec_roundtrip_mismatch"
        assert "undeclared" in result.evidence["roundtrip"]["error"]

    def test_a_divergent_code_expression_fails_with_a_counterexample(self, spec: dict) -> None:
        result = _phys.check_equation_spec(spec, "rho_air*A_disc*v_wind**3", **CONTROLS)
        assert result.status is Status.FAIL
        points = result.evidence["equivalence"]["points"]
        assert any(point["agree"] is False for point in points)

    def test_an_equation_spec_passes_and_fails_on_rhs_only(self, tmp_path: Path) -> None:
        spec = _spec_for(tmp_path, r"P = \frac{1}{2} \rho A v^{3}")
        ok = _phys.check_equation_spec(spec, "0.5*rho_air*A_disc*v_wind**3", **CONTROLS)
        assert ok.status is Status.PASS, ok.reason
        assert ok.evidence["target"] == "P_out"
        bad = _phys.check_equation_spec(spec, "rho_air*A_disc*v_wind**3", **CONTROLS)
        assert bad.status is Status.FAIL

    def test_an_undeclared_target_is_indeterminate(self, spec: dict) -> None:
        spec["target"] = "ghost"
        result = _phys.check_equation_spec(spec, "rho_air", **CONTROLS)
        assert result.status is Status.INDETERMINATE
        assert result.reason == "target_undeclared"

    def test_an_invalid_spec_is_indeterminate(self, spec: dict) -> None:
        spec["source"]["spec_srepr_sha256"] = "nothex"
        result = _phys.check_equation_spec(spec, "rho_air", **CONTROLS)
        assert result.status is Status.INDETERMINATE
        assert result.reason.startswith("invalid_spec:")
