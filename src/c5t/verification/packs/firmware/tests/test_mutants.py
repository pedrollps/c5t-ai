"""Mutants of the C filter that must FAIL: wrong coefficient, overflow, off-by-one,
truncation instead of rounding. Each is the bundled source with one small edit."""

import shutil

import pytest

from c5t.verification.packs.firmware.build import COMPILERS, find_compiler, ubsan_works
from c5t.verification.packs.firmware.checks import check_back_to_back
from c5t.verification.packs.firmware.result import Status
from c5t.verification.packs.firmware.tests.conftest import fx_input, mutate, needs_cc

pytestmark = needs_cc

D_LINE = "int64_t d = ((int64_t)x * Q15_ONE_IN_Q31) - (int64_t)f->s;"
D_INT32 = "int32_t d32 = (int32_t)x * Q15_ONE_IN_Q31 - f->s;\n    int64_t d = d32;"
UPDATE = "f->s = (int32_t)((int64_t)f->s + step);"
LATE = "int16_t late = sat16(floor_div((int64_t)f->s + HALF_Q31_TO_Q15, Q15_ONE_IN_Q31));\n    "
RETURN = "return sat16(floor_div((int64_t)f->s + HALF_Q31_TO_Q15, Q15_ONE_IN_Q31));"


def _run(src, **extra):
    return check_back_to_back(fx_input(source_dir=str(src), **extra))


def test_wrong_coefficient_euler(tmp_path):
    # Euler k = dt/tau = 0.01 gives 328 instead of 326.
    src = mutate(tmp_path, "rc_lpf_coef.h", [("K_Q15 326", "K_Q15 328")])
    res = _run(src)
    assert res.status is Status.FAIL
    assert "coefficient in rc_lpf_coef.h is 328, derived 326" in res.reason
    assert "differs from the Q15 model" in res.reason
    assert "format bound" in res.reason
    assert res.value > 1.0


def test_wrong_coefficient_one_code(tmp_path):
    src = mutate(tmp_path, "rc_lpf_coef.h", [("K_Q15 326", "K_Q15 327")])
    res = _run(src, signals=["impulse"])
    assert res.status is Status.FAIL
    assert "coefficient" in res.reason


def test_overflow_caught_by_the_comparison(tmp_path):
    src = mutate(tmp_path, "rc_lpf_q15.c", [(D_LINE, D_INT32)])
    res = _run(src, sanitize="off")
    assert res.status is Status.FAIL
    bad = {s["name"] for s in res.evidence["signals"] if s["bit_exact_max_lsb"]}
    assert "saturation" in bad
    assert res.value > 1.0


def test_overflow_caught_by_ubsan(tmp_path):
    cc = find_compiler(None)
    if not ubsan_works(cc, tmp_path):
        pytest.skip("this compiler cannot link UBSan")
    src = mutate(tmp_path, "rc_lpf_q15.c", [(D_LINE, D_INT32)])
    res = _run(src, sanitize="on", signals=["saturation"])
    assert res.status is Status.FAIL
    assert res.reason.startswith("harness failed")
    assert "overflow" in res.reason or "runtime error" in res.reason


def test_off_by_one_sample_delay(tmp_path):
    # Return the output from before the update: every sample one step late.
    src = mutate(
        tmp_path,
        "rc_lpf_q15.c",
        [
            (UPDATE, LATE + UPDATE),
            (RETURN, "return late;"),
        ],
    )
    res = _run(src)
    assert res.status is Status.FAIL
    step = next(s for s in res.evidence["signals"] if s["name"] == "step")
    assert step["first_mismatch"] == 0
    assert step["worst_ratio"] > 1.0


def test_off_by_one_shift(tmp_path):
    # Divide the product by 2^16 instead of 2^15: half the coefficient.
    src = mutate(
        tmp_path,
        "rc_lpf_q15.c",
        [("HALF_Q15_PRODUCT, Q15_SCALE)", "HALF_Q15_PRODUCT, Q15_ONE_IN_Q31)")],
    )
    res = _run(src, signals=["step"])
    assert res.status is Status.FAIL
    assert res.value > 1.0


def test_truncation_instead_of_rounding(tmp_path):
    src = mutate(
        tmp_path,
        "rc_lpf_q15.c",
        [(RETURN, "return sat16(floor_div((int64_t)f->s, Q15_ONE_IN_Q31));")],
    )
    res = _run(src)
    assert res.status is Status.FAIL
    assert "differs from the Q15 model" in res.reason


def test_compilers_listed_exist_somewhere():
    assert any(shutil.which(c) for c in COMPILERS)
