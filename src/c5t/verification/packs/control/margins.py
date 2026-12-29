"""Gain and phase margins of a SISO loop, judged by python-control.

The question is narrow: *how much extra gain, or how much extra phase lag, can
the loop take before the closed loop becomes marginal?* A margin only answers
that question when the closed loop is stable to begin with, so every check
first finds the poles of the unity negative feedback loop ``feedback(L, 1)``:

* continuous (``dt == 0``): every pole strictly in the open left half-plane;
* discrete (``dt > 0``): every pole strictly inside the unit circle.

An unstable closed loop is ``FAIL`` with the poles in evidence, before any
margin is reported -- a "good" classical margin on an unstable loop is the
mistake this check exists to catch. A pole within the caller's ``stability_tol``
of the axis/circle makes stability undecidable: ``INDETERMINATE``. No default
tolerance is right for every scaling, so ``stability_tol`` is required.

Only then is python-control's ``margin`` read. Units are explicit: the gain
margin is compared in dB (the linear ratio is also in evidence), the phase
margin in degrees; the requirement always comes from the caller. When a loop
has several crossings, python-control reports the worst one: the gain margin
closest to 0 dB (``np.abs(np.log(GM))`` minimum) and the phase margin smallest
in magnitude (``np.abs(PM)`` minimum), ``control/margins.py:412-417`` in
python-control 0.10.2.

Discrete loops have two phase crossovers python-control can miss: the ends of
the circle, ``z = 1`` (``w = 0``) and ``z = -1`` (``w = pi/dt``). ``L`` is
evaluated there exactly; where it is real (``|Im L| <= imag_tol``, declared by
the caller) and negative, ``1/|L|`` is a gain margin too, and the smallest of
these and python-control's is the one judged. ``0.45/(z + 0.5)`` is the case:
python-control reports an infinite margin, ``L(-1) = -0.9`` gives 0.915 dB.

Infinite margins are answers, not defects. No phase crossover with a stable
closed loop is an infinite gain margin: ``PASS`` with ``value=None``. No gain
crossover in python-control's analytic ``stability_margins`` means ``|L| - 1``
has no sign change on the axis/circle, so ``|L|`` at one finite non-pole point
decides the side: below 1 is an infinite phase margin (``PASS``, ``value=None``),
above 1 leaves it undefined and within ``_SMALL_GAIN_ABS_TOL`` of 1 undecidable
(both ``INDETERMINATE``). No frequency grid decides anything.

Transport delay (``exp(-s T)``) is not supported: ``L`` must be a rational
transfer function. Coefficients are in descending powers of ``s`` (or ``z``
when ``dt > 0``), the SciPy/python-control convention, in the system's own
units; nothing is converted here.
"""

from __future__ import annotations

import cmath
import math
import warnings
from collections.abc import Callable

import control
import numpy as np

from c5t.verification.packs.common import OracleResult, Status

from ._inputs import as_coefficients, as_number, safe_repr

__all__ = [
    "GAIN_MARGIN_CHECK_ID",
    "PHASE_MARGIN_CHECK_ID",
    "check_gain_margin",
    "check_phase_margin",
]

#: Dotted check ids this module reports under.
GAIN_MARGIN_CHECK_ID = "control.gain_margin"
PHASE_MARGIN_CHECK_ID = "control.phase_margin"

#: A margin within this absolute distance of the requirement counts as meeting
#: it: the verdict must not flip on the last bit of a float.
_MARGIN_ABS_TOL = 1e-9

#: ``|L|`` within this distance of 1 is neither below nor above unity gain.
_SMALL_GAIN_ABS_TOL = 1e-9

#: Imaginary residue tolerated when python-control hands back a complex scalar.
_COMPLEX_ABS_TOL = 1e-12


def _degree(coefficients: list[float]) -> int:
    """Degree of a coefficient list: the position of the last non-zero entry."""
    for index, value in enumerate(coefficients):
        if value != 0.0:
            return len(coefficients) - 1 - index
    return 0


def _plain(value: object) -> float | None:
    """One python-control scalar as a plain float; ``None`` when unusable.

    ``inf`` survives here on purpose: an infinite margin is a real answer, and
    each caller decides what it means. ``nan`` does not: it is never a margin.
    """
    if value is None:
        return None
    if isinstance(value, complex):
        if abs(value.imag) > _COMPLEX_ABS_TOL * max(1.0, abs(value.real)):
            return None
        value = value.real
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def _json_scalar(value: float | None) -> float | str | None:
    """Render a number for evidence: finite floats stay, infinities become text.

    The ``OracleResult`` contract refuses ``NaN``/``Infinity`` in evidence, and
    rightly so -- but an infinite margin is an answer, not a defect, so it is
    spelled as ``"inf"``/``"-inf"`` instead of being dropped. ``NaN`` is no
    answer at all and becomes ``None``.
    """
    if value is None or math.isfinite(value):
        return value
    if math.isnan(value):
        return None
    return "inf" if value > 0 else "-inf"


def _guarded[T](compute: Callable[[], T]) -> tuple[T | None, dict | None]:
    """Run one numerical step; return ``(value, error)``.

    The call sits under ``warnings.catch_warnings``: in this repo a warning is
    an error, and a number python-control only manages to approximate is not
    one we may report as a verdict.
    """
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            value = compute()
    except Exception as exc:  # a bad model is a verdict, never a traceback
        return None, {"error": type(exc).__name__, "message": str(exc)}

    if caught:
        return None, {
            "warnings": [
                {"category": warning.category.__name__, "message": str(warning.message)}
                for warning in caught
            ]
        }
    return value, None


def _margins(num: list[float], den: list[float], dt: float) -> dict[str, float | None]:
    """python-control's ``margin`` on ``L``, as plain floats."""
    gain, phase, wcg, wcp = control.margin(control.tf(num, den, dt))
    return {
        "gain_linear": _plain(gain),
        "phase_deg": _plain(phase),
        "gain_crossover_frequency": _plain(wcg),
        "phase_crossover_frequency": _plain(wcp),
    }


def _closed_loop_poles(num: list[float], den: list[float], dt: float) -> list[complex]:
    """Poles of ``feedback(L, 1)``, sorted so the evidence is reproducible."""
    poles = control.feedback(control.tf(num, den, dt), 1).poles()
    return sorted((complex(pole) for pole in poles), key=lambda p: (p.real, p.imag))


def _endpoint_gain_margins(
    num: list[float], den: list[float], dt: float, imag_tol: float
) -> list[dict[str, float]]:
    """Gain margins at the discrete phase crossovers ``z = 1`` and ``z = -1``.

    ``L(z)`` is real and negative there exactly when the phase is -180 deg, a
    crossing python-control's search can miss at the ends of the circle. Poles
    of ``L`` on the circle are skipped: the closed-loop gate judges those.
    """
    found: list[dict[str, float]] = []
    for point, frequency in ((1.0, 0.0), (-1.0, math.pi / dt)):
        denominator = complex(np.polyval(den, point))
        if denominator == 0:
            continue
        value = complex(np.polyval(num, point)) / denominator
        if abs(value.imag) <= imag_tol and value.real < 0:
            found.append(
                {
                    "z": point,
                    "frequency": frequency,
                    "loop_gain": value.real,
                    "gain_linear": -1.0 / value.real,
                }
            )
    return found


def _probe_gain(num: list[float], den: list[float], dt: float) -> tuple[list[float], float]:
    """``|L|`` at one finite point that is not a pole: ``(point, |L(point)|)``.

    Candidates are ``s = j k`` (continuous) or ``z = exp(j k)`` (discrete) for
    ``k = 0, 1, ...``: distinct points, so among ``deg(den) + 1`` of them at
    least one is not a root of ``den``.
    """
    for k in range(len(den)):
        point = cmath.exp(1j * k) if dt > 0 else complex(0.0, k)
        denominator = complex(np.polyval(den, point))
        if denominator != 0:
            return [point.real, point.imag], abs(complex(np.polyval(num, point)) / denominator)
    raise ValueError("no non-pole probe point")  # unreachable for a non-zero den


def _numerator_coefficients(numerator, evidence, errors):
    num, num_error = as_coefficients(numerator, "numerator")
    if num is None:
        evidence["numerator_repr"] = safe_repr(numerator)
        if num_error is not None:
            errors.append(num_error)
    else:
        evidence["numerator"] = num
        evidence["numerator_length"] = len(num)
    return num


def _validated(
    numerator: object, denominator: object
) -> tuple[list[float] | None, list[float] | None, dict[str, object], str | None]:
    """Validate the pair; return ``(num, den, evidence, error_reason)``."""
    evidence: dict[str, object] = {}
    errors: list[dict[str, object]] = []

    num = _numerator_coefficients(numerator, evidence, errors)

    den, den_error = as_coefficients(denominator, "denominator")
    if den is None:
        evidence["denominator_repr"] = safe_repr(denominator)
        if den_error is not None:
            errors.append(den_error)
    else:
        evidence["denominator"] = den
        evidence["denominator_length"] = len(den)

    if num is None or den is None:
        evidence["errors"] = errors
        fields = ", ".join(sorted({str(err["field"]) for err in errors}))
        return None, None, evidence, f"invalid {fields} coefficients"

    if not any(value != 0.0 for value in den):
        evidence["errors"] = [{"error": "zero denominator"}]
        return None, None, evidence, "denominator is the zero polynomial"

    evidence["numerator_degree"] = _degree(num)
    evidence["denominator_degree"] = _degree(den)
    if evidence["numerator_degree"] > evidence["denominator_degree"]:
        return (
            None,
            None,
            evidence,
            "improper transfer function: the numerator degree exceeds the denominator degree",
        )
    return num, den, evidence, None


def _invalid(check: str, evidence: dict[str, object], reason: str) -> OracleResult:
    """One ``INDETERMINATE`` verdict from already-collected evidence."""
    return OracleResult(check=check, status=Status.INDETERMINATE, evidence=evidence, reason=reason)


def _pole_list(poles: list[complex]) -> list[list[float]]:
    """Poles as ``[re, im]`` pairs: JSON has no complex numbers."""
    return [[pole.real, pole.imag] for pole in poles]


def _margin_parameters(required_value, required_name, dt, stability_tol, evidence, check):
    required, required_error = as_number(required_value, required_name)
    if required is None:
        evidence[required_name + "_repr"] = safe_repr(required_value)
        evidence["errors"] = [required_error]
        return _invalid(check, evidence, f"invalid {required_name}")

    sample_time, dt_error = as_number(dt, "dt")
    if sample_time is None or sample_time < 0:
        evidence["dt_repr"] = safe_repr(dt)
        evidence["errors"] = [dt_error or {"error": "negative sample time", "field": "dt"}]
        return _invalid(check, evidence, "invalid dt: expected 0 (continuous) or a positive period")

    tol, tol_error = as_number(stability_tol, "stability_tol")
    if tol is None or tol < 0:
        evidence["stability_tol_repr"] = safe_repr(stability_tol)
        evidence["errors"] = [
            tol_error or {"error": "negative tolerance", "field": "stability_tol"}
        ]
        return _invalid(check, evidence, "invalid stability_tol: expected a finite value >= 0")
    return required, sample_time, tol


def _loop_poles(num, den, sample_time, evidence, check):
    poles, pole_error = _guarded(lambda: _closed_loop_poles(num, den, sample_time))
    if pole_error is not None or poles is None:
        evidence["closed_loop_errors"] = pole_error
        return _invalid(check, evidence, "python-control could not compute the closed loop")
    if not all(math.isfinite(p.real) and math.isfinite(p.imag) for p in poles):
        return _invalid(check, evidence, "closed-loop poles are not finite")
    evidence["closed_loop_poles"] = _pole_list(poles)
    return poles


def _pole_stability(poles, discrete, tol, evidence, check):
    distances = [abs(p) - 1.0 if discrete else p.real for p in poles]
    unstable = [p for p, d in zip(poles, distances, strict=True) if d > tol]
    if unstable:
        evidence["closed_loop_stable"] = False
        evidence["unstable_poles"] = _pole_list(unstable)
        where = "outside the unit circle" if discrete else "in the right half-plane"
        return OracleResult(
            check=check,
            status=Status.FAIL,
            evidence=evidence,
            reason=(
                f"closed loop is unstable: {len(unstable)} pole(s) {where}; "
                "no margin is reported for an unstable loop"
            ),
        )
    if any(d >= -tol for d in distances):
        evidence["closed_loop_stable"] = None
        boundary = "unit circle" if discrete else "imaginary axis"
        return _invalid(
            check,
            evidence,
            f"closed-loop stability is undecidable: a pole lies on the {boundary} "
            "within the stability tolerance",
        )
    evidence["closed_loop_stable"] = True
    return None


def _stable_loop(
    check: str,
    numerator: object,
    denominator: object,
    required_value: object,
    required_name: str,
    dt: object,
    stability_tol: object,
) -> OracleResult | tuple[list[float], list[float], float, float, dict[str, object]]:
    """Validate everything and gate on closed-loop stability.

    Returns an ``OracleResult`` when the verdict is already decided (bad input,
    unstable or undecidable closed loop), else ``(num, den, dt, required,
    evidence)`` for a closed loop that is strictly stable.
    """
    num, den, evidence, error = _validated(numerator, denominator)
    if error is not None or num is None or den is None:
        return _invalid(check, evidence, error or "invalid transfer function")

    parsed = _margin_parameters(required_value, required_name, dt, stability_tol, evidence, check)
    if isinstance(parsed, OracleResult):
        return parsed
    required, sample_time, tol = parsed

    discrete = sample_time > 0
    evidence[required_name] = required
    evidence["dt"] = sample_time
    evidence["domain"] = "discrete" if discrete else "continuous"
    evidence["tolerance"] = {"abs": _MARGIN_ABS_TOL}
    evidence["stability_tolerance"] = {"abs": tol}
    evidence["stability_criterion"] = (
        "|p| < 1 for every closed-loop pole p of feedback(L, 1)"
        if discrete
        else "Re(p) < 0 for every closed-loop pole p of feedback(L, 1)"
    )

    parsed = _loop_poles(num, den, sample_time, evidence, check)
    if isinstance(parsed, OracleResult):
        return parsed
    poles = parsed

    problem = _pole_stability(poles, discrete, tol, evidence, check)
    if problem is not None:
        return problem
    return num, den, sample_time, required, evidence


def _gain_candidates(num, den, sample_time, imaginary, evidence):
    margins, margin_error = _guarded(lambda: _margins(num, den, sample_time))
    if margin_error is not None or margins is None:
        evidence["margin_errors"] = margin_error
        return _invalid(GAIN_MARGIN_CHECK_ID, evidence, "python-control could not compute margins")
    evidence["margins"] = {key: _json_scalar(item) for key, item in margins.items()}

    linear = margins["gain_linear"]
    if linear is None:
        return _invalid(GAIN_MARGIN_CHECK_ID, evidence, "gain margin is not a number")

    if linear <= 0.0:
        return _invalid(GAIN_MARGIN_CHECK_ID, evidence, "gain margin is not positive")

    candidates = [] if math.isinf(linear) else [linear]
    if sample_time > 0:
        endpoints = _endpoint_gain_margins(num, den, sample_time, imaginary)
        evidence["endpoint_phase_crossovers"] = endpoints
        candidates += [item["gain_linear"] for item in endpoints]

    if not candidates:
        # No phase crossover and a stable closed loop: no finite gain change
        # destabilises the loop, which passes every finite requirement.
        evidence["gain_margin_db"] = None
        evidence["gain_margin_ratio"] = None
        evidence["infinite_gain_margin"] = True
        return OracleResult(
            check=GAIN_MARGIN_CHECK_ID,
            status=Status.PASS,
            unit="dB",
            tolerance={"abs": _MARGIN_ABS_TOL},
            evidence=evidence,
        )
    return candidates


def _gain_verdict(candidates, evidence, required):
    linear = min(candidates)
    margin_db = 20.0 * math.log10(linear)
    evidence["gain_margin_db"] = margin_db
    evidence["gain_margin_ratio"] = linear
    evidence["infinite_gain_margin"] = False

    if margin_db + _MARGIN_ABS_TOL < required:
        return OracleResult(
            check=GAIN_MARGIN_CHECK_ID,
            status=Status.FAIL,
            value=margin_db,
            unit="dB",
            tolerance={"abs": _MARGIN_ABS_TOL},
            evidence=evidence,
            reason=f"gain margin {margin_db:.6g} dB is below the required {required:.6g} dB",
        )

    return OracleResult(
        check=GAIN_MARGIN_CHECK_ID,
        status=Status.PASS,
        value=margin_db,
        unit="dB",
        tolerance={"abs": _MARGIN_ABS_TOL},
        evidence=evidence,
    )


def _gain_at_crossovers(num, den, sample_time, required, evidence, imag_tol):
    imaginary, imag_error = as_number(imag_tol, "imag_tol")
    if imaginary is None or imaginary < 0:
        evidence["imag_tol_repr"] = safe_repr(imag_tol)
        evidence["errors"] = [imag_error or {"error": "negative tolerance", "field": "imag_tol"}]
        return _invalid(
            GAIN_MARGIN_CHECK_ID, evidence, "invalid imag_tol: expected a finite value >= 0"
        )
    evidence["imag_tolerance"] = {"abs": imaginary}

    parsed = _gain_candidates(num, den, sample_time, imaginary, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    candidates = parsed

    # The smallest margin is the verdict: any crossing below the requirement fails.
    return _gain_verdict(candidates, evidence, required)


def check_gain_margin(
    numerator: object,
    denominator: object,
    *,
    required_db: object,
    stability_tol: object,
    imag_tol: object,
    dt: object = 0,
) -> OracleResult:
    """Compare the loop's gain margin against a required margin in dB.

    Args:
        numerator: Coefficients of ``L``'s numerator, highest power first.
        denominator: Coefficients of ``L``'s denominator, same convention.
        required_db: Required gain margin in decibels; must be finite.
        stability_tol: Distance of a closed-loop pole from the axis/circle
            that counts as on it, ``>= 0``. Required.
        imag_tol: Largest ``|Im L(z)|`` at ``z = +-1`` that still counts as a
            real (phase crossover) value, ``>= 0``. Required.
        dt: ``0`` for a continuous loop, the sample period for a discrete one.

    Returns:
        ``FAIL`` when the closed loop is unstable or the margin is below
        ``required_db``; ``PASS`` when the closed loop is stable and the margin
        meets it (an infinite margin passes with ``value=None``);
        ``INDETERMINATE`` for invalid input, undecidable stability, or a margin
        python-control cannot produce. Never raises.
    """
    gate = _stable_loop(
        GAIN_MARGIN_CHECK_ID, numerator, denominator, required_db, "required_db", dt, stability_tol
    )
    if isinstance(gate, OracleResult):
        return gate
    num, den, sample_time, required, evidence = gate
    evidence["comparison"] = "gain_margin_db >= required_db"

    return _gain_at_crossovers(num, den, sample_time, required, evidence, imag_tol)


def _phase_without_crossover(num, den, sample_time, evidence):
    # stability_margins found no gain crossover analytically, so |L| - 1
    # keeps one sign on the axis/circle and one point decides which.
    probe, probe_error = _guarded(lambda: _probe_gain(num, den, sample_time))
    if probe_error is not None or probe is None or not math.isfinite(probe[1]):
        evidence["probe_errors"] = probe_error
        return _invalid(PHASE_MARGIN_CHECK_ID, evidence, "|L| at the probe point is not a number")
    evidence["probe_point"] = probe[0]
    evidence["probe_loop_gain"] = probe[1]
    evidence["small_gain_tolerance"] = {"abs": _SMALL_GAIN_ABS_TOL}
    if probe[1] < 1.0 - _SMALL_GAIN_ABS_TOL:
        # Small gain on a stable closed loop: no phase change can bring
        # the loop to -1, so the phase margin is infinite.
        evidence["phase_margin_deg"] = None
        evidence["infinite_phase_margin"] = True
        return OracleResult(
            check=PHASE_MARGIN_CHECK_ID,
            status=Status.PASS,
            unit="deg",
            tolerance={"abs": _MARGIN_ABS_TOL},
            evidence=evidence,
        )
    if probe[1] > 1.0 + _SMALL_GAIN_ABS_TOL:
        return _invalid(
            PHASE_MARGIN_CHECK_ID,
            evidence,
            "no gain crossover and |L| > 1 at every frequency: the phase margin is undefined",
        )
    return _invalid(
        PHASE_MARGIN_CHECK_ID,
        evidence,
        "no gain crossover but |L| at the probe point is 1: the phase margin is undecidable",
    )


def _phase_verdict(phase, evidence, required):
    evidence["phase_margin_deg"] = phase
    evidence["infinite_phase_margin"] = False
    if phase + _MARGIN_ABS_TOL < required:
        return OracleResult(
            check=PHASE_MARGIN_CHECK_ID,
            status=Status.FAIL,
            value=phase,
            unit="deg",
            tolerance={"abs": _MARGIN_ABS_TOL},
            evidence=evidence,
            reason=f"phase margin {phase:.6g} deg is below the required {required:.6g} deg",
        )

    return OracleResult(
        check=PHASE_MARGIN_CHECK_ID,
        status=Status.PASS,
        value=phase,
        unit="deg",
        tolerance={"abs": _MARGIN_ABS_TOL},
        evidence=evidence,
    )


def check_phase_margin(
    numerator: object,
    denominator: object,
    *,
    required_deg: object,
    stability_tol: object,
    dt: object = 0,
) -> OracleResult:
    """Compare the loop's phase margin against a required margin in degrees.

    Same arguments and closed-loop gate as ``check_gain_margin`` (no
    ``imag_tol``). With no analytic gain crossover, ``|L|`` at one non-pole
    point decides the side: ``< 1`` is an infinite phase margin (``PASS``,
    ``value=None``), ``> 1`` leaves it undefined (``INDETERMINATE``). Never
    raises.
    """
    gate = _stable_loop(
        PHASE_MARGIN_CHECK_ID,
        numerator,
        denominator,
        required_deg,
        "required_deg",
        dt,
        stability_tol,
    )
    if isinstance(gate, OracleResult):
        return gate
    num, den, sample_time, required, evidence = gate
    evidence["comparison"] = "phase_margin_deg >= required_deg"

    margins, margin_error = _guarded(lambda: _margins(num, den, sample_time))
    if margin_error is not None or margins is None:
        evidence["margin_errors"] = margin_error
        return _invalid(PHASE_MARGIN_CHECK_ID, evidence, "python-control could not compute margins")
    evidence["margins"] = {key: _json_scalar(item) for key, item in margins.items()}

    phase = margins["phase_deg"]
    if phase is None:
        return _invalid(PHASE_MARGIN_CHECK_ID, evidence, "phase margin is not a number")

    if math.isinf(phase):
        return _phase_without_crossover(num, den, sample_time, evidence)

    return _phase_verdict(phase, evidence, required)
