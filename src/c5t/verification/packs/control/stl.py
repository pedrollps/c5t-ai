"""Discrete-time robustness of four STL ``always`` properties of a step response.

The verdict comes from rtamt, run in the isolated ``.tools/rtamt`` venv through
``tools/rtamt_runner.py`` (this module never imports rtamt). A NumPy evaluator
recomputes ``rho`` as a differential: it can only downgrade a result to
``INDETERMINATE`` (``oracle_disagreement``), never promote one.

With ``s_k = (y_k - y0) / (r - y0)``, each ``rho`` is the minimum over samples of:

* ``overshoot``: ``os_max - (s_k - 1)``; ``rho_hat = rho``;
* ``settling``: ``eps - |s_k - 1|`` for ``t_k >= ts``; ``rho_hat = rho``;
* ``saturation``: ``min(u_k - u_min, u_max - u_k)``;
  ``rho_hat = rho / (u_max - u_min)``;
* ``actuator_rate``: ``rate_max - |u_{k+1} - u_k| / (t_{k+1} - t_k)``;
  ``rho_hat = rho / rate_max``.

The verdict compares the dimensionless ``rho_hat`` with ``tol``. Only the
samples are judged, not the behaviour between them.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np

from c5t.core.process import run_tool, start_tool
from c5t.verification.packs.common import OracleResult, Status, run_check

from ._inputs import as_coefficients, as_number, safe_repr

__all__ = ["STL_CHECK_ID", "RtamtError", "STLSpec", "check_stl"]

#: Dotted check id this module reports under.
STL_CHECK_ID = "control.stl"

_ROOT = Path(__file__).resolve().parents[5]
_RUNNER = Path(__file__).resolve().parent / "tools" / "rtamt_runner.py"
_VENV = _ROOT / ".tools" / "rtamt"
_PYTHON = _VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
_RTAMT_VERSION = "0.4.10"
_SCHEMA_VERSION = 1
_TIMEOUT = 30.0
# Absolute, so a taskkill.exe in the current directory is never the one run.
_TASKKILL = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
_DISAGREEMENT = 1e-9
_RESPONSE_KEYS = {"tool", "tool_version", "python_version", "semantics", "input_sha256", "results"}
#: The only variables the runner inherits (core ``verifier.ALLOWED_ENV``); no API keys.
_ALLOWED_ENV = frozenset(
    {
        "APPDATA",
        "COMSPEC",
        "CI",
        "HOME",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATH",
        "PATHEXT",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "WINDIR",
    }
)


class RtamtError(RuntimeError):
    """The isolated rtamt oracle is missing, failed or answered badly: never a verdict."""


@dataclass(frozen=True, kw_only=True)
class STLSpec:
    """Step from ``y0`` to ``r`` and the bounds to check; ``None`` skips a property."""

    y0: float
    r: float
    os_max: float | None = None
    ts: float | None = None
    eps: float | None = None
    t_hold: float | None = None
    u_min: float | None = None
    u_max: float | None = None
    rate_max: float | None = None


_SPEC_KEYS = tuple(f.name for f in fields(STLSpec))
_TRACE_KEYS = ("t", "u", "y")


def _number(value: object, name: str) -> float:
    number, error = as_number(value, name)
    if error is not None:
        raise ValueError(f"invalid {name}: {error['error']}")
    return number


def _validate_step(s):
    if s["r"] == s["y0"]:
        raise ValueError("invalid spec: r must differ from y0")
    if s["os_max"] is not None and s["os_max"] < 0:
        raise ValueError("invalid spec: os_max must be >= 0")
    for key in ("eps", "t_hold", "rate_max"):
        if s[key] is not None and s[key] <= 0:
            raise ValueError(f"invalid spec: {key} must be > 0")


def _validate_properties(s):
    for group in (("ts", "eps", "t_hold"), ("u_min", "u_max")):
        if len({s[key] is None for key in group}) > 1:
            raise ValueError(f"invalid spec: set all of {', '.join(group)} or none")
    if s["u_min"] is not None and s["u_min"] >= s["u_max"]:
        raise ValueError("invalid spec: u_min must be below u_max")
    if all(s[key] is None for key in ("os_max", "ts", "u_min", "rate_max")):
        raise ValueError("invalid spec: no property to check")


def _spec(spec: object) -> dict[str, float | None]:
    if isinstance(spec, STLSpec):
        spec = {key: getattr(spec, key) for key in _SPEC_KEYS}
    if not isinstance(spec, Mapping):
        raise ValueError(f"invalid spec: expected STLSpec or a mapping, got {safe_repr(spec)}")
    unknown = set(spec) - set(_SPEC_KEYS)
    if unknown:
        raise ValueError(f"invalid spec: unknown keys {safe_repr(unknown)}")
    s = {
        key: None
        if spec.get(key) is None and key not in ("y0", "r")
        else _number(spec.get(key), key)
        for key in _SPEC_KEYS
    }

    _validate_step(s)
    _validate_properties(s)
    return s


def _trace(trace: object) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not isinstance(trace, Mapping) or set(trace) != set(_TRACE_KEYS):
        raise ValueError("invalid trace: expected a mapping with exactly the keys t, u, y")
    signals = []
    for key in _TRACE_KEYS:
        values, error = as_coefficients(trace[key], key)
        if error is not None:
            raise ValueError(f"invalid trace {key}: {error['error']}")
        signals.append(np.array(values))
    t, u, y = signals
    if not len(t) == len(u) == len(y) or len(t) < 2:
        raise ValueError("invalid trace: t, u and y need the same length, at least 2")
    if np.any(t[1:] <= t[:-1]):
        raise ValueError("invalid trace: t must be strictly increasing")
    return t, u, y


def _numpy_check(
    s: Mapping[str, float | None], t: np.ndarray, u: np.ndarray, y: np.ndarray
) -> dict[str, tuple[float, float, float]]:
    """Differential evaluator: ``{name: (rho, t_at, scale)}`` for the checkable properties."""
    out: dict[str, tuple[float, float, float]] = {}

    def put(name: str, margin: np.ndarray, times: np.ndarray, scale: float = 1.0) -> None:
        k = int(np.argmin(margin))  # first occurrence
        out[name] = (float(margin[k]), float(times[k]), float(scale))

    # An overflowed difference would turn into a quiet 0 or inf and a wrong verdict.
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        error = (y - s["y0"]) / np.subtract(s["r"], s["y0"]) - 1.0
        if s["os_max"] is not None:
            put("overshoot", s["os_max"] - error, t)
        if s["ts"] is not None and not t[-1] < s["ts"] + s["t_hold"]:
            tail = t >= s["ts"]
            put("settling", s["eps"] - np.abs(error[tail]), t[tail])
        if s["u_min"] is not None:
            margin = np.minimum(u - s["u_min"], s["u_max"] - u)
            put("saturation", margin, t, np.subtract(s["u_max"], s["u_min"]))
        if s["rate_max"] is not None:
            rate = np.abs(np.diff(u)) / np.diff(t)
            put("actuator_rate", s["rate_max"] - rate, t[:-1], s["rate_max"])
    return out


_ERR = "((y - y0)/(r - y0) - 1)"


def _formulas(s: Mapping[str, float | None], t: np.ndarray) -> list[dict[str, str]]:
    n = len(t)
    specs = []
    if s["os_max"] is not None:
        specs.append(("overshoot", f"always(os_max - {_ERR} >= 0)"))
    if s["ts"] is not None and not t[-1] < s["ts"] + s["t_hold"]:
        # Bounded from the first sample at or after ts: an `or (t < ts)` guard would
        # mix the time margin into rho. Interval units are samples (period 1, time=index).
        first = int(np.argmax(t >= s["ts"]))
        specs.append(("settling", f"always[{first}:{n - 1}](eps - abs{_ERR} >= 0)"))
    if s["u_min"] is not None:
        specs.append(("saturation", "always((u >= u_min) and (u <= u_max))"))
    if s["rate_max"] is not None:
        specs.append(("actuator_rate", f"always[1:{n - 1}](abs((u - prev(u))/dt) <= rate_max)"))
    return [{"name": name, "formula": formula} for name, formula in specs]


def _digest(request: Mapping[str, object]) -> str:
    body = {k: v for k, v in request.items() if k != "input_sha256"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        run_tool([_TASKKILL, "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        import signal

        # Popen uses start_new_session=True, so the runner is its own group leader.
        # Never killpg the caller's group if a caller bypasses that.
        try:
            if os.getpgid(proc.pid) != os.getpgrp():
                os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()


def _default_command(python: Path = _PYTHON, runner: Path = _RUNNER) -> list[str]:
    if not python.is_file() or not runner.is_file():
        raise RtamtError("rtamt_unavailable: .tools/rtamt venv or rtamt_runner.py is missing")
    return [str(python), "-I", str(runner)]


def _run_rtamt(
    request: dict, command: Sequence[str | os.PathLike[str]] | None, timeout: float
) -> dict:
    """Send ``request`` to the isolated runner; return its validated response."""
    if command is None:
        command = _default_command()
    payload = json.dumps(request, allow_nan=False).encode("ascii")
    env = {k: v for k, v in os.environ.items() if k.upper() in _ALLOWED_ENV}
    try:
        proc = start_tool(
            [str(c) for c in command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=_ROOT,
            env=env,
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        raise RtamtError(f"rtamt_unavailable: cannot start runner: {exc}") from exc
    try:
        out, err = proc.communicate(payload, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        proc.communicate()
        raise RtamtError(f"rtamt_timeout: no answer within {timeout:g} s") from None
    if proc.returncode != 0:
        tail = err.decode("utf-8", "replace").strip()[-300:]
        raise RtamtError(f"rtamt_failed: exit {proc.returncode}: {tail}")
    try:
        response = json.loads(out.decode("utf-8"))
    except ValueError as exc:
        raise RtamtError(f"rtamt_malformed: stdout is not JSON: {exc}") from exc
    return _validated(response, request)


def _validate_oracle_identity(response, request):
    if not isinstance(response, dict) or set(response) != _RESPONSE_KEYS:
        raise RtamtError("rtamt_malformed: unexpected response keys")
    if response["tool"] != "rtamt" or response["semantics"] != "discrete-time":
        raise RtamtError("rtamt_malformed: wrong tool or semantics")
    if response["tool_version"] != _RTAMT_VERSION:
        raise RtamtError(f"rtamt_version: got {safe_repr(response['tool_version'])}")
    if response["input_sha256"] != request["input_sha256"]:
        raise RtamtError("rtamt_hash_mismatch: response does not echo the request hash")


def _validate_robustness(results):
    for r in results:
        rho = r["rho"]
        if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not math.isfinite(rho):
            raise RtamtError("rtamt_malformed: rho is not a finite number")


def _validated(response: object, request: Mapping[str, object]) -> dict:
    _validate_oracle_identity(response, request)
    asked = [item["name"] for item in request["specs"]]
    results = response["results"]
    if not isinstance(results, list) or not all(
        isinstance(r, dict) and set(r) == {"name", "rho"} for r in results
    ):
        raise RtamtError("rtamt_malformed: bad results")
    if [r["name"] for r in results] != asked:
        raise RtamtError("rtamt_malformed: results do not match the requested specs")
    _validate_robustness(results)
    return {r["name"]: float(r["rho"]) for r in results}


def _oracle_request(s, t, u, y, dt, command, timeout):
    consts = {k: v for k, v in s.items() if v is not None and k not in ("ts", "t_hold")}
    request: dict[str, object] = {
        "schema_version": _SCHEMA_VERSION,
        "trace": {"t": t.tolist(), "y": y.tolist(), "u": u.tolist()},
        "dt": dt,
        "consts": consts,
        "specs": _formulas(s, t),
    }
    request["input_sha256"] = _digest(request)
    rho_rtamt = _run_rtamt(request, command, timeout)
    return request, rho_rtamt


def _compare_robustness(s, local, rho_rtamt, tolerance):
    results: dict[str, dict[str, object]] = {}
    too_short = False
    disagree = []
    for name in ("overshoot", "settling", "saturation", "actuator_rate"):
        if name == "settling" and s["ts"] is not None and name not in local:
            too_short = True  # an observed violation elsewhere still wins
            results[name] = {"rho": None, "rho_hat": None, "t_at": None, "ok": None}
            continue
        if name not in local:
            continue
        rho_np, t_at, scale = local[name]
        rho = rho_rtamt[name]
        if abs(rho - rho_np) > _DISAGREEMENT:
            disagree.append(name)
        rho_hat = rho / scale
        ok = True if rho_hat > tolerance else False if rho_hat < -tolerance else None
        results[name] = {"rho": rho, "rho_hat": rho_hat, "t_at": t_at, "ok": ok}
    return results, too_short, disagree


def _classify_properties(results):
    failed = [name for name, item in results.items() if item["ok"] is False]
    unsure = [name for name, item in results.items() if item["ok"] is None]
    status = Status.FAIL if failed else Status.INDETERMINATE if unsure else Status.PASS
    return failed, unsure, status


def _property_verdict(results, too_short, disagree):
    failed, unsure, status = _classify_properties(results)
    reasons = []
    if failed:
        reasons.append(f"violated: {', '.join(failed)}")
    if unsure:
        reasons.append(f"indeterminate: {', '.join(unsure)}")
    if too_short:
        reasons.append("trace_too_short")
    if disagree:
        # NumPy only downgrades: it never turns an rtamt verdict into PASS or FAIL.
        status = Status.INDETERMINATE
        reasons = [f"oracle_disagreement: {', '.join(disagree)}"]
    return status, reasons


def _check(
    trace: object,
    spec: object,
    tol: object,
    command: Sequence[str | os.PathLike[str]] | None = None,
    timeout: float = _TIMEOUT,
) -> OracleResult:
    """``command`` replaces the runner subprocess and ``timeout`` its limit; for tests only."""
    s = _spec(spec)
    t, u, y = _trace(trace)
    tolerance = _number(tol, "tol")
    if tolerance < 0:
        raise ValueError("invalid tol: must be >= 0")
    steps = np.diff(t)
    if np.any(np.abs(steps - steps[0]) > 1e-12):
        raise ValueError("invalid trace: t must be uniformly spaced")
    dt = float((t[-1] - t[0]) / (len(t) - 1))

    local = _numpy_check(s, t, u, y)
    request, rho_rtamt = _oracle_request(s, t, u, y, dt, command, timeout)

    results, too_short, disagree = _compare_robustness(s, local, rho_rtamt, tolerance)

    status, reasons = _property_verdict(results, too_short, disagree)
    return OracleResult(
        check=STL_CHECK_ID,
        status=status,
        value=min(
            (i["rho_hat"] for i in results.values() if i["rho_hat"] is not None), default=None
        ),
        tolerance={"abs": tolerance},
        evidence={
            "samples": len(t),
            "spec": s,
            "properties": results,
            "tool": "rtamt",
            "tool_version": _RTAMT_VERSION,
            "input_sha256": request["input_sha256"],
        },
        reason="; ".join(reasons) or None,
    )


def check_stl(*, trace: object, spec: object, tol: object) -> OracleResult:
    """Monitor a step response for overshoot, settling, saturation and slew rate.

    Args (keyword-only, required):
        trace: ``{"t": [...], "u": [...], "y": [...]}``, equal length ``>= 2``,
            finite, ``t`` strictly increasing.
        spec: :class:`STLSpec` or a mapping with the same keys. ``ts``, ``eps``
            and ``t_hold`` go together, as do ``u_min`` and ``u_max``.
        tol: finite, ``>= 0``; band around zero on the normalized ``rho_hat``.

    A property passes if ``rho_hat > tol``, fails if ``rho_hat < -tol`` and is
    otherwise ``INDETERMINATE``; any ``FAIL`` wins, then any ``INDETERMINATE``.
    A trace ending before ``ts + t_hold`` leaves settling ``INDETERMINATE``
    (``trace_too_short``). ``t`` must be uniformly spaced. ``value`` is the smallest
    ``rho_hat``. A missing, failing or disagreeing rtamt oracle gives ``INDETERMINATE``.
    Never raises.
    """
    return run_check(STL_CHECK_ID, _check, trace, spec, tol)
