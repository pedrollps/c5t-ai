"""Shared test helpers: a fake OpenModelica session and contexts built on it."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pytest

from c5t.verification.packs.model.library import MODELICA_MODELS, PYTHON_MODELS
from c5t.verification.packs.model.modelica_path import find_omc
from c5t.verification.packs.model.reference import REFERENCES
from c5t.verification.packs.model.result import ToolMissingError
from c5t.verification.packs.model.runner import Context

REF_FOR_MODEL = {r.model: r for r in REFERENCES.values()}


class FakeSession:
    """Stands in for OMPython: returns the closed-form answer on OpenModelica's grid.

    It writes one repeated time row (as OpenModelica does at events) so the
    resampling is exercised, and records every call for the tests to inspect.
    """

    def __init__(self, work_dir: Path, scale: float = 1.0) -> None:
        self.work_dir = work_dir
        self.scale = scale
        self.calls: list[tuple[str, object]] = []
        self.params: dict[str, float] = {}
        self.options: dict[str, object] = {}
        self.model_name = ""

    def load(self, model_file: Path, model_name: str, libraries: tuple[str, ...]) -> None:
        assert Path(model_file).is_file()
        self.model_name = model_name
        self.calls.append(("load", (Path(model_file).name, model_name, libraries)))

    def set_parameters(self, params: Mapping[str, float]) -> None:
        self.params = dict(params)
        self.calls.append(("set_parameters", dict(params)))

    def set_options(self, options: Mapping[str, object]) -> None:
        self.options = dict(options)
        self.calls.append(("set_options", dict(options)))

    def simulate(self) -> None:
        self.calls.append(("simulate", None))

    def solutions(self, names: list[str]) -> np.ndarray:
        stop = float(self.options["stopTime"])
        step = float(self.options["stepSize"])
        t = np.arange(0.0, stop + step / 2, step)
        t = np.insert(t, 3, t[3])
        values = REF_FOR_MODEL[self.model_name].fn(t, self.params)
        rows = [t] + [self.scale * values[n] for n in names[1:]]
        return np.vstack(rows)

    def version(self) -> str:
        return "OpenModelica fake; Modelica Standard Library fake"


def fake_context(scale: float = 1.0, sessions: list[FakeSession] | None = None) -> Context:
    def factory(work_dir: Path) -> FakeSession:
        session = FakeSession(work_dir, scale)
        if sessions is not None:
            sessions.append(session)
        return session

    return Context(PYTHON_MODELS, MODELICA_MODELS, session_factory=factory)


def missing_context() -> Context:
    def factory(_work_dir: Path) -> FakeSession:
        raise ToolMissingError("OpenModelica (omc) not found")

    return Context(PYTHON_MODELS, MODELICA_MODELS, session_factory=factory)


requires_omc = pytest.mark.skipif(
    find_omc() is None, reason="OpenModelica (omc) is not installed on this machine"
)
