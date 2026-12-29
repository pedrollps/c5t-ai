"""Reference models with known closed-form answers, in Python and in Modelica.

Each entry pairs a Python model with the Modelica model that states the same
physics, so the two paths can be checked against each other and against the
closed-form reference.
"""

from __future__ import annotations

from pathlib import Path

from c5t.verification.packs.model.library import dcm, msd, rc
from c5t.verification.packs.model.modelica_path import ModelicaModel
from c5t.verification.packs.model.python_path import PyModel

MODELICA_DIR = Path(__file__).parent / "modelica"


def _modelica_twin(model: PyModel) -> ModelicaModel:
    return ModelicaModel(
        name=model.name,
        file=MODELICA_DIR / f"{model.name}.mo",
        outputs=dict(model.outputs),
        param_units=dict(model.param_units),
        defaults=dict(model.defaults),
    )


PYTHON_MODELS: dict[str, PyModel] = {
    m.name: m for m in (rc.MODEL, msd.MODEL, dcm.MODEL, dcm.MUTANT_KE_RPM, dcm.MUTANT_KT_KE)
}
MODELICA_MODELS: dict[str, ModelicaModel] = {
    name: _modelica_twin(m) for name, m in PYTHON_MODELS.items()
}
