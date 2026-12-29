"""replace moves a temp file over its target; on Windows it retries while the target is held."""

from __future__ import annotations

import pytest

from c5t.core import replace as mod


def test_replace_moves_the_file(tmp_path) -> None:
    src, dst = tmp_path / "a.tmp", tmp_path / "a"
    src.write_text("new", "utf-8", newline="\n")
    dst.write_text("old", "utf-8", newline="\n")
    mod.replace(src, dst)
    assert dst.read_text("utf-8") == "new" and not src.exists()


@pytest.mark.parametrize(("platform", "fails", "ok"), [("win32", 3, True), ("linux", 1, False)])
def test_retry_only_on_windows(monkeypatch, tmp_path, platform, fails, ok) -> None:
    calls = []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) <= fails:
            raise PermissionError("held open")

    monkeypatch.setattr(mod.sys, "platform", platform)
    monkeypatch.setattr(mod.os, "replace", flaky)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    if ok:
        mod.replace("a", "b")
        assert len(calls) == fails + 1
    else:
        with pytest.raises(PermissionError):
            mod.replace("a", "b")
        assert len(calls) == 1
