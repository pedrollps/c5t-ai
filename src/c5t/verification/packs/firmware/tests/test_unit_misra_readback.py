"""Unity unit tests, the MISRA check and the hardware read-back rule."""

from __future__ import annotations

import shutil

import pytest

from c5t.verification.packs.firmware.checks import CHECKS
from c5t.verification.packs.firmware.hashing import file_sha256
from c5t.verification.packs.firmware.readback import judge_step, run_step
from c5t.verification.packs.firmware.result import Status
from c5t.verification.packs.firmware.tests.conftest import mutate, needs_cc
from c5t.verification.packs.firmware.unit_tests import TESTS

HAS_CPPCHECK = shutil.which("cppcheck") is not None
needs_cppcheck = pytest.mark.skipif(not HAS_CPPCHECK, reason="no cppcheck")
LOCK = {"tests_sha256": file_sha256(TESTS)}
OLD_SHIFT = (
    "    int64_t step = floor_div(p + HALF_Q15_PRODUCT, Q15_SCALE);",
    "    int64_t step = (p + HALF_Q15_PRODUCT) >> 15;",
)


def unit(data):
    return CHECKS["firmware.unit_tests"](data, None)


def misra(data):
    return CHECKS["firmware.misra"](data, None)


@needs_cc
def test_unit_tests_pass_when_locked():
    res = unit(LOCK)
    assert res.status is Status.PASS and res.evidence["total"] == 8
    assert all(r["result"] == "PASS" for r in res.evidence["results"])


@needs_cc
def test_unit_tests_unlocked_or_changed():
    assert unit({}).status is Status.INDETERMINATE
    res = unit({"tests_sha256": "sha256:" + "0" * 64})
    assert res.status is Status.FAIL and "changed since the owner locked" in res.reason


@needs_cc
def test_unit_tests_catch_a_truncating_filter(tmp_path):
    src = mutate(
        tmp_path,
        "rc_lpf_q15.c",
        [
            (
                "floor_div((int64_t)f->s + HALF_Q31_TO_Q15, Q15_ONE_IN_Q31)",
                "floor_div((int64_t)f->s, Q15_ONE_IN_Q31)",
            )
        ],
    )
    res = unit(LOCK | {"source_dir": str(src)})
    assert res.status is Status.FAIL and "test_dc_gain_is_exactly_one" in res.reason


@needs_cc
def test_unit_tests_that_do_not_build_or_crash(tmp_path):
    broken = tmp_path / "broken.c"
    broken.write_text("int main(void) { return x; }\n")
    res = unit({"tests": str(broken)})
    assert res.status is Status.FAIL and "do not compile" in res.reason
    crash = tmp_path / "crash.c"
    crash.write_text(
        '#include <stdlib.h>\n#include "unity.h"\nvoid setUp(void) {}\n'
        "void tearDown(void) {}\nint main(void) { abort(); }\n"
    )
    res = unit({"tests": str(crash)})
    assert res.status is Status.FAIL and "crashed" in res.reason


def test_unit_tests_without_a_compiler():
    res = unit({"cc": "no-such-compiler", "optional": True})
    assert res.status is Status.SKIPPED
    assert unit({"cc": "no-such-compiler"}).status is Status.FAIL


@needs_cppcheck
def test_filter_is_misra_clean():
    res = misra({})
    assert res.status is Status.PASS and res.evidence["findings"] == []


@needs_cppcheck
def test_signed_shift_is_flagged(tmp_path):
    src = mutate(tmp_path, "rc_lpf_q15.c", [OLD_SHIFT])
    res = misra({"source_dir": str(src)})
    assert res.status is Status.FAIL and "misra-c2012-10.1" in res.reason


@needs_cppcheck
def test_deviations_need_a_reason_and_a_lock():
    found = misra({"files": ["harness.c"]})
    assert found.status is Status.FAIL
    rules = sorted({f["id"] for f in found.evidence["findings"]})
    devs = [
        {"rule": r, "file": "harness.c", "reason": "host test harness, not target code"}
        for r in rules
    ]
    res = misra({"files": ["harness.c"], "deviations": devs})
    assert res.status is Status.INDETERMINATE
    res = misra({"files": ["harness.c"], "deviations": devs, "deviations_locked": True})
    assert res.status is Status.PASS
    assert misra({"deviations": [{"rule": "x"}]}).status is Status.FAIL


def test_misra_without_cppcheck(monkeypatch):
    monkeypatch.setenv("C5T_CPPCHECK", "no-such-cppcheck")
    assert misra({"optional": True}).status is Status.SKIPPED
    assert misra({}).status is Status.FAIL


def test_read_back_rules():
    assert judge_step("set", {"a": 1}, None).status is Status.INDETERMINATE
    assert judge_step("set", {"a": 1}, {"a": 1}).status is Status.PASS
    res = judge_step("set", {"a": 1, "b": 2}, {"a": 1, "b": 3})
    assert res.status is Status.FAIL and "b" in res.reason
    res = judge_step("set", {"a": 1, "b": 2}, {"a": 1})
    assert res.status is Status.INDETERMINATE and "b" in res.reason


def test_run_step():
    def boom():
        raise OSError("no device")

    assert run_step("flash", boom, None).status is Status.FAIL
    assert run_step("flash", lambda: {"crc": 7}, boom).status is Status.INDETERMINATE
    assert run_step("flash", lambda: {"crc": 7}, None).status is Status.INDETERMINATE
    assert run_step("flash", lambda: {"crc": 7}, lambda: {"crc": 7}).status is Status.PASS


def test_readback_check_and_board():
    res = CHECKS["firmware.readback"](
        {"step": "can", "wrote": {"bitrate": 500000}, "read_back": {"bitrate": 500000}}, None
    )
    assert res.status is Status.PASS
    assert CHECKS["firmware.readback"]({"step": "can"}, None).status is Status.FAIL
    board = CHECKS["firmware.board"]({}, None)
    assert board.evidence["flashed"] is False and "readback" in board.evidence["postcondition"]
