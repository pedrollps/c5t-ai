"""Approval is a terminal human action, and verification exit codes are distinct.

``approve`` must read its confirmation from a TTY and the answer must be the
first 8 hex characters of the canonical form's sha256. Every refusal here must
leave the corpus untouched: no receipt file and no ``[[equation]]`` block.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import FakeTTY, confirming_tty, resign

from c5t.verification.packs.paper import cli, equations, receipts
from c5t.verification.packs.paper.cli import (
    EXIT_ERROR,
    EXIT_FAIL,
    EXIT_INDETERMINATE,
    EXIT_OK,
    main,
)
from c5t.verification.packs.paper.sources import SourceStore

POWER_TEX = r"P = \frac{1}{2} \rho A v^{3}"
SYMBOLS_TOML = (
    '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "mechanical power"\n\n'
    '[[symbol]]\nname = "rho"\nunit = "kg/m^3"\ndescription = "air density"\n\n'
    '[[symbol]]\nname = "A"\nunit = "m^2"\ndescription = "disc area"\n\n'
    '[[symbol]]\nname = "v"\nunit = "m/s"\ndescription = "wind speed"\n'
)


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "P = 1/2 rho A v^3")
    source = tmp_path / "paper.pdf"
    source.write_bytes(document.tobytes())
    document.close()
    root = tmp_path / "corpus"
    assert (
        main(["add", "--root", str(root), "--id", "pdf:betz", "--pdf", str(source), "--page", "1"])
        == EXIT_OK
    )
    (root / "papers" / "pdf_betz" / "symbols.toml").write_text(SYMBOLS_TOML, encoding="utf-8")
    argv = ["equation", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"]
    assert main([*argv, "--latex", POWER_TEX, "--page", "1"]) == EXIT_OK
    return root


def _approve(root: Path, stdin: object) -> int:
    argv = ["approve", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"]
    return main([*argv, "--approver", "Owner"], stdin=stdin)


def _receipt(root: Path) -> Path:
    return root / "papers" / "pdf_betz" / "receipts" / "eq_power.approval.json"


def _untouched(root: Path) -> bool:
    ledger = (root / "sources.toml").read_text(encoding="utf-8")
    return not _receipt(root).exists() and "[[equation]]" not in ledger


def _verify(root: Path) -> int:
    return main(["verify-receipt", "--root", str(root), "--id", "pdf:betz", "--label", "eq:power"])


def _write_and_reseal(root: Path, payload: dict[str, object]) -> None:
    """Write the receipt and update the ledger digest, so receipt-bytes is not the reason."""
    path = _receipt(root)
    path.write_text(json.dumps(payload), encoding="utf-8")
    new_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    ledger = root / "sources.toml"
    text = ledger.read_text(encoding="utf-8")
    old_digest = SourceStore(root).read_equations()[0].receipt_sha256
    assert old_digest in text
    ledger.write_text(text.replace(old_digest, new_digest), encoding="utf-8")
    SourceStore(root)._write_manifest()


DIGEST = equations.canonical_sha256(equations.canonicalise(POWER_TEX).srepr)


class TestTerminalConfirmation:
    def test_the_right_prefix_on_a_tty_approves(self, corpus: Path, capsys) -> None:
        tty = confirming_tty(POWER_TEX)
        capsys.readouterr()
        assert _approve(corpus, tty) == EXIT_OK
        assert tty.reads == 1
        assert f"canonical sha256: {DIGEST}" in capsys.readouterr().out
        payload = json.loads(_receipt(corpus).read_text(encoding="utf-8"))
        assert payload["sympy_srepr_sha256"] == DIGEST
        assert _verify(corpus) == EXIT_OK

    def test_an_uppercase_prefix_with_whitespace_is_the_same_answer(self, corpus: Path) -> None:
        assert _approve(corpus, FakeTTY(f"  {DIGEST[:8].upper()} ")) == EXIT_OK

    def test_an_agent_marker_refuses_even_a_tty_with_the_right_answer(
        self, corpus: Path, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setenv("CLAUDECODE", "1")
        tty = confirming_tty(POWER_TEX)
        assert _approve(corpus, tty) == EXIT_ERROR
        assert tty.reads == 0
        assert "agent marker CLAUDECODE" in capsys.readouterr().err
        assert _untouched(corpus)

    def test_a_non_tty_is_refused_before_reading(self, corpus: Path) -> None:
        agent = FakeTTY(DIGEST[:8], tty=False)
        assert _approve(corpus, agent) == EXIT_ERROR
        assert agent.reads == 0
        assert _untouched(corpus)

    @pytest.mark.parametrize("answer", ["", "00000000", DIGEST[:7], DIGEST[:9], DIGEST])
    def test_a_wrong_or_empty_answer_writes_nothing(self, corpus: Path, answer: str) -> None:
        assert _approve(corpus, FakeTTY(answer)) == EXIT_ERROR
        assert _untouched(corpus)

    def test_a_stream_without_isatty_is_not_a_terminal(self, corpus: Path) -> None:
        assert _approve(corpus, object()) == EXIT_ERROR
        assert _untouched(corpus)

    def test_a_closed_stream_is_refused(self, corpus: Path) -> None:
        class Closed(FakeTTY):
            def readline(self) -> str:
                raise ValueError("I/O operation on closed file")

        assert _approve(corpus, Closed("")) == EXIT_ERROR
        assert _untouched(corpus)

    def test_production_reads_sys_stdin(self, corpus: Path) -> None:
        # Under pytest sys.stdin is not a terminal: the default path must refuse.
        assert _approve(corpus, None) == EXIT_ERROR
        assert _untouched(corpus)


class TestReceiptBindsTheConfirmedHash:
    @pytest.fixture
    def approved(self, corpus: Path) -> Path:
        assert _approve(corpus, confirming_tty(POWER_TEX)) == EXIT_OK
        return corpus

    def _rewrite_receipt(self, root: Path, key: str, value: object) -> None:
        path = _receipt(root)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[key] = value
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _rewrite_receipt_and_reseal(self, root: Path, mutate) -> None:
        """Change, re-sign and re-seal the receipt, so neither bytes nor mac is the reason."""
        payload = json.loads(_receipt(root).read_text(encoding="utf-8"))
        mutate(payload)
        _write_and_reseal(root, resign(payload))

    @pytest.mark.parametrize("key", ["sympy_srepr_sha256", "latex_sha256"])
    def test_a_changed_text_digest_fails_verification(self, approved: Path, key: str) -> None:
        self._rewrite_receipt(approved, key, "0" * 64)
        assert _verify(approved) == EXIT_FAIL

    @pytest.mark.parametrize(
        "tools",
        [
            "1.0",
            {"pymupdf": 2},
            {"pymupdf": ""},
            {"pymupdf": "x", "python": "3"},
        ],
    )
    def test_malformed_tool_versions_fail_verification(self, approved: Path, tools) -> None:
        self._rewrite_receipt(approved, "tool_versions", tools)
        assert _verify(approved) == EXIT_FAIL

    def test_tool_drift_with_intact_hashes_passes_with_evidence(
        self, approved: Path, capsys
    ) -> None:
        def mutate(payload: dict[str, object]) -> None:
            payload["tool_versions"] = {**payload["tool_versions"], "sympy": "0.0.0-drift"}

        self._rewrite_receipt_and_reseal(approved, mutate)
        capsys.readouterr()
        assert _verify(approved) == EXIT_OK
        assert "tool_versions_mismatch" in capsys.readouterr().out

    def test_tool_drift_with_a_changed_hash_is_indeterminate(self, approved: Path) -> None:
        def mutate(payload: dict[str, object]) -> None:
            payload["tool_versions"] = {**payload["tool_versions"], "sympy": "0.0.0-drift"}
            payload["sympy_srepr_sha256"] = "0" * 64

        self._rewrite_receipt_and_reseal(approved, mutate)
        assert _verify(approved) == EXIT_INDETERMINATE

    @pytest.mark.parametrize("key", ["latex_sha256", "sympy_srepr_sha256", "tool_versions"])
    def test_a_receipt_missing_a_new_key_fails(self, approved: Path, key: str) -> None:
        path = _receipt(approved)
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload[key]
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert _verify(approved) == EXIT_FAIL


class TestSignedReceipts:
    """S1: a receipt counts as an approval only if the human-only key signed it."""

    @pytest.fixture
    def approved(self, corpus: Path) -> Path:
        assert _approve(corpus, confirming_tty(POWER_TEX)) == EXIT_OK
        return corpus

    def test_approve_signs_and_the_signed_receipt_verifies(self, approved: Path, capsys) -> None:
        mac = json.loads(_receipt(approved).read_text(encoding="utf-8"))["mac"]
        assert isinstance(mac, str) and len(mac) == 64
        capsys.readouterr()
        assert _verify(approved) == EXIT_OK
        assert "PASS receipt-signature" in capsys.readouterr().out

    @pytest.mark.parametrize("field", ["mac", "approver"])
    def test_one_changed_byte_is_refused(self, approved: Path, field: str, capsys) -> None:
        payload = json.loads(_receipt(approved).read_text(encoding="utf-8"))
        value = str(payload[field])
        payload[field] = value[:-1] + ("0" if value[-1] != "0" else "1")
        _write_and_reseal(approved, payload)
        capsys.readouterr()
        assert _verify(approved) == EXIT_FAIL
        assert "FAIL receipt-signature" in capsys.readouterr().out

    def test_a_receipt_signed_with_another_key_is_refused(
        self, approved: Path, attest_key: Path, capsys
    ) -> None:
        attest_key.write_bytes(os.urandom(32))
        capsys.readouterr()
        assert _verify(approved) == EXIT_FAIL
        assert "mac does not verify" in capsys.readouterr().out

    def test_an_unsigned_receipt_is_refused(self, approved: Path, capsys) -> None:
        payload = json.loads(_receipt(approved).read_text(encoding="utf-8"))
        del payload["mac"]
        _write_and_reseal(approved, payload)
        capsys.readouterr()
        assert _verify(approved) == EXIT_FAIL
        assert "unsigned" in capsys.readouterr().out

    @pytest.mark.parametrize("key_bytes", [None, b"short"])
    def test_approve_without_a_usable_key_refuses_and_writes_nothing(
        self, corpus: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key_bytes, capsys
    ) -> None:
        key = tmp_path / "other.key"
        if key_bytes is not None:
            key.write_bytes(key_bytes)
        monkeypatch.setenv(receipts.ATTEST_KEY_ENV, str(key))
        tty = confirming_tty(POWER_TEX)
        assert _approve(corpus, tty) == EXIT_ERROR
        assert tty.reads == 0
        assert "cannot sign the receipt" in capsys.readouterr().err
        assert _untouched(corpus)

    def test_the_missing_key_message_names_the_human_flow(
        self, corpus: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setenv(receipts.ATTEST_KEY_ENV, str(tmp_path / "absent.key"))
        assert _approve(corpus, confirming_tty(POWER_TEX)) == EXIT_ERROR
        assert "c5t attest" in capsys.readouterr().err

    def test_verify_without_a_key_is_indeterminate(
        self, approved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setenv(receipts.ATTEST_KEY_ENV, str(tmp_path / "absent.key"))
        capsys.readouterr()
        assert _verify(approved) == EXIT_INDETERMINATE
        assert "INDETERMINATE receipt-signature" in capsys.readouterr().out

    def test_the_key_path_follows_core(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(receipts.ATTEST_KEY_ENV)
        monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path / "data"))
        expected = (tmp_path / "data" / "private" / "attest.key").resolve()
        assert receipts.attest_key_path() == expected
        monkeypatch.delenv("C5T_DATA_DIR")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        expected = (tmp_path / "local" / "c5t" / "private" / "attest.key").resolve()
        assert receipts.attest_key_path() == expected
        monkeypatch.delenv("LOCALAPPDATA")
        monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
        expected = tmp_path / "home" / ".local" / "share" / "c5t" / "private" / "attest.key"
        assert receipts.attest_key_path() == expected.resolve()


class TestExitCodes:
    def test_the_codes_are_distinct_and_only_pass_is_zero(self) -> None:
        codes = {EXIT_OK, EXIT_FAIL, EXIT_ERROR, EXIT_INDETERMINATE}
        assert len(codes) == 4
        assert EXIT_OK == 0 and 0 not in {EXIT_FAIL, EXIT_ERROR, EXIT_INDETERMINATE}

    def test_fail_outranks_indeterminate_outranks_pass(self) -> None:
        from c5t.verification.packs.paper.verify import FAIL, INDETERMINATE, PASS, Verdict

        ok, fail, unknown = Verdict("a", PASS), Verdict("b", FAIL), Verdict("c", INDETERMINATE)
        assert cli._exit_for([ok]) == EXIT_OK
        assert cli._exit_for([ok, unknown]) == EXIT_INDETERMINATE
        assert cli._exit_for([unknown, fail, ok]) == EXIT_FAIL
        assert cli._exit_for([]) == EXIT_INDETERMINATE

    def test_a_tampered_ledger_outside_git_is_fail_not_indeterminate(
        self, corpus: Path, tmp_path: Path
    ) -> None:
        ledger = corpus / "sources.toml"
        ledger.write_bytes(ledger.read_bytes() + b"# x\n")
        argv = ["verify-ledger", "--root", str(corpus), "--repo", str(tmp_path / "nowhere")]
        assert main(argv) == EXIT_FAIL

    def test_an_intact_ledger_outside_git_is_indeterminate(
        self, corpus: Path, tmp_path: Path
    ) -> None:
        SourceStore(corpus)._verify_manifest()
        argv = ["verify-ledger", "--root", str(corpus), "--repo", str(tmp_path / "nowhere")]
        assert main(argv) == EXIT_INDETERMINATE
