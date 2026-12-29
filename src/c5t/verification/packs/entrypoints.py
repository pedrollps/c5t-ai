"""Adapt the shared CheckResult API to the keyword-based c5t.checks entry points."""

import json
from functools import partial
from importlib import import_module
from pathlib import Path

from c5t.core.locked import tagged_bytes

from .common import OracleResult, Status

__all__ = [
    "data_hash",
    "data_limits",
    "data_residual",
    "data_schema",
    "firmware_back_to_back",
    "firmware_board",
    "firmware_renode",
    "model_paths_agree",
    "model_reference",
    "optimization_cma",
    "optimization_morris",
]


def _legacy_parameters(pack, payload):
    """Map old PC motor and damping names only on the keyword API."""
    obj = payload.get("model") if pack == "data" else payload
    if not isinstance(obj, dict) or not isinstance(obj.get("params"), dict):
        return {}
    return _rename_parameters(obj["params"], obj, payload, pack)


def _rename_parameters(params, obj, payload, pack):
    aliases = {
        ("data", "dcm_step"): {"ke": "k_e", "kt": "k_t"},
        ("model", "msd"): {"c": "d"},
        ("optimization", "msd"): {"c": "d"},
    }
    model = obj.get("kind") if pack == "data" else payload.get("model")
    names = aliases.get((pack, model), {}) if isinstance(model, str) else {}
    active = {old: new for old, new in names.items() if old in params}
    if set(active.values()).intersection(params):
        raise ValueError("both legacy and current parameter names supplied")
    obj["params"] = {active.get(k, k): value for k, value in params.items()}
    if isinstance(payload.get("vary"), list):
        payload["vary"] = [active.get(key, key) for key in payload["vary"]]
    return {new: old for old, new in active.items()}


def _parameter_labels(value, aliases):
    if isinstance(value, dict):
        return {aliases.get(k, k): _parameter_labels(v, aliases) for k, v in value.items()}
    if isinstance(value, list):
        return [_parameter_labels(item, aliases) for item in value]
    return aliases.get(value, value) if isinstance(value, str) else value


def _motor_hash(params):
    raw = {k: float(v) for k, v in params.items()}
    return tagged_bytes(json.dumps(raw, sort_keys=True, allow_nan=False).encode())


def _check_digest(record, key, digest, original, translated):
    """Only translate a verified digest when its serialized input changes."""
    if digest(original) != record[key]:
        raise ValueError(f"inconsistent {key} in check evidence")
    return digest(translated)


def _wire_evidence(pack, evidence, aliases, inputs):
    """Bind hashes to the names on the wire. Source and artifact hashes stay untouched."""
    if not aliases:
        return evidence
    wire = _parameter_labels(evidence, aliases)
    if pack == "optimization" and "input_hash" in evidence:
        from .optimization.tools_info import input_hash

        wire["input_hash"] = _check_digest(evidence, "input_hash", input_hash, *inputs)
    elif pack == "data" and "params_hash" in evidence.get("model", {}):
        _bind_params(evidence["model"], wire["model"], _motor_hash)
    elif pack == "model":
        from .model.hashing import params_hash

        for name in ("run", "tightened_run"):
            if name in evidence:
                _bind_run(evidence[name], wire[name], params_hash)
        for raw, shown in zip(evidence.get("runs", []), wire.get("runs", []), strict=True):
            _bind_run(raw, shown, params_hash)
    return wire


def _bind_run(raw, shown, digest):
    if "params_hash" in raw.get("meta", {}):
        _bind_params(raw["meta"], shown["meta"], digest)


def _bind_params(raw, shown, digest):
    shown["params_hash"] = _check_digest(raw, "params_hash", digest, raw["params"], shown["params"])


def _run(check_id, **payload):
    requested = payload.copy()
    pack = check_id.split(".", 1)[0]
    module = "registry" if pack == "model" else "checks"
    check = import_module(f"c5t.verification.packs.{pack}.{module}").CHECKS[check_id]
    if isinstance(payload.get("model"), dict):
        payload["model"] = payload["model"].copy()
    aliases = _legacy_parameters(pack, payload)
    result = check(payload, Path.cwd()) if pack == "data" else check(payload)
    status = Status(result.status.value)
    return OracleResult(
        check=check_id,
        status=status,
        value=result.value,
        unit=result.unit or None,
        evidence=_wire_evidence(pack, result.evidence, aliases, (payload, requested)),
        reason=result.reason,
    )


data_hash = partial(_run, "data.hash")
data_limits = partial(_run, "data.limits")
data_residual = partial(_run, "data.residual")
data_schema = partial(_run, "data.schema")
firmware_back_to_back = partial(_run, "firmware.back_to_back")
firmware_board = partial(_run, "firmware.board")
firmware_renode = partial(_run, "firmware.renode")
model_paths_agree = partial(_run, "model.paths_agree")
model_reference = partial(_run, "model.reference")
optimization_cma = partial(_run, "optimization.cma")
optimization_morris = partial(_run, "optimization.morris")
