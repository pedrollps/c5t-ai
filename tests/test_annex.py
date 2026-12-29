"""B7: ``c5t annex`` builds Annex A only from stored receipts, byte-deterministic."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import annex, cli, db, intent, verifier

SHA = "a" * 64
CRITERIA = """[verifiers.sym]
argv = ["python", "sym.py"]
timeout_s = 5

[[criteria]]
id = "a.units"
claim_id = "FX-A"
claim = "tau = RC"
layer = "1"
metric = "value"
unit = "1"
comparator = "<="
target = 1.0
method = "sym"

[[criteria]]
id = "b.lean"
claim_id = "FX-B"
claim = "a1 > 0 and a0 > 0 => Re < 0"
layer = "3"
metric = "value"
unit = "1"
comparator = "<="
target = 1.0
method = "sym"
"""


def _entry(cid: str, verdict: str = verifier.PASS, claim_id: str = "FX-A") -> dict[str, object]:
    return {
        "criterion_id": cid,
        "claim_id": claim_id,
        "claim": "tau = RC",
        "layer": "1",
        "method": "phys.units",
        "tool_version": "pint 0.24",
        "argv": ["python", "units.py"],
        "rc": 0,
        "value": 1.0,
        "unit": "1",
        "status": "",
        "verdict": verdict,
        "reason": "",
        "origin": "",
        "criterion_sha256": SHA,
        "toolchain_sha256": SHA,
        "reproduce": "c5t verify <input_tree>",
    }


def _receipt(*entries: dict[str, object], input_sha256: str = SHA) -> dict[str, object]:
    return verifier.Receipt(SHA, verifier.PASS, tuple(entries), input_sha256).to_event()


@pytest.fixture
def conn(migrated_db: Path, monkeypatch: pytest.MonkeyPatch) -> sqlite3.Connection:
    monkeypatch.setenv("C5T_DB", str(migrated_db))
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _intent(conn: sqlite3.Connection, receipt: dict[str, object] | None) -> str:
    created = intent.new_intent(
        conn, intent.IntentSpec("feature", "annex", ("calc.py",), tests=("pytest",))
    )
    if receipt is not None:
        conn.execute(
            "INSERT INTO change_intent_events(intent_id, ts, action, detail) VALUES (?,?,?,?)",
            (created.intent_id, "2026-12-12T00:00:00Z", "verified", json.dumps(receipt)),
        )
        conn.commit()
    return created.intent_id


def _with_criteria(repo: Path) -> Path:
    (repo / ".c5t").mkdir()
    (repo / ".c5t" / "criteria.toml").write_bytes(CRITERIA.encode())
    for args in (["add", "."], ["commit", "-qm", "criteria"]):
        run_tool(["git", *args], cwd=repo, check=True, capture_output=True)
    return repo


def _annex(intent_id: str, repo: Path, fmt: str, out: Path) -> int:
    argv = ["annex", "--intent", intent_id, "--format", fmt, "--repo", str(repo)]
    return cli.main([*argv, "--out", str(out)])


@pytest.mark.parametrize("fmt", ["csv", "tex"])
def test_two_builds_give_identical_bytes(
    conn: sqlite3.Connection, make_repo: Callable[[str], Path], tmp_path: Path, fmt: str
) -> None:
    repo = _with_criteria(make_repo("annex"))
    intent_id = _intent(conn, _receipt(_entry("a.units"), _entry("a.sym", verifier.SKIPPED)))
    first, second = tmp_path / "1.out", tmp_path / "2.out"
    assert _annex(intent_id, repo, fmt, first) == 0
    assert _annex(intent_id, repo, fmt, second) == 0
    assert first.read_bytes() == second.read_bytes()
    assert b"\r\n" not in first.read_bytes()
    assert b"HYPOTHESIS" in first.read_bytes()


@pytest.mark.parametrize("fmt", ["csv", "tex"])
def test_two_separate_builds_have_the_same_sha256(
    conn: sqlite3.Connection, make_repo: Callable[[str], Path], tmp_path: Path, fmt: str
) -> None:
    """Two processes with different string-hash seeds, so set/dict order cannot leak out."""
    repo = _with_criteria(make_repo("annex"))
    entries = [_entry(f"a.{name}") | {"method": f"m.{name}"} for name in ("c", "a", "b", "d")]
    intent_id = _intent(conn, _receipt(*entries))
    argv = [sys.executable, "-m", "c5t.verification.loop.cli", "annex", "--intent", intent_id]
    digests: set[str] = set()
    for seed in ("1", "2"):
        out = tmp_path / f"{seed}.out"
        env = os.environ | {
            "PYTHONHASHSEED": seed,
            "PYTHONPATH": str(Path(annex.__file__).parents[3]),
        }
        run_tool(
            [*argv, "--format", fmt, "--repo", str(repo), "--out", str(out)],
            env=env,
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
        assert b"HYPOTHESIS" in out.read_bytes()  # FX-B has no receipt row
        digests.add(hashlib.sha256(out.read_bytes()).hexdigest())
    assert len(digests) == 1


def test_csv_rows_and_unproven_claim_is_hypothesis(
    conn: sqlite3.Connection, make_repo: Callable[[str], Path], tmp_path: Path
) -> None:
    repo = _with_criteria(make_repo("annex"))
    receipt = _receipt(_entry("a.units"))
    intent_id = _intent(conn, receipt)
    out = tmp_path / "annex.csv"
    assert _annex(intent_id, repo, "csv", out) == 0
    lines = out.read_bytes().decode("utf-8").split("\n")
    row_hash = annex.build_rows(receipt, verifier.Criteria((), {}, ""))[0].row_sha256
    assert lines[0] == "claim_id,claim,method,result,row_sha256"
    assert lines[1] == f"FX-A,tau = RC,L1 phys.units pint 0.24,PASS,{row_hash}"
    assert lines[2] == "FX-B,a1 > 0 and a0 > 0 => Re < 0,L3 sym,HYPOTHESIS,"
    assert lines[3:] == [""]


def test_one_input_byte_changes_the_row_hash() -> None:
    no_criteria = verifier.Criteria((), {}, "")
    first = annex.build_rows(_receipt(_entry("a.units")), no_criteria)
    second = annex.build_rows(_receipt(_entry("a.units"), input_sha256="b" + SHA[1:]), no_criteria)
    assert first[0].row_sha256 != second[0].row_sha256
    assert first[0].result == second[0].result == verifier.PASS


@pytest.mark.parametrize(
    "verdicts,worst",
    [
        ((verifier.PASS, verifier.SKIPPED, verifier.INDETERMINATE, verifier.FAIL), verifier.FAIL),
        ((verifier.PASS, verifier.SKIPPED, verifier.INDETERMINATE), verifier.INDETERMINATE),
        ((verifier.PASS, verifier.SKIPPED), verifier.SKIPPED),
        ((verifier.PASS, verifier.PASS), verifier.PASS),
    ],
)
def test_worst_verdict_wins(verdicts: tuple[str, ...], worst: str) -> None:
    entries = [_entry(f"c{index}", verdict) for index, verdict in enumerate(verdicts)]
    rows = annex.build_rows(_receipt(*entries), verifier.Criteria((), {}, ""))
    assert [(row.claim_id, row.result) for row in rows] == [("FX-A", worst)]


def test_criterion_without_claim_id_keys_on_criterion_id() -> None:
    rows = annex.build_rows(_receipt(_entry("solo", claim_id="")), verifier.Criteria((), {}, ""))
    assert rows[0].claim_id == "solo"


def test_latex_escapes_special_characters() -> None:
    assert annex.tex_escape("& % $ # _ { } ~ ^ \\") == (
        r"\& \% \$ \# \_ \{ \} \textasciitilde{} \textasciicircum{} \textbackslash{}"
    )
    row = annex.Row("FX_1", "50% & up", "L2 m", verifier.PASS, "f" * 64)
    tex = annex.to_tex([row]).decode("utf-8")
    assert r"FX\_1 & 50\% \& up & L2 m & PASS & \texttt{ffffffffffffffff} \\" in tex
    assert tex.startswith(r"\begin{tabular}") and tex.endswith("\\end{tabular}\n")
    assert r"\usepackage" not in tex


@pytest.mark.parametrize("field", ["verdict", "input_sha256"])
def test_invalid_receipt_fails(
    conn: sqlite3.Connection,
    make_repo: Callable[[str], Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    field: str,
) -> None:
    receipt = _receipt(_entry("a.units"))
    if field == "verdict":  # tampered after hashing: schema-valid, hash mismatch
        cast_results = receipt["results"]
        assert isinstance(cast_results, list)
        cast_results[0]["verdict"] = verifier.FAIL
    else:  # schema violation
        receipt[field] = "not-a-sha"
    out = tmp_path / "annex.csv"
    assert _annex(_intent(conn, receipt), make_repo("annex"), "csv", out) == 2
    assert "invalid receipt" in capsys.readouterr().err
    assert not out.exists()


def test_unknown_intent_fails(
    conn: sqlite3.Connection,
    make_repo: Callable[[str], Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _annex("no-such-intent", make_repo("annex"), "csv", tmp_path / "a.csv") == 2
    assert "intent not found" in capsys.readouterr().err


def test_no_receipt_lists_every_claim_as_hypothesis_on_stdout(
    conn: sqlite3.Connection,
    make_repo: Callable[[str], Path],
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    repo = _with_criteria(make_repo("annex"))
    intent_id = _intent(conn, None)
    conn.execute(  # a non-JSON event is not a receipt and is skipped
        "INSERT INTO change_intent_events(intent_id, ts, action, detail) VALUES (?,?,?,?)",
        (intent_id, "t", "note", "not json"),
    )
    conn.commit()
    assert cli.main(["annex", "--intent", intent_id, "--format", "csv", "--repo", str(repo)]) == 0
    body = capsysbinary.readouterr().out.decode("utf-8").splitlines()[1:]
    assert [line.split(",")[3] for line in body] == [annex.HYPOTHESIS, annex.HYPOTHESIS]


def test_command_is_reachable_via_the_w0_registry() -> None:
    assert "c5t.verification.loop.annex" in cli.COMMAND_MODULES
    args = cli.build_parser().parse_args(["annex", "--intent", "x", "--format", "tex"])
    assert args.func is annex.run
    assert args.base == "HEAD"


def test_output_is_utf8_without_a_bom() -> None:
    """Non-ASCII text (claims, the tex header) is written as plain UTF-8 in both formats."""
    rows = [annex.Row("FX-Ç", "Resíduo dentro de 2 %", "L5b phys.residual", annex.HYPOTHESIS, "")]
    for data in (annex.to_csv(rows), annex.to_tex(rows)):
        assert "Resíduo".encode() in data
        assert not data.startswith(b"\xef\xbb\xbf")
    assert "Afirmação".encode() in annex.to_tex(rows)
