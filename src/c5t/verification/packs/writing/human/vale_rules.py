"""Renders lexicon.toml into Vale rules (styles C5tHuman and C5tFiction): one source for both."""

from __future__ import annotations

import tomllib
from importlib import resources
from pathlib import Path

HERE = Path(str(resources.files("c5t.verification.packs.writing")))
LEXICON = HERE / "human" / "lexicon.toml"
VALE = HERE / "vale"
HEADER = (
    "# Made by c5t.verification.packs.writing.human.vale_rules "
    "from human/lexicon.toml. Do not edit by hand.\n"
)


def _q(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def lexicon() -> dict:
    return tomllib.loads(LEXICON.read_text("utf-8"))


def _existence(message: str, tokens: list[str], *, raw: bool = False, scope: str = "") -> str:
    lines = [
        HEADER + "extends: existence",
        f"message: {_q(message)}",
        "level: error",
        "ignorecase: true",
    ]
    if raw:
        lines.append("nonword: true")
    if scope:
        lines.append(f"scope: {scope}")
    return "\n".join([*lines, "tokens:", *(f"  - {_q(t)}" for t in tokens)]) + "\n"


def render() -> dict[str, str]:
    """Relative path -> file text, for every rule file the lexicon makes."""
    data = lexicon()
    out = {
        f"C5tHuman/{name}.yml": _existence(g["message"], g["tokens"], raw=bool(g.get("raw_regex")))
        for name, g in sorted(data["groups"].items())
    }
    out["C5tHuman/DashParagraph.yml"] = (
        HEADER
        + "extends: occurrence\nmessage: 'Two em dashes in one paragraph; keep one at most.'\n"
        "level: error\nscope: paragraph\nmax: 1\ntoken: '\u2014'\n"
    )
    fiction = data["fiction"]
    out["C5tFiction/Lists.yml"] = _existence(
        "A list in prose; write it as sentences.",
        ["(?m)" + fiction["lists"]],
        raw=True,
        scope="raw",
    )
    out["C5tFiction/Bold.yml"] = _existence(
        "Bold text in prose; let the sentence carry the weight.",
        [fiction["bold"]],
        raw=True,
        scope="raw",
    )
    return out


def write(root: Path = VALE) -> list[Path]:
    paths = []
    for rel, text in render().items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8", newline="\n")
        paths.append(path)
    return paths


def stale(root: Path = VALE) -> list[str]:
    """Rule files that don't match the lexicon (empty when in step)."""
    return [
        rel
        for rel, text in render().items()
        if not (root / rel).is_file() or (root / rel).read_text("utf-8") != text
    ]
