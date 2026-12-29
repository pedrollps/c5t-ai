"""Instrument Silverbox energy states and cross-check them against sampled power."""

import re

import numpy as np

TERMS = {"in": ["P_drive"], "out": ["P_damper", "P_qdamper"], "stored": ["E_kin", "E_spring"]}


def instrument(source: str, terms=None) -> str:
    """Extend the wrapper so declarations never appear inside its equation section."""
    terms = TERMS if terms is None else terms
    for key in ("in", "out", "stored"):
        if not terms[key] or not all(re.fullmatch(r"[A-Za-z_]\w*", n) for n in terms[key]):
            raise ValueError("use named energy outputs")
    return (
        source
        + """
model C5tWorkAudit
  extends EnergyCheck;
  output Real workIn(unit="J",start=0,fixed=true);
  output Real workOut(unit="J",start=0,fixed=true);
equation
  der(workIn) = """
        + " + ".join(terms["in"])
        + """;
  der(workOut) = """
        + " + ".join(terms["out"])
        + """;
end C5tWorkAudit;
"""
    )


def _validate(run, terms):
    t = run.time
    names = [*terms["in"], *terms["out"], *terms["stored"], "workIn", "workOut"]
    if len(t) < 2 or not np.isfinite(t).all() or not (np.diff(t) > 0).all():
        raise ValueError("invalid grid")
    for name in names:
        x = run.output(name)
        if x.shape != t.shape or not np.isfinite(x).all():
            raise ValueError("invalid trace")
    return names


def crosscheck(run, terms=None):
    from c5t.verification.packs.model.energy import balance

    terms = TERMS if terms is None else terms
    names = _validate(run, terms)
    quad = balance(run, terms)
    incoming, outgoing = (float(run.output(k)[-1] - run.output(k)[0]) for k in names[-2:])
    if not incoming > 0 or not quad["energy_in"] > 0:
        raise ValueError("no measurable drive work")
    errors = [
        quad["relative"],
        abs(incoming - outgoing - quad["stored"]) / incoming,
        abs(incoming - quad["energy_in"]) / incoming,
        abs(outgoing - quad["energy_out"]) / incoming,
    ]
    return {
        "quadrature": quad,
        "state_in": incoming,
        "state_out": outgoing,
        "relative_errors": errors,
        "consistent": bool(np.isfinite(errors).all() and max(errors) <= 0.001),
    }
