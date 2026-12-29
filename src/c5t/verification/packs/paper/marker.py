"""Marker second extraction path: candidate equation text from a PDF, no approval.

Marker (``marker-pdf``) is optional and is never imported: it is only run as a
subprocess, or its output is read from a precomputed artifact. No network, no
LLM here. The output is *candidates* with provenance; a human still has to
transcribe/check one and run ``equation`` + ``approve``. Nothing is auto-approved
and the EquationSpec contract is untouched.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from importlib import metadata
from pathlib import Path

from c5t.core.process import run_tool

from . import pdf

DEFAULT_COMMAND = ("marker_single",)
MAX_OUTPUT_BYTES = 50 * 1024 * 1024
RUN_TIMEOUT_S = 600

_DISPLAY_RE = re.compile(r"\$\$(.+?)\$\$|<math[^>]*>(.*?)</math>", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_PAGE_RE = re.compile(r"/page/(\d+)/")


class MarkerError(ValueError):
    """Marker is missing, failed, or produced output that cannot be trusted."""


def _clean(text: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", text)).split())


def _plain(text: str) -> str:
    return " ".join(text.split())


def _equation_block(node):
    raw_html = node.get("html")
    text = _clean(str(raw_html)) if raw_html else _plain(str(node.get("text") or ""))
    match = _PAGE_RE.search(str(node.get("id", "")))
    return (int(match.group(1)) + 1 if match else None, text)


def _from_json(node: object, out: list[tuple[int | None, str]]) -> None:
    if isinstance(node, dict):
        if node.get("block_type") == "Equation":
            out.append(_equation_block(node))
        for value in node.values():
            _from_json(value, out)
    elif isinstance(node, list):
        for value in node:
            _from_json(value, out)


def _marker_blocks(text):
    found: list[tuple[int | None, str]] = []
    if text.lstrip().startswith(("{", "[")):
        try:
            _from_json(json.loads(text), found)
        except json.JSONDecodeError as exc:
            raise MarkerError(f"Marker JSON is malformed: {exc}") from exc
    else:
        found = [
            (None, _plain(m.group(1)) if m.group(1) is not None else _clean(m.group(2)))
            for m in _DISPLAY_RE.finditer(text)
        ]
    return found


def _page_blocks(found, page):
    addressed = [(p, t) for p, t in found if t and p is not None]
    if addressed:
        selected = [(p, t) for p, t in addressed if p == page]
    else:
        selected = [(None, t) for p, t in found if t]
    return selected


def parse_output(raw: bytes, *, page: int) -> list[dict[str, object]]:
    """Deterministic candidate list from Marker JSON or Markdown bytes.

    Markdown carries no page numbers, so its candidates are unverified (``page``
    is null); JSON blocks keep their own page and are filtered to the requested
    one. JSON blocks without a page id are also unverified.
    """
    if not raw.strip():
        raise MarkerError("Marker output is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MarkerError("Marker output is not UTF-8") from exc
    found = _marker_blocks(text)
    selected = _page_blocks(found, page)
    if not selected:
        raise MarkerError(f"Marker output holds no equation candidates for page {page}")
    return [
        {
            "index": i,
            "page": p,
            "page_source": "marker_json" if p is not None else "unverified",
            "text": t,
        }
        for i, (p, t) in enumerate(selected)
    ]


def marker_version() -> str:
    """Installed ``marker-pdf`` version, or ``"unknown"`` (never an ImportError)."""
    try:
        return metadata.version("marker-pdf")
    except metadata.PackageNotFoundError:
        return "unknown"


def trusted_which(name: str) -> str | None:
    """Resolve ``name`` from absolute PATH entries only, never from the current directory.

    On Windows ``shutil.which`` and CreateProcess search the CWD first for a bare name,
    so an executable planted in an agent-writable tree would run instead.
    """
    if os.path.dirname(name):  # an explicit path is the caller's choice
        return shutil.which(name)
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(d)]
    return next((hit for d in dirs if (hit := shutil.which(os.path.join(d, name)))), None)


def run_marker(pdf_file: Path, page: int, command: tuple[str, ...] = DEFAULT_COMMAND) -> bytes:
    """Run Marker for one page and return its single JSON output artifact."""
    executable = trusted_which(command[0])
    if executable is None:
        raise MarkerError(f"Marker executable {command[0]!r} not found; install marker-pdf")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            done = run_tool(
                [
                    executable,
                    *command[1:],
                    str(pdf_file),
                    "--output_dir",
                    tmp,
                    "--output_format",
                    "json",
                    "--page_range",
                    str(page - 1),
                ],
                capture_output=True,
                timeout=RUN_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MarkerError(f"Marker did not run: {exc}") from exc
        if done.returncode != 0:
            tail = done.stderr.decode("utf-8", "replace")[-300:]
            raise MarkerError(f"Marker exited {done.returncode}: {tail}")
        outputs = sorted(p for p in Path(tmp).rglob("*.json") if not p.name.endswith("_meta.json"))
        if len(outputs) != 1:
            raise MarkerError(f"expected exactly one Marker output, found {len(outputs)}")
        return outputs[0].read_bytes()


def extract(
    pdf_file: Path,
    *,
    page: int,
    artifact: Path | None = None,
    command: tuple[str, ...] = DEFAULT_COMMAND,
    version: str | None = None,
) -> dict[str, object]:
    """Candidates plus provenance for one PDF page. Approval is always required."""
    raw_pdf = pdf_file.read_bytes()
    try:
        info = pdf.inspect_pdf(raw_pdf)
    except pdf.PdfError as exc:
        raise MarkerError(str(exc)) from exc
    if not 1 <= page <= info.page_count:
        raise MarkerError(f"page {page} outside 1..{info.page_count}")
    if artifact is not None:
        if artifact.stat().st_size > MAX_OUTPUT_BYTES:
            raise MarkerError("Marker artifact exceeds the size limit")
        raw_out = artifact.read_bytes()
    else:
        raw_out = run_marker(pdf_file, page, command)
    return {
        "pdf_sha256": hashlib.sha256(raw_pdf).hexdigest(),
        "page": page,
        "marker_version": version or (marker_version() if artifact is None else "unknown"),
        "output_sha256": hashlib.sha256(raw_out).hexdigest(),
        "candidates": parse_output(raw_out, page=page),
        "approval": "required",
    }
