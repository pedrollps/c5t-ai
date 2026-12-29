"""Archive hardening tests: a hostile tar is refused before anything is read.

Nothing here extracts to disk — the body is parsed in memory — but a tar member
is untrusted input all the same, and three kinds of abuse are cheap to mount:

* a member that is not a regular file (symlink, hardlink, device, fifo) and
  therefore either escapes the archive or blocks a reader;
* an archive with thousands of members, whose *headers* cost more than the body
  limit ever would;
* one member that decompresses to something enormous.

Each is refused by name, up front, so a caller can tell which limit it hit.
"""

from __future__ import annotations

import io
import tarfile

import pytest

from c5t.verification.packs.paper.eprint import (
    MAX_ARCHIVE_MEMBERS,
    MAX_MEMBER_BYTES,
    MAX_TEX_BYTES,
    MAX_UNPACKED_BYTES,
    EprintError,
    extract_tex,
)

BS = chr(92)

TEX = (BS + "documentclass{article}" + chr(10) + BS + "begin{document}" + chr(10)).encode()

#: A member paired with the bytes to write for it (``None`` = no data handle).
Member = tuple[tarfile.TarInfo, bytes | None]


def _archive(members: list[Member], *, mode: str = "w:gz") -> bytes:
    """Build an archive from ``(TarInfo, payload)`` pairs."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for info, payload in members:
            handle = io.BytesIO(payload) if payload is not None else None
            archive.addfile(info, handle)
    return buffer.getvalue()


def _file(name: str, payload: bytes = TEX) -> Member:
    """A regular-file member carrying ``payload``."""
    info = tarfile.TarInfo(name=name)
    info.size = len(payload)
    return info, payload


def _link(name: str, target: str, *, kind: str) -> Member:
    """A symlink (``SYMTYPE``) or hardlink (``LNKTYPE``) member."""
    info = tarfile.TarInfo(name=name)
    info.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
    info.linkname = target
    info.size = 0
    return info, None


def _special(name: str, type_code: bytes) -> Member:
    """A device or fifo member."""
    info = tarfile.TarInfo(name=name)
    info.type = type_code
    info.size = 0
    return info, None


class TestNonRegularMembers:
    def test_symlink_is_refused_even_beside_a_valid_tex(self) -> None:
        payload = _archive([_file("main.tex"), _link("evil.tex", "/etc/passwd", kind="sym")])
        with pytest.raises(EprintError, match="symlink"):
            extract_tex(payload, "x")

    def test_hardlink_is_refused(self) -> None:
        payload = _archive([_file("main.tex"), _link("evil.tex", "/etc/passwd", kind="hard")])
        with pytest.raises(EprintError, match="hardlink"):
            extract_tex(payload, "x")

    @pytest.mark.parametrize(
        ("type_code", "label"),
        [
            (tarfile.CHRTYPE, "character device"),
            (tarfile.BLKTYPE, "block device"),
            (tarfile.FIFOTYPE, "fifo"),
        ],
    )
    def test_device_and_fifo_members_are_refused(self, type_code: bytes, label: str) -> None:
        payload = _archive([_file("main.tex"), _special("special", type_code)])
        with pytest.raises(EprintError, match=label):
            extract_tex(payload, "x")

    def test_a_symlink_named_main_tex_cannot_be_selected(self) -> None:
        # The dangerous case: the *selected* member is the link.
        payload = _archive([_link("main.tex", "/etc/passwd", kind="sym")])
        with pytest.raises(EprintError, match="symlink"):
            extract_tex(payload, "x")

    def test_symlink_is_refused_even_when_it_sorts_last(self) -> None:
        payload = _archive([_file("zzz.tex"), _link("aaa", "/etc/passwd", kind="sym")])
        with pytest.raises(EprintError, match="symlink"):
            extract_tex(payload, "x")


class TestMemberCount:
    def test_too_many_members_is_refused(self) -> None:
        members = [_file("main.tex")] + [_file(f"f{index}.bin", b"") for index in range(5)]
        payload = _archive(members)
        with pytest.raises(EprintError, match="too many members"):
            extract_tex(payload, "x", max_members=3)

    def test_member_limit_is_inclusive(self) -> None:
        payload = _archive([_file("main.tex"), _file("b.bin", b"")])
        # Exactly two members is fine at a limit of two.
        assert extract_tex(payload, "x", max_members=2).tex_text.startswith(BS)

    def test_default_member_limit_is_2000(self) -> None:
        assert MAX_ARCHIVE_MEMBERS == 2000

    def test_a_two_thousand_member_archive_is_accepted(self) -> None:
        members = [_file("main.tex")]
        members += [_file(f"empty{index}", b"") for index in range(MAX_ARCHIVE_MEMBERS - 1)]
        payload = _archive(members)
        assert extract_tex(payload, "x").member_name == "main.tex"

    def test_one_member_over_the_limit_is_refused(self) -> None:
        members = [_file("main.tex")]
        members += [_file(f"empty{index}", b"") for index in range(MAX_ARCHIVE_MEMBERS)]
        payload = _archive(members)
        with pytest.raises(EprintError, match="too many members"):
            extract_tex(payload, "x")

    def test_the_count_limit_stops_the_walk_early(self) -> None:
        # 500 members but a limit of 10: the walk must give up before the end,
        # which is why _scan_members iterates instead of calling getmembers().
        members = [_file(f"f{index}.bin", b"") for index in range(500)]
        payload = _archive(members)
        with pytest.raises(EprintError, match="too many members"):
            extract_tex(payload, "x", max_members=10)


class TestUnpackedSize:
    def test_declared_total_size_over_the_limit_is_refused(self) -> None:
        # The header declares 4 KiB; the limit says 2 KiB. No payload is read
        # before the limit fires, which is the whole point.
        payload = _archive([_file("main.tex"), _file("huge.bin", b"x" * 4096)], mode="w")
        with pytest.raises(EprintError, match="unpacked"):
            extract_tex(payload, "x", max_unpacked_bytes=2048)

    def test_default_unpacked_limit_is_100_mb(self) -> None:
        assert MAX_UNPACKED_BYTES == 100 * 1024 * 1024

    def test_a_member_over_the_tex_limit_is_refused(self) -> None:
        big = TEX + b"%" + b"x" * 64
        payload = _archive([_file("main.tex", big)])
        with pytest.raises(EprintError, match=r"\.tex member"):
            extract_tex(payload, "x", max_tex_bytes=32)

    def test_default_tex_limit_is_10_mb(self) -> None:
        assert MAX_TEX_BYTES == 10 * 1024 * 1024

    def test_member_bytes_are_bounded_while_reading(self) -> None:
        # A member larger than the read budget stops even though the archive's
        # total is well under the unpacked limit.
        payload = _archive([_file("main.tex", TEX + b"%" + b"y" * 4096)])
        with pytest.raises(EprintError, match=r"\.tex member"):
            extract_tex(payload, "x", max_tex_bytes=1024)

    def test_member_byte_limit_constant_matches_read_cap(self) -> None:
        assert MAX_MEMBER_BYTES == MAX_TEX_BYTES


class TestStillAcceptsNormalArchives:
    def test_a_normal_archive_with_directories_is_fine(self) -> None:
        directory = tarfile.TarInfo(name="src")
        directory.type = tarfile.DIRTYPE
        directory.size = 0
        payload = _archive([(directory, None), _file("src/main.tex")])
        fetched = extract_tex(payload, "x")
        assert fetched.member_name == "src/main.tex"
