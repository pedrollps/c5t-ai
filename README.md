# c5t

**An agent harness for physical engineering.**

c5t wraps language models in deterministic checks. Models propose; an independent judge decides.
Every claim that reaches a report is either backed by a receipt from a check (a test, a
simulation, a units check, a Lean proof, a cited source) or marked as a hypothesis. The goal is
an engineering assistant whose output can be trusted at a glance, for work like control design,
multiphysics models, firmware and technical reports.

> **Status: work in progress.** This is a portfolio snapshot of a personal project, not a
> release. Much of it is written and unit-tested; not every path has run end to end, and some
> parts are only half wired. See [docs/status.md](docs/status.md) for an honest list.

## The idea

LLMs are good at proposing and bad at knowing when they are wrong. c5t keeps the two jobs apart:

- **Models propose** plans, code, equations and options.
- **A deterministic judge decides** whether a requirement is met, using checks that do not
  depend on the model that did the work.
- **The human locks** requirements and approves plans. Nothing that changes the world runs
  without that approval.
- **Memory remembers failures.** A plan that already failed is refused, and three failed tries
  stop the loop until the owner resets it.

## Five machines

The code is split into five machines. They never import each other; they talk through
commands, files and JSON (enforced by [import rules](.importlinter)).

| Machine | Folder | Job |
| --- | --- | --- |
| Search | [`search`](src/c5t/search) | Find and vet sources: arXiv, Crossref, OpenAlex, Semantic Scholar, Zotero, web search; book page checks; a local file index |
| Verification | [`verification`](src/c5t/verification) | The judge, the gate, and the scientific check packs (control, model, field, circuit, firmware, data, optimization, Lean, units, writing...) |
| Decisions | [`decisions`](src/c5t/decisions) | The plan stage: meetings between model seats, requirements (DRAFT, then LOCKED), claims, decision records |
| Memory | [`memory`](src/c5t/memory) | Layered memory with paging, failed-attempt fingerprints, the three-try brake, session handoff |
| Execution | [`execution`](src/c5t/execution) | Gateway and routing, workers (Pi, Codex and others), scheduler, approval keys, scope hook, offload |

Shared code lives in [`core`](src/c5t/core) (receipts, hashing, locks, run folders).
[`flows`](src/c5t/flows) defines four workflows that chain the machines, and
[`visuals`](src/c5t/visuals) plus the Rust [screens](crates/ui) show the results.

## The loop

```
  question ──► memory first look ──► meeting (models propose, challenge, search, check)
                                            │
                                            ▼
                          requirements: DRAFT ──► LOCKED by the owner
                                            │
                                            ▼
                   plan (built from LOCKED requirements only) ──► approved by the owner
                                            │
                     memory: same failed plan? brake tripped? ──► refuse
                                            │
                                            ▼
                            execute (fixed workflow, workers)
                                            │
                                            ▼
                judge: gate first, then each LOCKED requirement's check
                                            │
                 ┌──────────────────────────┴───────────────────────────┐
                 ▼                                                      ▼
     PASS: stored in memory as VERIFIED                miss: stored as an UNVERIFIED dead end,
     answer + Anexo A built from receipts               back to requirements (3 misses = brake)
```

The plan stage is a state machine with ten states; each step is one command
(`c5t-decisions stage <step>`), and inside a step the code calls the other machines by
subprocess. [docs/architecture.md](docs/architecture.md) walks through it state by state.

## Receipts and Anexo A

Every check writes a receipt: what was checked, the inputs and their sha256, the verdict
(`PASS`, `FAIL`, `INDETERMINATE`, `SKIPPED`) and the reason. Reports carry an annex
("Anexo A") built **only from receipts**: one row per claim, the worst verdict wins, and a
claim with no receipt is printed as `HYPOTHESIS`. Claims are marked `sourced`, `checked` or
`extrapolated`; an extrapolated claim still has to pass sense checks (units, balances, limits),
and an answer from the open web never counts as a source on its own.

Examples of checks in the packs:

- **Control:** gain and phase margins, control barrier functions, interlocks (python-control,
  CVXPY, Z3).
- **Models:** signal temporal logic on simulation traces (RTAMT), Modelica and FMU runs,
  a refusal when a model only passes because a parameter moved after a failure.
- **Field:** small FEM cases (scikit-fem) and a Rust reader for CalculiX results.
- **Lean:** equations stated in Lean 4 with Mathlib and proved through LeanInteract, with the
  statements and allowed axioms locked by hash.
- **Units and sense:** every parameter needs a unit (Pint), a dimension and a source.
- **Writing:** deterministic checks for AI-sounding prose (Vale rules, readability, lexicon),
  calibrated separately for technical and fiction writing.

## Guard rails

- **Gate first.** Fast checks (ruff, lizard complexity, vulture, import rules, file map, size
  limits) run before any test suite.
- **Locked criteria.** Check criteria and tolerances live in files locked by sha256; the judge
  refuses a criteria file that changed.
- **Anti-gaming.** Edits that weaken tests, loosen requirements or touch protected files are
  held for the owner's signature, never applied silently.
- **Approvals.** Plan approval uses Windows Hello on Windows and the system account prompt on
  Linux; a hardware-key path is built but off.
- **Fail closed.** The scope hook that guards worker tool calls refuses everything if it is
  missing.
- **One file, one job.** Every Python file starts with one line saying what it does;
  [MAP.md](MAP.md) is generated from those lines and checked by the gate.

## Tech

Python 3.12 with uv · Rust (screens, hook shim, CalculiX reader, index helpers) · Lean 4 +
Mathlib · Z3 and CLIPS · python-control, CVXPY, SciPy, scikit-fem, OpenModelica (OMPython),
FMPy, RTAMT · Pint and SymPy · SQLite FTS5 memory with optional sqlite-vec clusters · llama.cpp
for local models · Herdr panes with ratatui screens · Marimo notebooks and Rerun traces ·
pytest, ruff, lizard, vulture, import-linter.

Tools and libraries used are listed in [CREDITS.md](CREDITS.md) and [NOTICE](NOTICE).

## Layout

```
src/c5t/
  core/           shared contracts: receipts, hashing, locks, run folders
  search/         sources, book checks, file index, candidates
  verification/   judge (loop), gate, packs/<pack>, bug and worker benches, stress catalog
  decisions/      plan stage and meetings, decision records
  memory/         store (layers, brake, handoff), paging
  execution/      gateway, harness, hook, scheduler, oracle, offload, codemode, pop
  flows/          the four cross-machine workflows
  visuals/        Rerun traces, Marimo notebooks
crates/ui/        Rust screens (Herdr plugin)
fixtures/         practice problems with known answers and mutants the judge must catch
benchmarks/       system-identification benchmark tasks
tests/            integration tests
```

Each feature folder keeps its code, tests and README together. All fixtures use textbook values
or invented numbers; no real project data is included.

## Trying it

```sh
uv sync --python 3.12 --group pc-dev
uv run python -m c5t.verification.gate.map check .   # the file map is current
uv run python -m c5t.flows list                     # the four workflows
uv run pytest src/c5t/decisions -q                  # plan-stage tests
```

Most packs need their own extras (`uv sync --extra control`, `--extra model`, ...). The full
checklist of what to install on Windows and Pop!_OS is in [INSTALL.md](INSTALL.md). Prebuilt
Rust binaries are not committed; build them with `cargo build --release` in each crate.

## License

[MIT](LICENSE).
