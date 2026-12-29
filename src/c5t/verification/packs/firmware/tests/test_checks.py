"""firmware.back_to_back on the real C, compiled with the host compiler."""

import pytest

from c5t.verification.packs.firmware import reference
from c5t.verification.packs.firmware.checks import CHECKS, check_back_to_back
from c5t.verification.packs.firmware.result import CheckResult, Status
from c5t.verification.packs.firmware.tests.conftest import fx_input, mutate, needs_cc


@needs_cc
def test_bundled_filter_passes_fx_rc():
    res = check_back_to_back(fx_input())
    assert res.status is Status.PASS, res.reason
    ev = res.evidence
    assert ev["bit_exact_max_lsb"] == 0
    assert ev["design"]["k_q15_header"] == ev["design"]["k_q15_derived"] == 326
    assert 0 < res.value <= 1.0 and res.unit == "ratio"
    assert {s["name"] for s in ev["signals"]} == {
        "step",
        "impulse",
        "sine",
        "noise",
        "saturation",
    }
    assert round(ev["fx_rc_step_at_tau"]["closed_form_y_over_x"], 3) == 0.632
    assert abs(ev["fx_rc_step_at_tau"]["c_y_over_x"] - 0.632) < 1e-3
    assert all(h.startswith("sha256:") for h in ev["source_hashes"].values())
    assert ev["toolchain"]["version"]


@needs_cc
def test_other_designs_and_start_value_need_a_matching_header(tmp_path):
    # tau = 0.05 s, dt = 10 ms: k = 1 - e^-0.2 = 0.18127, K = round(5939.8) = 5940
    src = mutate(tmp_path, "rc_lpf_coef.h", [("K_Q15 326", "K_Q15 5940")])
    data = fx_input(design={"tau": 0.05, "dt": 0.01}, y0=-12000, source_dir=str(src))
    res = check_back_to_back(data)
    assert res.status is Status.PASS, res.reason


@needs_cc
def test_no_reference_is_indeterminate():
    res = check_back_to_back({"design": {"tau": 1.0, "dt": 0.01}, "signals": ["step"]})
    assert res.status is Status.INDETERMINATE
    assert "no reference" in res.reason


@needs_cc
def test_broken_reference_is_indeterminate_not_fail(monkeypatch):
    real = reference.closed_step
    monkeypatch.setattr(reference, "closed_step", lambda *a, **k: [v * 1.01 for v in real(*a, **k)])
    res = check_back_to_back(fx_input(signals=["step"]))
    assert res.status is Status.INDETERMINATE
    assert "reference broken" in res.reason


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"design": {"tau": 1.0}},
        {"design": {"tau": -1.0, "dt": 0.01}},
        {"design": {"tau": 1.0, "dt": 0.01, "R": 1}},
        fx_input(signals=["ramp"]),
        fx_input(y0=40000),
        fx_input(sanitize="maybe"),
        fx_input(timeout_s=0),
        fx_input(reference={"kind": "no name"}),
        fx_input(source_dir="does-not-exist"),
        fx_input(colour="blue"),
        {"design": {"tau": 1e6, "dt": 1e-3}},
    ],
)
def test_bad_input_fails(data):
    res = check_back_to_back(data)
    assert res.status is Status.FAIL
    assert res.reason.startswith("bad input")


def test_missing_compiler_skipped_when_optional_else_fail():
    data = fx_input(cc="no-such-compiler-c5t", signals=["step"])
    res = check_back_to_back({**data, "optional": True})
    assert res.status is Status.SKIPPED
    assert res.reason.startswith("tool_missing")
    res = check_back_to_back(data)
    assert res.status is Status.FAIL
    assert res.reason.startswith("tool_missing")


@needs_cc
def test_code_that_does_not_compile_fails(tmp_path):
    src = mutate(tmp_path, "rc_lpf_q15.c", [("return out;", "return out")])
    res = check_back_to_back(fx_input(source_dir=str(src)))
    assert res.status is Status.FAIL
    assert res.reason.startswith("does not compile")


@needs_cc
def test_harness_that_hangs_times_out(tmp_path):
    src = mutate(tmp_path, "harness.c", [("int main(int argc", "int main_(int argc")])
    (src / "harness.c").write_text(
        (src / "harness.c").read_text("utf-8")
        + "\nint main(int argc, char **argv)\n{\n    for (;;) {\n        if (argc < 0) {\n"
        "            return main_(argc, argv);\n        }\n    }\n}\n",
        encoding="utf-8",
    )
    res = check_back_to_back(fx_input(source_dir=str(src), timeout_s=1))
    assert res.status is Status.FAIL
    assert "timed out" in res.reason


def test_result_rules():
    with pytest.raises(ValueError):
        CheckResult(1.0, "", Status.PASS, {}, "no reference")
    with pytest.raises(ValueError):
        CheckResult(None, "", Status.SKIPPED, {}, "just because")
    with pytest.raises(ValueError):
        CheckResult(None, "", Status.FAIL, {}, "")
    assert CheckResult(float("nan"), "", Status.FAIL, {}, "x").to_dict()["value"] is None


def test_registry():
    assert set(CHECKS) == {
        "firmware.back_to_back",
        "firmware.renode",
        "firmware.board",
        "firmware.unit_tests",
        "firmware.misra",
        "firmware.readback",
    }
