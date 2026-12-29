"""The append-only source store: ``<root>/sources.toml`` plus the paper tree.

Two responsibilities, both deterministic:

* **Naming.** An external id (``arxiv:2404.03647``) becomes a *safe* directory
  name. Nothing the user types reaches the filesystem verbatim: the id is
  reduced to a fixed alphabet, so a hostile id such as ``arxiv:../../etc``
  cannot escape ``<root>``.
* **Recording.** Each ingested paper appends one ``[[source]]`` block to
  ``sources.toml``. Existing blocks are never rewritten or reordered — the file
  is the provenance ledger, and a ledger you can rewrite is not evidence.

The file is read with :mod:`tomllib` and written by hand: TOML's grammar for
what is stored here is small (strings and string arrays), and a hand-written
writer keeps the output byte-stable across Python versions and avoids a
dependency for one file format.

**Append means append.** ``append`` never re-serialises the file: it reads the
existing bytes, verifies they still hash to what the manifest recorded, and
writes ``old_bytes + new_block`` to a temporary file in the same directory,
then ``os.replace``s it into place. A reader therefore never sees a partial
ledger, and the prefix is byte-identical by construction rather than by
re-parsing.

**The manifest is a tamper check, not a second copy.** ``sources.toml.sha256``
holds the SHA-256 of the ledger's bytes. It is rewritten atomically *after* the
ledger on every append, and it is verified *before* every read and append: if it
exists and disagrees, the store fails closed. Deleting the manifest is not
tampering to hide — a missing manifest is simply an unverified ledger — but an
existing manifest that does not match means the ledger changed behind the
store's back, and a provenance log that can be edited silently is not evidence.
"""

from __future__ import annotations

import datetime as dt
import os
import tomllib
from pathlib import Path

from .source_records import _BACKSLASH as _BACKSLASH
from .source_records import _CONTROL_MAX as _CONTROL_MAX
from .source_records import _CORE_KEYS as _CORE_KEYS
from .source_records import _CROP_KEYS as _CROP_KEYS
from .source_records import _DEL as _DEL
from .source_records import _DIGITS as _DIGITS
from .source_records import _EQUATION_KEYS as _EQUATION_KEYS
from .source_records import _ESCAPES as _ESCAPES
from .source_records import _LABEL_PATTERN as _LABEL_PATTERN
from .source_records import _PDF_KEYS as _PDF_KEYS
from .source_records import _QUOTE as _QUOTE
from .source_records import _SAFE_ID_COLLAPSE as _SAFE_ID_COLLAPSE
from .source_records import _SAFE_ID_UNSAFE as _SAFE_ID_UNSAFE
from .source_records import _SYMBOL_KEYS as _SYMBOL_KEYS
from .source_records import _TEX_KEYS as _TEX_KEYS
from .source_records import SOURCE_KINDS as SOURCE_KINDS
from .source_records import EquationRecord as EquationRecord
from .source_records import SourceExistsError as SourceExistsError
from .source_records import SourceRecord as SourceRecord
from .source_records import SourceStoreError as SourceStoreError
from .source_records import SymbolEntry as SymbolEntry
from .source_records import _require_digest as _require_digest
from .source_records import _require_text as _require_text
from .source_records import _toml_string as _toml_string
from .source_records import _toml_string_array as _toml_string_array
from .source_records import _validate_crop_fields as _validate_crop_fields
from .source_records import _validate_local_pdf as _validate_local_pdf
from .source_records import _validate_symbol_pairs as _validate_symbol_pairs
from .source_records import extract_labels as extract_labels
from .source_records import safe_paper_id as safe_paper_id
from .source_records import sha256_bytes as sha256_bytes
from .source_records import sha256_text as sha256_text
from .source_records import toml_string as toml_string
from .source_records import toml_string_array as toml_string_array

__all__ = [
    "MANIFEST_SUFFIX",
    "SOURCE_KINDS",
    "EquationRecord",
    "SourceExistsError",
    "SourceRecord",
    "SourceStore",
    "SourceStoreError",
    "SymbolEntry",
    "extract_labels",
    "now_utc",
    "safe_paper_id",
    "sha256_bytes",
    "sha256_text",
    "toml_string",
    "toml_string_array",
    "write_atomic",
]

_HEADER = "# c5t-paper provenance ledger. Append-only: never rewrite a block." + chr(10)

_EMPTY_LEDGER = _HEADER + chr(10)

#: Suffix of the ledger's tamper-check manifest: the SHA-256 of its bytes.
MANIFEST_SUFFIX = ".sha256"


def _write_atomic(path: Path, data: bytes) -> None:
    """Replace ``path`` with ``data`` so no reader ever sees a partial file.

    The temporary file lives in the same directory as the target, because
    ``os.replace`` is only atomic within one filesystem. It is written and
    flushed before the rename, so the bytes are on disk when the name changes.
    """
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f".{path.name}.{os.getpid()}.tmp"
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        # A half-written temp file is litter, never a ledger; drop it so a later
        # run cannot confuse it with state.
        temporary.unlink(missing_ok=True)
        raise


def _source_kind(self, table, index):
    if not isinstance(table, dict):
        raise SourceStoreError(f"{self.path}: source #{index} is not a table")
    for required in ("id", "kind", "title", "added_at", "labels"):
        if required not in table:
            raise SourceStoreError(f"{self.path}: source #{index} is missing {required}")
    kind = table["kind"]
    if kind not in SOURCE_KINDS:
        allowed = ", ".join(sorted(SOURCE_KINDS))
        raise SourceStoreError(
            f"{self.path}: source #{index}: unknown kind {kind!r}; expected one of: {allowed}"
        )
    return kind


def _read_symbol_pairs(self, table, index):
    raw_symbols = table["symbols"]
    if not isinstance(raw_symbols, list):
        raise SourceStoreError(
            f"{self.path}: equation #{index} symbols must be an array of [name, unit] pairs"
        )
    pairs: list[tuple[str, str]] = []
    for entry in raw_symbols:
        if not (isinstance(entry, list) and len(entry) == 2):
            raise SourceStoreError(
                f"{self.path}: equation #{index} symbols must be [name, unit] pairs"
            )
        pairs.append((entry[0], entry[1]))
    return pairs


def _check_equation_keys(self, table, index):
    if not isinstance(table, dict):
        raise SourceStoreError(f"{self.path}: equation #{index} is not a table")
    expected = set(_EQUATION_KEYS)
    missing = sorted(expected - set(table))
    if missing:
        raise SourceStoreError(f"{self.path}: equation #{index} is missing {', '.join(missing)}")
    unknown = sorted(set(table) - expected - set(_CROP_KEYS))
    if unknown:
        raise SourceStoreError(
            f"{self.path}: equation #{index} has unknown key(s) {', '.join(unknown)}"
        )


def _validate_source_keys(self, table, index, kind):
    # The allowed key set depends on the kind, so the unknown-key check can
    # only run once the kind is known. A ``local_pdf`` block carrying
    # ``tex_sha256`` is exactly the mix this refuses.
    expected = set(_CORE_KEYS) | set(_PDF_KEYS if kind == "local_pdf" else _TEX_KEYS)
    missing = sorted(expected - set(table))
    if missing:
        raise SourceStoreError(f"{self.path}: source #{index} is missing {', '.join(missing)}")
    optional = {"provider", "cut_from_sha256"} if kind == "local_pdf" else set()
    unknown = sorted(set(table) - expected - optional)
    if unknown:
        raise SourceStoreError(
            f"{self.path}: source #{index} has unknown key(s) {', '.join(unknown)}"
        )
    return optional


class SourceStore:
    """``<root>/sources.toml`` and the ``<root>/papers/`` tree it describes."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.path = self.root / "sources.toml"
        self.manifest_path = self.root / f"sources.toml{MANIFEST_SUFFIX}"

    # ---- manifest --------------------------------------------------------

    def _verify_manifest(self) -> None:
        """Fail closed when the ledger no longer matches its manifest.

        A ledger without its manifest is not "unverified"; it is a ledger whose
        integrity cannot be established, and every read or append would launder
        an edit into provenance. Only the bootstrap state -- neither file exists
        -- is accepted. An *existing* manifest that disagrees is also a hard
        failure.
        """
        if not self.path.is_file():
            if self.manifest_path.is_file():
                raise SourceStoreError(
                    f"{self.manifest_path} exists but {self.path} does not: the ledger was deleted"
                )
            return
        if not self.manifest_path.is_file():
            raise SourceStoreError(
                f"{self.path} exists without {self.manifest_path}: "
                "the ledger is present but its integrity cannot be verified"
            )
        expected = self.manifest_path.read_text(encoding="ascii").strip()
        actual = sha256_bytes(self.path.read_bytes())
        if expected != actual:
            raise SourceStoreError(
                f"{self.path} does not match its manifest {self.manifest_path}: "
                "the ledger was modified outside the store"
            )

    def _write_manifest(self) -> None:
        """Atomically record the ledger's current digest."""
        digest = sha256_bytes(self.path.read_bytes())
        _write_atomic(self.manifest_path, (digest + chr(10)).encode("ascii"))

    # ---- reading ---------------------------------------------------------

    def _parse(self) -> dict[str, object]:
        """Read and TOML-parse the ledger, after proving it matches its manifest.

        One parse feeds every reader, so ``read`` and ``read_equations`` cannot
        disagree about the same file, and an unknown top-level key is reported
        once, in one place.
        """
        if not self.path.is_file():
            # A manifest with no ledger is a contradiction worth reporting.
            self._verify_manifest()
            return {}
        self._verify_manifest()
        try:
            with self.path.open("rb") as handle:
                data = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise SourceStoreError(f"{self.path} is not valid TOML: {exc}") from exc

        unknown = sorted(set(data) - {"source", "equation"})
        if unknown:
            raise SourceStoreError(
                f"{self.path} has unknown top-level key(s): {', '.join(unknown)}"
            )
        return data

    def _array(self, data: dict[str, object], key: str) -> list[object]:
        """Fetch one array-of-tables, refusing a value of the wrong shape."""
        raw = data.get(key, [])
        if not isinstance(raw, list):
            raise SourceStoreError(f"{self.path}: {key!r} must be an array of tables")
        return raw

    def read(self) -> list[SourceRecord]:
        """Parse the ``[[source]]`` blocks. A missing file is an empty ledger."""
        data = self._parse()
        records = [
            self._record_from_table(table, index)
            for index, table in enumerate(self._array(data, "source"))
        ]
        seen: set[str] = set()
        for record in records:
            if record.id in seen:
                raise SourceStoreError(f"{self.path}: duplicate source id {record.id!r}")
            seen.add(record.id)
        return records

    def _record_from_table(self, table: object, index: int) -> SourceRecord:
        """Validate one parsed ``[[source]]`` table into a :class:`SourceRecord`."""
        kind = _source_kind(self, table, index)

        optional = _validate_source_keys(self, table, index, kind)
        labels = table["labels"]
        if not isinstance(labels, list) or not all(isinstance(item, str) for item in labels):
            raise SourceStoreError(f"{self.path}: source #{index} labels must be a list of strings")

        shared: dict[str, object] = {
            "id": table["id"],
            "kind": kind,
            "title": table["title"],
            "added_at": table["added_at"],
            "labels": tuple(labels),
        }
        if kind == "local_pdf":
            shared.update({name: table[name] for name in _PDF_KEYS})
            shared.update({name: table[name] for name in optional if name in table})
        else:
            shared.update({name: table[name] for name in _TEX_KEYS})
        try:
            return SourceRecord(**shared)  # type: ignore[arg-type]
        except SourceStoreError as exc:
            raise SourceStoreError(f"{self.path}: source #{index}: {exc}") from exc

    def read_equations(self) -> list[EquationRecord]:
        """Parse the ``[[equation]]`` blocks, in ledger order.

        Equations live in the same file as their sources because they are the
        same artifact: Base B compares one file, and an approval that could be
        checked only by reading a second ledger would be checkable half the time.
        """
        data = self._parse()
        records = [
            self._equation_from_table(table, index)
            for index, table in enumerate(self._array(data, "equation"))
        ]
        seen: set[str] = set()
        for record in records:
            if record.id in seen:
                raise SourceStoreError(f"{self.path}: duplicate equation id {record.id!r}")
            seen.add(record.id)
        return records

    def _equation_from_table(self, table: object, index: int) -> EquationRecord:
        """Validate one parsed ``[[equation]]`` table into an :class:`EquationRecord`."""
        _check_equation_keys(self, table, index)
        crop_bbox = table.get("crop_bbox")

        pairs = _read_symbol_pairs(self, table, index)

        try:
            return EquationRecord(
                id=table["id"],
                source=table["source"],
                label=table["label"],
                latex=table["latex"],
                sympy_srepr=table["sympy_srepr"],
                sympy_latex=table["sympy_latex"],
                page=table["page"],
                symbols=tuple(pairs),
                symbols_path=table["symbols_path"],
                symbols_sha256=table["symbols_sha256"],
                pdf_sha256=table["pdf_sha256"],
                png_sha256=table["png_sha256"],
                approved_by=table["approved_by"],
                approved_at=table["approved_at"],
                receipt_path=table["receipt_path"],
                receipt_sha256=table["receipt_sha256"],
                crop_bbox=crop_bbox,
                crop_scale=table.get("crop_scale"),
                crop_sha256=table.get("crop_sha256"),
            )
        except SourceStoreError as exc:
            raise SourceStoreError(f"{self.path}: equation #{index}: {exc}") from exc

    def ids(self) -> set[str]:
        """Every source id already recorded, for the duplicate check."""
        return {record.id for record in self.read()}

    def equation_ids(self) -> set[str]:
        """Every equation id already recorded, for the duplicate check."""
        return {record.id for record in self.read_equations()}

    def find(self, source_id: str) -> SourceRecord | None:
        """Return the source record for ``source_id``, or ``None``."""
        for record in self.read():
            if record.id == source_id:
                return record
        return None

    # ---- writing ---------------------------------------------------------

    def append(self, record: SourceRecord) -> None:
        """Append one ``[[source]]`` block; never touch what is already there.

        The existing bytes are read once, verified against the manifest, and
        reused verbatim as the prefix of the new file: nothing is re-serialised
        and no byte of an old block is rewritten. The whole ledger then goes to a
        sibling temporary file and is renamed over the old one, so a reader sees
        the old ledger or the new one and never a half-written file.

        Args:
            record: The provenance row to add. Its ``id`` must be new.

        Raises:
            SourceExistsError: ``record.id`` is already in the ledger.
            SourceStoreError: The ledger is malformed, or its manifest disagrees.
        """
        if record.id in self.ids():
            raise SourceExistsError(f"source {record.id!r} is already recorded in {self.path}")
        self._append_block(record.to_toml_block())

    def append_equation(self, record: EquationRecord) -> None:
        """Append one **approved** ``[[equation]]`` block; fail closed otherwise.

        The gate is here and not only in the CLI: an equation block carries
        ``approved_by``/``approved_at``/``receipt_sha256``, and a block that
        reached the ledger without an approval would be a locked entry nobody
        signed. The constructor already requires those fields, so this check is
        about *state*: the source must exist and be a PDF source, the page must
        be the source's page, and the digests must be the source's digests. An
        equation attached to a page the reviewer never saw is not approved.

        Raises:
            SourceExistsError: The equation id is already in the ledger.
            SourceStoreError: The source is missing/not a PDF, the page or the
                digests disagree with the source record, or the ledger is
                malformed.
        """
        self.check_equation_source(record)
        if record.id in self.equation_ids():
            raise SourceExistsError(f"equation {record.id!r} is already recorded in {self.path}")
        self._append_block(record.to_toml_block())

    def check_equation_source(self, record: EquationRecord) -> None:
        """Refuse an equation whose source, page or digests disagree with the ledger."""
        source = self.find(record.source)
        if source is None:
            raise SourceStoreError(
                f"equation {record.id!r} names source {record.source!r}, "
                f"which is not recorded in {self.path}"
            )
        if source.kind != "local_pdf":
            raise SourceStoreError(
                f"equation {record.id!r} needs a local_pdf source; "
                f"{record.source!r} is {source.kind!r}"
            )
        if record.page != source.page:
            raise SourceStoreError(
                f"equation {record.id!r} is on page {record.page}, "
                f"but source {record.source!r} rendered page {source.page}"
            )
        if record.pdf_sha256 != source.pdf_sha256:
            raise SourceStoreError(
                f"equation {record.id!r} names pdf_sha256 {record.pdf_sha256}, "
                f"but source {record.source!r} recorded {source.pdf_sha256}"
            )
        if record.png_sha256 != source.png_sha256:
            raise SourceStoreError(
                f"equation {record.id!r} names png_sha256 {record.png_sha256}, "
                f"but source {record.source!r} recorded {source.png_sha256}"
            )

    def _append_block(self, block: str) -> None:
        """Append one already-rendered block, atomically, after the manifest check.

        ``append`` and ``append_equation`` differ only in what they validate
        before getting here; the byte discipline is identical, and one
        implementation is the reason a reader never sees a partial ledger.
        """
        self.root.mkdir(parents=True, exist_ok=True)
        existing = self.path.read_bytes() if self.path.is_file() else b""

        if not existing.strip():
            # An absent or whitespace-only ledger gets the header. There is no
            # meaningful content in those bytes to preserve.
            prefix = b""
            separator = _EMPTY_LEDGER.encode("utf-8")
        else:
            prefix = existing
            # Blocks are separated by one blank line. Add only what is missing,
            # so the old bytes stay an exact prefix instead of being rewritten.
            if existing.endswith(b"\n\n"):
                separator = b""
            elif existing.endswith(b"\n"):
                separator = b"\n"
            else:
                separator = b"\n\n"

        payload = prefix + separator + block.encode("utf-8")
        _write_atomic(self.path, payload)
        self._write_manifest()

    def paper_dir(self, source_id: str) -> Path:
        """``<root>/papers/<safe-id>`` — the directory a paper's files live in."""
        return self.root / "papers" / safe_paper_id(source_id)

    def store_tex(self, source_id: str, tex_text: str, *, filename: str = "main.tex") -> Path:
        """Write ``tex_text`` as ``main.tex`` under the paper's directory.

        The path is composed from :func:`safe_paper_id`, so no caller-supplied
        text ever becomes a path segment.
        """
        directory = self.paper_dir(source_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / filename
        # newline="" writes the text exactly as hashed, with no platform
        # translation: the file on disk is the bytes the digest describes.
        with target.open("w", encoding="utf-8", newline="") as handle:
            handle.write(tex_text)
        return target

    def store_pdf(self, source_id: str, raw: bytes) -> Path:
        """Write the PDF's raw bytes as ``source.pdf`` under the paper's dir."""
        directory = self.paper_dir(source_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "source.pdf"
        write_atomic(target, raw)
        return target

    def store_png(self, source_id: str, page: int, raw: bytes) -> Path:
        """Write a page render as ``page-<N>.png`` under the paper's dir.

        The name carries the page so a corpus can hold several pages of one
        paper without a second manifest: the file name *is* the page number.
        """
        directory = self.paper_dir(source_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"page-{page}.png"
        write_atomic(target, raw)
        return target

    def relative_path(self, path: Path) -> str:
        """Render a stored file's path relative to the root, POSIX-style."""
        return self.relative_tex_path(path)

    def relative_tex_path(self, tex_file: Path) -> str:
        """Render a stored file's path relative to the root, POSIX-style.

        A ledger should be readable on any machine, so the stored path is
        relative and uses a forward slash rather than the local separator.
        """
        try:
            relative = tex_file.resolve().relative_to(self.root.resolve())
        except ValueError:
            return tex_file.as_posix()
        return relative.as_posix()


#: Public aliases: :mod:`c5t.verification.packs.paper.equations` writes TOML and atomic files
#: with the same primitives, and one implementation is the point — a second
#: hand-rolled writer is a second way to get escaping wrong.
write_atomic = _write_atomic


def now_utc() -> str:
    """Timestamp for ``added_at``: UTC, second precision, ``Z`` suffix."""
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
