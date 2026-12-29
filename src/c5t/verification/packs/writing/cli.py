"""Command line: c5t-writing-check runs one check; c5t-writing builds annex, .tex or PDF."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.verification.packs.writing.annex import build_rows, render_csv, render_tex
from c5t.verification.packs.writing.build import compile_pdf
from c5t.verification.packs.writing.checks import CHECKS, run_check
from c5t.verification.packs.writing.inputs import CheckInput
from c5t.verification.packs.writing.receipts import load_claims, load_receipts
from c5t.verification.packs.writing.report import load_sources, render
from c5t.verification.packs.writing.result import (
    BadInputError,
    BuildError,
    RenderError,
    ToolMissingError,
)
from c5t.verification.packs.writing.style import load_style


def _read_input(ref: str) -> tuple[dict, Path]:
    if ref == "-":
        return json.loads(sys.stdin.read()), Path.cwd()
    path = Path(ref)
    return json.loads(path.read_text("utf-8")), path.resolve().parent


def check_main(argv: list[str] | None = None) -> int:
    """``c5t-writing-check <check_id> --input <file.json | ->``: one JSON result, exit 0."""
    parser = argparse.ArgumentParser(prog="c5t-writing-check")
    parser.add_argument("check_id")
    parser.add_argument("--input", required=True)
    args = parser.parse_args(argv)
    if args.check_id not in CHECKS:
        print(f"unknown check {args.check_id}; known: {', '.join(sorted(CHECKS))}", file=sys.stderr)
        return 2
    try:
        data, base = _read_input(args.input)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"can't read input: {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("input must be a JSON object", file=sys.stderr)
        return 2
    outcome = run_check(args.check_id, CheckInput(data, base))
    print(json.dumps(outcome.to_dict(), ensure_ascii=False, sort_keys=True))
    return 0


def _emit(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


def _annex(args: argparse.Namespace) -> None:
    rows = build_rows(load_claims(Path(args.claims)), load_receipts(Path(args.receipts)))
    style = load_style(args.style)
    text = render_csv(rows, style.annex) if args.format == "csv" else render_tex(rows, style.annex)
    _emit(text, args.out)


def _render(args: argparse.Namespace) -> None:
    _emit(render(load_sources(Path(args.report)), load_style(args.style)), args.out)


def _build(args: argparse.Namespace) -> None:
    style = load_style(args.style)
    tex = render(load_sources(Path(args.report)), style)
    print(compile_pdf(tex, style, Path(args.outdir), args.name))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-writing")
    sub = parser.add_subparsers(dest="command", required=True)
    annex = sub.add_parser("annex", help="Anexo A from claims and receipts")
    annex.add_argument("--claims", required=True)
    annex.add_argument("--receipts", required=True)
    annex.add_argument("--style", default="builtin:standin")
    annex.add_argument("--format", choices=("tex", "csv"), default="tex")
    annex.add_argument("--out")
    annex.set_defaults(run=_annex)
    rend = sub.add_parser("render", help="the report as one .tex")
    rend.add_argument("--report", required=True)
    rend.add_argument("--style", default="builtin:standin")
    rend.add_argument("--out")
    rend.set_defaults(run=_render)
    build = sub.add_parser("build", help="the report as a PDF")
    build.add_argument("--report", required=True)
    build.add_argument("--style", default="builtin:standin")
    build.add_argument("--outdir", required=True)
    build.add_argument("--name", default="report")
    build.set_defaults(run=_build)
    return parser


def main(argv: list[str] | None = None) -> int:
    """``c5t-writing annex|render|build``. Exit 1 on bad input or a failed build."""
    args = _parser().parse_args(argv)
    try:
        args.run(args)
    except (BadInputError, RenderError, BuildError, ToolMissingError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0
