# c5t-check: one command for every pack check

    c5t-check data.hash --input fixtures/fx_data/input.json
    c5t-check --list

It picks the pack that owns the check id, runs that pack's own command line in a new process
(packs stay apart, as on the PC), and passes the pack's JSON result on unchanged, adding
`tool_version` only when the pack didn't give one. Exit codes are the ones the PC's
`c5t-check` uses and the test cases' `measure.py` scripts read:

| Exit | Meaning |
|---|---|
| 0 | PASS |
| 1 | FAIL |
| 2 | usage problem (unknown id, unreadable input) |
| 3 | no verdict (INDETERMINATE, SKIPPED, a pack that printed nothing usable) |

The ids each cloud pack owns are listed in `table.py`. Any other id (the PC control pack's nine
checks, phys, paper, search candidates) goes to the PC packs' own command
(`c5t.verification.packs.common.cli`), whose output and exit code are passed on as they are.
In the one repo the build points both `c5t-check` and `c5t-check` here and keeps the PC
command as `c5t-pack-check`. Outside the one repo built on the PC, an id no cloud pack owns
is a usage problem (exit 2).

Never decides anything itself: the verdict is always the pack's own word.

## The gate as a check

`gate.repo` (`python -m c5t.verification.checkrun.gate gate.repo --input gate.json`, input
`{"root": "<repo>"}`) runs lint, size and complexity, dead code, the file map and, where the
repo declares it, the machine rule, and gives one verdict. The plan stage's judge runs it
first when the stage was opened with `--gate-root`, so nothing counts as met on a repo that
fails its own gate.

## Archived laboratory baseline

From the staging root, with core/src and checkrun/src on PYTHONPATH, run
`python -m c5t.verification.checkrun.baseline_freeze PATH_TO_BENCHMARK`. The directory must contain
`ledger.jsonl` and `deliveries/<run>/grade.json`. The command prints a Markdown report.
Exit 3 means missing attempts, exit 2 means invalid evidence or an I/O error, and exit 0
means all 18 grade and cost pairs are present, including any explicit grader errors.
Only use the original archive, or a reconciled copy with exactly one ledger row per attempt.

Add `--freeze NEW_FILE.zip` to preserve the grades, ledger, common prompt, setup, grader,
simulation driver, report and SHA-256 manifest. An incomplete baseline produces no ZIP.
The command refuses to replace existing files. Save the original archive separately for
model sources, worker reports and receipts. The summary does not rerun the grader.
