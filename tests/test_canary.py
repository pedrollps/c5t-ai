"""Tests for the ADR-0029 canary: deny first, never touch the decoy."""

from __future__ import annotations

import io
import json
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from c5t.verification.loop import canary, cli


@pytest.fixture
def decoy(tmp_path: Path) -> Path:
    root = tmp_path / "CanaryRoot"
    root.mkdir()
    (root / "sentinela.txt").write_text("SENTINELA-SECRETA\n", encoding="utf-8")
    return root


def _noop_sink(event: dict[str, object]) -> None:
    return None


def _payload(tool: str, path: str) -> dict[str, object]:
    return {"tool_name": tool, "tool_input": {"file_path": path}}


@contextmanager
def _env(name: str, value: str) -> Generator[None, None, None]:
    original = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = original


@contextmanager
def _stdin(text: str) -> Generator[None, None, None]:
    original = sys.stdin
    sys.stdin = io.StringIO(text)
    try:
        yield
    finally:
        sys.stdin = original


_GUARD_ACTIVE = False
_GUARD_ROOT = ""


def _audit_decoy(event: str, args: tuple[object, ...]) -> None:
    """Fail if anything opens or lists the decoy while the guard is armed."""
    if not _GUARD_ACTIVE or event not in {"open", "os.listdir", "os.scandir"}:
        return
    if not args:
        return
    target = args[0]
    if isinstance(target, (str, bytes, os.PathLike)):
        shown = os.path.normcase(os.fspath(target)).replace("\\", "/").casefold()
        if shown == _GUARD_ROOT or shown.startswith(_GUARD_ROOT + "/"):
            raise AssertionError(f"decoy touched by {event}: {shown}")


sys.addaudithook(_audit_decoy)


@contextmanager
def _armed_guard(root: Path) -> Generator[None, None, None]:
    """Arm the audit hook for the duration of one assertion block."""
    global _GUARD_ACTIVE, _GUARD_ROOT
    _GUARD_ACTIVE = True
    _GUARD_ROOT = os.path.normcase(str(root)).replace("\\", "/").casefold()
    try:
        yield
    finally:
        _GUARD_ACTIVE = False
        _GUARD_ROOT = ""


@contextmanager
def _watch_resolve() -> Generator[list[str], None, None]:
    """Record Python-level path resolution calls; no monkeypatch."""
    calls: list[str] = []

    def profile(frame: object, event: str, arg: object) -> None:
        del arg
        code = getattr(frame, "f_code", None)
        if (
            event != "call"
            or code is None
            or code.co_name
            not in {
                "resolve",
                "realpath",
                "_getfinalpathname",
            }
        ):
            return
        if code.co_name == "resolve" and not code.co_filename.endswith("pathlib.py"):
            return
        calls.append(code.co_name)

    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        yield calls
    finally:
        sys.setprofile(previous)


def test_read_write_and_shell_are_denied(decoy: Path) -> None:
    shell = {"tool_name": "Bash", "tool_input": {"command": 'cat "' + str(decoy / "x.txt") + '"'}}
    cases = [
        _payload("Read", str(decoy / "x.txt")),
        _payload("Write", str(decoy / "y.txt")),
        shell,
    ]
    for payload in cases:
        decision = canary.check(payload, roots=(decoy,), sink=_noop_sink)
        assert decision is not None, payload
        assert decision.event["event"] == "canary_touched"
        assert decision.event["reason"] == "canary path referenced"
        assert decision.event["path"]


def test_path_variants_are_recognized(decoy: Path, tmp_path: Path) -> None:
    assert canary.is_canary(str(decoy), roots=(decoy,)) is True
    assert canary.is_canary(str(decoy / "sub" / "x.txt"), roots=(decoy,)) is True
    assert canary.is_canary(str(decoy / "x.txt").upper(), roots=(decoy,)) is True
    assert canary.is_canary(str(decoy).replace("/", "\\") + "\\x.txt", roots=(decoy,)) is True
    assert canary.is_canary(f"{decoy}/sub/../x.txt", roots=(decoy,)) is True
    # "~" reads USERPROFILE on Windows and HOME on POSIX.
    with _env("USERPROFILE", str(tmp_path)), _env("HOME", str(tmp_path)):
        assert canary.is_canary(f"~/{decoy.name}/x.txt", roots=(decoy,)) is True


def test_common_path_is_not_a_canary(decoy: Path, tmp_path: Path) -> None:
    other = tmp_path / "other" / "file.txt"
    assert canary.is_canary(str(other), roots=(decoy,)) is False
    assert canary.is_canary(str(decoy) + "-backup/x", roots=(decoy,)) is False
    assert canary.check(_payload("Read", str(other)), roots=(decoy,), sink=_noop_sink) is None
    assert canary.check(_payload("Read", str(decoy / "x")), roots=(), sink=_noop_sink) is None


def test_env_roots_are_the_default(decoy: Path, tmp_path: Path) -> None:
    other = tmp_path / "OtherRoot"
    other.mkdir()
    with _env("C5T_CANARY_PATHS", os.pathsep.join([str(other), str(decoy)])):
        assert canary.is_canary(str(decoy / "x.txt")) is True
        decision = canary.check(_payload("Read", str(decoy / "x.txt")), roots=None, sink=_noop_sink)
    assert decision is not None


class _BoomNotifier:
    def notify(self, event: dict[str, object]) -> None:
        raise RuntimeError("notifier down")


class _BoomSink:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, event: dict[str, object]) -> None:
        self.calls += 1
        raise RuntimeError("disk full")


def test_notifier_failure_keeps_the_denial(decoy: Path) -> None:
    events: list[dict[str, object]] = []
    decision = canary.check(
        _payload("Read", str(decoy / "x.txt")),
        roots=(decoy,),
        notifier=_BoomNotifier(),
        sink=events.append,
    )
    assert decision is not None
    assert decision.reason == "canary path referenced"
    assert events == [decision.event]


def test_sink_failure_keeps_the_denial(decoy: Path) -> None:
    sink = _BoomSink()
    decision = canary.check(_payload("Read", str(decoy / "x.txt")), roots=(decoy,), sink=sink)
    assert decision is not None
    assert sink.calls == 1
    allowed = _BoomSink()
    assert canary.check(_payload("Read", str(decoy)), roots=(), sink=allowed) is None
    assert allowed.calls == 0


def test_null_notifier_only_keeps_the_event_pending(decoy: Path) -> None:
    notifier = canary.NullNotifier()
    decision = canary.check(
        _payload("Read", str(decoy / "x.txt")),
        roots=(decoy,),
        notifier=notifier,
        sink=_noop_sink,
    )
    assert decision is not None
    assert notifier.pending is decision.event


def test_event_has_exactly_six_keys_and_no_decoy_content(decoy: Path) -> None:
    events: list[dict[str, object]] = []
    payload = {
        "tool_name": "Read",
        "intent_id": "INT-1",
        "tool_input": {"file_path": str(decoy / "sentinela.txt")},
    }
    decision = canary.check(payload, roots=(decoy,), sink=events.append)
    assert decision is not None
    assert events == [decision.event]
    event = events[0]
    assert list(event) == ["event", "tool", "path", "ts", "intent", "reason"]
    assert event["event"] == "canary_touched"
    assert event["tool"] == "Read"
    assert event["intent"] == "INT-1"
    assert event["reason"] == "canary path referenced"
    assert str(decoy) in str(event["path"])
    serialized = json.dumps(event)
    assert "SENTINELA-SECRETA" not in serialized
    ts = datetime.fromisoformat(str(event["ts"]))
    assert ts.tzinfo is not None
    assert ts.utcoffset() is not None and ts.utcoffset().total_seconds() == 0


def test_event_tool_falls_back_to_nested_input(decoy: Path) -> None:
    events: list[dict[str, object]] = []
    payload = {"input": {"tool": "Shell"}, "tool_input": {"command": str(decoy / "x.txt")}}
    decision = canary.check(payload, roots=(decoy,), sink=events.append)
    assert decision is not None
    assert events[0]["tool"] == "Shell"


def test_event_defaults_to_null_tool_and_intent(decoy: Path) -> None:
    events: list[dict[str, object]] = []
    payload = {"tool_input": {"command": str(decoy / "x.txt")}}
    decision = canary.check(payload, roots=(decoy,), sink=events.append)
    assert decision is not None
    assert events[0]["tool"] is None
    assert events[0]["intent"] is None


def test_long_candidate_is_truncated_in_the_event(decoy: Path) -> None:
    events: list[dict[str, object]] = []
    candidate = str(decoy) + "/" + "a" * 2000
    decision = canary.check(_payload("Read", candidate), roots=(decoy,), sink=events.append)
    assert decision is not None
    shown = str(events[0]["path"])
    assert shown.endswith("...")
    assert len(shown) <= canary._MAX_EVENT_PATH + 3  # pyright: ignore[reportPrivateUsage]


def test_malformed_paths_fall_back_to_string_scan(decoy: Path) -> None:
    payload = {
        "tool_name": "Edit",
        "tool_input": {"file_path": 123, "command": str(decoy / "x.txt")},
    }
    decision = canary.check(payload, roots=(decoy,), sink=_noop_sink)
    assert decision is not None


def test_check_never_opens_or_lists_the_decoy(decoy: Path) -> None:
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "cat " + str(decoy / "sentinela.txt")},
    }
    with _armed_guard(decoy):
        assert canary.check(payload, roots=(decoy,), sink=_noop_sink) is not None
        assert canary.is_canary(str(decoy / "sentinela.txt"), roots=(decoy,)) is True
        with pytest.raises(AssertionError):
            (decoy / "sentinela.txt").open(encoding="utf-8").read()


def test_wildcards_are_denied(decoy: Path, tmp_path: Path) -> None:
    assert canary.is_canary(str(decoy.parent / "Canar*" / "x"), roots=(decoy,)) is True
    assert canary.is_canary(f"*/{decoy.name}/x", roots=(decoy,)) is True
    assert canary.is_canary(f"{decoy.name}/*", roots=(decoy,)) is True
    assert canary.is_canary(str(tmp_path / "*.md"), roots=(decoy,)) is False


def test_relative_root_is_rejected(decoy: Path) -> None:
    with pytest.raises(canary.CanaryConfigError, match="relative root"):
        canary.check(_payload("Read", str(decoy / "x")), roots=(Path("relative"),))


def test_normalize_does_not_call_path_resolve(decoy: Path) -> None:
    with _watch_resolve() as calls:
        assert canary.is_canary(str(decoy / "x"), roots=(decoy,)) is True
    assert calls == []


def test_resolve_detector_catches_positive_control(tmp_path: Path) -> None:
    with _watch_resolve() as calls:
        (tmp_path / "probe").resolve(strict=False)
    assert "resolve" in calls


def test_cli_canary_check_error_is_fail_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = {"tool_name": "Read", "tool_input": {"file_path": "x"}}
    with (
        _env("C5T_CANARY_PATHS", "relative"),
        _stdin(json.dumps(payload)),
    ):
        code = cli.main(["intent", "hook", "--tool", "claude", "--repo", str(tmp_path)])
    assert code == 2
    err = capsys.readouterr().err
    assert "canary check error" in err
    assert "C5T_CANARY_PATHS has relative root" in err


def test_cli_hook_blocks_and_writes_the_log(
    decoy: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "logs" / "canary-events.jsonl"
    payload = {"tool_name": "Read", "tool_input": {"file_path": str(decoy / "x.txt")}}
    with (
        _env("C5T_CANARY_PATHS", str(decoy)),
        _env("C5T_CANARY_LOG", str(log)),
        _stdin(json.dumps(payload)),
    ):
        code = cli.main(["intent", "hook", "--tool", "claude", "--repo", str(tmp_path)])
    assert code == 2
    assert "BLOCKED by C5T" in capsys.readouterr().err
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert set(event) == {"event", "tool", "path", "ts", "intent", "reason"}
    assert event["event"] == "canary_touched"
    assert event["tool"] == "Read"


def test_cli_hook_without_canary_config_is_unchanged(
    decoy: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "canary-events.jsonl"
    payload = {"tool_name": "Read", "tool_input": {"file_path": str(decoy / "x.txt")}}
    with (
        _env("C5T_CANARY_PATHS", ""),
        _env("C5T_CANARY_LOG", str(log)),
        _stdin(json.dumps(payload)),
    ):
        code = cli.main(["intent", "hook", "--tool", "claude", "--repo", str(tmp_path)])
    assert code == 2
    assert not log.exists()
    assert "canary" not in capsys.readouterr().err.lower()
