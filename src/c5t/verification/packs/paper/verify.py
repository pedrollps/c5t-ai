"""Verification: recompute every hash, and compare the ledger against Base B.

Two independent checks live here, and both fail closed:

* :func:`verify_equation` re-derives everything an approval claims — the PDF's
  digest, the render's digest, the symbol table's digest, and the equation's
  canonical form — and compares each against the receipt and the ledger entry.
  A file that changed, a table that was edited, or an equation that no longer
  parses the same way invalidates the approval, because the approval was of the
  old bytes.
* :func:`verify_ledger` compares the current ``sources.toml`` with a copy taken
  from git at a revision. The CLI never lets the caller choose that revision:
  :func:`protected_base` derives it as ``merge-base refs/heads/main HEAD``, so an
  agent cannot pass ``HEAD`` and compare its own edit with itself. New blocks
  are allowed, but a new equation block must name a receipt the human-only
  attestation key signed; a block that already existed and now differs is a
  failure unless such a receipt covers the change. The
  ledger is the Base B artifact, so "it still has the same number of blocks" is
  not the claim — "no approved block was edited" is.

Neither function writes anything. They report :class:`Verdict` values so the CLI
can print one line per problem and exit non-zero, and so a caller can decide
what to do without parsing prose.
"""

from __future__ import annotations

import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import equations, pdf, sources
from . import receipts as receipts_module

__all__ = [
    "FAIL",
    "INDETERMINATE",
    "PASS",
    "Verdict",
    "git_show",
    "parse_ledger_bytes",
    "protected_base",
    "resolve_revision",
    "verify_equation",
    "verify_ledger",
]

#: Status strings a verdict may carry. Deliberately not the four-value Oracle
#: contract from c5t-common: this is a file report, not a physical check.
PASS = "PASS"  # noqa: S105 - public verdict label
FAIL = "FAIL"
#: The check could not be run to a verdict: git failed, the protected base could
#: not be derived, or the base copy is unreadable. Never treated as a PASS.
INDETERMINATE = "INDETERMINATE"

#: The branch the protected base is derived from. Fully qualified, so a tag or a
#: remote named ``main`` can never be what resolves.
MAIN_REF = "refs/heads/main"

#: Ledger field -> receipt key, where the two do not share a name.
#:
#: ``approved_by`` is the ledger's column; the receipt calls the same fact
#: ``approver``. The mapping is explicit because a silent name mismatch is
#: invisible: an ``approved_by`` edit would be judged against a key the receipt
#: does not have, and the field would look "unmentioned" while the receipt does
#: in fact cover it.
_RECEIPT_ALIASES = {"approved_by": "approver"}

#: Ledger fields a re-approval legitimately changes, which a receipt therefore
#: cannot be asked to corroborate: the digest *of* the receipt is not inside it.
_RECEIPT_BOOKKEEPING = frozenset({"receipt_sha256", "receipt_path"})


@dataclass(frozen=True, slots=True)
class Verdict:
    """One check's outcome, with the reason a failure failed."""

    check: str
    status: str
    reason: str | None = None

    @property
    def ok(self) -> bool:
        """True when the check passed."""
        return self.status == PASS

    def render(self) -> str:
        """One printable line, with the reason appended when there is one."""
        if self.reason is None:
            return f"{self.status} {self.check}"
        return f"{self.status} {self.check}: {self.reason}"


def _fail(check: str, reason: str) -> Verdict:
    return Verdict(check=check, status=FAIL, reason=reason)


def _indeterminate(check: str, reason: str) -> Verdict:
    return Verdict(check=check, status=INDETERMINATE, reason=reason)


def _pass(check: str) -> Verdict:
    return Verdict(check=check, status=PASS)


def _run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run one git command in ``repo`` without raising on a non-zero exit."""
    from c5t.core.git import run_git

    try:
        return run_git(["-C", str(repo), *args], capture_output=True, check=False)
    except OSError as exc:
        raise ValueError(f"cannot run git: {exc}") from exc


def resolve_revision(repo: Path, rev: str) -> str:
    """Prove ``rev`` names a commit in ``repo``, and return the full hash.

    This runs *before* the file lookup because git's "the file is not there"
    messages are not distinguishable at the call site: an unresolvable revision
    and a path absent from a good revision both come back as ``path 'x' exists on
    disk, but not in 'REV'`` / ``path 'x' does not exist in 'REV'``. Treating
    that as "no base file" would report PASS for a Base B that was never read,
    which is the worst possible failure for a provenance check, so the revision
    is resolved first and the two cases become distinguishable.

    Raises:
        ValueError: The revision does not name a commit, or ``repo`` is not a
            repository.
    """
    completed = _run_git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    if completed.returncode == 0:
        return completed.stdout.decode("utf-8", "replace").strip()
    message = completed.stderr.decode("utf-8", "replace").strip()
    if "not a git repository" in message:
        raise ValueError(f"{repo} is not a git repository: {message}")
    raise ValueError(f"revision {rev!r} does not name a commit in {repo}")


def protected_base(repo: Path) -> str:
    """Derive Base B as the merge-base of ``main`` and ``HEAD``; never caller-chosen.

    Refuses rather than guesses when ``main`` is absent, when a ``refs/tags/main``
    also exists (so the bare name ``main`` is ambiguous to any human re-running
    the check), when ``HEAD`` does not resolve, or when the histories have more
    than one merge-base (a criss-cross merge has no single honest base).

    Returns:
        The full hash of the single merge-base commit.

    Raises:
        ValueError: ``repo`` is not a repository, or any of the above.
    """
    main = resolve_revision(repo, MAIN_REF)
    if _run_git(repo, "rev-parse", "--verify", "--quiet", "refs/tags/main").returncode == 0:
        raise ValueError(f"'main' is ambiguous in {repo}: both a branch and a tag are named main")
    head = resolve_revision(repo, "HEAD")
    completed = _run_git(repo, "merge-base", "--all", main, head)
    bases = completed.stdout.decode("utf-8", "replace").split()
    if completed.returncode != 0 or not bases:
        message = completed.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"main and HEAD share no merge-base in {repo}: {message}")
    if len(bases) > 1:
        raise ValueError(f"main and HEAD have {len(bases)} merge-bases in {repo}; refusing to pick")
    return bases[0]


def git_show(repo: Path, rev: str, path: str) -> bytes | None:
    """Return ``rev:path`` from ``repo``, or ``None`` when the file is absent.

    ``None`` means the revision is good and the path is simply not in it, so
    there is nothing to compare and a bootstrap is the honest answer — never a
    silent PASS for a repository or revision that could not be read.

    Args:
        repo: The git repository.
        rev: A revision that must resolve to a commit.
        path: The path inside the repository.

    Returns:
        The file's bytes at that revision, or ``None`` if it is not there.

    Raises:
        ValueError: The revision does not resolve, ``repo`` is not a repository,
            or git failed for any other reason.
    """
    resolve_revision(repo, rev)
    object_spec = f"{rev}:{path}"
    completed = _run_git(repo, "show", object_spec)
    if completed.returncode == 0:
        return completed.stdout
    message = completed.stderr.decode("utf-8", "replace").strip()
    # The revision is known good by now, so "not in that revision" is the only
    # honest reading of these two messages.
    if "does not exist in" in message or "exists on disk, but not in" in message:
        return None
    raise ValueError(f"git show {object_spec} failed in {repo}: {message}")


def _decode_ledger(raw: bytes) -> dict:
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"ledger is not UTF-8 TOML: {exc}") from exc


def parse_ledger_bytes(raw: bytes) -> dict[str, dict[str, object]]:
    """Parse ledger bytes into ``{block_key: table}``, keyed by kind + id.

    The key is the kind and id together, so a ``[[source]]`` and an
    ``[[equation]]`` can never collide and both are compared by identity rather
    than by position: reordering blocks is not an edit, and the append-only
    writer never reorders anyway.

    Raises:
        ValueError: The bytes are not a TOML document this ledger understands.
    """
    data = _decode_ledger(raw)

    blocks: dict[str, dict[str, object]] = {}
    for kind in ("source", "equation"):
        tables = data.get(kind, [])
        if not isinstance(tables, list):
            raise ValueError(f"ledger: {kind!r} must be an array of tables")
        for index, table in enumerate(tables):
            if not isinstance(table, dict):
                raise ValueError(f"ledger: {kind} #{index} is not a table")
            identifier = table.get("id")
            if not isinstance(identifier, str) or not identifier:
                raise ValueError(f"ledger: {kind} #{index} has no string id")
            key = f"{kind}:{identifier}"
            if key in blocks:
                raise ValueError(f"ledger: duplicate block {key!r}")
            blocks[key] = table
    return blocks


def _check_equation_files(root, source, equation, pdf_path, png_path, verdicts):
    if not pdf_path.is_file():
        verdicts.append(_fail("pdf", f"{pdf_path} is missing"))
    else:
        verdicts.append(
            _pass("pdf")
            if sources.sha256_bytes(pdf_path.read_bytes()) == equation.pdf_sha256
            else _fail("pdf", f"{pdf_path} no longer hashes to {equation.pdf_sha256}")
        )

    if not png_path.is_file():
        verdicts.append(_fail("png", f"{png_path} is missing"))
    else:
        verdicts.append(
            _pass("png")
            if sources.sha256_bytes(png_path.read_bytes()) == equation.png_sha256
            else _fail("png", f"{png_path} no longer hashes to {equation.png_sha256}")
        )

    symbols_path = root / equation.symbols_path
    if not symbols_path.is_file():
        verdicts.append(_fail("symbols", f"{symbols_path} is missing"))
    else:
        verdicts.append(
            _pass("symbols")
            if sources.sha256_bytes(symbols_path.read_bytes()) == equation.symbols_sha256
            else _fail("symbols", f"{symbols_path} no longer hashes to {equation.symbols_sha256}")
        )


def _receipt_hash_drift(equation, receipt):
    # Tool drift is a distinct question from tampering. Recompute the hashes from
    # the ledger bytes and compare them with the receipt; if the tools changed,
    # a mismatching hash is ambiguous (drift vs edit), never a plain FAIL.
    receipt_tools = receipt.payload.get("tool_versions")
    current_tools = equations.tool_versions()
    tool_drift = receipt_tools != current_tools
    computed_latex_sha = sources.sha256_bytes(equation.latex.encode("utf-8"))
    computed_srepr_sha = equations.canonical_sha256(equation.sympy_srepr)
    hash_disagreements = [
        key
        for key, expected in (
            ("latex_sha256", computed_latex_sha),
            ("sympy_srepr_sha256", computed_srepr_sha),
        )
        if receipt.payload.get(key) != expected
    ]
    return receipt_tools, tool_drift, hash_disagreements


def _compare_approved_fields(equation, receipt, tool_drift, hash_disagreements, verdicts):
    field_checks = (
        ("equation_id", equation.id),
        ("approver", equation.approved_by),
        ("approved_at", equation.approved_at),
        ("pdf_sha256", equation.pdf_sha256),
        ("png_sha256", equation.png_sha256),
        ("latex", equation.latex),
        ("sympy_srepr", equation.sympy_srepr),
        ("symbols_sha256", equation.symbols_sha256),
    )
    disagreements = []
    for key, expected in field_checks:
        if receipt.payload.get(key) != expected:
            disagreements.append(key)
    if receipt.payload.get("page") != equation.page:
        disagreements.append("page")
    # Crop fields must agree both ways: a crop stripped from the ledger, or one
    # added to it, is a disagreement. A legacy pair carries none on either side.
    crop_bbox = None if equation.crop_bbox is None else list(equation.crop_bbox)
    for key, expected in (
        ("crop_bbox", crop_bbox),
        ("crop_scale", equation.crop_scale),
        ("crop_sha256", equation.crop_sha256),
    ):
        if receipt.payload.get(key) != expected:
            disagreements.append(key)
    if not tool_drift:
        disagreements.extend(hash_disagreements)
    verdicts.append(
        _pass("receipt-fields")
        if not disagreements
        else _fail(
            "receipt-fields", "receipt disagrees with the ledger on: " + ", ".join(disagreements)
        )
    )


def _report_tool_drift(tool_drift, hash_disagreements, verdicts):
    if tool_drift and hash_disagreements:
        verdicts.append(
            _indeterminate(
                "tool-versions",
                "tool drift and recomputed hash mismatch on "
                + ", ".join(hash_disagreements)
                + "; cannot distinguish drift from tampering",
            )
        )
    elif tool_drift:
        verdicts.append(
            Verdict(
                check="tool-versions",
                status=PASS,
                reason="tool_versions_mismatch; recomputed hashes still match",
            )
        )
    else:
        verdicts.append(_pass("tool-versions"))


def _check_canonical_symbols(equation, verdicts):
    # The equation must still canonicalise to the stored form. This is the check
    # that catches an edit to `latex` that also rewrote `sympy_srepr` by hand:
    # both would have to move together, and only the parser can say they do.
    try:
        form = equations.canonicalise(equation.latex)
    except equations.EquationError as exc:
        verdicts.append(_fail("canonical", str(exc)))
    else:
        verdicts.append(
            _pass("canonical")
            if form.srepr == equation.sympy_srepr
            else _fail("canonical", f"latex now canonicalises to {form.srepr}")
        )
        # The declared-symbol check reads the same parse, so a symbol that
        # appeared in the LaTeX but not in the table has no unit and no meaning.
        declared = {name for name, _unit in equation.symbols}
        undeclared = sorted(set(form.free_symbols) - declared)
        verdicts.append(
            _pass("declared")
            if not undeclared
            else _fail("declared", "symbol(s) no longer declared: " + ", ".join(undeclared))
        )


def _audit_receipt(equation, receipt, receipt_path, pdf_path, source, verdicts):
    verdicts.append(
        _pass("receipt-bytes")
        if receipt.sha256 == equation.receipt_sha256
        else _fail("receipt-bytes", f"{receipt_path} changed since it was recorded")
    )
    verdicts.append(_signature_verdict("receipt-signature", receipt))

    receipt_tools, tool_drift, hash_disagreements = _receipt_hash_drift(equation, receipt)

    _compare_approved_fields(equation, receipt, tool_drift, hash_disagreements, verdicts)

    _report_tool_drift(tool_drift, hash_disagreements, verdicts)

    if equation.crop_bbox is not None:
        verdicts.append(_crop_verdict(pdf_path, source.stored_page, equation, receipt_tools))

    _check_canonical_symbols(equation, verdicts)


def verify_equation(root: Path, equation: sources.EquationRecord) -> list[Verdict]:
    """Recompute everything one approved equation claims, and compare.

    The checks are independent and all of them run, so a report names every
    disagreement rather than the first. Each one answers a different question:

    * do the source's stored PDF and render still hash to the recorded digests?
    * does the symbol table on disk still hash to what was approved?
    * does the receipt still hash to what the ledger recorded?
    * does the receipt agree with the ledger entry, field by field?
    * does ``latex`` still canonicalise to ``sympy_srepr``?

    Args:
        root: The corpus root.
        equation: The ledger entry to verify.

    Returns:
        One verdict per check, in a fixed order. Empty input is impossible; an
        empty list means something went wrong upstream.
    """
    store = sources.SourceStore(root)
    verdicts: list[Verdict] = []

    source = store.find(equation.source)
    if source is None:
        return [_fail("source", f"source {equation.source!r} is not in the ledger")]
    if source.kind != "local_pdf":
        return [_fail("source", f"source {equation.source!r} is {source.kind!r}, not local_pdf")]

    pdf_path = root / str(source.pdf_path)
    png_path = root / str(source.png_path)
    _check_equation_files(root, source, equation, pdf_path, png_path, verdicts)

    receipt_path = root / equation.receipt_path
    try:
        receipt = receipts_module.load_receipt(receipt_path)
    except receipts_module.ReceiptError as exc:
        verdicts.append(_fail("receipt", str(exc)))
        return verdicts

    _audit_receipt(equation, receipt, receipt_path, pdf_path, source, verdicts)
    return verdicts


def _signature_verdict(check: str, receipt: receipts_module.ReceiptRecord) -> Verdict:
    """FAIL for an unsigned or tampered receipt; INDETERMINATE when no key can judge it."""
    try:
        receipts_module.check_mac(receipt)
    except receipts_module.ReceiptKeyError as exc:
        return _indeterminate(check, f"approval not attested: {exc}")
    except receipts_module.ReceiptError as exc:
        return _fail(check, f"approval not attested: {exc}")
    return _pass(check)


def _crop_verdict(
    pdf_path: Path, page: int | None, equation: sources.EquationRecord, receipt_tools: object
) -> Verdict:
    """Re-render the crop from the PDF on disk and compare; never read a stored PNG.

    ``page`` is the equation's page as numbered in the stored file (see
    ``SourceRecord.stored_page``): 1 when only that page was kept.

    Only the renderer's version can change crop bytes, so only a renderer
    drift turns a mismatch into INDETERMINATE; any other mismatch is a FAIL.
    """
    if not pdf_path.is_file():
        return _fail("crop", f"{pdf_path} is missing")
    try:
        crop = pdf.render_region(
            pdf_path.read_bytes(),
            page,
            bbox=equation.crop_bbox,
            scale=equation.crop_scale,
        )
    except pdf.PdfError as exc:
        return _fail("crop", str(exc))
    if crop.sha256 == equation.crop_sha256:
        return _pass("crop")
    recorded = receipt_tools.get(pdf.CROP_RENDERER) if isinstance(receipt_tools, dict) else None
    if recorded != equations.tool_versions().get(pdf.CROP_RENDERER):
        return _indeterminate(
            "crop", "the renderer changed since approval and the re-rendered crop differs"
        )
    return _fail("crop", f"re-rendered crop hashes to {crop.sha256}, not {equation.crop_sha256}")


def _compare_blocks(root, previous, current):
    verdicts: list[Verdict] = []
    for key, before in previous.items():
        after = current.get(key)
        check = f"block {key}"
        if after is None:
            verdicts.append(_fail(check, "block was removed from the ledger"))
            continue
        if after == before:
            verdicts.append(_pass(check))
            continue
        verdicts.append(_edited_block_verdict(root, key, before, after))

    added = sorted(set(current) - set(previous))
    verdicts.extend(_appended_block_verdict(root, key, current[key]) for key in added)
    return verdicts


def _compare_ledger_bytes(store, base_raw, base, path, root):
    try:
        current = parse_ledger_bytes(store.path.read_bytes())
    except ValueError as exc:
        return [_fail("ledger", str(exc))]
    try:
        previous = parse_ledger_bytes(base_raw)
    except ValueError as exc:
        return [_indeterminate("base", f"{base}:{path} is not a usable ledger: {exc}")]

    return _compare_blocks(root, previous, current)


def verify_ledger(
    root: Path,
    *,
    repo: Path,
    base: str | None = None,
    path: str = "sources.toml",
) -> list[Verdict]:
    """Compare the current ledger with its Base B copy from git.

    New blocks are allowed — appending is what the ledger is for — but a new
    equation block passes only with a signed receipt that agrees with it, since
    an equation is an approval and an unsigned receipt proves no human made it.
    A block present in both that differs is a failure **unless** a signed
    approval receipt covers the new form: the receipt is the human decision, so
    a change it authorises is a legitimate re-approval rather than tampering.

    Args:
        root: The corpus root holding ``sources.toml``.
        repo: The git repository to read the base revision from.
        base: ``None`` (the CLI's only mode) derives :func:`protected_base`
            after the local checks, so a missing or tampered ledger is still a
            FAIL without git. A revision string is a library/test seam only.
        path: The ledger's path inside ``repo``.

    Returns:
        One verdict per compared block, plus the summary verdict.
    """
    store = sources.SourceStore(root)
    if not store.path.is_file():
        return [_fail("ledger", f"{store.path} is missing")]

    try:
        store._verify_manifest()
    except sources.SourceStoreError as exc:
        return [_fail("manifest", str(exc))]

    try:
        if base is None:
            base = protected_base(repo)
        base_raw = git_show(repo, base, path)
    except ValueError as exc:
        return [_indeterminate("base", str(exc))]
    if base_raw is None:
        return [_pass("base"), _pass("ledger")]

    return _compare_ledger_bytes(store, base_raw, base, path, root)


def _appended_block_verdict(root: Path, key: str, after: dict[str, object]) -> Verdict:
    """A new source needs no receipt; a new equation needs a signed one that agrees."""
    check = f"appended {key}"
    if not key.startswith("equation:"):
        return _pass(check)
    receipt = _signed_receipt(root, check, key, after)
    if isinstance(receipt, Verdict):
        return receipt
    disagreeing = _disagreeing_fields(receipt, after)
    if disagreeing:
        return _fail(check, "the receipt disagrees with the block on: " + ", ".join(disagreeing))
    return _pass(check)


def _receipt_key(field: str) -> str:
    return _RECEIPT_ALIASES.get(field, field)


def _disagreeing_fields(
    receipt: receipts_module.ReceiptRecord, block: dict[str, object]
) -> list[str]:
    """Block fields the receipt carries with a different value."""
    return sorted(
        name
        for name, value in block.items()
        if name not in _RECEIPT_BOOKKEEPING
        and _receipt_key(name) in receipt.payload
        and receipt.payload[_receipt_key(name)] != value
    )


def _signed_receipt(
    root: Path, check: str, key: str, block: dict[str, object]
) -> receipts_module.ReceiptRecord | Verdict:
    """Load the block's receipt and prove it is the signed approval of this block.

    Returns the receipt, or the failing verdict: no receipt named, an unusable
    file, a digest or equation id that does not match, or a missing or invalid
    ``mac`` (INDETERMINATE when the key itself is unavailable).
    """
    receipt_path = block.get("receipt_path")
    if not isinstance(receipt_path, str) or not receipt_path:
        return _fail(check, "the block names no receipt")
    try:
        receipt = receipts_module.load_receipt(root / receipt_path)
    except receipts_module.ReceiptError as exc:
        return _fail(check, f"the block has no usable receipt: {exc}")
    if block.get("receipt_sha256") != receipt.sha256:
        return _fail(check, "the block names a receipt digest that does not match the receipt file")
    if receipt.payload.get("equation_id") != key.partition(":")[2]:
        return _fail(check, "the receipt approves a different equation")
    signature = _signature_verdict(check, receipt)
    return receipt if signature.ok else signature


def _edited_block_verdict(
    root: Path,
    key: str,
    before: dict[str, object],
    after: dict[str, object],
) -> Verdict:
    """Decide whether an edited block is covered by an approval receipt."""
    if not key.startswith("equation:"):
        return _fail(
            f"block {key}",
            "an existing source block changed and no approval receipt can cover a source",
        )
    receipt = _signed_receipt(root, f"block {key}", key, after)
    if isinstance(receipt, Verdict):
        return receipt

    # A receipt covers a block only if it can account for **every** field the
    # block claims. Two ways a field fails to be covered, and both fail closed:
    #
    # * the receipt carries the field and disagrees with the block;
    # * the receipt does not carry the field at all, so it says nothing about it
    #   and cannot authorise a change to it. Such a field must still equal its
    #   base value — approval of an equation is not a licence to edit the fields
    #   the receipt never mentioned.
    #
    # Treating an unmentioned field as "in agreement" (a ``dict.get`` default) is
    # exactly the hole this closes: it would let any field the receipt omits be
    # rewritten without failing Base B.
    disagreeing = _disagreeing_fields(receipt, after)
    edited_unmentioned = sorted(
        name
        for name, value in after.items()
        if name not in _RECEIPT_BOOKKEEPING
        and _receipt_key(name) not in receipt.payload
        and before.get(name) != value
    )

    if disagreeing:
        return _fail(
            f"block {key}", "the receipt disagrees with the block on: " + ", ".join(disagreeing)
        )
    if edited_unmentioned:
        return _fail(
            f"block {key}",
            "field(s) the receipt does not cover were edited: " + ", ".join(edited_unmentioned),
        )
    return _pass(f"block {key}")
