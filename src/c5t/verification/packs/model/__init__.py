"""c5t model pack.

Runs a simulation model through one of three paths and returns the same result
shape from each:

- ``python``: equations written in Python, integrated with SciPy ``solve_ivp``;
- ``modelica``: a Modelica model compiled and run by OpenModelica through OMPython;
- ``fmu``: a Functional Mock-up Unit run by FMPy, locked by its SHA-256.

A run is evidence, never a verdict. The checks in :mod:`c5t.verification.packs.model.checks` turn a
run into PASS only when it matches a locked reference.
"""

from c5t.verification.packs.model.result import CheckResult, Meta, SimResult, Status

__all__ = ["CheckResult", "Meta", "SimResult", "Status"]
