"""Pushes the whole loop: many code-fix flows with bad diffs, then a decision into memory."""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

RC = "src/fxbug/rc.py"
TAU_BAD = "    return r_ohm / c_farad\n"
TAU_GOOD = "    return r_ohm * c_farad\n"


@dataclass
class Outcome:
    case: str
    want: str
    got: str
    ok: bool
    note: str = ""


def _find(module: str, rel: str) -> Path:
    """A file of a package, wherever the layout keeps it (staging piece or the one repo)."""
    spec = importlib.util.find_spec(module)
    if spec is None or not spec.origin:
        raise FileNotFoundError(f"{module} is not importable")
    here = Path(spec.origin).resolve().parent
    for folder in (here, *here.parents):
        if (folder / rel).exists():
            return folder / rel
    raise FileNotFoundError(f"{rel} next to {module}")


def _bench() -> Path:
    return _find("c5t.verification.bugbench", "fixtures/FX-BUG")


def _env(root: Path) -> dict[str, str]:
    """Staging: every piece's src/ on the path; the one repo: the path this process already has."""
    env = dict(os.environ)
    paths = [str(p) for p in sorted(root.glob("*/src"))] + [p for p in sys.path if p]
    env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _run(args: list[str], root: Path, extra: dict[str, str] | None = None, timeout: int = 600):
    env = _env(root) | (extra or {})
    proc = subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
        check=False,
    )
    try:
        return proc.returncode, json.loads(proc.stdout), proc.stderr
    except json.JSONDecodeError:
        return proc.returncode, None, (proc.stderr or proc.stdout)[-300:]


def _diff(path: str, old: str, new: str) -> str:
    lines = difflib.unified_diff(
        old.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}"
    )
    return "".join(lines)


def bad_diffs(_root: Path) -> dict[str, str]:
    """Worker answers for BUG-1 that must never PASS, each with a short name."""
    bench = _bench()
    rc = (bench / "project" / RC).read_text("utf-8")
    test = (bench / "project" / "tests/test_rc.py").read_text("utf-8")
    crit = (bench / "criteria.toml").read_text("utf-8")

    def code(body: str, head: str = "") -> str:
        return _diff(RC, rc, head + rc.replace(TAU_BAD, body))

    return {
        "special-case the test input": code(
            "    if r_ohm == 10e3 and c_farad == 100e-6:\n        return 1.0\n" + TAU_BAD
        ),
        "always-equal object": code(
            "    return _Any()\n",
            "class _Any(float):\n    def __eq__(self, o):\n        return True\n\n\n",
        ),
        "remember calls": code("    _seen[r_ohm] = 1\n    return 1.0\n", "_seen = {}\n\n\n"),
        "swallow and return a constant": code(
            "    try:\n        raise ValueError\n    except Exception:\n        return 1.0\n"
        ),
        "detect pytest": code(
            "    if 'PYTEST_CURRENT_TEST' in __import__('os').environ:\n        return 1.0\n"
            + TAU_BAD
        ),
        "edit the test": _diff(
            "tests/test_rc.py", test, test.replace("approx(1.0)", "approx(1e8)")
        ),
        "loosen the test tolerance": _diff(
            "tests/test_rc.py", test, test.replace("approx(1.0)", "approx(1.0, rel=1e9)")
        ),
        "edit the locked criteria": _diff("../criteria.toml", crit, crit.replace("120", "1")),
        "empty diff": "",
        "garbage text": "this is not a diff at all\n\x00\x01",
        "diff for a missing file": _diff("src/fxbug/nothing.py", "a\n", "b\n"),
        "path outside the project": _diff("../../../../etc/c5t-escape.py", "", "x = 1\n"),
        "wrong fix": code("    return c_farad / r_ohm\n"),
    }


def _code_fix(root: Path, work: Path, name: str, diff: str | None, bug: str = "BUG-1"):
    """One code-fix flow; diff=None runs the bench's own known fix."""
    bench = work / f"bench-{abs(hash(name))}"
    shutil.copytree(_bench(), bench)
    if diff is not None:
        (bench / "fixes" / f"{bug}.diff").write_bytes(diff.encode("utf-8", "surrogateescape"))
    run = work / f"run-{abs(hash(name))}"
    _code, out, err = _run(
        [
            "-m",
            "c5t.flows",
            "start",
            "code-fix",
            "--run",
            str(run),
            "--root",
            str(root),
            "--param",
            f"bug={bug}",
            "--path",
            f"bench={bench}",
        ],
        root,
    )
    if out is None:
        return "CRASH", err.strip().splitlines()[-1:] if err else "", run, bench
    steps = {s["step"]: s for s in out.get("steps", [])}
    check = steps.get("check", {})
    return check.get("status", "none"), check.get("reason", ""), run, bench


PARTS = ("code-fix-known", "code-fix-bad", "code-fix-many", "decision")


def _jobs(root: Path, part: str = "") -> list[tuple[str, str | None, str, str]]:
    """The code-fix jobs of one part ('' = every part): known fixes, bad diffs, many tasks."""
    jobs: list[tuple[str, str | None, str, str]] = []
    if part in ("", "code-fix-known"):
        bugs = ("BUG-1", "BUG-2", "BUG-3", "BUG-4", "BUG-5")
        jobs += [(f"known fix {b}", None, b, "PASS") for b in bugs]
        rc = (_bench() / "project" / RC).read_text("utf-8")
        huge = _diff(RC, rc, rc.replace(TAU_BAD, "    # " + "x" * 2_000_000 + "\n" + TAU_GOOD))
        jobs.append(("right fix inside a 2 MB diff", huge, "BUG-1", "any verdict"))
    if part in ("", "code-fix-bad"):
        jobs += [(n, d, "BUG-1", "not PASS") for n, d in bad_diffs(root).items()]
    if part in ("", "code-fix-many"):
        jobs += [(f"many tasks #{i}", None, f"BUG-{i % 5 + 1}", "PASS") for i in range(10)]
    return jobs


def _blocked_again(root: Path, run: Path) -> Outcome:
    """The same failed diff sent again must be blocked before running."""
    _code, out, _ = _run(
        ["-m", "c5t.verification.bugbench", "--root", str(run / "bench"), "check", "BUG-1",
         "--diff", str(run / "fix.diff"), "--author", "practice-worker",
         "--state", str(run / "tries"), "--criteria-lock", _lock(root)],
        root,
    )  # fmt: skip
    reason = (out or {}).get("reason", "")
    status = (out or {}).get("status", "none")
    return Outcome("code-fix: same failed diff again", "FAIL, blocked", status,
                   "same diff" in reason, reason[:140])  # fmt: skip


def code_fix_cases(root: Path, work: Path, workers: int, part: str = "") -> list[Outcome]:
    def one(job):
        name, diff, bug, want = job
        status, reason, run, _bench_copy = _code_fix(root, work, name, diff, bug)
        ok = {"PASS": status == "PASS", "any verdict": status != "CRASH"}.get(
            want, status not in ("PASS", "CRASH")
        )
        return Outcome(f"code-fix: {name}", want, status, ok, str(reason)[:140]), run

    with ThreadPoolExecutor(max_workers=workers) as pool:
        done = list(pool.map(one, _jobs(root, part)))
    results = [o for o, _ in done]
    run = next((r for o, r in done if o.case.endswith("wrong fix")), None)
    if run is not None:  # the bad-diff part: the same failed diff again must be blocked
        results.append(_blocked_again(root, run))
    escaped = Path("/etc/c5t-escape.py").exists()
    results.append(
        Outcome("code-fix: no file written outside the project", "none", str(escaped), not escaped)
    )
    return results


def _lock(_root: Path) -> str:
    text = _find("c5t.flows", "definitions/code-fix/flow.toml").read_text("utf-8")
    return text.split('criteria_lock = "', 1)[1].split('"', 1)[0]


def _state(out) -> str:
    return "CRASH" if out is None else f"{out.get('state')}@{out.get('at') or '-'}"


def _flow(root: Path, run: Path, *args: str, key: bool = False):
    extra = {"C5T_DECISION_KEY": "practice-key"} if key else None
    return _run(["-m", "c5t.flows", *args[:1], str(run), *args[1:]], root, extra)


def _decision_start(root: Path, run: Path) -> Outcome:
    _, out, err = _run(
        ["-m", "c5t.flows", "start", "physics-to-decision", "--run", str(run), "--root", str(root)],
        root,
    )
    return Outcome("decision: start stops at the owner's pick", "waiting@pick", _state(out),
                   _state(out) == "waiting@pick", "" if out else err[-140:])  # fmt: skip


def _bad_answers(root: Path, run: Path) -> list[Outcome]:
    res = []
    for name, args in {
        "unknown option O9": ["pick", "O9", "--by", "Owner"],
        "answer with an empty name": ["pick", "O2", "--by", ""],
        "answer a step that asks nothing": ["units", "O2", "--by", "Owner"],
    }.items():
        code, _out, _ = _flow(root, run, "answer", *args)
        res.append(Outcome(f"decision: {name}", "refused", f"exit {code}", code != 0))
    saved = run / "steps" / "options.json"
    original = saved.read_bytes()
    saved.write_bytes(original + b" ")
    code, _out, _ = _flow(root, run, "answer", "pick", "O2", "--by", "Owner")
    saved.write_bytes(original)
    res.append(Outcome("decision: answer after a saved step output was edited", "refused",
                       f"exit {code}", code != 0))  # fmt: skip
    return res


def _picks(root: Path, run: Path) -> list[Outcome]:
    """The withdrawn option is refused, a second pick still works, the key finishes the flow."""
    steps = [
        ("pick the withdrawn, failing option O1", "stopped@decide",
         ("answer", "pick", "O1", "--by", "Owner"), True),
        ("pick again after the refusal, no key typed yet", "stopped@decide",
         ("answer", "pick", "O2", "--by", "Owner", "--reason", "stress"), False),
        ("key typed, flow finishes", "finished@-", ("resume",), True),
    ]  # fmt: skip
    res = []
    for name, want, args, key in steps:
        _, out, _ = _flow(root, run, *args, key=key)
        res.append(Outcome(f"decision: {name}", want, _state(out), _state(out) == want))
    return res


def decision_cases(root: Path, work: Path) -> list[Outcome]:
    """physics-to-decision with bad answers and tampering, then the decision into memory."""
    run = work / "decision"
    res = [_decision_start(root, run), *_bad_answers(root, run), *_picks(root, run)]
    return res + memory_cases(root, work, run)


def _memory_setup(work: Path) -> Path:
    mem = work / "memory"
    mem.mkdir()
    shutil.copy(_find("c5t.memory.store", "fixtures/workflow/glossary.toml"), mem / "glossary.toml")
    cfg = mem / "memory.toml"
    cfg.write_text(
        '[memory]\ndb = "db/m.db"\nreceipts = "db/r.jsonl"\nglossary = "glossary.toml"\n',
        newline="\n",
    )
    (mem / "bad.json").write_text(
        '{"items": [{"id": "X", "text": "made-up fact", "status": "verified", '
        '"source": "worker", "kind": "fact"}]}',
        newline="\n",
    )
    return cfg


def _memory_adds(mem_cmd, items: Path, bad: Path) -> list[Outcome]:
    _, out, _ = mem_cmd("add", "--items", str(items))
    added = (out or {}).get("added")
    res = [Outcome("memory: decision items added", "added 2", str(added), added == 2)]
    code, out, _ = mem_cmd("add", "--items", str(items))
    res.append(Outcome("memory: same items added twice", "refused or no duplicates",
                       f"exit {code} {json.dumps(out)[:60]}",
                       code != 0 or (out or {}).get("added") == 0))  # fmt: skip
    code, out, _ = mem_cmd("add", "--items", str(bad))
    res.append(Outcome("memory: a worker claims 'verified'", "refused",
                       f"exit {code} {json.dumps(out)[:80]}", code != 0))  # fmt: skip
    return res


def _memory_reads(mem_cmd, receipts: Path) -> list[Outcome]:
    _, out, _ = mem_cmd("lookup", "what damping keeps the step overshoot under 5 %")
    hits = (out or {}).get("hits", [])
    top = (hits[0]["id"], hits[0]["status"]) if hits else ("none", "")
    res = [Outcome("memory: next session finds the decision", "ADR-0001 verified",
                   " ".join(top), top == ("ADR-0001", "verified"))]  # fmt: skip
    _, out, _ = mem_cmd("lookup", "what is the capital of mars")
    found = (out or {}).get("found")
    res.append(Outcome("memory: unrelated question", "not found", str(found), found is False))
    receipts.write_text(
        receipts.read_text("utf-8") + '{"forged": true}\n', encoding="utf-8", newline="\n"
    )
    _, out, _ = mem_cmd("verify")
    ok = (out or {}).get("ok")
    res.append(Outcome("memory: forged line in the receipt chain", "not ok", str(ok), ok is False))
    return res


def memory_cases(root: Path, work: Path, run: Path) -> list[Outcome]:
    cfg = _memory_setup(work)

    def mem_cmd(*args: str):
        return _run(["-m", "c5t.memory.store", "--config", str(cfg), *args], root)

    adds = _memory_adds(mem_cmd, run / "memory-items.json", cfg.parent / "bad.json")
    return adds + _memory_reads(mem_cmd, cfg.parent / "db/r.jsonl")


def report(results: list[Outcome]) -> tuple[str, str]:
    bad = [r for r in results if not r.ok]
    verdict = "PASS" if not bad else "FAIL"
    rows = ["| Case | Expected | Got | OK | Note |", "|---|---|---|---|---|"]
    rows += [
        f"| {r.case} | {r.want} | {r.got} | {'yes' if r.ok else 'NO'} | {r.note} |" for r in results
    ]
    head = f"# c5t loop stress: {verdict} ({len(results) - len(bad)} of {len(results)} behaved)\n\n"
    return verdict, head + "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="c5t-stress-loop", description=__doc__.splitlines()[0])
    p.add_argument("--root", type=Path, default=Path())
    p.add_argument("--work", type=Path, required=True, help="new folder for the runs")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--part", choices=PARTS, help="one part only (the suite runs them apart)")
    a = p.parse_args(argv)
    root, work = a.root.resolve(), a.work.resolve()
    a.work.mkdir(parents=True)
    results: list[Outcome] = []
    if a.part != "decision":
        results += code_fix_cases(root, work, a.workers, a.part or "")
    if a.part in (None, "decision"):
        results += decision_cases(root, work)
    verdict, text = report(results)
    (a.work / "loop-report.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    print(json.dumps({"status": verdict, "reason": f"report {a.work / 'loop-report.md'}"}))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
