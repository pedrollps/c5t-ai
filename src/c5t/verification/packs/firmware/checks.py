"""Checks the judge calls: each takes the JSON input and returns a CheckResult.

``firmware.back_to_back`` compiles the C filter with the host compiler, runs it on
the test signals and judges the output against the Python references:

- coefficient in rc_lpf_coef.h differs from round((1 - e^(-dt/tau)) * 2^15): FAIL;
- any sample differs from the bit-exact Q15 model: FAIL;
- any sample outside the error bound derived from the format: FAIL;
- does not compile, crashes, trips UBSan or times out: FAIL;
- the ideal filter disagrees with its closed form: INDETERMINATE (reference broken);
- everything matches but no reference is named: INDETERMINATE;
- no C compiler: SKIPPED when optional, otherwise FAIL.

A pack can only lower a verdict (rule 17): PASS needs every item above to hold.
"""

from __future__ import annotations

import platform
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from c5t.verification.packs.firmware import bounds, build, hardware, signals
from c5t.verification.packs.firmware.compare import SignalReport, compare, fx_rc_anchor
from c5t.verification.packs.firmware.hashing import value_sha256
from c5t.verification.packs.firmware.request import Request, parse
from c5t.verification.packs.firmware.result import (
    BuildError,
    CheckResult,
    RunError,
    Status,
    ToolMissingError,
)
from c5t.verification.packs.firmware.verdict import input_error, tool_missing

Check = Callable[[Mapping[str, Any], Any], CheckResult]
FORMAT = "Q15 in/out (int16), Q31 state (int32), int64 products, rounding half up"


def _design_evidence(req: Request, header_k: int | None) -> dict[str, Any]:
    d = req.design
    return {
        "tau_s": d.tau,
        "dt_s": d.dt,
        "a": d.a,
        "k": d.k,
        "k_q15_derived": d.k_q15,
        "k_q15_header": header_k,
        "format": FORMAT,
        "y0": req.y0,
    }


def _run_all(req: Request, work: Path, evidence: dict[str, Any]):
    built = build.build(req.src, work, req.cc, req.sanitize)
    evidence["toolchain"] = {
        "cc": built.toolchain.cc,
        "version": built.toolchain.version,
        "flags": list(built.toolchain.flags),
        "python": platform.python_version(),
    }
    evidence["source_hashes"] = built.source_hashes
    header_k = build.read_coefficient(built, req.timeout_s)
    sigs = signals.make(req.signals, req.design)
    outs = [build.run_filter(built, s.x, req.y0, req.timeout_s) for s in sigs]
    return header_k, sigs, outs


def _execute(req: Request, evidence: dict[str, Any]):
    """Build and run; returns (header_k, signals, outputs) or a CheckResult on failure."""
    with build.work_dir() as tmp:
        try:
            return _run_all(req, Path(tmp), evidence)
        except ToolMissingError as exc:
            return tool_missing(exc, req.optional, evidence)
        except BuildError as exc:
            return CheckResult(None, "", Status.FAIL, evidence, f"does not compile: {exc}")
        except RunError as exc:
            return CheckResult(None, "", Status.FAIL, evidence, f"harness failed: {exc}")


def check_back_to_back(data: Mapping[str, Any], ctx: Any = None) -> CheckResult:
    """``firmware.back_to_back``: C filter against the Python references."""
    base = Path(ctx) if isinstance(ctx, str | Path) else None
    try:
        req = parse(data, base)
        signals.make(req.signals, req.design)
    except (KeyError, ValueError, TypeError, FileNotFoundError) as exc:
        return input_error(exc)
    evidence: dict[str, Any] = {"design": _design_evidence(req, None)}
    ran = _execute(req, evidence)
    if isinstance(ran, CheckResult):
        return ran
    header_k, sigs, outs = ran
    reports = _compare_all(req, header_k, sigs, outs, evidence)
    return judge(reports, header_k, req, evidence)


def _compare_all(
    req: Request, header_k: int, sigs: list, outs: list, evidence: dict[str, Any]
) -> list[SignalReport]:
    evidence["design"] = _design_evidence(req, header_k)
    pairs = list(zip(sigs, outs, strict=True))
    reports = [compare(s, o, req.design, req.design.k_q15, req.y0) for s, o in pairs]
    anchors = [a for s, o in pairs if (a := fx_rc_anchor(s, o, req.design))]
    evidence |= {
        "bound": bounds.derivation(req.design.k_q15),
        "signals_sha256": value_sha256({s.name: s.x for s in sigs}),
        "signals": [r.to_dict() for r in reports],
        "fx_rc_step_at_tau": anchors[0] if anchors else None,
    }
    if req.reference:
        evidence["reference"] = req.reference
    return reports


def _failures(reports: list[SignalReport], header_k: int, derived_k: int) -> list[str]:
    out = []
    if header_k != derived_k:
        out.append(f"coefficient in rc_lpf_coef.h is {header_k}, derived {derived_k}")
    out += [
        f"{r.name}: differs from the Q15 model by {r.bit_exact_max_lsb} LSB "
        f"(first at sample {r.first_mismatch})"
        for r in reports
        if not r.bit_exact
    ]
    out += [
        f"{r.name}: error {r.worst_ratio:.3g} x the format bound at sample {r.worst_index}"
        for r in reports
        if not r.within_bound
    ]
    return out


def judge(
    reports: list[SignalReport], header_k: int, req: Request, evidence: dict[str, Any]
) -> CheckResult:
    value = max((r.worst_ratio for r in reports), default=0.0)
    evidence["bit_exact_max_lsb"] = max((r.bit_exact_max_lsb for r in reports), default=0)
    broken_ref = [r.name for r in reports if not r.reference_ok]
    if broken_ref:
        reason = f"ideal filter disagrees with its closed form on {broken_ref}: reference broken"
        return CheckResult(value, "ratio", Status.INDETERMINATE, evidence, reason)
    failures = _failures(reports, header_k, req.design.k_q15)
    if failures:
        return CheckResult(value, "ratio", Status.FAIL, evidence, "; ".join(failures))
    if not req.reference:
        reason = "matches the Q15 model and the bound, but no reference is named"
        return CheckResult(value, "ratio", Status.INDETERMINATE, evidence, reason)
    reason = f"bit-exact with the Q15 model and inside the format bound on {len(reports)} signals"
    return CheckResult(value, "ratio", Status.PASS, evidence, reason)


CHECKS: dict[str, Check] = {
    "firmware.back_to_back": check_back_to_back,
    "firmware.renode": hardware.check_renode,
    "firmware.board": hardware.check_board,
}


def _more_checks() -> None:
    """Checks that live in their own modules, added here so CHECKS has every id."""
    from c5t.verification.packs.firmware.misra import (
        check_misra,  # noqa: PLC0415 (avoids an import cycle)
    )
    from c5t.verification.packs.firmware.readback import check_readback  # noqa: PLC0415
    from c5t.verification.packs.firmware.unit_tests import check_unit_tests  # noqa: PLC0415

    CHECKS.update(
        {
            "firmware.unit_tests": check_unit_tests,
            "firmware.misra": check_misra,
            "firmware.readback": check_readback,
        }
    )


_more_checks()
