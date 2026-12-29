"""One picture per equation: the paper, the parser's formula, the symbol mapping and the code.

The owner's check (13/12): the code must match the LaTeX and the LaTeX must match the paper, so
one image puts four columns side by side:

1. the PDF crop (or the whole page) the equation was read from;
2. the formula as the parser understood it (SymPy's LaTeX of the canonical form, drawn with
   matplotlib's math renderer, no TeX install), with the LaTeX that was typed under it;
3. the symbol mapping, term by term: code name -> symbol -> unit and signed domain;
4. the tagged code: the function with its ``# EQ:`` line, with line numbers.

The mapping comes from a bindings file kept in the base (``.c5t/eq-bindings.toml``), the
same one the fixture's check reads, so what is shown is what is checked:

    [[binding]]
    equation = "pdf:openstax-up2#eq:rc-charging-voltage"
    code = "src/rc.py"          # relative to the folder above the bindings file's folder
    function = "v_charge"
    args = ["t", "R", "C", "V_s"]   # the table ident each positional argument stands for

A formula the renderer cannot draw raises :class:`ViewError`: an approval that cannot show
the formula is refused rather than shown as raw text. The view proves nothing by itself; the
numeric check (``equations.spec``) is what ties the code to the equation.
"""

from __future__ import annotations

import ast
import io
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import sympy
from matplotlib import image as mpimg
from matplotlib import mathtext
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from . import marker, pdf
from .equations import SymbolTable
from .sources import EquationRecord, SourceStore

__all__ = [
    "Binding",
    "ViewError",
    "code_block",
    "equation_view",
    "load_bindings",
    "mapping_rows",
    "open_view",
    "paper_image",
    "render_view",
    "show",
    "solved_symbol",
    "write_view",
]

MAX_CODE_LINES = 60
MAX_LINE_CHARS = 100


class ViewError(ValueError):
    """The view cannot be drawn: an undrawable formula, a bad binding or unreadable code."""


@dataclass(frozen=True)
class Binding:
    """One function that implements one locked equation, with its argument mapping."""

    equation: str
    code: Path
    function: str
    args: tuple[str, ...]


def _text(raw: dict, key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ViewError(f"{where}: {key} must be a non-empty string")
    return value


def load_bindings(path: Path) -> list[Binding]:
    """Read a bindings file; code paths resolve against the folder above its folder."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ViewError(f"cannot read the bindings file {path}: {exc}") from exc
    entries = data.get("binding", [])
    if not isinstance(entries, list) or not entries:
        raise ViewError(f"{path}: no [[binding]] entries")
    root = path.resolve().parent.parent
    out = []
    for number, raw in enumerate(entries, 1):
        where = f"{path} binding #{number}"
        args = raw.get("args") if isinstance(raw, dict) else None
        if not isinstance(args, list) or not all(isinstance(a, str) and a for a in args):
            raise ViewError(f"{where}: args must be a list of symbol idents")
        out.append(
            Binding(
                equation=_text(raw, "equation", where),
                code=root / _text(raw, "code", where),
                function=_text(raw, "function", where),
                args=tuple(args),
            )
        )
    return out


def _functions(path: Path) -> dict[str, ast.FunctionDef]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        raise ViewError(f"cannot read the code {path}: {exc}") from exc
    return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}


def _called(node: ast.FunctionDef, functions: dict[str, ast.FunctionDef]) -> list[str]:
    """Same-file functions ``node`` calls by plain name, directly or through each other."""
    seen, todo = {node.name}, [node]
    while todo:
        for call in ast.walk(todo.pop()):
            name = getattr(getattr(call, "func", None), "id", None)
            if isinstance(call, ast.Call) and name in functions and name not in seen:
                seen.add(name)
                todo.append(functions[name])
    return sorted(seen - {node.name}, key=lambda name: functions[name].lineno)


def code_block(binding: Binding) -> tuple[list[str], list[str]]:
    """(parameter names, numbered lines): the function with the comment lines right above it,
    then every same-file helper it calls, so each term of the formula can be traced."""
    functions = _functions(binding.code)
    node = functions.get(binding.function)
    if node is None:
        raise ViewError(f"{binding.code}: no top-level function {binding.function!r}")
    params = [arg.arg for arg in node.args.posonlyargs + node.args.args]
    if len(params) != len(binding.args):
        raise ViewError(
            f"{binding.function} takes {len(params)} argument(s) but the binding maps "
            f"{len(binding.args)}"
        )
    lines = binding.code.read_text(encoding="utf-8").splitlines()

    def block(item: ast.FunctionDef) -> list[str]:
        start = item.lineno - 1
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        return [f"{n + 1:4d}  {lines[n]}" for n in range(start, item.end_lineno or item.lineno)]

    numbered = block(node)
    for name in _called(node, functions):
        numbered += ["", f"      (called above: {name})", *block(functions[name])]
    return params, numbered


def mapping_rows(
    table: SymbolTable,
    binding: tuple[list[str], tuple[str, ...]] | None,
    target: str | None = None,
) -> list[tuple[str, str, str, str]]:
    """(code name, symbol LaTeX, unit, domain) per table symbol, in table order.

    ``binding`` is (parameter names, idents). ``target`` is the symbol the equation solves
    for (its isolated left side): with a binding, that row reads ``return value``. Any other
    symbol no parameter stands for shows ``-``.
    """
    code_for: dict[str, str] = {}
    if binding is not None:
        params, idents = binding
        known = {str(spec["ident"]) for spec in table.specs.values()}
        unknown = sorted(set(idents) - known)
        if unknown:
            raise ViewError("binding names ident(s) not in the symbol table: " + ", ".join(unknown))
        code_for = dict(zip(idents, params, strict=True))
    rows = []
    for name, unit, _description in table.entries:
        spec = table.specs.get(name, {})
        code = code_for.get(str(spec.get("ident", "")), "-")
        if code == "-" and binding is not None and name == target:
            code = "return value"
        domain = str(spec.get("domain", "-"))
        rows.append((code, sympy.latex(sympy.Symbol(name)), unit, domain))
    return rows


def _escape(text: str) -> str:
    """Plain text for matplotlib: a ``$`` would otherwise start math mode."""
    return text.replace("$", r"\$")


def _drawable(tex: str) -> str:
    """``$tex$`` after proving the math renderer can draw it."""
    math = f"${tex}$"
    try:
        mathtext.math_to_image(math, io.BytesIO(), dpi=72, format="png")
    except Exception as exc:  # the renderer raises several types; all mean "cannot draw"
        raise ViewError(f"the formula cannot be drawn ({type(exc).__name__}): {tex}") from exc
    return math


def _paper(ax, image_png: bytes, caption: str) -> None:
    ax.imshow(mpimg.imread(io.BytesIO(image_png), format="png"))
    ax.set_xticks([])  # ticks off, frame kept: a white page stays visible
    ax.set_yticks([])
    ax.set_title(caption, fontsize=10)


def _formula(ax, drawn: str, typed: str) -> None:
    ax.set_axis_off()
    ax.set_title("formula as the parser understood it", fontsize=10)
    ax.text(0.5, 0.6, drawn, ha="center", va="center", fontsize=22)
    ax.text(0.5, 0.3, "typed: " + _escape(typed), ha="center", fontsize=8, wrap=True)


def _mapping(ax, rows: list[tuple[str, str, str, str]]) -> None:
    ax.set_axis_off()
    ax.set_title("code name  \u2192  symbol  [unit]  domain", fontsize=10)
    for index, (code, symbol, unit, domain) in enumerate(rows):
        line = f"{_escape(code)}  \u2192  ${symbol}$  [{_escape(unit)}]  {_escape(domain)}"
        ax.text(0.02, 0.9 - index * 0.09, line, fontsize=13, va="top")


def _code(ax, title: str, lines: list[str]) -> None:
    ax.set_axis_off()
    ax.set_title(title, fontsize=10)
    shown = [_escape(line[:MAX_LINE_CHARS]) for line in lines[:MAX_CODE_LINES]]
    if len(lines) > MAX_CODE_LINES:
        shown.append(f"... {len(lines) - MAX_CODE_LINES} more line(s)")
    body = "\n".join(shown) or "no code tagged with this equation yet"
    ax.text(0.0, 1.0, body, family="monospace", fontsize=9, va="top")


def render_view(
    *,
    identifier: str,
    image_png: bytes,
    image_caption: str,
    parsed_latex: str,
    typed_latex: str,
    rows: list[tuple[str, str, str, str]],
    code_title: str,
    code_lines: list[str],
) -> bytes:
    """The four-column PNG; raises :class:`ViewError` if the formula cannot be drawn."""
    drawn = _drawable(parsed_latex)
    for _code_name, symbol, _unit, _domain in rows:
        _drawable(symbol)
    figure = Figure(figsize=(22, 6.5), dpi=100)
    FigureCanvasAgg(figure)
    grid = figure.add_gridspec(1, 4, width_ratios=[3.2, 3.0, 2.8, 4.0], wspace=0.04)
    _paper(figure.add_subplot(grid[0]), image_png, image_caption)
    _formula(figure.add_subplot(grid[1]), drawn, typed_latex)
    _mapping(figure.add_subplot(grid[2]), rows)
    _code(figure.add_subplot(grid[3]), code_title, code_lines)
    figure.suptitle(_escape(identifier), fontsize=12)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", metadata={"Software": None})
    return buffer.getvalue()


def equation_view(
    *,
    identifier: str,
    image_png: bytes,
    image_caption: str,
    parsed_latex: str,
    typed_latex: str,
    table: SymbolTable,
    bindings: Path | None,
    target: str | None = None,
) -> bytes:
    """The view of one equation; the code column comes from its binding, if any.

    At most one function may be bound to an equation, so the mapping column is unambiguous.
    """
    matched = [b for b in load_bindings(bindings) if b.equation == identifier] if bindings else []
    if len(matched) > 1:
        names = ", ".join(f"{b.code.name}:{b.function}" for b in matched)
        raise ViewError(f"{identifier} is bound to more than one function ({names})")
    title, lines, mapping = "code: none bound to this equation", [], None
    if matched:
        params, lines = code_block(matched[0])
        title, mapping = (
            f"code: {matched[0].code.name}, {matched[0].function}()",
            (
                params,
                matched[0].args,
            ),
        )
    return render_view(
        identifier=identifier,
        image_png=image_png,
        image_caption=image_caption,
        parsed_latex=parsed_latex,
        typed_latex=typed_latex,
        rows=mapping_rows(table, mapping, target),
        code_title=title,
        code_lines=lines,
    )


def open_view(path: Path) -> None:
    """Open the PNG in the system's default image viewer (never in tests: see callers)."""
    path = path.resolve(strict=True)
    with path.open("rb") as stream:
        if path.suffix.lower() != ".png" or stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ViewError("expected a local PNG preview")
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - resolved PNG preview only
        return
    viewer = "/usr/bin/open" if sys.platform == "darwin" else marker.trusted_which("xdg-open")
    if not viewer or not PurePosixPath(viewer).is_absolute():
        raise ViewError("cannot locate an absolute PNG viewer")
    subprocess.run([viewer, str(path)], check=False)  # noqa: S603 - absolute viewer and PNG


def show(path: Path, *, watching: bool) -> None:
    """Open the view only when a person is watching (stdout is a real terminal)."""
    if watching:
        open_view(path)


def solved_symbol(expression: sympy.Basic) -> str | None:
    """The symbol an ``lhs = rhs`` equation solves for, when one side is a lone symbol."""
    if isinstance(expression, sympy.Eq):
        for side in (expression.lhs, expression.rhs):
            if isinstance(side, sympy.Symbol):
                return side.name
    return None


def write_view(folder: Path, identifier: str, picture: bytes, out: Path | None = None) -> Path:
    """Write the PNG to ``out``, else under ``folder`` named after the equation id."""
    path = out or folder / (re.sub(r"[^A-Za-z0-9_.-]+", "_", identifier) + ".view.png")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(picture)
    except OSError as exc:
        raise ViewError(f"cannot write the equation view {path}: {exc}") from exc
    return path


def paper_image(root: Path, record: EquationRecord) -> tuple[bytes, str]:
    """The approved evidence of a locked equation: its crop re-rendered, else its page render."""
    source = SourceStore(root).find(record.source)
    if source is None:  # verify_equation already requires the source
        raise ViewError(f"source {record.source!r} is not recorded")
    try:
        if record.crop_bbox is None:
            return (root / str(source.png_path)).read_bytes(), f"paper: page {record.page}"
        raw = (root / str(source.pdf_path)).read_bytes()
    except OSError as exc:
        raise ViewError(f"cannot read the paper image: {exc}") from exc
    page = source.stored_page
    crop = pdf.render_region(raw, page, bbox=record.crop_bbox, scale=record.crop_scale)
    return crop.raw, f"paper: page {record.page} (crop)"
