"""c5t optimization pack.

Two checks, each comparing a numerical method with an exact answer:

- ``optimization.cma``: CMA-ES (pycma) searches a simulated objective; its
  answer must agree with the closed-form answer (for FX-2ND, the damping ratio
  that gives 5 % overshoot, 0.690);
- ``optimization.morris``: Morris elementary effects (SALib) on a simulated
  output; each effect, divided by the parameter's range, must agree with the
  analytic partial derivative (for FX-MSD, the overshoot and the peak time).

A search or a sensitivity run is evidence, never a verdict by itself.
"""

from c5t.verification.packs.optimization.result import CheckResult, Status

__all__ = ["CheckResult", "Status"]
