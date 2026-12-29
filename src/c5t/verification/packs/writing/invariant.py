"""Pulls content (numbers, equations, text, annex results) out of a .tex to compare styles."""

from __future__ import annotations

import re
from typing import Any

from c5t.verification.packs.writing.latex import parse_number
from c5t.verification.packs.writing.scan import equations, normalize_equation
from c5t.verification.packs.writing.style import Style

_ARG = r"\{((?:[^{}]|\{[^{}]*\})*)\}"
RECEIPT_VALUE_RE = re.compile(r"\\receiptvalue" + _ARG + _ARG + _ARG)
ANNEX_MARK = "% Anexo A: generated from judge receipts"
_ROW_SPLIT = re.compile(r"(?<!\\)&")


def _body(tex: str) -> str:
    _, _, after = tex.partition("\\begin{document}")
    start = after.find("\\section{")
    body, _, _ = after[start if start >= 0 else 0 :].partition(ANNEX_MARK)
    return body.replace("\\clearpage", "")


def _annex_results(tex: str, style: Style) -> list[tuple[str, str]] | None:
    keys = [c.key for c in style.annex.columns]
    if ANNEX_MARK not in tex or "claim_id" not in keys or "result" not in keys:
        return None
    table = tex.split(ANNEX_MARK, 1)[1].split("\\endhead", 1)[1].split("\\bottomrule", 1)[0]
    words = {v: k for k, v in style.annex.result_words.items()}
    rows = []
    for line in filter(None, (r.strip() for r in table.splitlines())):
        cells = [c.strip() for c in _ROW_SPLIT.split(line.removesuffix("\\\\").strip())]
        claim = cells[keys.index("claim_id")].removeprefix("\\texttt{").removesuffix("}")
        rows.append((claim, words.get(cells[keys.index("result")], "?")))
    return rows


def content(tex: str, style: Style) -> dict[str, Any]:
    """Content that no style may change. Numbers are compared digit for digit."""
    body = _body(tex)
    values = [
        (
            claim,
            str(parse_number(number, style.numbers)),
            unit.replace(style.numbers.unit_separator, " ", 1).strip(),
        )
        for claim, number, unit in RECEIPT_VALUE_RE.findall(body)
    ]
    text = re.sub(r"\s+", " ", RECEIPT_VALUE_RE.sub(lambda m: f"<{m.group(1)}>", body))
    return {
        "values": values,
        "equations": [normalize_equation(e.body) for e in equations(body)],
        "text": text.strip(),
        "annex": _annex_results(tex, style),
    }


def differences(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    found = []
    for key in sorted(a):
        if a[key] == b[key]:
            continue
        if isinstance(a[key], list) and isinstance(b[key], list) and len(a[key]) == len(b[key]):
            found += [
                f"{key}: {x!r} != {y!r}" for x, y in zip(a[key], b[key], strict=True) if x != y
            ]
        else:
            found.append(f"{key} differs")
    return found
