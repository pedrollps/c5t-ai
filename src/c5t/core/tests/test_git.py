"""Read-only git questions: None outside a repo, the full HEAD inside one."""

import shutil
import subprocess

import pytest

from c5t.core import git


def test_not_a_repo(tmp_path):
    assert git.head(tmp_path) is None
    assert git.run(tmp_path, "status") is None


@pytest.mark.skipif(not shutil.which("git"), reason="tool_missing: git")
def test_head_of_a_repo(tmp_path):
    exe = str(shutil.which("git"))
    for args in (
        ["init", "-q"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
    ):
        subprocess.run([exe, "-C", str(tmp_path), *args], check=True)
    sha = git.head(tmp_path)
    assert sha is not None and len(sha) == 40
