"""Compile trusted models once per offline session and run the executable without sockets."""

import json
import re
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import loadmat

from c5t.verification.packs.model.result import ModelRunError


def _signal(data, index):
    table, row = index[:2]
    if table not in (1, 2) or row == 0:
        raise ModelRunError("invalid OpenModelica result index")
    values = data[f"data_{table}"][abs(row) - 1]
    if table == 1:
        values = np.full(data["data_2"].shape[1], values[0])
    return values if row > 0 else -values


class OfflineSession:
    """Use a runner-owned, read-only MSL source tree inside the existing isolation boundary."""

    def __init__(self, work_dir, compiler, library):
        self.root = work_dir.resolve()
        self.compiler = compiler
        self.library = Path(library).resolve()

    def _run(self, args):
        proc = subprocess.run(  # noqa: S603 - fixed tools and argument lists, no shell
            args, cwd=self.root, capture_output=True, text=True, timeout=300, check=False
        )
        log = proc.stdout + proc.stderr
        if proc.returncode or "override variable name not found" in log or "LOG_ERROR" in log:
            raise ModelRunError(log[:450] + log[-1300:])
        return log

    def load(self, model_file, model_name, libraries):
        if libraries not in ((), ("Modelica",)) or not re.fullmatch(
            r"[A-Za-z_]\w*(?:\.\w+)*", model_name
        ):
            raise ModelRunError("offline mode requires a simple model path and standard library")
        files = [
            self.library / x
            for x in ("Complex.mo", "ModelicaServices/package.mo", "Modelica/package.mo")
        ]
        files.append(model_file.resolve())
        loads = [f"loadFile({json.dumps(p.as_posix())},uses=false);" for p in files]
        script = [
            *loads,
            'setCompiler("gcc");',
            'setCXXCompiler("g++");',
            'print("MSL=" + getVersion(Modelica) + "\\n");',
            f'buildModel({model_name},fileNamePrefix="trial",outputFormat="mat");',
            "getErrorString();",
        ]
        (self.root / "build.mos").write_text("\n".join(script), encoding="utf-8")
        self.exe = self.root / "trial"
        self.exe.unlink(missing_ok=True)
        log = self._run(
            [
                self.compiler,
                "--target=gcc",
                "--installMissingPackages=false",
                "--loadMissingLibraries=false",
                "build.mos",
            ]
        )
        version = re.search(r"MSL=([0-9.]+)", log)
        if not self.exe.is_file() or not version or "Error:" in log:
            raise ModelRunError(log[:450] + log[-1300:])
        self.identity = (
            self._run([self.compiler, "--version"]).strip()
            + "; offline Modelica Standard Library "
            + version[1]
        )

    def version(self):
        return self.identity

    def set_parameters(self, params):
        if any(
            not re.fullmatch(r"[A-Za-z_]\w*(?:\.\w+)*", k) or not np.isfinite(v)
            for k, v in params.items()
        ):
            raise ModelRunError("invalid override")
        self.params = ",".join(f"{k}={float(v)!r}" for k, v in params.items())

    def set_options(self, options):
        self.args = [f"-{'s' if k == 'solver' else k}={v}" for k, v in options.items()]

    def select_outputs(self, outputs):
        if all(re.fullmatch(r"[A-Za-z_]\w*", key) for key in outputs):
            self.args.append("-variableFilter=time|" + "|".join(outputs))

    def simulate(self):
        self.result = self.root / "output.mat"
        self.result.unlink(missing_ok=True)
        args = [str(self.exe), *self.args, "-r=output.mat"]
        if self.params:
            args.append("-override=" + self.params)
        log = self._run(args)
        if not self.result.is_file() or "simulation finished successfully" not in log:
            raise ModelRunError(log[-1200:])

    def solutions(self, names):
        data = loadmat(self.result, chars_as_strings=False)
        labels = ["".join(row).rstrip("\x00 ") for row in data["name"].T]
        indices = dict(zip(labels, data["dataInfo"].T, strict=True))
        return np.vstack([data["data_2"][0], *[_signal(data, indices[k]) for k in names[1:]]])
