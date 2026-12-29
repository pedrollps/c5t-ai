"""Rebuilds fixtures/fx_rc (SYNTHETIC receipts, Anexo A, book check, traces), stdlib only.

Usage: python -I tools/make_fixture.py [out_dir]
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTE = "SYNTHETIC test data made up for the tests (2026-12-23); not real judge output."


def png(width: int, height: int, stripe: int) -> bytes:
    """A small grey PNG with dark horizontal stripes every ``stripe`` rows."""
    rows = b"".join(
        b"\x00" + bytes([40 if y % stripe == 0 else 230]) * width for y in range(height)
    )

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def receipt(claim_id, claim, layer, method, verdict, reason, tool, extra=None) -> dict:
    base = {
        "claim_id": claim_id,
        "claim": claim,
        "layer": layer,
        "method": method,
        "verdict": verdict,
        "reason": reason,
        "tool": tool,
        "tool_version": "0.0-synthetic",
        "input_sha256": hashlib.sha256(f"in-{claim_id}-{layer}".encode()).hexdigest(),
        "criterion_sha256": hashlib.sha256(f"crit-{claim_id}".encode()).hexdigest(),
        "toolchain_sha256": hashlib.sha256(f"tc-{tool}".encode()).hexdigest(),
        "reproduce": f"c5t verify fixtures/FX-RC --claim {claim_id} --layer {layer}",
        "number_origin": "receipt",
    }
    return {**base, **(extra or {})}


RECEIPTS = [
    receipt(
        "FX-RC/q-units",
        "q(t) has units of coulomb",
        "units",
        "pint",
        "PASS",
        "dimension check matched",
        "pint",
        {"limit": "units only, not the value"},
    ),
    receipt(
        "FX-RC/q-closed-form",
        "q(t) = C V (1 - exp(-t/RC)) (book eq. 10.8)",
        "symbolic",
        "sympy-equivalence",
        "PASS",
        "simplify(lhs - rhs) == 0",
        "sympy",
        {"limit": "for R, C > 0 and t >= 0 only"},
    ),
    receipt(
        "FX-RC/q-closed-form",
        "q(t) = C V (1 - exp(-t/RC)) (book eq. 10.8)",
        "units",
        "pint",
        "PASS",
        "dimension check matched",
        "pint",
    ),
    receipt(
        "FX-RC/tau-value",
        "tau = 4.7 ms for R = 4.7 kOhm, C = 1 uF",
        "numeric",
        "exact-rational",
        "FAIL",
        "got 4.7e-3 s, criterion 47e-3 s",
        "sympy",
        {"value": "0.0047", "unit": "s"},
    ),
    receipt(
        "FX-RC/step-sim",
        "simulated step settles within 5 tau",
        "simulation",
        "fmpy",
        "INDETERMINATE",
        "tool changed in the same run as the claim",
        "fmpy",
    ),
]


def write_receipts(out: Path) -> None:
    folder = out / "receipts"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run-001.json").write_text(
        json.dumps({"note": NOTE, "receipts": RECEIPTS[:3]}, indent=1) + "\n", encoding="utf-8"
    )
    lines = "".join(json.dumps(r, sort_keys=True) + "\n" for r in RECEIPTS[3:])
    (folder / "run-002.jsonl").write_text(lines, encoding="utf-8")


def write_annex(out: Path) -> None:
    rows = [
        ("FX-RC/q-units", "q(t) has units of coulomb", "pint", "PASS"),
        (
            "FX-RC/q-closed-form",
            "q(t) = C V (1 - exp(-t/RC)) (book eq. 10.8)",
            "sympy-equivalence + pint",
            "PASS",
        ),
        ("FX-RC/tau-value", "tau = 4.7 ms for R = 4.7 kOhm, C = 1 uF", "exact-rational", "FAIL"),
        ("FX-RC/step-sim", "simulated step settles within 5 tau", "fmpy", "INDETERMINATE"),
        ("FX-RC/energy", "energy stored is C V^2 / 2", "", "HYPOTHESIS"),
    ]
    text = "Id,Afirmação,Método,Resultado,Hash\n"
    text += "".join(f'{i},"{c}",{m},{r},\n' for i, c, m, r in rows)
    (out / "annex.csv").write_text(text, encoding="utf-8")


def write_book(out: Path) -> None:
    folder = out / "book"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "eq-10-8-crop.png").write_bytes(png(120, 40, 7))
    (folder / "eq-10-8-render.png").write_bytes(png(120, 40, 5))
    items = [
        {
            "id": "BOOK-1",
            "claim_id": "FX-RC/q-closed-form",
            "source": "SYNTHETIC textbook",
            "label": "eq. 10.8",
            "page": 412,
            "crop": "eq-10-8-crop.png",
            # Left empty on purpose: the cloud shared folder rewrites PNG files later (it
            # adds a Content Credentials chunk with a time in it), so a hash written here
            # goes stale. The tests seal their own copy (tests/conftest.py, fx fixture).
            "crop_sha256": "",
            "equation_latex": r"q(t) = C V \left(1 - e^{-t/RC}\right)",
            "equation_image": "eq-10-8-render.png",
        }
    ]
    (folder / "book-check.json").write_text(
        json.dumps({"note": NOTE, "items": items}, indent=1) + "\n", encoding="utf-8"
    )


def write_gallery(out: Path) -> None:
    folder = out / "runs" / "run-001" / "evidence"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "step-response.png").write_bytes(png(160, 60, 9))
    (folder / "bode.html").write_text("<!doctype html><p>synthetic trace</p>\n", "utf-8")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    write_receipts(out)
    write_annex(out)
    write_book(out)
    write_gallery(out)
    (out / "README.md").write_text(f"# fx_rc\n\n{NOTE}\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "fixtures" / "fx_rc")
