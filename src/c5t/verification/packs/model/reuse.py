"""Reuse one deterministic Modelica build and bounded validated trajectories per fit."""

from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from c5t.verification.packs.model.hashing import sha256_file
from c5t.verification.packs.model.modelica_path import (
    ModelicaModel,
    OMPythonSession,
    SessionFactory,
    _to_result,
    simulate_loaded,
)
from c5t.verification.packs.model.params import merge_params
from c5t.verification.packs.model.result import ModelRunError, SimResult, ToolMissingError
from c5t.verification.packs.model.solver import SolverSettings


def _files(paths: tuple[Path, ...]) -> tuple[tuple[str, str], ...]:
    return tuple((str(p.resolve()), sha256_file(p)) for p in paths)


class FitCache:
    """Single-owner context. Declare every dependency and only safe runtime overrides."""

    def __init__(
        self,
        factory: SessionFactory,
        *,
        runtime: frozenset[str],
        resources: tuple[Path, ...] = (),
        build_inputs: tuple[Path, ...] = (),
        capacity: int = 8,
    ) -> None:
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self.factory = factory
        self.runtime = runtime
        self.resources = resources
        self.build_inputs = build_inputs
        self.capacity = capacity
        self.results: OrderedDict[str, SimResult] = OrderedDict()
        self.directory: TemporaryDirectory | None = None
        self.build = None
        self.hits = self.loads = self.runs = 0

    def counts(self):
        """Count session loads, solver calls and exact trajectory hits separately."""
        return {"loads": self.loads, "runs": self.runs, "hits": self.hits}

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self) -> None:
        self.results.clear()
        self.build = None
        if self.directory:
            if isinstance(self.session, OMPythonSession):
                self.session.close()
            del self.session
            self.directory.cleanup()
            self.directory = None

    def _load(self, key, model):
        if self.build == key and self.session.version() == self.version:
            return
        self.close()
        directory = TemporaryDirectory(prefix="c5t-fit-")
        try:
            self.session = self.factory(Path(directory.name))
        except Exception:
            directory.cleanup()
            raise
        self.directory = directory
        self.session.load(model.file, model.name, model.libraries)
        self.version = self.session.version()
        self.build = key
        self.loads += 1

    def run(self, model: ModelicaModel, params: Mapping[str, float], settings: SolverSettings):
        """Drop a suspect session even when an earlier run on it was valid."""
        p = merge_params(model.defaults, params)
        if not model.outputs or not self.runtime.issubset(model.defaults):
            raise ValueError("expected outputs and declared runtime parameters")
        try:
            return self._run(model, p, settings)
        except Exception as exc:
            self.close()
            if isinstance(exc, (ToolMissingError, ModelRunError)):
                raise
            raise ModelRunError(f"OpenModelica run of {model.name} failed: {exc}") from exc

    def _run(self, model, p, settings):
        structural = {k: v for k, v in p.items() if k not in self.runtime}
        sources = (model.file, *self.build_inputs)
        build = (
            _files(sources),
            model.name,
            model.libraries,
            json.dumps(structural, sort_keys=True),
        )
        self._load(build, model)
        inputs = _files(self.resources)
        key = json.dumps(
            [self.version, inputs, p, settings.to_dict(), model.outputs, model.param_units],
            sort_keys=True,
            allow_nan=False,
        )
        if key in self.results:
            self.hits += 1
            self.results.move_to_end(key)
            return deepcopy(self.results[key])
        self.runs += 1
        outputs = list(model.outputs)
        data = simulate_loaded(self.session, p, settings, outputs)
        result = _to_result(model, p, settings, data, outputs, self.version)
        if (build[0], inputs, self.version) != (
            _files(sources),
            _files(self.resources),
            self.session.version(),
        ):
            raise ModelRunError("dependencies changed during simulation")
        self.results[key] = deepcopy(result)
        if len(self.results) > self.capacity:
            self.results.popitem(last=False)
        return result
