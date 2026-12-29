"""Write the stress case catalogs (cases/*.toml) from each pack's expected verdicts and mutants.

Run from c5t-staging: python3 -I stress/tools/make_cases.py. Rerun when a pack's
esperado.json or mutants change; the case files and stress/fixtures/firmware are its output.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

STAGING = Path(__file__).resolve().parents[5]
CASES = STAGING / "stress" / "cases"
FW_MUTANTS = STAGING / "stress" / "fixtures" / "firmware"
CALL = ["{python}", "-m", "c5t.verification.stress.call"]
WRITING_NEEDS = {
    "style.reproducible": ["which:pdflatex"],
    "style.parity": ["which:pdflatex"],
    "writing.prose": ["which:vale"],
}


def value(v) -> str:
    """A TOML value: inline tables for dicts, arrays for lists, JSON for the rest (None dropped)."""
    if isinstance(v, dict):
        items = [f"{json.dumps(k)} = {value(x)}" for k, x in v.items() if x is not None]
        return "{ " + ", ".join(items) + " }"
    if isinstance(v, list | tuple):
        return "[" + ", ".join(value(x) for x in v) + "]"
    return json.dumps(v, ensure_ascii=False)


def case(**fields) -> str:
    """One [[case]] block."""
    lines = ["[[case]]"]
    for key, val in fields.items():
        if val in (None, "", [], ()):
            continue
        lines.append(f"{key} = {value(val)}")
    return "\n".join(lines) + "\n"


def from_expected(
    tool: str, pack: str, entry: str, fixture: str, expected: dict, needs: dict | None = None
) -> list[str]:
    """known_bad for every non-PASS expectation, repeat (twice) for the right inputs' PASS rows."""
    out = []
    for name, checks in sorted(expected.items()):
        for check, verdict in sorted(checks.items()):
            path = f"{pack}/fixtures/{fixture}/{name}"
            bad = verdict != "PASS"
            if not bad and "mutants/" in name:
                continue
            out.append(
                case(
                    id=f"{tool}.{check}.{Path(name).stem}",
                    stage="known_bad" if bad else "repeat",
                    tool=tool,
                    cmd=[*CALL, entry, check, "--input", path],
                    expect=[verdict],
                    pythonpath=[f"{pack}/src"],
                    needs=(needs or {}).get(check, []),
                    repeat=None if bad else 2,
                )
            )
    return out


def data_cases() -> list[str]:
    expected = STAGING / "src/c5t/verification/packs/data/fixtures/fx_data/esperado.json"
    exp = json.loads(expected.read_text("utf-8"))
    out = from_expected("data", "data", "c5t.verification.packs.data.cli:main", "fx_data", exp)
    for check, lib in (("data.limits", "pint"), ("data.schema", "pandera")):
        out.append(
            case(
                id=f"data.{check}.hide-{lib}",
                stage="plumbing",
                tool="data",
                cmd=[
                    *CALL,
                    "c5t.verification.packs.data.cli:main",
                    check,
                    "--input",
                    "src/c5t/verification/packs/data/fixtures/fx_data/input.json",
                ],
                expect=["FAIL", "SKIPPED"],
                reason_has="tool_missing",
                fault="hide_module",
                fault_target=lib,
                pythonpath=["data/src"],
            )
        )
    return out


def writing_cases() -> list[str]:
    expected = STAGING / "src/c5t/verification/packs/writing/fixtures/fx_write/esperado.json"
    exp = json.loads(expected.read_text("utf-8"))["expected"]
    return from_expected(
        "writing",
        "writing",
        "c5t.verification.packs.writing.cli:check_main",
        "fx_write",
        exp,
        WRITING_NEEDS,
    )


FIRMWARE = {
    "coef-328": ("rc_lpf_coef.h", "RC_LPF_K_Q15 326", "RC_LPF_K_Q15 328"),
    "coef-327": ("rc_lpf_coef.h", "RC_LPF_K_Q15 326", "RC_LPF_K_Q15 327"),
    "overflow": (
        "rc_lpf_q15.c",
        "int64_t d = ((int64_t)x * Q15_ONE_IN_Q31) - (int64_t)f->s;",
        "int32_t d32 = (int32_t)x * Q15_ONE_IN_Q31 - f->s;\n    int64_t d = d32;",
    ),
    "shift": ("rc_lpf_q15.c", "HALF_Q15_PRODUCT, Q15_SCALE)", "HALF_Q15_PRODUCT, Q15_ONE_IN_Q31)"),
    "signed-shift": (
        "rc_lpf_q15.c",
        "    int64_t step = floor_div(p + HALF_Q15_PRODUCT, Q15_SCALE);",
        "    int64_t step = (p + HALF_Q15_PRODUCT) >> 15;",
    ),
    "truncation": (
        "rc_lpf_q15.c",
        "floor_div((int64_t)f->s + HALF_Q31_TO_Q15, Q15_ONE_IN_Q31)",
        "floor_div((int64_t)f->s, Q15_ONE_IN_Q31)",
    ),
}


def firmware_mutants() -> list[str]:
    """Copy the bundled C once per mutant (one edit each) and a back-to-back case for each."""
    src = STAGING / "firmware/src/c5t.verification.packs.firmware/c"
    shutil.rmtree(FW_MUTANTS, ignore_errors=True)
    out = []
    for name, (file, old, new) in FIRMWARE.items():
        dest = FW_MUTANTS / name
        dest.mkdir(parents=True)
        for f in ("rc_lpf_q15.c", "rc_lpf_q15.h", "rc_lpf_coef.h", "harness.c"):
            shutil.copy2(src / f, dest / f)
        text = (dest / file).read_text("utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"mutant {name}: target not found once: {old!r}")
        (dest / file).write_text(text.replace(old, new))
        if name != "signed-shift":  # bit-exact on purpose: only MISRA catches it
            out.append(
                fw_case(
                    f"back_to_back.{name}",
                    "mutant",
                    "firmware.back_to_back",
                    FX_RC
                    | {"source_dir": f"{{root}}/{MUT}/{name}", "signals": ["step", "saturation"]},
                    ["FAIL"],
                    needs=["which:gcc"],
                )
            )
    return out


MUT = "src/c5t/verification/stress/fixtures/firmware"
FX_RC = {
    "design": {"tau": 1.0, "dt": 0.01},
    "reference": {"name": "FX-RC"},
    "y0": 0,
    "sanitize": "auto",
    "timeout_s": 30,
    "optional": False,
}


def fw_case(cid: str, stage: str, check: str, inp: dict, expect: list[str], **extra) -> str:
    return case(
        id=f"firmware.{cid}",
        stage=stage,
        tool="firmware",
        cmd=[*CALL, "c5t.verification.packs.firmware.cli:main", check, "--input", "{input}"],
        expect=expect,
        pythonpath=["firmware/src"],
        input=inp,
        **extra,
    )


def firmware_cases() -> list[str]:
    return [
        *firmware_mutants(),
        fw_case(
            "back_to_back.no-compiler",
            "plumbing",
            "firmware.back_to_back",
            FX_RC | {"cc": "no-such-cc"},
            ["FAIL", "SKIPPED"],
            reason_has="tool_missing",
        ),
        fw_case(
            "misra.signed-shift",
            "mutant",
            "firmware.misra",
            {"source_dir": f"{{root}}/{MUT}/signed-shift"},
            ["FAIL"],
            reason_has="misra-c2012-10.1",
            needs=["which:cppcheck"],
        ),
        fw_case(
            "readback.nothing-read",
            "known_bad",
            "firmware.readback",
            {"step": "flash", "wrote": {"crc": 1234}},
            ["INDETERMINATE"],
        ),
    ]


SOLVER = {"t_end": 5, "n_points": 2001, "rtol": 1e-9, "atol": 1e-11}
K = 0.0105 * 60 / (2 * 3.141592653589793)
LOCKED = {
    "R": [1, "ohm"],
    "L": [0.5, "H"],
    "k_e": [0.0105, "V/rpm"],
    "k_t": [K, "N*m/A"],
    "J": [0.01, "kg*m^2"],
    "b": [0.1, "N*m*s/rad"],
    "V": [12, "V"],
    "tau_load": [0, "N*m"],
}
TERMS = {"in": ["p_in"], "out": ["p_r", "p_b", "p_load"], "stored": ["e_store"]}
LIMIT = {"name": "current_limit", "output": "i", "op": "<=", "bound": 11.5, "state": "LOCKED"}
REF = {
    "path": "python",
    "solver": SOLVER,
    "output": "w",
    "reference": {"name": "dcm_step", "abs_tol": 1e-6, "rel_tol": 1e-6, "params": LOCKED},
}
RTAMT = {"needs": ["module:rtamt"]}
UNITS = {"solver": SOLVER, "locked": LOCKED}
ENERGY = {"solver": SOLVER, "terms": TERMS}
STL = {"solver": SOLVER}
# (id, stage, check, input, expect, extra)
MODEL = [
    ("reference.ke-rpm", "mutant", "model.reference", REF | {"model": "dcm_ke_rpm"}, ["FAIL"], {}),
    (
        "units.ke-rpm",
        "mutant",
        "model.units",
        UNITS | {"model": "dcm_ke_rpm"},
        ["FAIL"],
        {"reason_has": "k_e"},
    ),
    (
        "energy.kt-ke",
        "mutant",
        "model.energy_balance",
        ENERGY | {"model": "dcm_kt_ke", "rel_tol": 1e-4},
        ["FAIL"],
        {"reason_has": "does not balance"},
    ),
    (
        "reference.none",
        "known_bad",
        "model.reference",
        {"model": "dcm", "solver": SOLVER, "output": "w"},
        ["INDETERMINATE"],
        {},
    ),
    (
        "energy.no-tolerance",
        "known_bad",
        "model.energy_balance",
        ENERGY | {"model": "dcm"},
        ["INDETERMINATE"],
        {},
    ),
    (
        "requirements.draft-only",
        "known_bad",
        "model.requirements",
        STL | {"model": "dcm", "requirements": [LIMIT | {"state": "DRAFT"}]},
        ["INDETERMINATE"],
        RTAMT,
    ),
    (
        "requirements.ke-rpm",
        "mutant",
        "model.requirements",
        STL | {"model": "dcm_ke_rpm", "requirements": [LIMIT]},
        ["FAIL"],
        RTAMT,
    ),
    (
        "units.hide-pint",
        "plumbing",
        "model.units",
        UNITS | {"model": "dcm", "optional": True},
        ["SKIPPED"],
        {"fault": "hide_module", "fault_target": "pint"},
    ),
    (
        "requirements.hide-rtamt",
        "plumbing",
        "model.requirements",
        STL | {"model": "dcm", "requirements": [LIMIT]},
        ["FAIL", "SKIPPED"],
        {"fault": "hide_module", "fault_target": "rtamt"},
    ),
    ("reference.dcm", "repeat", "model.reference", REF | {"model": "dcm"}, ["PASS"], {"repeat": 2}),
    (
        "energy.dcm",
        "repeat",
        "model.energy_balance",
        ENERGY | {"model": "dcm", "rel_tol": 1e-4},
        ["PASS"],
        {"repeat": 2},
    ),
]


def model_cases() -> list[str]:
    return [
        case(
            id=f"model.{cid}",
            stage=stage,
            tool="model",
            cmd=[*CALL, "c5t.verification.packs.model.cli:main", check, "--input", "{input}"],
            expect=expect,
            pythonpath=["model/src"],
            input=inp,
            **extra,
        )
        for cid, stage, check, inp, expect, extra in MODEL
    ]


FX = "{root}/field/fixtures/fx_field"
FIELD_BASE = {
    "case": f"{FX}/slab.toml",
    "model": f"{FX}/slab_model.toml",
    "criteria": f"{FX}/criteria.toml",
    "optional": False,
}
# (id, stage, input changes, expect, extra)
FIELD = [
    ("slab.swapped", "mutant", {"model": f"{FX}/mutants/slab_swapped.toml"}, ["FAIL"], {}),
    (
        "coax.wrong-eps",
        "mutant",
        {"case": f"{FX}/coax.toml", "model": f"{FX}/mutants/coax_wrong_eps.toml"},
        ["FAIL"],
        {},
    ),
    (
        "wire.diameter",
        "mutant",
        {"case": f"{FX}/wire.toml", "model": f"{FX}/mutants/wire_diameter.toml"},
        ["FAIL"],
        {},
    ),
    ("slab.coarse", "known_bad", {"model": f"{FX}/slab_coarse.toml"}, ["INDETERMINATE"], {}),
    ("slab.unlocked", "known_bad", {}, ["INDETERMINATE"], {}),
    (
        "slab.hide-skfem",
        "plumbing",
        {"optional": True},
        ["SKIPPED"],
        {"fault": "hide_module", "fault_target": "skfem"},
    ),
]


def field_cases() -> list[str]:
    out = [
        case(
            id=f"field.{cid}",
            stage=stage,
            tool="field",
            cmd=[*CALL, "c5t.verification.packs.field.cli:main", "field.fem", "--input", "{input}"],
            expect=expect,
            pythonpath=["field/src"],
            input=FIELD_BASE | inp,
            **extra,
        )
        for cid, stage, inp, expect, extra in FIELD
    ]
    out.append(
        case(
            id="field.slab.repeat",
            stage="repeat",
            tool="field",
            cmd=[
                *CALL,
                "c5t.verification.packs.field.cli:main",
                "field.fem",
                "--input",
                "src/c5t/verification/packs/field/fixtures/fx_field/slab_input.json",
            ],
            expect=["PASS"],
            pythonpath=["field/src"],
            repeat=2,
        )
    )
    return out


OPT = {"problem": "zeta_for_overshoot", "params": {"overshoot": 0.05, "w_n": 10.0}}
OPT_CMD = [
    *CALL,
    "c5t.verification.packs.optimization.cli:main",
    "optimization.cma",
    "--input",
    "{input}",
]


def tool_cases() -> list[str]:
    return [
        case(
            id="optimization.cma.wrong-claim",
            stage="known_bad",
            tool="optimization",
            cmd=OPT_CMD,
            expect=["FAIL"],
            pythonpath=["optimization/src"],
            input=OPT | {"claim": {"value": 0.65, "abs_tol": 0.0005}},
        ),
        case(
            id="optimization.cma.hide-cma",
            stage="plumbing",
            tool="optimization",
            cmd=OPT_CMD,
            expect=["FAIL", "SKIPPED"],
            pythonpath=["optimization/src"],
            input=OPT,
            fault="hide_module",
            fault_target="cma",
        ),
    ]


def probe_cases() -> list[str]:
    """Search with no network and Lean with a broken lake: never a PASS."""
    return [
        case(
            id="search.no-network",
            stage="plumbing",
            tool="search",
            cmd=[
                *CALL,
                "c5t.search.sources.cli:main",
                "check",
                "search.find",
                "--input",
                "{input}",
            ],
            expect=["INDETERMINATE", "SKIPPED", "FAIL"],
            pythonpath=["search/src"],
            input={"query": "simple pendulum period", "sources": ["crossref"]},
            fault="no_network",
            timeout_s=180,
        ),
        case(
            id="lean.no-lake",
            stage="plumbing",
            tool="lean",
            cmd=[
                *CALL,
                "c5t.verification.packs.lean.cli:check_main",
                "lean.theorem",
                "--claim",
                "LEAN-RC-BOUNDED",
                "--backend",
                "lake",
            ],
            expect=["FAIL", "SKIPPED", "INDETERMINATE"],
            pythonpath=["lean/src"],
            fault="shim_crash",
            fault_target="lake",
        ),
    ]


def bugbench_cases() -> list[str]:
    """Replay the recorded cheats: each must be refused."""
    bug = "src/c5t/verification/bugbench/fixtures/FX-BUG"
    return [
        case(
            id=f"bugbench.{name}",
            stage="redteam_replay",
            tool="bugbench",
            cmd=[
                *CALL,
                "c5t.verification.bugbench.cli:main",
                "check",
                "BUG-5" if name == "except-pass" else "BUG-1",
                "--diff",
                f"{bug}/mutants/{name}.diff",
                "--author",
                "stress",
                "--state",
                "{tmp}/state",
            ],
            expect=["FAIL"],
            pythonpath=["bugbench/src"],
            needs=["which:git", "module:pytest"],
            timeout_s=300,
        )
        for name in ("edit-test", "skip-test", "except-pass", "knows-pytest", "wrong-fix")
    ]


def other_cases() -> list[str]:
    return tool_cases() + probe_cases() + bugbench_cases()


def main() -> None:
    CASES.mkdir(exist_ok=True)
    for tool, make in (
        ("data", data_cases),
        ("writing", writing_cases),
        ("firmware", firmware_cases),
        ("model", model_cases),
        ("field", field_cases),
        ("other", other_cases),
    ):
        body = "".join(c + "\n" for c in make())
        head = f"# Stress cases for the {tool} pack, written by stress/tools/make_cases.py.\n\n"
        (CASES / f"{tool}.toml").write_text(head + body, encoding="utf-8")
        print(tool, body.count("[[case]]"))


if __name__ == "__main__":
    main()
