"""Tests for the disk check and the fixed folders: Windows-shared disks and /mnt/c are refused."""

from __future__ import annotations

from pathlib import Path

from c5t.execution.pop.mounts import Mount, mount_of, parse, shared_reason
from c5t.execution.pop.places import places, problems

INFO = (
    "22 1 259:7 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p7 rw\n"
    "40 22 259:3 / /mnt/c rw,relatime shared:20 - ntfs3 /dev/nvme0n1p3 rw,uid=1000\n"
    "41 22 0:50 / /mnt/my\\040disk rw - exfat /dev/sda1 rw\n"
    "bad line without separator\n"
)


def test_parse_reads_point_type_and_escapes() -> None:
    mounts = parse(INFO)
    assert [m.point for m in mounts] == ["/", "/mnt/c", "/mnt/my disk"]
    assert mounts[1] == Mount("/mnt/c", "ntfs3", "/dev/nvme0n1p3")


def test_longest_mount_point_wins() -> None:
    mounts = parse(INFO)
    assert mount_of(Path("/mnt/c/Users/dev"), mounts).fstype == "ntfs3"
    assert mount_of(Path("/home/dev"), mounts).fstype == "ext4"
    assert mount_of(Path("/mnt/cdrom"), mounts).point == "/"  # /mnt/c is not a prefix of it


def test_shared_reason_names_the_disk() -> None:
    mounts = parse(INFO)
    assert "under /mnt/c" in shared_reason(Path("/mnt/c/c5t"), mounts)
    assert "exfat" in shared_reason(Path("/mnt/my disk/x"), mounts)
    assert shared_reason(Path("/home/dev/c5t"), mounts) == ""
    other = [Mount("/", "ext4", "x"), Mount("/data", "ntfs3", "y")]
    assert "ntfs3 (/data)" in shared_reason(Path("/data/repo"), other)


def test_places_follow_xdg_and_ignore_relative_values(tmp_path: Path) -> None:
    env = {"HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "d"), "XDG_CONFIG_HOME": "rel"}
    p = places(env)
    assert p.bin == tmp_path / "d" / "c5t" / "bin"
    assert p.locks == tmp_path / "d" / "c5t" / "locks"
    assert p.config == tmp_path / ".config" / "c5t"
    assert p.state == tmp_path / ".local" / "state" / "c5t"


def test_problems_refuse_shared_worktree_and_hook_inside_worktree(tmp_path: Path) -> None:
    linux = [Mount("/", "ext4", "x")]
    p = places({"HOME": str(tmp_path)})
    assert problems(p, tmp_path / "repo", linux) == []
    assert problems(p, Path("/mnt/c/Users/dev/c5t-core"), linux)
    inside = problems(p, tmp_path, linux)
    assert any("inside the worktree" in line for line in inside)
