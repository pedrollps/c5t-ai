"""Reads and validates a style file (how a report looks) into frozen settings.

The file is checked against ``schemas/style.v1.json`` (unknown keys are refused, so a
typo can't pass silently), then read into small frozen dataclasses with defaults.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from c5t.verification.packs.writing.hashing import sha256_bytes
from c5t.verification.packs.writing.result import BadInputError


@dataclass(frozen=True)
class Package:
    name: str
    options: str = ""


@dataclass(frozen=True)
class DocumentStyle:
    doc_class: str
    options: tuple[str, ...] = ()
    packages: tuple[Package, ...] = ()
    extra_preamble: tuple[str, ...] = ()
    body_prefix: tuple[str, ...] = ()


@dataclass(frozen=True)
class NumberStyle:
    decimal_separator: str = "."
    thousands_separator: str = ""
    unit_separator: str = "\\,"
    max_decimals: int | None = None


@dataclass(frozen=True)
class AnnexColumn:
    key: str
    header: str
    spec: str = "l"


@dataclass(frozen=True)
class AnnexStyle:
    caption: str
    columns: tuple[AnnexColumn, ...]
    result_words: dict[str, str]
    title: str = ""
    font_size: str = ""
    column_sep: str = ""
    hash_chars: int = 12


@dataclass(frozen=True)
class CheckRules:
    markers: tuple[str, ...] = ("TODO", "FIXME", "XXX", "TBD")
    allow_integers_below: int = 10
    ignore_macro_args: tuple[str, ...] = ()
    require_equation_anchor: bool = True


@dataclass(frozen=True)
class Engine:
    argv: tuple[str, ...]
    preamble: tuple[str, ...] = ()
    runs: int = 1


@dataclass(frozen=True)
class BuildStyle:
    engine: str = "pdflatex"
    source_date_epoch: int = 1767225600
    timeout_s: int = 120
    engines: dict[str, Engine] = field(default_factory=dict)


@dataclass(frozen=True)
class ProseStyle:
    vale_command: str = "vale"
    vale_styles: tuple[str, ...] = ("c5t",)
    min_alert_level: str = "suggestion"
    fail_level: str = "error"


@dataclass(frozen=True)
class Style:
    name: str
    version: str
    stand_in: bool
    language: str
    document: DocumentStyle
    required_metadata: tuple[str, ...]
    sections: tuple[str, ...]
    annex_required: bool
    numbers: NumberStyle
    annex: AnnexStyle
    require_caption: bool
    require_label: bool
    checks: CheckRules
    parity_ignore: tuple[str, ...]
    build: BuildStyle
    prose: ProseStyle
    source_hash: str

    def engine(self) -> Engine:
        try:
            return self.build.engines[self.build.engine]
        except KeyError as exc:
            raise BadInputError(f"style has no engine named {self.build.engine!r}") from exc


def _schema() -> dict[str, Any]:
    text = (
        resources.files("c5t.verification.packs.writing")
        .joinpath("schemas/style.v1.json")
        .read_text("utf-8")
    )
    return json.loads(text)


def _tuples(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: tuple(v) if isinstance(v, list) else v for k, v in raw.items()}


def _document(raw: dict[str, Any]) -> DocumentStyle:
    return DocumentStyle(
        doc_class=raw["class"],
        options=tuple(raw.get("options", ())),
        packages=tuple(Package(p["name"], p.get("options", "")) for p in raw.get("packages", ())),
        extra_preamble=tuple(raw.get("extra_preamble", ())),
        body_prefix=tuple(raw.get("body_prefix", ())),
    )


def _annex(raw: dict[str, Any]) -> AnnexStyle:
    words = dict(raw["result_words"])
    if len(set(words.values())) != len(words):
        raise BadInputError("annex.result_words must give each result its own word")
    columns = tuple(AnnexColumn(c["key"], c["header"], c.get("spec", "l")) for c in raw["columns"])
    rest = {k: v for k, v in raw.items() if k not in ("columns", "result_words")}
    return AnnexStyle(columns=columns, result_words=words, **rest)


def _build(raw: dict[str, Any]) -> BuildStyle:
    engines = {name: Engine(**_tuples(spec)) for name, spec in raw.get("engines", {}).items()}
    rest = {k: v for k, v in raw.items() if k != "engines"}
    return BuildStyle(engines=engines, **rest)


def parse_style(raw: dict[str, Any], source_hash: str = "") -> Style:
    """Validate a style dict against the schema and read it."""
    import jsonschema  # 60 ms at start: only when a style is read

    try:
        jsonschema.validate(raw, _schema())
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(top)"
        raise BadInputError(f"style {where}: {exc.message}") from exc
    head = raw["style"]
    structure = raw.get("structure", {})
    figures = raw.get("figures", {})
    return Style(
        name=head["name"],
        version=head["version"],
        stand_in=head.get("stand_in", False),
        language=head.get("language", ""),
        document=_document(raw["document"]),
        required_metadata=tuple(raw.get("metadata", {}).get("required", ())),
        sections=tuple(structure.get("sections", ())),
        annex_required=structure.get("annex_required", True),
        numbers=NumberStyle(**raw.get("numbers", {})),
        annex=_annex(raw["annex"]),
        require_caption=figures.get("require_caption", True),
        require_label=figures.get("require_label", True),
        checks=CheckRules(**_tuples(raw.get("checks", {}))),
        parity_ignore=tuple(raw.get("parity", {}).get("ignore_packages", ())),
        build=_build(raw.get("build", {})),
        prose=ProseStyle(**_tuples(raw.get("prose", {}))),
        source_hash=source_hash,
    )


def builtin_style_path(name: str) -> Path:
    path = Path(
        str(resources.files("c5t.verification.packs.writing").joinpath(f"styles/{name}.toml"))
    )
    if not path.is_file():
        raise BadInputError(f"no built-in style named {name!r}")
    return path


def load_style(ref: str | Path, base: Path | None = None) -> Style:
    """Load a style from a path, or from a built-in name such as ``standin``."""
    ref_text = str(ref)
    if ref_text.startswith("builtin:"):
        path = builtin_style_path(ref_text.removeprefix("builtin:"))
    else:
        path = Path(ref_text) if base is None else base / ref_text
    try:
        data = path.read_bytes()
        raw = tomllib.loads(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise BadInputError(f"can't read style {path.name}: {exc}") from exc
    return parse_style(raw, sha256_bytes(data))
