"""Fetching an arXiv e-print and turning its bytes into one ``.tex`` source.

This module is deliberately transport-shaped: one function performs the HTTP
request (and takes the opener as an argument, so a test can hand in a fake
without patching anything), and a second function turns whatever came back into
a :class:`FetchedSource`.

The e-print endpoint answers with one of three bodies:

* a gzipped tarball (the usual case, served without a useful filename),
* a plain ``.tex`` file (single-file submissions),
* an HTML page — an error or a consent wall. HTML is *never* an e-print and is
  rejected explicitly, because silently "ingesting" a login page is how a
  pipeline ends up with nonsense in its corpus.

Two boundaries are hardened here, because both cross into untrusted data:

**The transport.** An id is matched against arXiv's two id grammars before any
request is made, the request carries a timeout, the body is read in chunks
against a byte ceiling, and the *final* URL — after any redirect — must still be
``https`` on an arXiv host with no embedded credentials. A redirect to another
host is exactly how a fetch silently stops being about arXiv.

**The archive.** An e-print tar is parsed in memory, never extracted, but a
member is still untrusted: a symlink, hardlink, device or fifo is refused by
name before any selection, alongside absolute and ``..`` names; only a regular
file can be the paper. Member count, total declared unpacked size, the chosen
``.tex`` size and the bytes read from it are all bounded, so a tar bomb hits a
stated limit instead of this process's memory.

The hash of what was fetched is the hash of the **raw bytes as received** — the
tar or the ``.tex`` body, CRLF and all. Newline normalisation is applied to the
decoded *text* that gets parsed and stored, never to the digest.
"""

from __future__ import annotations

import io
import re
import tarfile
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

__all__ = [
    "ALLOWED_EPRINT_HOSTS",
    "EPRINT_URL",
    "FETCH_TIMEOUT_SECONDS",
    "MAX_ARCHIVE_MEMBERS",
    "MAX_EPRINT_BYTES",
    "MAX_MEMBER_BYTES",
    "MAX_TEX_BYTES",
    "MAX_UNPACKED_BYTES",
    "EprintError",
    "FetchedSource",
    "HopValidator",
    "build_redirect_handler",
    "check_eprint_url",
    "decode_tex",
    "extract_tex",
    "fetch_eprint",
]

#: arXiv's e-print endpoint; the canonical id is appended verbatim.
EPRINT_URL = "https://arxiv.org/e-print/"

#: Hosts a fetch may end up on. ``export.arxiv.org`` is arXiv's own download
#: host; nothing else is arXiv, whatever a redirect claims.
ALLOWED_EPRINT_HOSTS = frozenset({"arxiv.org", "export.arxiv.org"})

#: Seconds to wait for a response before giving up. An e-print is a few MB at
#: most; a stalled socket should not hold the process open indefinitely.
FETCH_TIMEOUT_SECONDS = 30.0

#: Hard ceiling on a downloaded body. A real e-print is a few MB; 50 MB leaves
#: generous headroom while refusing to buffer something pathological.
MAX_EPRINT_BYTES = 50 * 1024 * 1024

#: Most members an e-print archive may claim. arXiv submissions are a handful
#: of files; thousands of members means the archive is the attack.
MAX_ARCHIVE_MEMBERS = 2000

#: Ceiling on the sum of every member's declared size — the "unpacked size" a
#: tar bomb lies about being small and then expands past.
MAX_UNPACKED_BYTES = 100 * 1024 * 1024

#: Ceiling on the chosen ``.tex`` member. A paper's source is well under this;
#: the cap is also the read budget, so a lying header cannot exceed it.
MAX_TEX_BYTES = 10 * 1024 * 1024

#: Bytes read from the chosen member at most. One over the cap is enough to
#: prove the member is too big, so that is the budget.
MAX_MEMBER_BYTES = MAX_TEX_BYTES

#: Leading bytes of an HTML/XML document, lowercased for comparison.
_HTML_PREFIXES = (b"<!doctype html", b"<html", b"<?xml")

#: arXiv's two id grammars, anchored: new-style ``2404.03647`` (4-5 digits
#: after the dot), old-style ``hep-th/9901001`` / ``math.AG/0601001``, each with
#: an optional ``vN``. Anchored on purpose: a prefix match is how ``2404.03647/../x``
#: slips through.
#: ``re.ASCII`` is load-bearing: without it ``\d`` also matches fullwidth and
#: other Unicode digits, so a "strict" check would accept an id whose digits are
#: not ASCII at all.
_ARXIV_ID = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z-]*(?:\.[A-Za-z]{2})?/\d{7})(?:v\d+)?$",
    re.ASCII,
)

#: A ``.tex`` member we are willing to call the paper's source.
_TEX_SUFFIX = ".tex"

#: A TeX source begins with a comment or a control sequence; anything else is
#: not TeX and must not be ingested as if it were.
_TEX_START = re.compile(chr(92) + "s*(?:%|" + chr(92) * 2 + ")")

#: Member types refused outright: each can escape the archive or block a reader.
_REFUSED_MEMBER_TYPES: dict[bytes, str] = {
    tarfile.SYMTYPE: "symlink",
    tarfile.LNKTYPE: "hardlink",
    tarfile.CHRTYPE: "character device",
    tarfile.BLKTYPE: "block device",
    tarfile.FIFOTYPE: "fifo",
}

#: How much to ask a response for per ``read``; one MB keeps memory flat.
_READ_CHUNK = 1024 * 1024


class EprintError(ValueError):
    """An e-print could not be fetched or did not contain usable TeX."""


@dataclass(frozen=True, slots=True)
class FetchedSource:
    """One e-print reduced to its TeX source.

    Attributes:
        source_id: The arXiv id the bytes came from, e.g. ``"2404.03647"``.
        tex_text: The decoded TeX source with canonical newlines, ready to
            parse, label-scan and store.
        raw_tex_bytes: The chosen ``.tex`` member's bytes exactly as they came
            out of the archive (or the plain body). This — not ``tex_text`` —
            is what a provenance digest must describe.
        member_name: The archive member it came from, or ``None`` for a plain
            ``.tex`` body. Kept for provenance: it says which file in a tarball
            was chosen as the paper's main source.
    """

    source_id: str
    tex_text: str
    raw_tex_bytes: bytes
    member_name: str | None = None


def _looks_like_html(body: bytes) -> bool:
    """True when the body is an HTML/XML document rather than an e-print."""
    head = body.lstrip()[:512].lower()
    return any(head.startswith(prefix) for prefix in _HTML_PREFIXES)


def decode_tex(raw: bytes) -> str:
    """Decode TeX bytes to text with canonical ``\\n`` line endings.

    Newlines are normalised because the decoded text is what gets parsed,
    label-scanned and written for a reviewer: a source that round-trips through
    a Windows checkout should compare equal to the one arXiv served.

    This is a *text* transform. It is never applied to bytes that are hashed for
    provenance: ``sha256`` of ``b"a\\r\\nb"`` and of ``b"a\\nb"`` differ, and a
    digest that normalised first would claim two different artifacts were one.

    Latin-1 is the fallback for older submissions, which still carry accented
    bytes that are not valid UTF-8.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return text.replace(chr(13) + chr(10), chr(10)).replace(chr(13), chr(10))


def _select_tex_members(members: list[tarfile.TarInfo]) -> list[tarfile.TarInfo]:
    """Return the ``.tex`` members of an archive, in deterministic order.

    ``main.tex`` wins when present; otherwise the lexicographically first
    ``.tex`` by member name. The order is fixed so the same archive always
    yields the same source, which is what makes the hash reproducible.
    """
    tex_members = [
        member
        for member in members
        if member.isfile() and member.name.lower().endswith(_TEX_SUFFIX)
    ]
    if not tex_members:
        return []
    tex_members.sort(key=lambda member: member.name)
    for index, member in enumerate(tex_members):
        if member.name.rsplit("/", 1)[-1].lower() == "main.tex":
            tex_members.insert(0, tex_members.pop(index))
            break
    return tex_members


def _member_label(member: tarfile.TarInfo) -> str:
    """The human name of a member's type, for an error message."""
    return _REFUSED_MEMBER_TYPES.get(member.type, "non-regular file")


def _reject_unsafe_member(member: tarfile.TarInfo) -> None:
    """Refuse an archive member that escapes the extraction root or is not a file.

    Nothing is extracted to disk here, but a member is still untrusted input:

    * a symlink, hardlink, character/block device or fifo is refused by name —
      a link points outside the archive, and a device blocks whoever reads it;
    * an absolute path or a ``..`` segment means the archive is hostile, and
      accepting it would bake a path traversal into provenance.

    Directories are tolerated: they are inert and arXiv archives contain them.
    Whether a member may be the *paper* is a separate question, answered by
    ``isfile()`` in :func:`_select_tex_members`.
    """
    if member.type in _REFUSED_MEMBER_TYPES:
        refused = _member_label(member)
        raise EprintError(
            f"e-print archive member {member.name!r} is a {refused}, not a regular file"
        )
    name = member.name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise EprintError(f"e-print archive member has an absolute path: {member.name!r}")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise EprintError(f"e-print archive member escapes the archive root: {member.name!r}")


def _archive_or_tex(body, source_id, max_members, max_unpacked_bytes, max_tex_bytes):
    try:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as archive:
            return _source_from_archive(
                archive,
                source_id,
                max_members=max_members,
                max_unpacked_bytes=max_unpacked_bytes,
                max_tex_bytes=max_tex_bytes,
            )
    except tarfile.TarError:
        pass

    text = decode_tex(body)
    if not _TEX_START.match(text):
        raise EprintError(
            f"e-print {source_id!r} is neither a tar archive nor TeX source "
            f"(body starts with {body[:16]!r})"
        )
    return FetchedSource(source_id=source_id, tex_text=text, raw_tex_bytes=body)


def extract_tex(
    body: bytes,
    source_id: str,
    *,
    max_members: int = MAX_ARCHIVE_MEMBERS,
    max_unpacked_bytes: int = MAX_UNPACKED_BYTES,
    max_tex_bytes: int = MAX_TEX_BYTES,
) -> FetchedSource:
    """Turn an e-print body into a :class:`FetchedSource`.

    Accepts a plain ``.tex`` body or a (possibly gzipped) tar archive. Rejects
    HTML, an empty body, an archive with no ``.tex`` member, an archive whose
    members are links/devices/fifos, whose names are absolute or contain ``..``,
    or which breaks a size or count limit, and a body that is neither tar nor
    TeX.

    Args:
        body: The bytes exactly as fetched.
        source_id: The id they were fetched for, for provenance and messages.
        max_members: Most members the archive may hold.
        max_unpacked_bytes: Most bytes the members may declare in total.
        max_tex_bytes: Most bytes the chosen ``.tex`` may occupy; also the read
            budget, so a member whose header understates its size still stops.

    Raises:
        EprintError: The body is not a usable e-print, or it is hostile.
    """
    if not body.strip():
        raise EprintError(f"e-print {source_id!r} is empty")
    if _looks_like_html(body):
        raise EprintError(
            f"e-print {source_id!r} returned an HTML page, not a paper "
            "(arXiv refusal, consent wall or a wrong id)"
        )

    # A tar archive is detected by trying to open it, not by magic bytes: the
    # endpoint serves gzipped tarballs under no filename at all.
    return _archive_or_tex(body, source_id, max_members, max_unpacked_bytes, max_tex_bytes)


def _scan_members(
    archive: tarfile.TarFile,
    source_id: str,
    *,
    max_members: int,
    max_unpacked_bytes: int,
) -> list[tarfile.TarInfo]:
    """Walk the archive once, validating every member as it is met.

    Iterating (rather than ``getmembers()``) lets the count limit stop the walk,
    so an archive with a million headers costs a bounded amount of work instead
    of materialising a million ``TarInfo`` objects first.

    Raises:
        EprintError: A member is a link/device/fifo, has an unsafe name, or the
            archive breaks the member-count or unpacked-size limit.
    """
    members: list[tarfile.TarInfo] = []
    total_size = 0
    for member in archive:
        members.append(member)
        if len(members) > max_members:
            raise EprintError(
                f"e-print {source_id!r} has too many members: more than the {max_members} allowed"
            )
        _reject_unsafe_member(member)
        if member.isfile():
            total_size += member.size
            if total_size > max_unpacked_bytes:
                raise EprintError(
                    f"e-print {source_id!r} declares more than {max_unpacked_bytes} bytes "
                    "unpacked, over the limit"
                )
    return members


def _read_member_bounded(
    archive: tarfile.TarFile, member: tarfile.TarInfo, source_id: str, max_tex_bytes: int
) -> bytes:
    """Read one member, refusing to buffer more than ``max_tex_bytes``.

    The cap is on the bytes actually read, not just on the declared size: a
    header can understate ``size``, and a reader that trusts it is the bug.
    """
    if member.size > max_tex_bytes:
        raise EprintError(
            f"e-print {source_id!r}: .tex member {member.name!r} is {member.size} bytes, "
            f"over the {max_tex_bytes}-byte limit"
        )
    handle = archive.extractfile(member)
    if handle is None:  # pragma: no cover - isfile() already guards this
        raise EprintError(f"e-print {source_id!r}: cannot read member {member.name!r}")
    chunks: list[bytes] = []
    read_total = 0
    try:
        while True:
            # Ask for one byte more than the budget so the overrun is visible.
            chunk = handle.read(min(_READ_CHUNK, max_tex_bytes - read_total + 1))
            if not chunk:
                break
            chunks.append(chunk)
            read_total += len(chunk)
            if read_total > max_tex_bytes:
                raise EprintError(
                    f"e-print {source_id!r}: .tex member {member.name!r} reads past the "
                    f"{max_tex_bytes}-byte limit"
                )
    finally:
        handle.close()
    return b"".join(chunks)


def _source_from_archive(
    archive: tarfile.TarFile,
    source_id: str,
    *,
    max_members: int,
    max_unpacked_bytes: int,
    max_tex_bytes: int,
) -> FetchedSource:
    """Pick the paper's ``.tex`` from an open archive and read it."""
    members = _scan_members(
        archive,
        source_id,
        max_members=max_members,
        max_unpacked_bytes=max_unpacked_bytes,
    )
    selected = _select_tex_members(members)
    if not selected:
        raise EprintError(f"e-print {source_id!r} contains no .tex file")
    member = selected[0]
    raw = _read_member_bounded(archive, member, source_id, max_tex_bytes)
    return FetchedSource(
        source_id=source_id,
        tex_text=decode_tex(raw),
        raw_tex_bytes=raw,
        member_name=member.name,
    )


def _url_problem(url: str) -> tuple[str | None, str, str]:
    """Answer the one question every URL here must pass.

    Returns ``(problem, host, allowed)``: ``problem`` is ``None`` when the URL is
    https, credential-free and on an allowed host, and otherwise a short clause
    naming what is wrong. One predicate, three call sites (request, redirect hop,
    final URL) — the point is that none of them can drift from the others, while
    each still words its own message.
    """
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    allowed = ", ".join(sorted(ALLOWED_EPRINT_HOSTS))
    if parsed.scheme.lower() != "https":
        return "it is not https", host, allowed
    if parsed.username is not None or parsed.password is not None:
        return "it carries credentials", host, allowed
    if host not in ALLOWED_EPRINT_HOSTS:
        return f"host {host!r} is not one of: {allowed}", host, allowed
    return None, host, allowed


def check_eprint_url(url: str, *, context: str = "URL") -> str:
    """Prove ``url`` is https, credential-free and on an allowed arXiv host.

    Args:
        url: The URL to check.
        context: What the URL is, for the error message ("redirect hop", ...).

    Returns:
        The host, lowercased, once it has been proved allowed.

    Raises:
        EprintError: The scheme is not https, the URL carries credentials, or the
            host is not one of :data:`ALLOWED_EPRINT_HOSTS`.
    """
    problem, host, _allowed = _url_problem(url)
    if problem is not None:
        raise EprintError(f"refusing {context} {url!r}: {problem}")
    return host


class HopValidator(urllib.request.HTTPRedirectHandler):
    """A redirect handler that refuses a hop before the body is fetched.

    ``urllib`` follows redirects inside ``open()``, so by the time a caller can
    inspect ``response.geturl()`` the bytes at the other end are already being
    read — or have been. Validating only the final URL therefore reports a
    redirect that was already followed, which is too late to be a refusal.

    This handler overrides :meth:`redirect_request`, the single hook ``urllib``
    calls between receiving a 3xx response and issuing the next request. Every
    hop is checked with the same predicate as the first request, and a refused
    hop raises before any connection to it is made.

    Only the *scheme/host/credentials* question is answered here; the archive and
    size checks stay where they were, in :func:`fetch_eprint`.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        """Refuse an unsafe hop; otherwise defer to ``urllib``'s own behaviour."""
        check_eprint_url(newurl, context=f"redirect to {newurl!r}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_redirect_handler() -> urllib.request.OpenerDirector:
    """Build the opener ``fetch_eprint`` uses when no opener is injected.

    The default ``urlopen`` installs a plain redirect handler, so a custom one is
    only reachable through a real opener. This returns that opener: a
    ``build_opener`` with :class:`HopValidator` plus the standard handlers
    ``urllib`` would have added anyway, which keeps proxies and https working.

    Tests never call this: they inject an opener, so no test opens a socket.
    """
    return urllib.request.build_opener(HopValidator)


def _validated_final_url(response: object, url: str) -> str:
    """Return the URL the response came from, having proved it is still arXiv.

    A redirect is followed by ``urllib`` before the caller sees anything, so the
    only trustworthy statement about where the bytes came from is
    ``response.geturl()``. It must be ``https``, credential-free, and on an
    allowed host — a redirect to another host is a fetch that stopped being
    about arXiv.
    """
    getter = getattr(response, "geturl", None)
    if not callable(getter):
        raise EprintError(f"could not verify the origin of {url}: response has no geturl()")
    final = getter()
    if not isinstance(final, str) or not final:
        raise EprintError(f"could not verify the origin of {url}: empty final URL")

    # The same predicate every hop got. Keeping it is not redundant: an injected
    # opener (a test's, or a caller's) need not have gone through
    # :class:`HopValidator` at all, and a response that lies about ``geturl`` is
    # exactly what this function exists to catch.
    problem, host, allowed = _url_problem(final)
    if problem == "it is not https":
        raise EprintError(f"refusing {url}: it resolved to {final!r}, which is not https")
    if problem == "it carries credentials":
        raise EprintError(f"refusing {url}: final URL {final!r} carries credentials")
    if problem is not None:
        raise EprintError(f"refusing {url}: it resolved to host {host!r}, not one of: {allowed}")
    return final


def _read_eprint(response, url, source_id, max_bytes):
    closer = getattr(response, "close", None)
    try:
        _validated_final_url(response, url)
        read = getattr(response, "read", None)
        if read is None:  # pragma: no cover - a real response always has read
            raise EprintError(f"could not read {url}: response has no read()")
        body = _read_body_bounded(read, source_id, max_bytes)
    except OSError as exc:
        raise EprintError(f"could not read {url}: {exc}") from exc
    finally:
        if callable(closer):
            closer()
    return body


def fetch_eprint(
    source_id: str,
    *,
    opener: Callable[..., object] | None = None,
    max_bytes: int = MAX_EPRINT_BYTES,
    timeout: float = FETCH_TIMEOUT_SECONDS,
) -> bytes:
    """Download the raw e-print body for ``source_id``.

    Args:
        source_id: Canonical arXiv id, e.g. ``"2404.03647"`` or ``"hep-th/9901001"``.
        opener: Callable with ``urllib.request.urlopen``'s signature, called as
            ``opener(url, timeout=timeout)``. Tests pass a fake; production
            leaves it ``None`` and gets the real one. No patching is involved
            either way.
        max_bytes: Refuse a body larger than this instead of buffering it.
        timeout: Seconds to wait on the socket.

    Returns:
        The raw body bytes, ready for :func:`extract_tex` — unnormalised, so
        their digest describes the artifact as served.

    Raises:
        EprintError: The id is not a plain id, the request failed, the response
            did not come from arXiv over https, or the body exceeded
            ``max_bytes``.
    """
    if not isinstance(source_id, str) or not source_id or source_id.strip() != source_id:
        raise EprintError(f"invalid arXiv id: {source_id!r}")
    if not _ARXIV_ID.match(source_id):
        raise EprintError(f"invalid arXiv id: {source_id!r}")

    url = f"{EPRINT_URL}{source_id}"
    check_eprint_url(url, context="e-print request")

    # The default path is a real opener carrying HopValidator, so a redirect is
    # refused hop by hop rather than inspected after the fact. An injected opener
    # is used as given: the final-URL check still runs, and no test opens a
    # socket, but a caller who supplies an opener owns its redirect policy.
    open_url = build_redirect_handler().open if opener is None else opener

    try:
        response = open_url(url, timeout=timeout)
    except OSError as exc:
        raise EprintError(f"could not fetch {url}: {exc}") from exc

    return _read_eprint(response, url, source_id, max_bytes)


def _read_body_bounded(read: Callable[..., bytes], source_id: str, max_bytes: int) -> bytes:
    """Read a response in chunks, stopping the moment it passes ``max_bytes``.

    ``read()`` with no argument trusts the server to end the stream; a chunked
    read at most one byte over budget keeps a hostile body from being buffered
    before it is refused.
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = read(min(_READ_CHUNK, max_bytes - total + 1))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise EprintError(
                f"e-print {source_id!r} is over the {max_bytes}-byte limit "
                f"(stopped reading at {total} bytes)"
            )
    return b"".join(chunks)
