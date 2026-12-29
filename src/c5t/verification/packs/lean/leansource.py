"""Reads Lean source text: strips comments and strings, splits declarations, finds statements.

This is a light reader, not a Lean parser. It only needs to find, in our own proof files,
the text of a theorem's statement (up to ``:=``) and of the definitions it uses, so their
hashes can be compared with the locks. Lean itself checks the proofs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DECL_RE = re.compile(
    r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|partial)\s+)*"
    r"(theorem|lemma|def|abbrev)\s+([^\s:(\[{]+)"
)
NAMESPACE_RE = re.compile(r"^namespace\s+(\S+)")
END_RE = re.compile(r"^end(?:\s+(\S+))?\s*$")


@dataclass(frozen=True)
class Decl:
    """One top-level declaration: kind, full name (with namespace) and its text."""

    kind: str
    name: str
    text: str


def _skip_block_comment(src: str, i: int, out: list[str]) -> int:
    depth = 0
    n = len(src)
    while i < n:
        if src.startswith("/-", i):
            depth += 1
            out.append("  ")
            i += 2
        elif src.startswith("-/", i):
            depth -= 1
            out.append("  ")
            i += 2
            if depth == 0:
                return i
        else:
            out.append("\n" if src[i] == "\n" else " ")
            i += 1
    return i


def _skip_line_comment(src: str, i: int, out: list[str]) -> int:
    end = src.find("\n", i)
    end = len(src) if end < 0 else end
    out.append(" " * (end - i))
    return end


def _copy_string(src: str, i: int, out: list[str], blank: bool) -> int:
    j = i + 1
    while j < len(src) and src[j] != '"':
        j += 2 if src[j] == "\\" else 1
    j = min(j + 1, len(src))
    piece = src[i:j]
    out.append('"' + " " * (len(piece) - 2) + '"' if blank and len(piece) >= 2 else piece)
    return j


def strip(src: str, blank_strings: bool = False) -> str:
    """Return the source with comments blanked out (newlines kept); optionally strings too."""
    out: list[str] = []
    i = 0
    while i < len(src):
        if src.startswith("/-", i):
            i = _skip_block_comment(src, i, out)
        elif src.startswith("--", i):
            i = _skip_line_comment(src, i, out)
        elif src[i] == '"':
            i = _copy_string(src, i, out, blank_strings)
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


def normalize(text: str) -> str:
    """Collapse all whitespace runs to one space, so layout changes don't move a hash."""
    return " ".join(text.split())


def _blocks(code: str) -> list[str]:
    """Split comment-free code into top-level blocks (each starts at column 0)."""
    blocks: list[list[str]] = []
    for line in code.splitlines():
        if line and not line[0].isspace():
            blocks.append([line])
        elif blocks:
            blocks[-1].append(line)
    return ["\n".join(b) for b in blocks]


def _update_namespace(stack: list[str], block: str) -> None:
    first = block.split("\n", 1)[0].strip()
    ns = NAMESPACE_RE.match(first)
    if ns:
        stack.append(ns.group(1))
        return
    end = END_RE.match(first)
    if end and end.group(1) and stack and stack[-1] == end.group(1):
        stack.pop()


def declarations(src: str) -> list[Decl]:
    """All theorem, lemma, def and abbrev declarations in a file, with namespaced names."""
    stack: list[str] = []
    decls: list[Decl] = []
    for block in _blocks(strip(src)):
        _update_namespace(stack, block)
        m = DECL_RE.match(block)
        if m:
            name = ".".join([*stack, m.group(2)])
            decls.append(Decl(m.group(1), name, block.rstrip()))
    return decls


def statement(decl_text: str) -> str:
    """The text of a theorem up to its first ``:=`` outside brackets (binders and type)."""
    depth = 0
    for i, ch in enumerate(decl_text):
        if ch in "([{⟨":
            depth += 1
        elif ch in ")]}⟩":
            depth -= 1
        elif depth == 0 and decl_text.startswith(":=", i):
            return decl_text[:i]
    raise ValueError("no ':=' found after the statement")


def imports(src: str) -> list[str]:
    """Module names imported by the file."""
    found = []
    for line in strip(src).splitlines():
        m = re.match(r"^import\s+(.+)$", line.strip())
        if m:
            found.extend(m.group(1).split())
    return found
