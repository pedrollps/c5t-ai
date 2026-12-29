"""c5t data pack: checks car data against a schema, physical limits and a model.

Checks the judge calls (see ``checks.CHECKS``): ``data.hash``, ``data.schema``,
``data.limits`` and ``data.residual``. A check result is evidence; it is PASS only
when it matches something locked (the criteria file, and for the residual also the
measured data).
"""

__version__ = "0.1.0a1"
