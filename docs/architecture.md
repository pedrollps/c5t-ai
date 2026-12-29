# Architecture

c5t is five machines plus a small shared core. A machine never imports another; one machine
starts another's command in a new process and reads its JSON or files. That keeps each part
replaceable and makes every hand-off visible on disk.

## The plan stage: ten states

The plan stage (`src/c5t/decisions/meeting`) drives the loop. Each step is one command the
owner (or a session) runs; inside a step, the code calls the other machines itself.

| # | State | Command | What it calls | Next |
|---|---|---|---|---|
| 1 | Question | `stage open P1 --question ...` | memory's first look (`c5t-memory attend`) and the pager's first turn | meeting |
| 2 | Meeting | `stage say`, `stage note`, `stage ask P1 -- <cmd>` | the pager pages memory in for each turn; an `ask` runs one allowed machine command and keeps its answer | requirements |
| 3 | Requirements and claims | `stage req draft/why/lock/unlock`, `stage claim add/confirm` | locks go to memory as decisions; extrapolated claims need passing sense checks | plan |
| 4 | Plan | `stage make-plan P1` | builds the plan draft from LOCKED requirements only | approval |
| 5 | Plan approved | `stage approve-plan P1` | stores the plan's sha256; any change to the plan or a requirement drops the approval | execute |
| 6 | May this try run? | first part of `stage execute` | memory refuses a plan that already failed, and everything after three failures | execute |
| 7 | Execute | `stage execute P1 -- c5t-flows start ...` | runs one fixed workflow, which chains machine commands and stops at the owner's questions | judge |
| 8 | Judge | `stage judge P1` | the gate first, then the check named by each LOCKED requirement (up to four in parallel, ordered by `needs`) | record |
| 9 | Record | end of `stage judge` | each PASS goes to memory as VERIFIED, each miss as an UNVERIFIED dead end; the try is counted | answer, or back to 3 |
| 10 | Answer and Anexo A | `c5t-writing annex --claims ... --receipts ...` | builds the annex rows from receipts only; no receipt means HYPOTHESIS | done |

A worker path sits beside the plan stage: `stage work` makes a run folder from the approved
plan, the gateway routes each request (rules first, then a small local router model on
llama.cpp), the scheduler decides where a local turn runs (GPU slot, CPU, or wait), and a Rust
hook shim checks every tool call the worker makes against the plan's scope. The worker's
receipt goes to the judge like any other.

## The judge

`c5t-check <id>` finds the check pack for an id and runs the pack's own command in a new
process. A pack returns one of four verdicts with a reason:

- `PASS`: the requirement is met, with the receipt naming its evidence.
- `FAIL`: it is not met, with the measured miss.
- `INDETERMINATE`: the check could not decide (missing source, timeout, a capped run).
- `SKIPPED`: a tool the check needs is not installed.

Criteria files are locked by sha256 and refused if they change. Solvers and agent code run
through `c5t-cap`, a small Rust launcher that caps memory and time (Job Objects on Windows,
rlimits and a systemd scope on Linux); a run stopped by a cap gives `INDETERMINATE`, never a
pass.

## Memory

| Layer | What it holds | How a lookup reaches it |
|---|---|---|
| L1 working context | a fixed top plus what attention selects before each turn | the plan stage's first look and every turn |
| L2 exact keys | ids, dead-end fingerprints, promoted questions | `c5t-memory lookup` |
| L3 search | SQLite FTS5 with a not-found cut-off and spelling repair | `c5t-memory lookup` |
| Shelves | clusters for fuzzy finds, confirmed by the exact index | lookup and attend |
| File map | one index per folder, like a page table | an `ask` in the stage |

Paging gives every note a stable address. L1 works as a page cache with a token budget, a share
kept for pinned slots, and eviction by heat (LRU and ARC can be chosen). On replayed sessions
the pager had 92 to 99 percent of the needed pages ready, against 82 percent for plain search,
with 63 to 73 percent fewer tokens (stand-in data, not a real workload).

## Workflows

Four fixed workflows in `src/c5t/flows/definitions` chain the machines through commands only:

- `physics-to-decision`: physics checks, then control options simulated against a locked
  requirement, then a meeting, then the owner locks a choice and a decision record is written.
- `code-fix`: a bug as a task, a worker's diff, then the judge's tests decide.
- `technical-writing`: a report's numbers and equations are checked against receipts, then
  Anexo A is built.
- `ecvt-reengage`: a transmission controller's re-engage trace checked against a locked
  bounded-response rule, with a Rerun recording of the worst point.
