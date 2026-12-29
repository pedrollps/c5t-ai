"""Compare the C output of one signal with the three Python references.

1. bit-exact: the C output must equal the Python Q15 model (built from the
   coefficient derived from tau and dt) in every sample: 0 LSB.
2. bound: |C - ideal| must stay inside the bound derived from the format
   (see bounds.py) in every sample.
3. closed form: for a step and an impulse the ideal filter itself is checked
   against its closed form; if that fails the reference is broken, not the C.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from c5t.verification.packs.firmware import bounds, reference
from c5t.verification.packs.firmware.q15 import LSB, Design, model_q15, to_float
from c5t.verification.packs.firmware.signals import Signal


@dataclass(frozen=True)
class SignalReport:
    name: str
    samples: int
    bit_exact_max_lsb: int
    first_mismatch: int | None
    worst_ratio: float
    worst_index: int
    worst_error: float
    bound_at_worst: float
    closed_form: str | None
    closed_form_error: float | None
    closed_form_tolerance: float | None

    @property
    def bit_exact(self) -> bool:
        return self.bit_exact_max_lsb == 0

    @property
    def within_bound(self) -> bool:
        return self.worst_ratio <= 1.0

    @property
    def reference_ok(self) -> bool:
        if self.closed_form_error is None or self.closed_form_tolerance is None:
            return True
        return self.closed_form_error <= self.closed_form_tolerance

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["worst_error_lsb"] = self.worst_error / LSB
        out["bound_at_worst_lsb"] = self.bound_at_worst / LSB
        return out


def _closed(signal: Signal, design: Design, y0: float) -> list[float] | None:
    amp = signal.amplitude * LSB
    if signal.closed_form == "step":
        return reference.closed_step(len(signal.x), amp, design, y0)
    if signal.closed_form == "impulse" and y0 == 0.0:
        return reference.closed_impulse(len(signal.x), amp, design)
    return None


def _bit_exact(c_out: Sequence[int], model: Sequence[int]) -> tuple[int, int | None]:
    diffs = [abs(a - b) for a, b in zip(c_out, model, strict=True)]
    first = next((i for i, d in enumerate(diffs) if d), None)
    return max(diffs, default=0), first


def compare(
    signal: Signal, c_out: Sequence[int], design: Design, k_q15: int, y0: int
) -> SignalReport:
    """Judge one signal. ``k_q15`` is the coefficient derived from tau and dt."""
    max_lsb, first = _bit_exact(c_out, model_q15(signal.x, k_q15, y0))
    xf, y0f = to_float(signal.x), y0 * LSB
    ideal = reference.ideal(xf, design, y0f)
    bound = bounds.output_bound(xf, ideal, k_q15, y0f)
    errors = [abs(c * LSB - y) for c, y in zip(c_out, ideal, strict=True)]
    ratios = [e / b for e, b in zip(errors, bound, strict=True)]
    worst = max(range(len(ratios)), key=ratios.__getitem__, default=0)
    closed = _closed(signal, design, y0f)
    cf_err = cf_tol = None
    if closed is not None:
        cf_err = max(abs(a - b) for a, b in zip(ideal, closed, strict=True))
        cf_tol = bounds.double_slack(k_q15) + 4 * bounds.UNIT_ROUNDOFF
    return SignalReport(
        name=signal.name,
        samples=len(signal.x),
        bit_exact_max_lsb=max_lsb,
        first_mismatch=first,
        worst_ratio=ratios[worst] if ratios else 0.0,
        worst_index=worst,
        worst_error=errors[worst] if errors else 0.0,
        bound_at_worst=bound[worst] if bound else 0.0,
        closed_form=signal.closed_form if closed is not None else None,
        closed_form_error=cf_err,
        closed_form_tolerance=cf_tol,
    )


def fx_rc_anchor(signal: Signal, c_out: Sequence[int], design: Design) -> dict[str, float] | None:
    """For the step: y at t = tau as a fraction of the step (FX-RC says 0.632)."""
    i = round(design.tau / design.dt) - 1
    if signal.closed_form != "step" or not 0 <= i < len(c_out):
        return None
    return {
        "index": float(i),
        "c_y_over_x": c_out[i] / signal.amplitude,
        "closed_form_y_over_x": 1.0 - design.a ** (i + 1),
    }
