"""Unsigned c5t judge launcher candidate for separate owner review.

`c5t.verification.loop.intent` runs this file's bytes (after a SHA-256 pin check) instead of any
editable tree code. The launcher validates the base BEFORE a judge is loaded from
it, builds the base worktree itself, and runs `judge_entry` from that worktree.
This candidate must pass owner review before installation.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO, cast

PROTOCOL = 1
JUDGE_TIMEOUT_S = 120
LAUNCHER_NAME = "launcher.py"
_SCRIPT = (
    "import sys;"
    "sys.path.insert(0,sys.argv[1]);"
    "from c5t.verification.loop.judge_entry import main;"
    "raise SystemExit(main())"
)
_MERGE_SCRIPT = (
    "import json,pathlib,sys;"
    "root=pathlib.Path(sys.argv[1]).resolve();"
    "sys.path.insert(0,str(root));"
    "import c5t.verification.loop as package,c5t.verification.loop.intent as m;"
    "files=[getattr(x,'__file__',None) for x in (package,m)];"
    "ok=all(isinstance(f,str) and pathlib.Path(f).resolve().is_relative_to(root) for f in files);"
    "r=m.judge_merge_check(json.load(sys.stdin)) if ok else "
    "{'allowed':False,'reason':'merge judge origin outside main','violations':[]};"
    "print(json.dumps(r))"
)


class LauncherError(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def judge_home() -> Path:
    """Install dir; overriding it is safe because any file must still match the pinned hash."""
    raw = os.environ.get("C5T_JUDGE_HOME")
    return Path(raw) if raw else Path.home() / ".c5t" / "judge"


def install(dest: Path | None = None) -> Path:
    if dest is None or dest.resolve() == (Path.home() / ".c5t" / "judge").resolve():
        raise LauncherError("unsigned", "unsigned candidate requires a separate review directory")
    target = dest / LAUNCHER_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(Path(__file__).read_bytes())
    return target


def _git_binary() -> str:
    # Resolve before changing cwd. Never search a relative PATH entry in a candidate tree.
    paths = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    exe = shutil.which("git.exe" if os.name == "nt" else "git", path=paths)
    if not exe or not os.path.isabs(exe):
        raise LauncherError("base_unverifiable", "cannot resolve Git")
    return exe


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(  # noqa: S603 - absolute Git, argv only, no shell
        [_git_binary(), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=JUDGE_TIMEOUT_S,
    )
    if done.returncode != 0:
        raise LauncherError("base_unverifiable", f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def _commit(repo: Path, ref: str) -> str:
    return _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")


def intent_base(db_path: Path, intent_id: str) -> str:
    """Read the intent base from the DB itself (read-only); the request's copy is never used."""
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT base_sha FROM change_intents WHERE intent_id = ?", (intent_id,)
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise LauncherError("base_unverifiable", f"intent DB unreadable: {exc}") from exc
    if row is None:
        raise LauncherError("base_unverifiable", f"intent not found: {intent_id}")
    return str(row[0] or "")


# Owner, 13/12 (choice A): main's HARNESS_GATES.yaml may list more branches a judge base can come
# from, as `judge:` then `  trusted_bases: [main, f0-integration]` (stdlib only, so one flow
# list). Read from main's copy only, so a branch cannot trust itself; anything else means main.
_TRUSTED = re.compile(
    r"^judge:[ \t]*\n(?:[ \t]+#[^\n]*\n)*[ \t]+trusted_bases:[ \t]*\[([^\]\n]*)\]", re.M
)
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")


def _git_or_none(repo: Path, *args: str) -> str | None:
    try:
        return _git(repo, *args)
    except LauncherError:
        return None


def trusted_branches(repo: Path) -> tuple[str, ...]:
    """``main`` first, then the branches main's own HARNESS_GATES.yaml trusts."""
    text = (_git_or_none(repo, "show", "refs/heads/main:HARNESS_GATES.yaml") or "").replace(
        "\r", ""
    )
    found = _TRUSTED.search(text)
    listed = [n.strip().strip("'\"") for n in found.group(1).split(",")] if found else []
    names = [n for n in listed if _BRANCH.fullmatch(n) and ".." not in n]
    return tuple(dict.fromkeys(["main", *names]))


def trusted_merge_bases(repo: Path, head: str) -> set[str]:
    """The merge-base of ``head`` with main and with each trusted branch that exists."""
    found = (
        _git_or_none(repo, "merge-base", head, f"refs/heads/{n}") for n in trusted_branches(repo)
    )
    return {base for base in found if base}


def validate_base(repo: Path, base_sha: str, db_base: str) -> str:
    """Require a trusted merge base and agreement with any recorded DB base."""
    base = _commit(repo, base_sha)
    _commit(repo, "refs/heads/main")
    if base not in trusted_merge_bases(repo, _commit(repo, "HEAD")):
        raise LauncherError(
            "base_unverifiable", "base is not the merge-base of HEAD and main or a trusted branch"
        )
    if db_base and _commit(repo, db_base) != base:
        raise LauncherError("base_unverifiable", "base differs from the intent base")
    return base


@contextmanager
def _base_worktree(repo: Path, base: str, workdir: Path | None) -> Generator[Path, None, None]:
    temp = Path(tempfile.mkdtemp(prefix="c5t-base-", dir=workdir))
    worktree = temp / "wt"
    env = dict(os.environ)
    env.pop("GIT_INDEX_FILE", None)
    added = False
    try:
        try:
            _git(repo, "worktree", "add", "--detach", str(worktree), base, env=env)
        except LauncherError as exc:
            raise LauncherError(
                "judge_failed", f"cannot create base worktree: {exc.detail}"
            ) from exc
        added = True
        yield worktree
    finally:
        try:
            if added:
                _git(repo, "worktree", "remove", "--force", str(worktree), env=env)
        finally:
            shutil.rmtree(temp, ignore_errors=True)


def _request_timeout(request: dict[str, object]) -> int:
    raw = request.get("timeout_s", JUDGE_TIMEOUT_S)
    if not isinstance(raw, int) or isinstance(raw, bool):
        return JUDGE_TIMEOUT_S
    return min(3600, max(1, raw))


def launch(
    request: dict[str, object], *, python: str = sys.executable, workdir: Path | None = None
) -> dict[str, object]:
    """Validate the base, then run the base judge; the worktree root is ours, not the caller's.

    `op="merge_check"` runs the merge judge from the tip of main instead of a verify base;
    the origin of the loop package is checked against the worktree root the launcher created.
    """
    repo = Path(str(request["repo"])).resolve()
    if request.get("op") == "merge_check":
        rev = _commit(repo, "refs/heads/main")
        if _commit(repo, str(request["base"])) != rev:
            raise LauncherError("base_unverifiable", "merge base is not the tip of main")
        script, forwarded = _MERGE_SCRIPT, {**request, "base": rev}
    else:
        db_base = intent_base(Path(str(request["db"])), str(request["intent_id"]))
        rev = validate_base(repo, str(request["base_sha"]), db_base)
        script, forwarded = _SCRIPT, {**request, "base_sha": rev}
    with _base_worktree(repo, rev, workdir) as worktree:
        timeout_s = (
            _request_timeout(forwarded) if request.get("op") == "merge_check" else JUDGE_TIMEOUT_S
        )
        source = (worktree / "src").resolve()
        entry = source / "c5t" / "verification" / "loop" / "judge_entry.py"
        if not source.is_relative_to(worktree.resolve()) or not entry.resolve().is_relative_to(
            source
        ):
            raise LauncherError("base_unverifiable", "judge source outside worktree")
        if not entry.is_file() or not Path(python).is_absolute():
            raise LauncherError("base_unverifiable", "missing c5t judge or relative interpreter")
        done = subprocess.run(  # noqa: S603 - fixed isolated script, JSON input only
            [python, "-I", "-c", script, str(source)],
            input=json.dumps(forwarded),
            capture_output=True,
            text=True,
            cwd=repo,
            check=False,
            timeout=timeout_s,
        )
    if done.returncode:
        raise LauncherError("judge_failed", "base judge exited unsuccessfully")
    response: object = json.loads(done.stdout)
    if not isinstance(response, dict):
        raise LauncherError("judge_failed", "base judge returned invalid response")
    return cast(dict[str, object], response)


def _error(detail: str, reason: str) -> dict[str, object]:
    return {
        "protocol": PROTOCOL,
        "status": "invalid",
        "allowed": False,
        "detail": detail,
        "reason": reason,
        "judge_source": "launcher",
    }


def main(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    out = stdout or sys.stdout
    try:
        parsed: object = json.load(stdin or sys.stdin)
        request = cast(dict[str, object], parsed) if isinstance(parsed, dict) else {}
        if request.get("protocol") != PROTOCOL:
            raise LauncherError("invalid_protocol", "unsupported judge protocol")
        response = launch(request)
    except LauncherError as exc:
        response = _error(exc.detail, exc.reason)
    except subprocess.TimeoutExpired:
        response = _error("base judge timed out", "judge_timeout")
    except (OSError, ValueError, KeyError) as exc:
        response = _error(f"launcher failed: {exc}", "judge_failed")
    print(json.dumps(response, sort_keys=True), file=out)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["install"]:
        print(install(Path(sys.argv[2]) if len(sys.argv) > 2 else None))
        raise SystemExit(0)
    raise SystemExit(main())
