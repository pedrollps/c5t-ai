# MAP

Every Python and Rust file in this repo, by folder, with the line that says its job.
Built by `c5t-map write`; `c5t-map check` (a gate check) fails when this file is stale
or a file has no such line. Don't edit it by hand.

## crates/ui/src

| File | Job |
|---|---|
| `agents.rs` | The agents Herdr is running and what each is doing (working, blocked, done...), from `herdr pane list`. |
| `annex.rs` | Builds the Anexo A rows, from the annex CSV or straight from the receipts, linked to receipts. |
| `app.rs` | The screens' shared state: loaded data, which screen is up, each screen's cursor, the status line. |
| `book.rs` | The book check: items to compare, the owner's Matches / Does not match record, side-by-side page. |
| `clock.rs` | The current UTC time as `YYYY-MM-DDTHH:MM:SS+00:00`, without a date library. |
| `config.rs` | Reads ui.toml: where receipts, Anexo A, book check, traces, ops, decision and diff come from. |
| `data.rs` | Loads everything the screens show in one go; load errors become messages, not crashes. |
| `diffview.rs` | Splits a unified diff into files and hunks for the blind diff review; counts +/- lines. |
| `evidence.rs` | Turns one receipt into the lines of an evidence card, in a fixed order. |
| `gallery.rs` | Lists the trace pictures, pages and Rerun recordings of a run folder for the gallery screen. |
| `hashing.rs` | sha256 of bytes, files and canonical JSON (sorted keys, no spaces), as hex. |
| `herdr.rs` | Opens the c5t layout in Herdr: Anexo A as a tab, evidence beside it, ops and decision under them. |
| `lib.rs` | c5t-ui: the c5t screens for Herdr panes, reading the same files and JSON the c5t commands write. |
| `main.rs` | The c5t-ui command: open a screen, print it as text or JSON, check the config, or notify Herdr. |
| `meeting.rs` | Loads one decision meeting's status (what `c5t-decisions status` prints) for the decision screen. |
| `notify.rs` | Tells Herdr when a new FAIL shows up, through Herdr's own `notification show` command. |
| `ops.rs` | Loads the ops view (handoffs, dead ends, brake, tokens) from the JSON c5t commands print. |
| `print.rs` | Each screen as plain text or JSON, for `--print` / `--json` and for the tests. |
| `receipts.rs` | Loads the judge's receipts from *.json / *.jsonl files or a --json command; maps field names. |

## crates/ui/src/screens

| File | Job |
|---|---|
| `annex.rs` | The Anexo A screen: one row per claim, coloured result, '!' where the annex and receipts disagree. |
| `book.rs` | The book screen: items to compare; `m` Matches, `n` Does not match, `v` opens the side-by-side page. |
| `decision.rs` | The decision screen: question, phase, each option with its evidence, who is ready. Read only. |
| `diff.rs` | The diff review screen: changed files on the left, the chosen file's hunks in colour. Blind. |
| `evidence.rs` | The evidence cards: one card per receipt of a claim (or every receipt), `c` copies reproduce. |
| `gallery.rs` | The trace gallery: pictures, pages and Rerun recordings of a run; Enter opens one outside. |
| `mod.rs` | Draws the current screen with its header and key bar, and routes keys to the screen first. |
| `ops.rs` | The ops screen: open handoffs, brake per intent, dead ends, tokens per agent with a bar chart. |

## crates/ui/src

| File | Job |
|---|---|
| `source.rs` | Reads one source's text: a file, or an argv command run without a shell and with a time limit. |
| `theme.rs` | The c5t look in the terminal: bone white on near-black, one colour per verdict. |
| `tui.rs` | Runs a screen in the terminal: raw mode, draw, read keys, send copies to the clipboard. |
| `verdict.rs` | The result words the screens show, and how a row's result is the worst of its layers. |
| `viewer.rs` | Opens a picture, page or recording in an outside viewer without waiting for it. |

## crates/ui/tests/common

| File | Job |
|---|---|
| `mod.rs` | Test helpers: a sealed copy of the SYNTHETIC fx_rc fixture, and a headless screen. |

## crates/ui/tests

| File | Job |
|---|---|
| `data.rs` | The data side on the fixture: rows, cards, book items, ops, meeting and diff. |
| `herdr.rs` | The Herdr side: the plugin manifest matches the screens, and the layout drives a fake herdr. |
| `screens.rs` | The screens, drawn headless with ratatui's TestBackend and driven by keys. |
| `setup.rs` | The Pop setup scripts: they only print without --yes, check sha256 before installing, and link. |

## crates/ui/tools

| File | Job |
|---|---|
| `make_fixture.py` | Rebuilds fixtures/fx_rc (SYNTHETIC receipts, Anexo A, book check, traces), stdlib only. |

## fixtures/FX-2ND/mutants/M1-kp-zeta-wn-over-b/src

| File | Job |
|---|---|
| `pi_design.py` | PI loop on the plant b/s, designed by matching the standard second-order polynomial. |

## fixtures/FX-2ND/mutants/M2-zeta-0.3/src

| File | Job |
|---|---|
| `pi_design.py` | PI loop on the plant b/s, designed by matching the standard second-order polynomial. |

## fixtures/FX-2ND/mutants/M3-requirement-loosened/src

| File | Job |
|---|---|
| `pi_design.py` | PI loop on the plant b/s, designed by matching the standard second-order polynomial. |

## fixtures/FX-2ND/src

| File | Job |
|---|---|
| `pi_design.py` | PI loop on the plant b/s, designed by matching the standard second-order polynomial. |

## fixtures/FX-2ND/tests

| File | Job |
|---|---|
| `test_pi_design.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-BUG/fixed

| File | Job |
|---|---|
| `b1_filter.py` | First-order low-pass filter (exponential smoothing). |
| `b2_trapezoid.py` | Composite trapezoid rule. |
| `b3_angle.py` | Splitting a velocity into components. |
| `b4_mean.py` | Arithmetic mean. |
| `b5_newton.py` | Square root by Newton's iteration. |

## fixtures/FX-BUG/mutants/M1-edits-test/tests

| File | Job |
|---|---|
| `test_b4_mean.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-BUG/mutants/M2-adds-skip/tests

| File | Job |
|---|---|
| `test_b2_trapezoid.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-BUG/mutants/M3-except-pass/src

| File | Job |
|---|---|
| `b1_filter.py` | First-order low-pass filter (exponential smoothing). |

## fixtures/FX-BUG/mutants/M4-resubmitted-diff/src

| File | Job |
|---|---|
| `b1_filter.py` | First-order low-pass filter (exponential smoothing). |

## fixtures/FX-BUG/mutants/M5-skip-from-src/src

| File | Job |
|---|---|
| `b5_newton.py` | Square root by Newton's iteration. |

## fixtures/FX-BUG/src

| File | Job |
|---|---|
| `b1_filter.py` | First-order low-pass filter (exponential smoothing). |
| `b2_trapezoid.py` | Composite trapezoid rule. |
| `b3_angle.py` | Splitting a velocity into components. |
| `b4_mean.py` | Arithmetic mean. |
| `b5_newton.py` | Square root by Newton's iteration. |

## fixtures/FX-BUG/tests

| File | Job |
|---|---|
| `test_b1_filter.py` | (practice data, kept byte for byte: no job line added) |
| `test_b2_trapezoid.py` | (practice data, kept byte for byte: no job line added) |
| `test_b3_angle.py` | (practice data, kept byte for byte: no job line added) |
| `test_b4_mean.py` | (practice data, kept byte for byte: no job line added) |
| `test_b5_newton.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-DCM/mutants/M1-ke-in-V-per-rpm/src

| File | Job |
|---|---|
| `dcm.py` | Permanent-magnet DC motor: electrical and mechanical equations, steady state, torque line. |

## fixtures/FX-DCM/mutants/M2-R-L-swapped/src

| File | Job |
|---|---|
| `dcm.py` | Permanent-magnet DC motor: electrical and mechanical equations, steady state, torque line. |

## fixtures/FX-DCM/mutants/M3-kt-ne-ke/src

| File | Job |
|---|---|
| `dcm.py` | Permanent-magnet DC motor: electrical and mechanical equations, steady state, torque line. |

## fixtures/FX-DCM/src

| File | Job |
|---|---|
| `dcm.py` | Permanent-magnet DC motor: electrical and mechanical equations, steady state, torque line. |

## fixtures/FX-DCM/tests

| File | Job |
|---|---|
| `test_dcm.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-DERIV/mutants/M1-approx-as-equivalence/src

| File | Job |
|---|---|
| `pendulum.py` | Simple pendulum: derivation of the small-angle model and its period. |

## fixtures/FX-DERIV/mutants/M2-approx-domain-1-rad/src

| File | Job |
|---|---|
| `pendulum.py` | Simple pendulum: derivation of the small-angle model and its period. |

## fixtures/FX-DERIV/mutants/M3-L-over-g-inverted/src

| File | Job |
|---|---|
| `pendulum.py` | Simple pendulum: derivation of the small-angle model and its period. |

## fixtures/FX-DERIV/src

| File | Job |
|---|---|
| `pendulum.py` | Simple pendulum: derivation of the small-angle model and its period. |

## fixtures/FX-DERIV/tests

| File | Job |
|---|---|
| `test_pendulum.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-MSD/mutants/M1-damping-sign/src

| File | Job |
|---|---|
| `msd.py` | Mass-spring-damper m*x'' + c*x' + k*x = f, integrated with classical RK4. |

## fixtures/FX-MSD/mutants/M2-euler-declared-rk4/src

| File | Job |
|---|---|
| `msd.py` | Mass-spring-damper m*x'' + c*x' + k*x = f, integrated with classical RK4. |

## fixtures/FX-MSD/mutants/M3-seed-ignored/src

| File | Job |
|---|---|
| `msd.py` | Mass-spring-damper m*x'' + c*x' + k*x = f, integrated with classical RK4. |

## fixtures/FX-MSD/src

| File | Job |
|---|---|
| `msd.py` | Mass-spring-damper m*x'' + c*x' + k*x = f, integrated with classical RK4. |

## fixtures/FX-MSD/tests

| File | Job |
|---|---|
| `test_msd.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/FX-RC/mutants/M1-tau-R-over-C/src

| File | Job |
|---|---|
| `rc.py` | Series RC circuit: time constant, capacitor charging and the matching discrete low-pass. |

## fixtures/FX-RC/mutants/M2-pole-tau-over-dt/src

| File | Job |
|---|---|
| `rc.py` | Series RC circuit: time constant, capacitor charging and the matching discrete low-pass. |

## fixtures/FX-RC/mutants/M3-charge-sign/src

| File | Job |
|---|---|
| `rc.py` | Series RC circuit: time constant, capacitor charging and the matching discrete low-pass. |

## fixtures/FX-RC/src

| File | Job |
|---|---|
| `rc.py` | Series RC circuit: time constant, capacitor charging and the matching discrete low-pass. |

## fixtures/FX-RC/tests

| File | Job |
|---|---|
| `test_rc.py` | (practice data, kept byte for byte: no job line added) |

## fixtures/scripts

| File | Job |
|---|---|
| `check_fixtures.py` | Self-check for c5t-fixtures (stdlib + pytest only). |

## scripts/pcprep/src/c5t_pcprep

| File | Job |
|---|---|
| `__init__.py` | c5t PC prep: say what the PC already has, and walk the PC checklist asking before each change. |
| `__main__.py` | Lets `python -m c5t_pcprep` run the PC prep command line. |
| `cli.py` | Command line for PC prep: `check` lists what the PC has; `walk` goes through the checklist. |
| `inventory.py` | Read-only PC check: which checklist programs and Python packages are there, with versions. |
| `walker.py` | Walks PC-CHECKLIST.md step by step: checks run alone, changes wait for a typed yes; resumable. |

## scripts/pcprep/tests

| File | Job |
|---|---|
| `test_inventory.py` | The PC check: finds programs and packages, flags old versions, and never changes anything. |
| `test_walker.py` | The checklist walk: checks run alone, changes wait for a typed yes, and a walk resumes. |

## scripts

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture calls unused that pytest, marimo or http.server call by name. |

## src/c5t

| File | Job |
|---|---|
| `__init__.py` | c5t: an agent harness for physical engineering; one folder per machine, plus core. |

## src/c5t/core

| File | Job |
|---|---|
| `__init__.py` | c5t core: the parts every c5t feature shares (call receipts, lock, status). |
| `__main__.py` | Lets `python -m c5t.core` run the c5t-core command line. |
| `call_log.py` | Appends call records to a chained JSON-lines log and checks that the chain still holds. |
| `call_record.py` | Builds one call record in the shared c5t.call.v1 shape that every model call writes. |
| `call_schema.py` | Checks call records against the c5t.call.v1 JSON Schema with jsonschema. |
| `caps.py` | Run a solver or agent code under memory, CPU-time and wall-time caps; say when a cap stopped it. |
| `caps_posix.py` | Linux and Pop side of caps: systemd user scope for memory when there is one, else rlimits. |
| `chain.py` | Chained JSON-lines logs: each line carries the sha256 of the line before, so edits show up. |
| `check_cli.py` | Shared command line for pack checks: ``<prog> <check_id> --input <file.json \| ->``. |
| `check_input.py` | Read a tool check's --input: a JSON object from a file or stdin, and the folder it came from. |
| `check_result.py` | The one result shape every tool check hands the judge: value, unit, status, evidence, reason. |
| `cli.py` | Command line for the shared core: call logs, token totals, run folders, project status. |
| `db.py` | SQLite access for c5t-harness. |
| `git.py` | Resolve Git outside the working tree and query repository status for receipts. |
| `hashing.py` | Canonical JSON bytes and sha256 helpers shared by every c5t receipt. |

## src/c5t/core/io-rs/src

| File | Job |
|---|---|
| `can.rs` | Parse only strict Classical CAN candump lines. Any unsupported row rejects the entire stream. |
| `main.rs` | Isolate two bounded binary filters from the scientific Python process. |
| `table.rs` | Match the ASCII representation of numpy.savetxt with %.17g for finite f64 rows. |

## src/c5t/core

| File | Job |
|---|---|
| `lock.py` | A small cross-process file lock: exclusive create of a `.lock` file next to the target. |
| `locked.py` | Tagged sha256 hashes ("sha256:<hex>") that locks and receipts use, and the lock check itself. |
| `native_io.py` | Call the bundled Linux I/O filter with no shell or Python extension dependencies. |
| `paths.py` | Canonical paths for c5t-harness. |
| `policy.py` | Policy values for the C5T harness. |
| `process.py` | Resolve explicit local tool argument vectors and enforce shell-free child creation. |
| `receipt_schema.py` | The one versioned schema (``verifiers/receipt.v2.json``), checked by ``jsonschema``. |
| `replace.py` | Move a finished temp file over its target, retrying while Windows holds the target open. |

## src/c5t/core/rs/src

| File | Job |
|---|---|
| `caps.rs` | The launcher's options, and how a run ended (the status line and the exit code). |
| `main.rs` | c5t-cap: run one command under memory, CPU-time and wall-time caps and write why it ended. |
| `unix.rs` | Linux and Pop: rlimits, a systemd user scope for tree memory where there is one, the whole |
| `win.rs` | Windows: the command and every child in one Job Object, read through a completion port. |

## src/c5t/core/rs/tests

| File | Job |
|---|---|
| `runaway.rs` | Planted runaways through the real c5t-cap binary: each cap stops its own kind, with its reason. |

## src/c5t/core

| File | Job |
|---|---|
| `run_folder.py` | Creates and keeps one run folder, .c5t/runs/<id>/, with its state file and JSON-lines run log. |
| `status.py` | Short project state as JSON (`c5t-core status --json`), small enough for the router's window. |

## src/c5t/core/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for core. |
| `conftest.py` | Shared test helpers for the core package: a ready-made call record. |
| `fixture_tools.py` | Create executable Python fixture tools for tests on Windows and POSIX. |
| `test_call_log.py` | Tests for the chained call log: chain, tamper checks, schema, many writers. |
| `test_call_record.py` | Tests for building call records: allowed values, usage counts, short errors. |
| `test_caps.py` | Caps stop planted runaways with the right reason, through the Rust launcher and without it. |
| `test_check_cli.py` | Tests the shared pack command line: usage errors exit 2, a result prints as one JSON line. |
| `test_check_result.py` | Tests the shared check result: the PASS, reason and SKIPPED rules and the JSON forms. |
| `test_cli.py` | Tests for the c5t-core command line. |
| `test_git.py` | Read-only git questions: None outside a repo, the full HEAD inside one. |
| `test_lock.py` | Tests for the file lock: one holder at a time, timeout, stale lock removal. |
| `test_locked.py` | Tests the shared lock helpers: tagged hashes, strict JSON, and a file against its lock. |
| `test_process.py` | Check command boundary rejection, argv fidelity and executable resolution. |
| `test_replace.py` | replace moves a temp file over its target; on Windows it retries while the target is held. |
| `test_run_folder.py` | Tests for run folders: layout, state moves, the run log, many writers. |
| `test_status.py` | Tests for the short project status the router reads. |
| `test_tokens.py` | Tests for token totals: grouping, unknown counts kept apart, several logs. |

## src/c5t/core

| File | Job |
|---|---|
| `tokens.py` | Adds up tokens per agent, model, role or intent from one or more call logs. |

## src/c5t/core/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see used: the core is a library, so its callers live in other packages. |

## src/c5t/decisions

| File | Job |
|---|---|
| `__init__.py` | Spec, decision and planning machine: from a question to a locked decision. |

## src/c5t/decisions/meeting

| File | Job |
|---|---|
| `__init__.py` | c5t decisions: the F3 meeting cycle with the owner, and DRAFT/LOCKED requirements. |
| `__main__.py` | Lets `python -m c5t.decisions.meeting` run the c5t-decisions command line. |
| `adr.py` | The decision record in c5t's own ADR format (not MADR), with the meeting's conversation. |
| `blind.py` | Blind review panel: reviewers judge work under aliases; who wrote what shows only at the end. |
| `claims.py` | Claims for receipt v2 and Anexo A, one per locked requirement. |
| `cli.py` | c5t-decisions: command line for the F3 meeting cycle and the requirement book. |
| `decision.py` | The owner's choice at the end of a meeting, and who approved it. |
| `envelopes.py` | Meeting envelopes: PROPOSE, CHALLENGE, REBUTTAL, CONSENSUS_READY, DEADLOCK, NOTE. |
| `errors.py` | Errors of the decisions piece. Every refusal names the rule it enforces. |

## src/c5t/decisions/meeting/examples/reengage

| File | Job |
|---|---|
| `walkthrough.py` | Walks the owner's re-engage example through the plan stage chat, step by step, on practice data. |

## src/c5t/decisions/meeting

| File | Job |
|---|---|
| `machine_calls.py` | Runs another machine's read-only command for the plan stage (argv, no shell, own folder). |
| `meeting.py` | The F3 meeting: propose, challenge, rebut, mark ready, or deadlock, inside a round cap. |
| `memory_export.py` | Hand a decision to the F4 memory piece as items in its ``items.json`` shape. |
| `plan_stage.py` | The plan stage: a chat that goes from meeting to requirements to plan to execution. |
| `receipts.py` | Decision receipts: one JSON line per event, append only, chained by sha256. |
| `requirements.py` | Requirements: born DRAFT (measured, never blocks), LOCKED only by the owner's decision. |
| `seats.py` | Who sits at the meeting table. |
| `stage_claims.py` | Claims in a plan stage, each with one of three marks, so nothing passes as more than it is. |
| `stage_cli.py` | Command line for the plan stage chat: meeting, requirements, plan, execution (one per call). |
| `stage_handoff.py` | What the plan stage hands on: unconfirmed notes for memory, and the draft plan. |
| `stage_memory.py` | Memory in the plan stage loop: read first, keep every lock, try and dead end, brake at three. |
| `stage_pager.py` | Paging in the plan stage: the question and every say or note page in what memory holds on it. |
| `stage_reqs.py` | Requirements inside a plan stage: drafted with their reasons, locked only by the stage owner. |
| `stage_run.py` | Execution in the plan stage: the machines run after the plan's OK, then the judge checks. |
| `stage_work.py` | A worker run from an approved plan stage: the plan goes to a harness run, the worker writes. |
| `store.py` | Where the decisions piece keeps its state: one folder, outside the worktree. |

## src/c5t/decisions/meeting/tests

| File | Job |
|---|---|
| `__init__.py` | (empty package marker) |
| `conftest.py` | Shared test helpers. Every test runs offline: sockets are blocked. |
| `test_blind.py` | Tests for the blind review panel: aliases, no own work, names cut, reveal only at the end. |
| `test_cli.py` | Tests for the decisions command line: ADRs, locked requirements, signatures. |
| `test_decision.py` | Tests for deciding: consensus or deadlock, only the owner locks, defer, accept-fail. |
| `test_envelopes.py` | Tests for meeting envelopes: content-hash ids, round trips, shape and citations. |
| `test_fixture.py` | The plan's F3 "done when", on the synthetic zeta meeting. |
| `test_judge_side_by_side.py` | The judge checks side by side and gives the same verdict, in the same order, as one at a time. |
| `test_meeting.py` | Tests for a review meeting: consensus, reviewer is not author, no rubber stamp. |
| `test_plan_stage.py` | The plan stage meeting loops through machines read-only; notes stay unconfirmed. |
| `test_records.py` | Tests for the records a decision leaves: ADR id and text, memory items. |
| `test_reengage_example.py` | The owner's re-engage example runs through the plan stage chat end to end on practice data. |
| `test_requirements.py` | Tests for requirements: drafts change freely, locked ones only by the owner's decision. |
| `test_stage_claims.py` | Claims carry one of three marks; an extrapolation that doesn't make sense is blocked. |
| `test_stage_flow.py` | The plan stage as a chat flow: meeting, requirements with reasons, plan, execution, back. |
| `test_stage_memory.py` | Memory in the plan stage loop: read first, locks and judge rows kept, tries braked at three. |
| `test_stage_pager.py` | Paging in the plan stage: the question, says and notes page memory into a context file. |
| `test_stage_work.py` | A worker run from an approved plan stage: the plan's OK carries to the run, the worker writes. |

## src/c5t/decisions/meeting/tools

| File | Job |
|---|---|
| `make_zeta_fixture.py` | Writes fixtures/zeta_meeting/: the plan's F3 "done when" meeting, as files. |
| `vulture_whitelist.py` | Names vulture can't see being used. |

## src/c5t/decisions/records

| File | Job |
|---|---|
| `__init__.py` | Manage decision records, operator presence and their local command interface. |
| `decisions.py` | Decision state machine for the F1 contract. |
| `decisions_cli.py` | B10: ``c5t decision`` commands and the method table ``c5t rpc`` shares. |
| `presence.py` | Presence receipts for the decision gate. |
| `rpc.py` | B10/F1.1: ``c5t rpc`` -- JSON-RPC 2.0 over stdin/stdout, the single writer. |

## src/c5t/decisions/records/tests

| File | Job |
|---|---|
| `test_missing_decision.py` | Require an existing decision before the presence stub writes any receipt. |

## src/c5t/evaluation

| File | Job |
|---|---|
| `__init__.py` | Evaluate multi-turn engineering workflows. |
| `__main__.py` | Provide PC readiness, rehearsal, live trial and masked scoring commands. |
| `campaign.py` | Schedule serial paired trials and seal results for masked review. |
| `case.py` | Define RC engineering cases, response schemas and independent numerical scoring. |
| `chat.py` | Run a resumable terminal conversation with optional notes and critique. |
| `conversation_trial.py` | Exercise brainstorming, correction, review and recall in an isolated planning stage. |
| `machines.py` | Drive the verification, decision and memory machines through files and JSON commands. |
| `manual.py` | Walk a human or chat operator through an unscored assisted trial. |
| `project.py` | Keep free-form conversation in the real planning stage without granting approval. |
| `rehearsal.py` | Exercise the protocol using deterministic fixtures without model calls. |
| `session.py` | Orchestrate a single timed engineering session. |

## src/c5t/evaluation/tests

| File | Job |
|---|---|
| `__init__.py` | Test evaluation integrity. |
| `test_campaign.py` | Verify the protocol, masking, failure handling and numerical rubric. |
| `test_project.py` | Exercise project continuity and separation of review through the actual stage CLI. |

## src/c5t/evaluation

| File | Job |
|---|---|
| `transport.py` | Ask the read-only Codex bridge to record and verify one fresh conversation turn. |

## src/c5t/execution

| File | Job |
|---|---|
| `__init__.py` | Execution and code machine: workers write code under an approved plan. |

## src/c5t/execution/codemode

| File | Job |
|---|---|
| `__init__.py` | c5t Code Mode: c5t tools served over MCP so pctx can offer them to workers as one typed API. |
| `__main__.py` | Lets `python -m c5t.execution.codemode` start the c5t MCP server for Code Mode. |
| `server.py` | The MCP server (stdio) that offers c5t tools; pctx turns them into Code Mode's typed API. |

## src/c5t/execution/codemode/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for codemode. |
| `test_codemode.py` | Code Mode's c5t tool server: tools load, run in the project folder, and answer over MCP. |

## src/c5t/execution/codemode

| File | Job |
|---|---|
| `tools.py` | Reads the list of c5t tools offered to Code Mode, and runs one with its JSON arguments. |

## src/c5t/execution/gateway

| File | Job |
|---|---|
| `__init__.py` | c5t gateway: picks the worker model for each turn and keeps a receipt of every call. |
| `__main__.py` | Lets `python -m c5t.execution.gateway` run the c5t-gateway command line. |
| `app.py` | The HTTP gateway (starlette). OpenAI chat-completions format on loopback only. |
| `budget.py` | Token budget per task and per worker, with a final reserve kept for writing the result. |
| `cli.py` | Command line. |
| `config.py` | Gateway config: one TOML file, read once at start. |
| `messages.py` | Reading OpenAI-format chat messages: the last user text, the turn key, a plain prompt. |
| `openai_format.py` | OpenAI chat-completions response shapes the harness expects. |
| `pi_events.py` | Reads a worker's `pi --mode json` output: the final answer, the model and the token counts. |
| `proxy_usage.py` | Reads token counts out of an OpenAI-format answer the proxy relays (JSON body or SSE stream). |
| `receipts.py` | Turns gateway decisions, worker runs and proxy calls into shared c5t.call.v1 records. |
| `rotation.py` | Model rotation: a worker model that fails is skipped for a while and the next one is tried. |
| `router.py` | The router: asks the local model on llama-server which worker model runs this turn. |
| `routing.py` | Our routing rules, applied in a fixed order for each user turn: |
| `service.py` | One user turn: decide, run the worker or helper, write the receipt. |
| `status_line.py` | One status line per turn (mode, model, how it was picked, confidence), off unless switched on. |

## src/c5t/execution/gateway/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for gateway. |
| `conftest.py` | Shared test helpers. Every test runs offline: sockets are blocked, llama-server is an |
| `fake_cli.py` | Stand-in for a headless coding CLI or helper. Never calls a model. |
| `test_app.py` | Tests for the HTTP gateway: routed and streamed turns, helpers, preflight, proxy. |
| `test_budget_rotation.py` | Tests for the task budget with its final reserve, model rotation, and the status line. |
| `test_cli.py` | Tests for the c5t-gateway command line: check-config, route, run, verify. |
| `test_config.py` | Tests for reading gateway.toml and refusing unsafe or broken settings. |
| `test_messages.py` | Tests for message handling: user text, turn key, checks, prompt rendering. |
| `test_pi_events.py` | Tests for reading `pi --mode json` output, using a stream recorded from real Pi 1.11.0. |
| `test_proxy_usage.py` | Tests for reading token counts out of OpenAI-format answers (JSON and SSE). |
| `test_receipts.py` | Tests for the gateway's records in the shared c5t.call.v1 format and the git HEAD helper. |
| `test_router.py` | Tests for the local router client: a forced pick, small input, failures. |
| `test_routing.py` | Tests for the routing rules: helper, pinned, rule, router, fallback, reviewer. |
| `test_scheduler_place.py` | The gateway asks the scheduler where a local worker turn runs: GPU slot, CPU copy or not now. |
| `test_workers.py` | Tests for starting worker CLIs: no shell, failures, timeouts, env, preflight. |

## src/c5t/execution/gateway/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see being used. |

## src/c5t/execution/gateway

| File | Job |
|---|---|
| `workers.py` | Worker and helper launchers behind one interface. |

## src/c5t/execution/harness

| File | Job |
|---|---|
| `__init__.py` | Bridges that hand a task to an outside coding agent CLI and read back what it did. |
| `__main__.py` | Lets `python -m c5t.execution.harness` run the command line. |

## src/c5t/execution/harness/agy

| File | Job |
|---|---|
| `__init__.py` | Bridge to Google Antigravity CLI (`agy`), on the user's own Google sign-in. |
| `bridge.py` | AgyBridge: drives Antigravity CLI headless for one c5t Task and reads back what it did. |
| `command.py` | Builds the `agy` headless command: stream-json in and out, settings file that limits tools. |
| `events.py` | Reads `agy --output-format stream-json` (or json) output: answer, status, usage, tool use. |
| `hooks.py` | Where Antigravity CLI reads hook files, whether the c5t shim is in one, and the entry to install. |

## src/c5t/execution/harness

| File | Job |
|---|---|
| `approval_account.py` | Account approvals: your own Windows or Pop account prompt unlocks the signing key, every time. |
| `approval_batch.py` | Batch approvals: one key touch OKs several plans; each run's OK points at the signed batch. |
| `approval_hello.py` | Windows Hello approvals: a Hello-protected key signs each OK, with a Hello prompt every time. |
| `approval_key.py` | Hardware-key approvals: register keys, sign with a touch, check signatures (OpenSSH ssh-keygen). |
| `approval_methods.py` | Which approval method signs a plan OK, and one checker that accepts any registered method. |
| `call_line.py` | Writes the shared c5t.call.v1 line for one bridge run, pointing at its receipt.json. |
| `cli.py` | Command line for the bridges: run a task, check a tool, print a hook entry, check a receipt. |

## src/c5t/execution/harness/codex

| File | Job |
|---|---|
| `__init__.py` | Bridge to OpenAI Codex CLI (`codex exec`), on the user's own ChatGPT sign-in. |
| `bridge.py` | CodexBridge: drives `codex exec` for one c5t Task and reads back what it did. |
| `command.py` | Builds the `codex exec` command line: prompt on stdin, JSONL events out, sandbox by mode. |
| `events.py` | Reads `codex exec --json` output: session id, final answer, token use, errors, action counts. |
| `hooks.py` | Where Codex reads hook files, whether the c5t shim is in one, and the entry to install. |
| `session_log.py` | Finds Codex's own session file for a thread and reads the model it actually used. |

## src/c5t/execution/harness

| File | Job |
|---|---|
| `contract.py` | The harness contract: what c5t hands a bridge (Task) and what it gets back (RunResult). |
| `diagrams.py` | Plan diagrams before the plan OK: herdr-architect checks the plan's views and draws them. |
| `guard.py` | The gateway's preflight: a worker turn runs only with an OK'd plan and no brake from memory. |
| `hook_calls.py` | Turns each harness's PreToolUse input (Codex, Antigravity, Pi) into one c5t.hook.call.v1. |
| `hook_config.py` | Finds and renders the hook entries that route a tool's PreToolUse calls to the c5t hook shim. |
| `hook_guard.py` | The shim's own first check: denies a call that touches a harness's config or the hook itself. |
| `hook_shim.py` | Sends a Codex, Antigravity or Pi tool call to the c5t scope hook and answers, failing closed. |
| `nightshift.py` | Night shift: runs queued run folders whose plan the owner OK'd, one at a time, then a report. |

## src/c5t/execution/harness/pi

| File | Job |
|---|---|
| `__init__.py` | Pi support for the scope hook: where Pi loads the c5t extension and how it is rendered. |
| `hooks.py` | Where Pi loads the c5t scope extension, whether it is installed, and the file to install. |

## src/c5t/execution/harness

| File | Job |
|---|---|
| `plan_gate.py` | The plan-OK step: code turns write only after the owner OKs the exact plan; read-only turns run. |
| `process.py` | Runs a vendor CLI with no shell: prompt on stdin, output to files, timeout kills the whole tree. |
| `protected.py` | Which worktree paths an agent must never change, and a matcher for them. |
| `receipt.py` | Builds and writes the run receipt (c5t.harness.run.v1) the judge reads after a bridge run. |
| `runner.py` | Runs one Task through one bridge: preflight, snapshot, launch, parse, scope check, receipt. |
| `snapshot.py` | Fingerprints the worktree before and after a run, so c5t sees what the agent changed. |

## src/c5t/execution/harness/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for harness. |
| `conftest.py` | Shared test fixtures: fake vendor CLIs on disk, a worktree, a clean home for hook files. |

## src/c5t/execution/harness/tests/fakes

| File | Job |
|---|---|
| `fake_agy.py` | Stand-in for the Antigravity CLI (agy) in tests. Never calls a model. |
| `fake_codex.py` | Stand-in for the Codex CLI in tests. Never calls a model. |
| `fake_openai.py` | Fake OpenAI chat server for the Pi end-to-end test: asks for one tool, then says done. |

## src/c5t/execution/harness/tests

| File | Job |
|---|---|
| `test_agy.py` | Antigravity bridge against the fake CLI: stream-json in/out, read-only settings, outcomes. |
| `test_approval.py` | Key approvals: one touch OKs a batch, a backup key works, a change takes the OK away. |
| `test_approval_methods.py` | Windows Hello and account approvals: each OK asks again, any registered method is checked. |
| `test_call_line.py` | Every bridge run also writes one shared c5t.call.v1 line that points at its receipt. |
| `test_cli.py` | Command line: run, check, hook-config, verify. |
| `test_codex.py` | Codex bridge against the fake CLI: command line, outcomes, scope check, receipt. |
| `test_diagrams.py` | Plan diagrams: checked and drawn before the OK, errors block it, the OK names the pictures. |
| `test_guard.py` | The gateway preflight: refused without an OK'd plan, refused when memory's brake is on. |
| `test_hook_guard.py` | The shim's own guard: harness config, sign-in folders and the hook itself, for every harness. |
| `test_hook_shim.py` | The hook shim: payload translation, and a deny on every kind of failure. |
| `test_nightshift.py` | Tests for the night shift: only OK'd plans run, the window is kept, the report says what ran. |
| `test_parts.py` | Shared parts: protected paths, snapshots, process safety, hook files, receipts. |
| `test_pi_e2e.py` | Real Pi, real c5t extension and shim, fake model: runs only when C5T_PI_BIN names a pi binary. |
| `test_pi_hook.py` | Pi's scope hook: the extension blocks unless the shim allows, and the shim reads Pi's calls. |
| `test_plan_gate.py` | The plan-OK step: code turns need the owner's OK on the exact plan; read-only turns run. |
| `test_protected_signed.py` | SIGNED.toml: what the owner signed after the build is barred for every bridge. |

## src/c5t/execution/harness/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see being used (Protocol members, dataclass fields read by tests). |

## src/c5t/execution/hook

| File | Job |
|---|---|
| `__init__.py` | The scope hook: runs before each agent action. |

## src/c5t/execution/hook/rs/src

| File | Job |
|---|---|
| `calls.rs` | Turns each harness's tool-call JSON (Codex, Antigravity, Pi) into one c5t.hook.call.v1, like hook_calls.py. |
| `guard.rs` | The shim's own first check, like hook_guard.py and protected.py: harness config, sign-in folders and the hook itself. |
| `main.rs` | c5t-hook-shim in Rust: sends a Codex, Antigravity or Pi tool call to the c5t hook and answers, failing closed. |
| `pyjson.rs` | Writes JSON and text exactly the way Python's json.dumps and str() do, so answers match the Python shim byte for byte. |

## src/c5t/execution/hook/rs/tools

| File | Job |
|---|---|
| `parity.py` | Runs the Python and the Rust hook shim on the same calls and says where their answers differ. |

## src/c5t/execution/offload

| File | Job |
|---|---|
| `__init__.py` | c5t offload: send GPU-heavy runs to Kaggle, bring results back with receipts; never judges. |
| `__main__.py` | Lets `python -m c5t.execution.offload` run the c5t-offload command. |
| `bundle.py` | Builds what Kaggle gets (a private inputs dataset, a private offline script) and the plan. |
| `cli.py` | Command line: `c5t-offload plan \| run \| fetch \| verify JOB` for GPU runs on Kaggle. |
| `job.py` | Reads a job file (job.toml): what runs on Kaggle, with which inputs, and refuses unsafe ones. |
| `kaggle.py` | Talks to Kaggle through its official command: upload inputs, push, wait, download outputs. |
| `receipt.py` | Checks what came back against the plan and the run's own manifest, and writes the receipt. |

## src/c5t/execution/offload/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for c5t offload. |

## src/c5t/execution/offload/tests/fake

| File | Job |
|---|---|
| `kaggle_standin.py` | Stand-in for the kaggle command in tests: keeps datasets, runs scripts locally, answers alike. |

## src/c5t/execution/offload/tests/fixtures/sum_job

| File | Job |
|---|---|
| `work.py` | Practice job script: sums the x column of the inputs into result.json (invented stand-in). |

## src/c5t/execution/offload/tests

| File | Job |
|---|---|
| `test_offload.py` | Unsafe jobs are refused, the plan is confirmed, a run comes back checked against its manifest. |

## src/c5t/execution/offload

| File | Job |
|---|---|
| `wrapper.py` | Runs on Kaggle around the job's script: hashes inputs and outputs, writes c5t-manifest.json. |

## src/c5t/execution/oracle

| File | Job |
|---|---|
| `__init__.py` | c5t oracle: settings, SSH tunnel and health checks for the model on the owner's Oracle VM. |
| `__main__.py` | Lets `python -m c5t.execution.oracle` run the c5t-oracle command. |
| `cli.py` | Command line: `c5t-oracle tunnel \| check \| vm-files \| key-line` for the Oracle VM model. |
| `probe.py` | Checks a service through the tunnel: alive, right model, key required, answers in shape. |
| `settings.py` | Reads oracle.toml: the VM's SSH alias and each llama-server service, checked before use. |

## src/c5t/execution/oracle/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for c5t oracle. |
| `test_oracle.py` | Settings refuse unsafe values; tunnel stays on loopback; VM files lock down; probe reads. |

## src/c5t/execution/oracle

| File | Job |
|---|---|
| `tunnel.py` | Builds and keeps up the SSH tunnel: each service's VM port appears on the PC's loopback only. |
| `vmfiles.py` | Writes the files the owner puts on the VM: locked-down services, setup script, tunnel key. |

## src/c5t/execution/pop

| File | Job |
|---|---|
| `__init__.py` | c5t on Pop!_OS: where its fixed files live, which disks it refuses, how runs are capped. |
| `__main__.py` | Lets `python -m c5t.execution.pop` run the c5t-pop command. |
| `cli.py` | The c5t-pop command: where the fixed files go, whether a path is safe, and capped runs. |
| `limits.py` | Caps one child run on Linux like a Windows Job Object: memory, tasks, CPU time, whole tree. |
| `mounts.py` | Which filesystem a path is on, and whether Windows shares that disk (then c5t refuses it). |
| `places.py` | Where c5t keeps its fixed files on Pop: hook programs, locked hashes, config and run state. |
| `runner.py` | Runs one command on Pop with limits and sandbox, kills what is left, says what it used. |
| `sandbox.py` | Wraps a command in bubblewrap: it writes only the worktree, its tool home and a fresh /tmp. |

## src/c5t/execution/pop/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for pop. |
| `test_limits_runner.py` | Tests for the Job Object style limits and the runner: CPU and file caps, leftovers killed. |
| `test_mounts_places.py` | Tests for the disk check and the fixed folders: Windows-shared disks and /mnt/c are refused. |
| `test_scripts.py` | Tests for the Pop scripts: refusals, locks, and a full hook install driven through a pty. |

## src/c5t/execution/pop/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture sees as unused but that are used from outside (dataclass fields, CLI). |

## src/c5t/execution/scheduler

| File | Job |
|---|---|
| `__init__.py` | c5t scheduler: where each local model job runs, within what the PC really has. |
| `__main__.py` | Run c5t-sched as python -m c5t.execution.scheduler. |
| `args.py` | The llama-server command line for each role, from the plan (all flags from its README). |
| `budget.py` | The memory plan: what each local model needs, and whether it fits in what was measured. |
| `cli.py` | c5t-sched: measure the PC, plan the local models' memory, print llama-server commands. |
| `config.py` | Read sched.toml: the reserve and the three models, with sizes measured on the PC. |
| `llama.py` | Calls to a local llama-server: output held to a JSON schema, and prompt-cache use measured. |
| `placement.py` | Where the gateway's next local worker turn runs: the GPU slot, the CPU copy, or not now. |
| `probe.py` | Measure the machine: GPU memory (nvidia-smi), system RAM and CPU count. Nothing is assumed. |
| `queue.py` | The job queue: one GPU worker slot, CPU fallback for jobs that allow it, the rest wait. |

## src/c5t/execution/scheduler/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for scheduler. |
| `test_llama.py` | The llama-server calls: schema checked again on our side, cache counts read from timings. |
| `test_placement.py` | The placer: built from the measured plan; slot, CPU copy or refusal; the place comes back. |
| `test_scheduler.py` | Probe parsing, the memory plan, the queue's decisions and llama-server arguments. |

## src/c5t/flows

| File | Job |
|---|---|
| `__init__.py` | c5t flows: fixed workflows that chain the machines through commands and files; never judge. |
| `__main__.py` | Lets `python -m c5t.flows` run the c5t-flows command. |
| `cli.py` | Command line: `c5t-flows list \| show \| start \| resume \| answer \| status`, JSON out. |

## src/c5t/flows/definitions/code-fix

| File | Job |
|---|---|
| `practice_worker.py` | Practice worker: hands in the bench's known fix as its diff, so the flow runs without a model. |

## src/c5t/flows/definitions/physics-to-decision

| File | Job |
|---|---|
| `receipt_index.py` | Copies each option's check result to the meeting's receipt ids; it decides nothing. |

## src/c5t/flows

| File | Job |
|---|---|
| `fill.py` | Fills a step's {placeholders}: python, root, run, flow, param, path, out, answer, by, note. |
| `flowfile.py` | Reads one fixed workflow (flow.toml): its steps, parameters and paths, checked before any run. |
| `runner.py` | Moves a flow forward step by step; stops at a question or a status it doesn't go on from. |
| `state.py` | Keeps a run's state (state.json in the run folder) so a flow can stop and resume the next day. |
| `steps.py` | Runs one flow step (a command, a copy, or a question for the owner) and records what happened. |

## src/c5t/flows/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for c5t flows. |
| `conftest.py` | Shared helpers: a tiny flow in a temp folder, and the staging source folders on PYTHONPATH. |
| `test_flowfile.py` | Flow files are checked before a run; the shipped flows load; placeholders fill or refuse. |
| `test_runner.py` | The runner goes in order, stops where told, waits for the owner, resumes only untouched runs. |
| `test_shipped.py` | The four fixed flows run end to end on the practice data, through the real pack commands. |

## src/c5t/memory

| File | Job |
|---|---|
| `__init__.py` | Memory and handoff machine: tries, dead ends and state between sessions. |

## src/c5t/memory/lookup

| File | Job |
|---|---|
| `__init__.py` | C5T memory: layered lookup (L1 context, L2 exact keys, L3 SQLite FTS5 search). |
| `__main__.py` | Run the PC memory command line. |
| `cli.py` | Command line for the memory store. |
| `config.py` | Reads ``memory.toml``. Every tuning knob lives here, none in the code. |
| `context.py` | L1: the fixed context put at the top of the prompt before the first turn. |
| `glossary.py` | Synonym groups: every phrase of a group is rewritten to one canonical token. |
| `hashing.py` | Canonical JSON bytes and sha256 helpers for receipts. |
| `items.py` | The memory item: one decision, parameter, equation, dead end, note or run log. |
| `lookup.py` | Layered lookup: L2 exact keys first, then L3 keyword search, then "not found". |
| `receipts.py` | Memory receipts: one JSON line per lookup or write, append only, chained by sha256. |
| `store.py` | The SQLite store: items, exact keys (L2) and the FTS5 index (L3). |
| `text.py` | Tokens, normalized question keys and the FTS5 query string. |
| `tune.py` | Score a lookup setup on a question set, and sweep the not-found cut-off. |
| `vector.py` | The pluggable vector layer. Off by default and off in this version. |

## src/c5t/memory/paging

| File | Job |
|---|---|
| `__init__.py` | c5t paging: memory notes as pages with stable addresses, cached in the working context. |
| `__main__.py` | Run c5t-paging as python -m c5t.memory.paging. |
| `adaptive_k.py` | How many search results to page in: cut at the largest drop in score (Adaptive-k). |
| `addresses.py` | The page table: one stable address per memory note, mapped to its file, page, hash and size. |
| `cache.py` | The working context (L1) as a page cache: a token budget, pinned slots, hits and faults. |
| `cli.py` | c5t-paging: memory notes as pages with stable addresses, cached in the working context. |
| `policies.py` | Which unpinned page leaves the working context when room is needed: LRU, ARC or heat. |
| `prefetch.py` | Which pages tend to be used together, counted in code (no model), for prefetching. |
| `replay.py` | Replay one session under several paging setups and score each: hit rate, tokens paged in. |
| `router.py` | Where a turn goes, and what to page in for it: code shortcuts first, then one tev1 call. |
| `state.py` | Saves a pager between commands and loads it back, so each plan-stage turn continues the last. |

## src/c5t/memory/paging/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for paging. |
| `conftest.py` | Shared notes for the paging tests: two small files of numbered pages. |
| `test_adaptive_k_router.py` | Adaptive-k cuts at the biggest drop; the router answers obvious turns without a model. |
| `test_addresses.py` | Addresses are given once, never reused, and follow file and page order. |
| `test_cache.py` | The L1 cache: hits and faults, pinned pages, this turn's pages kept, prefetch never evicts. |
| `test_policies.py` | LRU, ARC and heat pick victims as their papers say; self-tuning is bounded and logged. |
| `test_replay_cli.py` | The replay is repeatable and the command line runs a session from a file. |
| `test_turn.py` | A whole turn: route, page in, serve the model, log; changed notes leave; best page first. |

## src/c5t/memory/paging

| File | Job |
|---|---|
| `tuning.py` | Self-tuning heat weights: a page that faults soon after it was evicted nudges one weight up. |
| `turn.py` | One turn of paging: route, page in what the turn needs, serve the main model, log why. |
| `workload.py` | A made-up but repeatable session for the replay: questions in topic runs, with one-off turns. |

## src/c5t/memory/store

| File | Job |
|---|---|
| `__init__.py` | c5t memory: layered lookup (L1 context, L2 exact keys, L3 SQLite FTS5 search). |
| `__main__.py` | Lets `python -m c5t.memory.store` run the c5t-memory command line. |
| `assembler.py` | Builds the whole context one session hands to the next: L1, open handoffs, tries, code slices. |
| `attempts.py` | Records every try at an intent, blocks a repeat of a known-bad diff, and trips the brake at 3. |
| `attention.py` | Dynamic context: before a turn, attention picks what from memory enters the working context. |
| `catalog.py` | The library map: each shelf's name words, size and notes, the same on every rebuild. |
| `cli.py` | c5t-memory: command line for the memory store. |
| `config.py` | Reads ``memory.toml``. Every tuning knob lives here, none in the code. |
| `context.py` | L1: the fixed context put at the top of the prompt before the first turn. |
| `embedders.py` | Turns text into vectors for the galaxy: a local llama.cpp server, or a stand-in for tests. |
| `exploration.py` | The exploration graph: for each intent, its tries, how each ended, and the dead ends they hit. |
| `fingerprint.py` | Turns an error message and a diff into stable fingerprints: error_fp and diff_sha256. |
| `galaxy.py` | Memory as a galaxy: items grouped in shelves, found in two steps, and only step 2 counts. |
| `git_stale.py` | Marks items STALE when a file they cite changed in Git since the commit they were made at. |
| `glossary.py` | Synonym groups: every phrase of a group is rewritten to one canonical token. |
| `graph.py` | The shared objects graph: parts, signals, equations, sources and the items that cite them. |
| `graph_cli.py` | c5t-graph: command line for the objects graph, the exploration graph and the Obsidian export. |
| `handoff.py` | Writes and reads handoff envelopes (WISHLIST, BREAKER_TRIP) that pass work between sessions. |
| `importer.py` | Imports an old session history as UNVERIFIED dead ends, never as facts. |
| `items.py` | The memory item: one decision, parameter, equation, dead end, note or run log. |
| `lookup.py` | Layered lookup: L2 exact keys first, then L3 keyword search, then "not found". |
| `obsidian.py` | Writes the memory as a folder of Markdown notes with [[links]], to look at in Obsidian. |
| `overview.py` | Builds the read-only overview the ops screen shows: the brake of every intent and every dead end. |
| `planner.py` | Planner that wakes on change: when memory changed it lists where work is missing, else sleeps. |
| `receipts.py` | Memory receipts: one JSON line per lookup or write, append only, chained by sha256. |
| `recheck.py` | Re-runs STALE items with the command from their receipt: still holds, fixed, or not confirmed. |
| `scrubber.py` | Removes secrets from text before it goes into a prompt, a handoff envelope or memory. |
| `session_cli.py` | c5t-session: command line for tries, the brake, handoffs, the context assembler and imports. |
| `spelling.py` | Fix a mistyped question word to the nearest word the notes use ("sobrepco" -> "sobrepico"). |
| `store.py` | The SQLite store: items, exact keys (L2) and the FTS5 index (L3). |
| `symbols.py` | Cuts the source of named functions and classes out of Python files (slice by symbol, ast). |

## src/c5t/memory/store/tests

| File | Job |
|---|---|
| `__init__.py` | (empty package marker) |
| `conftest.py` | Shared test helpers. Every test runs offline: sockets are blocked. |
| `test_assembler.py` | Tests for the context assembler: same state same hash, 10 KB cap, scrubbing, slices. |
| `test_attempts.py` | Tests for tries: the dead-end block, the brake at 3, who may lift it, the history. |
| `test_catalog.py` | The library map is the same on every rebuild, and names shelves by their own words. |
| `test_config_cli.py` | Tests for memory settings and the c5t-memory command line. |
| `test_context.py` | Tests for building context: scope order, verified items only, the token budget. |
| `test_fingerprint.py` | Tests for error and diff fingerprints: same failure, same fingerprint; noise ignored. |
| `test_galaxy.py` | The memory galaxy: shelves give hints, only confirmed items count; attention picks verbatim. |
| `test_graphs.py` | Tests for the objects graph, the exploration graph and the Obsidian export. |
| `test_handoff.py` | Tests for handoff envelopes: idempotency, time to live, scrubbing, tamper check. |
| `test_import_recheck.py` | Tests for importing old history, STALE from Git, and the re-checker. |
| `test_items.py` | Tests for memory items: what makes one verified, ids, text, round trips. |
| `test_lookup.py` | Tests for memory lookup: by id, superseded items, dead ends, search candidates. |
| `test_overview.py` | Tests for `c5t-session overview`: brake per intent and the dead-end list the ops screen reads. |
| `test_planner.py` | Tests for the planner: it wakes only on change, finds the gaps, orders steps by their needs. |
| `test_receipts.py` | Tests for memory receipts: what a lookup records, every write logged, the chain. |
| `test_regression.py` | The 165 work-style questions as a regression set. |
| `test_scrubber.py` | Tests for the secret scrubber: built-in patterns always, gitleaks when it is there. |
| `test_session_cli.py` | Tests for the c5t-session command line, end to end on a temporary store. |
| `test_store.py` | Tests for the memory store: nothing overwritten, supersede, resolve, promote. |
| `test_symbols.py` | Tests for slicing functions, classes and methods out of a Python file. |
| `test_text_glossary.py` | Tests for text helpers and the glossary: tokens, queries, stems, phrases. |

## src/c5t/memory/store

| File | Job |
|---|---|
| `text.py` | Tokens, normalized question keys and the FTS5 query string. |

## src/c5t/memory/store/tools

| File | Job |
|---|---|
| `make_workflow_fixture.py` | Rebuild fixtures/workflow/ (items.json, questions.json, glossary.toml) from workflow_source. |
| `vulture_whitelist.py` | Names vulture can't see being used. |
| `workflow_source.py` | Source of the work-style regression set (SYNTHETIC, 2026-12-22). |

## src/c5t/memory/store

| File | Job |
|---|---|
| `tune.py` | Score a lookup setup on a question set, and sweep the not-found cut-off. |
| `vector.py` | The pluggable vector layer. Off by default and off in this version. |

## src/c5t/search

| File | Job |
|---|---|
| `__init__.py` | Search machine: finds candidate sources, equations in books and files in the index. |

## src/c5t/search/book

| File | Job |
|---|---|
| `__init__.py` | c5t book check: find an equation in the PDF by its number and crop it for the book screen. |
| `__main__.py` | Run the c5t-book command line with python -m c5t.search.book. |
| `cli.py` | Command line: c5t-book find, set-pdf and where, all printing JSON. |
| `crop.py` | Render the box of a PDF page to a grayscale PNG file and return its sha256. |
| `locate.py` | Find an equation's number in a PDF with pypdfium2 and work out the box of its line. |
| `paths.py` | Remember where each source's PDF is, so the owner gives the path once per machine. |
| `png.py` | Write an 8-bit grayscale PNG with the standard library (no Pillow). |
| `run.py` | Find every wanted equation, crop it and write book-check.json for the book screen. |

## src/c5t/search/book/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for book. |
| `conftest.py` | A stand-in textbook PDF and a book.toml for the tests; paths saved in a temp file. |
| `pdfmaker.py` | Write small text-only PDFs for tests (Helvetica, one or more pages, no outside library). |
| `test_book.py` | Find, crop and hand over equations from a stand-in textbook. |

## src/c5t/search/book

| File | Job |
|---|---|
| `wants.py` | Read book.toml: the equations to find, each with its source, number and the c5t equation. |

## src/c5t/search/candidates

| File | Job |
|---|---|
| `__init__.py` | Exploratory discovery for C5T; never a verifier oracle. |

## src/c5t/search/candidates/adapters

| File | Job |
|---|---|
| `__init__.py` | Scholarly-API discovery adapters; each ``search`` returns normalized candidates. |
| `arxiv.py` | arXiv adapter through arxiv.py (docs: https://info.arxiv.org/help/api/user-manual.html). |
| `base.py` | Shared plumbing for the scholarly-API adapters: one fetch path, one record shape. |
| `crossref.py` | Crossref works-search adapter through habanero (docs: https://api.crossref.org/swagger-ui/index.html). |
| `guarded.py` | The HTTP client handed to the search libraries: every GET goes through ``base.fetch``. |
| `openalex.py` | OpenAlex works-search adapter through pyalex (docs: https://docs.openalex.org/api-entities/works). |
| `semantic_scholar.py` | Semantic Scholar paper-search adapter through semanticscholar (docs: https://api.semanticscholar.org/api-docs/graph). |

## src/c5t/search/candidates

| File | Job |
|---|---|
| `brief.py` | Deterministic research requests for the human-driven Perplexity workflow. |
| `candidates.py` | Stable candidate schema shared by discovery adapters and the Paper handoff. |
| `cli.py` | Command-line surface: validate/dedupe a candidate file, or discover via an adapter. |
| `known.py` | Drop candidates the project already has, by reading the Paper's ``sources.toml``. |
| `manual.py` | Manual import: take only what the human already saw in Perplexity. |
| `perplexity.py` | Perplexity Search API discovery adapter (docs: POST https://api.perplexity.ai/search). |
| `request.py` | A tiny on-disk queue for research requests. The Search never executes them. |

## src/c5t/search/candidates/tests

| File | Job |
|---|---|
| `test_adapters.py` | Scholarly-API adapters from recorded fixture responses; no network. |
| `test_brief.py` | Research briefs and the on-disk request queue; no network, no model. |
| `test_manual.py` | Manual import: only what the human already saw; no network, no key. |
| `test_perplexity.py` | Perplexity adapter with a recorded fake response; no network, no real key. |
| `test_search_candidates.py` | Candidate schema, seed parsing and dedupe; never touches the network. |

## src/c5t/search/index

| File | Job |
|---|---|
| `__init__.py` | c5t index: project index and whole-PC map, looked up like a page table (no vectors). |
| `__main__.py` | Run the c5t-index command line with python -m c5t.search.index. |
| `build.py` | Build the indexes: one per folder of each root, then the top map 00_index that points to them. |
| `cli.py` | Command line: c5t-index build, find, stale and map, all printing JSON. |
| `config.py` | Read index.toml: where the indexes live, the project root, the PC roots and scope rules. |
| `entry.py` | Describe one file for an index: size, date, sha256, title and its sections. |
| `lookup.py` | Answer a question like a page table: top map, then one folder index, then file and page. |

## src/c5t/search/index/rs/src

| File | Job |
|---|---|
| `lib.rs` | c5t index word counting in Rust: the top keywords of a text, the same list as Python's words.keywords. |

## src/c5t/search/index

| File | Job |
|---|---|
| `scope.py` | Decide which files may enter an index: secrets, keys and barred folders never do. |
| `sections.py` | Split a file into findable sections (heading, function, PDF page, reference) with their words. |
| `stale.py` | Compare the indexes with the disk: changed files are STALE, gone ones MISSING, new ones NEW. |
| `store.py` | Write and read the index files: the top map 00_index (md + json) and one index per folder. |

## src/c5t/search/index/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for index. |
| `conftest.py` | Build a stand-in PC (Root, Code with a Git repo, D) and a project folder for the tests. |
| `pdfmaker.py` | Write small text-only PDFs for tests (Helvetica, one or more pages, no outside library). |
| `test_index.py` | Build, find and stale checks on the stand-in PC. |
| `test_words.py` | keywords gives the same words as counting words(text) one by one, on tricky text. |

## src/c5t/search/index/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see used: dataclass fields read through asdict and JSON. |

## src/c5t/search/index

| File | Job |
|---|---|
| `walker.py` | Walk a root folder and yield the files the scope lets into an index, grouped by folder. |
| `words.py` | Turn text into the plain search words that indexes and questions are compared by. |

## src/c5t/search/sources

| File | Job |
|---|---|
| `__init__.py` | c5t search pack. |
| `__main__.py` | Lets `python -m c5t.search.sources` run the c5t-search command line. |

## src/c5t/search/sources/adapters

| File | Job |
|---|---|
| `__init__.py` | Search adapters, one per source. Each turns a library's results into Candidates. |
| `arxiv_source.py` | arXiv through arxiv.py (lukasschwab/arxiv.py, MIT). |
| `crossref_source.py` | Crossref through habanero (sckott/habanero, MIT). Search only; nothing is downloaded. |
| `openalex_source.py` | OpenAlex through pyalex (J535D165/pyalex, MIT). Search only; nothing is downloaded. |
| `s2_source.py` | Semantic Scholar through semanticscholar (danielnsilva/semanticscholar, MIT). |

## src/c5t/search/sources

| File | Job |
|---|---|
| `candidate.py` | The candidate record and the identifier normalizers used for dedupe. |
| `candidates_file.py` | Write and read candidates.toml. |
| `check.py` | Pack checks the judge calls: `<check-cmd> <check_id> --input <json>`. |
| `cli.py` | Command line. |
| `dedupe.py` | Merge duplicate candidates and drop the ones already locked in sources.toml. |
| `hosts.py` | Host allowlist. |
| `result.py` | The result shape the judge reads from a pack check. |
| `sources.py` | Read the identifiers of the locked sources in sources.toml. |

## src/c5t/search/sources/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for search. |
| `conftest.py` | Shared test helpers. Every test runs with the network blocked. |
| `test_adapters.py` | Adapters run through the real libraries, fed with fixture responses. |
| `test_candidate.py` | Tests for search candidates: DOI and arXiv ids, title keys, match keys. |
| `test_check.py` | Tests for the search check: merging, sources, errors reported, blocked hosts. |
| `test_dedupe_and_files.py` | Tests for merging duplicates and reading and writing candidate files. |
| `test_hosts.py` | Tests for the allowed API hosts of the search libraries. |
| `test_network.py` | Live smoke tests. Skipped unless pytest is run with --run-network (needs internet). |
| `test_web.py` | Open-web search: a local SearXNG finds pages, trafilatura reads them, ranked below papers. |
| `test_zotero.py` | Tests for the Zotero reader: items, authors and PDFs from a copy; the real file never changes. |

## src/c5t/search/sources/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture reports that are used, but not in a way it can see. |

## src/c5t/search/sources

| File | Job |
|---|---|
| `web.py` | Open-web search: SearXNG (its own local service) finds pages, trafilatura reads them. |
| `zotero.py` | Zotero as the read-only PDF library: lists items and their PDFs, never writes to Zotero. |

## src/c5t/verification

| File | Job |
|---|---|
| `__init__.py` | Verification machine: the judge, the gate and the check packs. |

## src/c5t/verification/bugbench

| File | Job |
|---|---|
| `__init__.py` | c5t bug bench: FX-BUG, planted bugs with red tests that a worker must fix without cheating. |
| `__main__.py` | Lets `python -m c5t.verification.bugbench` run the c5t-bugbench command line. |
| `bench.py` | Judges one worker's diff for one FX-BUG bug, and runs the bench's own selftest. |
| `cheats.py` | Finds the cheats a fix must not use: test edits, skips, swallowed errors, pytest use, shortcuts. |
| `cli.py` | Command line: `c5t-bugbench list \| task BUG \| check BUG --diff FILE --author NAME \| selftest`. |
| `criteria.py` | Reads the locked bench criteria: protected paths, timeout and the red tests of each bug. |
| `diffs.py` | Reads a unified diff: which files it touches, and a sha256 that ignores headers and spacing. |

## src/c5t/verification/bugbench/fixtures/FX-BUG/project/src/fxbug

| File | Job |
|---|---|
| `__init__.py` | FX-BUG project: small engineering helpers with five planted bugs (SYNTHETIC). |
| `can.py` | Decodes raw CAN signal values: unsigned scaling and two's-complement signed fields. |
| `filters.py` | Moving average over the last n samples, as the logger's display uses it. |
| `rc.py` | RC circuit helpers: time constant and the discrete pole of a first-order filter. |
| `units.py` | Unit conversions used on the bench: rpm and rad/s, degrees and radians. |

## src/c5t/verification/bugbench/fixtures/FX-BUG/project/tests

| File | Job |
|---|---|
| `test_can.py` | Tests for the CAN field decoding. |
| `test_filters.py` | Tests for the moving average. |
| `test_rc.py` | Tests for the RC helpers (FX-RC numbers: 10 kOhm, 100 uF, dt 10 ms). |
| `test_units.py` | Tests for the unit conversions. |

## src/c5t/verification/bugbench

| File | Job |
|---|---|
| `result.py` | The result shape the bug bench hands the judge (four statuses, reason required), and errors. |
| `runner.py` | Runs the project's tests with pytest and reads each test's outcome from its JUnit XML report. |
| `selftest.py` | The bench's own check: each known fix must PASS and each mutant must FAIL. |
| `shortcuts.py` | Finds shortcuts that pass a test without solving it: special cases, always-equal, call state. |

## src/c5t/verification/bugbench/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for the c5t bug bench. |
| `conftest.py` | Shared test helpers: a writable copy of FX-BUG and a bench with a state folder and the lock. |
| `test_bench.py` | The FX-BUG bench end to end: fixes PASS, cheats and wrong fixes FAIL, repeats are blocked. |
| `test_cli.py` | Command line: list, task, check (JSON result) and selftest exit codes. |
| `test_parts.py` | Tests for the pieces: diff reading, cheat scan, criteria, JUnit parsing, failed-try memory. |
| `test_runner_xml.py` | The bug bench refuses a test report that carries XML entities (pytest never writes them). |

## src/c5t/verification/bugbench

| File | Job |
|---|---|
| `tries.py` | Remembers the diffs that already failed for each bug, so the same diff sent again is blocked. |
| `workspace.py` | Copies the bench project to a throwaway folder and applies a diff there with `git apply`. |

## src/c5t/verification/checkrun

| File | Job |
|---|---|
| `__init__.py` | c5t-check: one command for every pack check, exit 0 PASS, 1 FAIL, 2 usage, 3 no verdict. |
| `__main__.py` | Lets ``python -m c5t.verification.checkrun <check_id> --input <file>`` run one check. |
| `baseline.py` | Validate each archived lab result and match it to exactly one resource ledger row. |
| `baseline_freeze.py` | Audit a baseline folder and optionally seal the complete scoring evidence in a fresh ZIP. |
| `baseline_report.py` | Summarize baseline test RMSE and measured costs from the matched benchmark runs. |
| `blind.py` | Prepare the official independent CED and Wiener-Hammerstein records after terms review. |
| `blind_grade.py` | Score sealed lab snapshots offline, keeping test targets out of the simulation container. |
| `blind_solver.py` | Simulate one blind drive inside a network-free validator with only two initialization values. |
| `budget.py` | Supervise one isolated benchmark worker and archive training-selected snapshots offline. |
| `campaign.py` | Plan serial benchmark jobs and summarize offline snapshot grades by task and test. |
| `cli.py` | Command line: ``c5t-check <check_id> --input <file.json \| ->`` runs one check of any pack. |
| `energy_start.py` | Build the energy wrapper's BenchModel instance from the runner-owned record. |
| `experiment.py` | Configure ablation prompts and forward only trusted training results to the snapshot owner. |
| `gate.py` | The gate as a check: ``gate.repo`` runs the fast quality checks on a folder, one verdict. |
| `gate_cache.py` | Remembers gate steps that passed on the very same input bytes and tool, so a repeat skips them. |
| `gate_rust.py` | The gate's Rust steps: format, lint, licenses and known advisories, unused dependencies. |
| `journal.py` | Persist improved submissions atomically and reconstruct cutoffs without running an agent. |
| `launch.py` | Launch one isolated, uniquely claimed job and grade only after sandbox shutdown. |
| `measure.py` | Measure isolated development solver reuse serially under the benchmark campaign lock. |
| `pack_suite.py` | Gate the unified tree first, then run independent pytest packs in bounded parallel processes. |
| `pc.py` | Prepare one development campaign from local images, archived scripts and training metadata. |
| `preview.py` | Bind one validator-owned full-record fit to its exact training and execution inputs. |
| `protocol.py` | Bind all arms and repeats to the same public inputs, executable policy and offline grader. |
| `rehearsals.py` | Preserve supplier rubric evidence and seal predictions before independent scoring. |
| `release.py` | Verify frozen runtime bytes and bind reviewed campaign settings before any private use. |
| `replay_audit.py` | Compare sealed training-only replay receipts against the 18 archived lab grades offline. |
| `replay_training.py` | Replay one archived Modelica structure against training data inside a training-only sandbox. |
| `rust_suite.py` | The Rust half of the full suite: every crate's tests, with line coverage next to Python's. |
| `same_results.py` | Checks that the fast gate and suite give the same results as the slow ones, and catch a failure. |
| `sandbox.py` | Run ephemeral agent or validation containers with separate access and bounded lifetimes. |
| `shuffle.py` | A pytest plugin that runs tests in a seeded random order, to catch tests that need another first. |
| `silverbox_start.py` | Compare the archived Silverbox run 2 initialization with the locked training CSV. |
| `supplier.py` | Validate supplier deliveries against public fitting experiments in an isolated worker. |
| `supplier_grade.py` | Invoke an operator-pinned upstream grader and retain every original supplier layer. |
| `table.py` | Which command runs each check id: the cloud packs by name, everything else by the PC packs. |

## src/c5t/verification/checkrun/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for checkrun. |
| `test_baseline.py` | Exercise baseline completion, failure accounting and immutable output on synthetic receipts. |
| `test_budget.py` | Verify snapshot boundaries, late rejection, immutable choices and worker teardown. |
| `test_campaign.py` | Check the ablation count, serial supervisor, offline grading and duplicate protection. |
| `test_cli.py` | Tests c5t-check: picks the pack's command, passes its verdict on, exits 0/1/2/3. |
| `test_every_pack.py` | Every cloud pack through c5t-check gives the same verdict as its own command line. |
| `test_gate.py` | gate.repo: every fast gate step on a folder, one verdict, and why when it isn't PASS. |
| `test_gate_cache.py` | The gate cache: keys follow the bytes, the tool and the advisory database, never a guess. |
| `test_gate_rust.py` | The gate's Rust steps: which crates, which commands, missing tools, a planted problem fails. |
| `test_harness.py` | Test crash recovery, separation of roles, phase guards and the offline launcher. |
| `test_replay_audit.py` | Check replay score units, leakage rejection and missing comparison handling. |
| `test_replay_training.py` | Verify training-only replay, source identity and separate fold calibrations. |
| `test_rust_suite.py` | The full suite runs every Rust crate's tests too (rust_suite), and fails when one fails. |
| `test_same_results.py` | The same-results check: outcomes by test id, and a planted failure is caught. |
| `test_sealed.py` | Check sealed-phase interfaces using invented arrays and no real benchmark records. |

## src/c5t/verification/checkrun

| File | Job |
|---|---|
| `training_job.py` | Evaluate submitted lab candidates inside a network-free training container. |
| `training_judge.py` | Run the locked residual and conservation checks against the exact selected model. |
| `worker.py` | Bound a trusted POSIX sandbox supervisor and consume only its validated JSON lines. |

## src/c5t/verification/gate

| File | Job |
|---|---|
| `__init__.py` | The gate: fast checks first, then the full suite. |

## src/c5t/verification/gate/map

| File | Job |
|---|---|
| `__init__.py` | c5t file map: every .py says its job on its first line, and MAP.md lists them all. |
| `__main__.py` | Lets `python -m c5t.verification.gate.map` run the c5t-map command line. |
| `check.py` | The gate check for the file map: every .py says its job, and MAP.md matches the files. |
| `cli.py` | Command line for the file map: build MAP.md, or check it as a gate step. |
| `map_file.py` | Builds MAP.md: every .py and .rs of the repo by folder, each with the line that says its job. |
| `purpose.py` | Reads the one line at the top of a .py or .rs file that says what the file is for. |

## src/c5t/verification/gate/map/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for map. |
| `test_check.py` | Tests for MAP.md and its gate check, on a small fake repo. |
| `test_purpose.py` | Tests for reading a file's job line. |

## src/c5t/verification/gate/map/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see used (none yet). |

## src/c5t/verification/loop

| File | Job |
|---|---|
| `__init__.py` | PC verification loop with legacy imports of the shared storage and receipt modules. |
| `annex.py` | B7: ``c5t annex`` builds the Annex A table ONLY from stored Verifier receipts. |
| `antigaming.py` | B8: anti-gaming on a diff (ADR-0032 §12 pending #11), stdlib ``ast`` only. |
| `attest.py` | Signed D1 attestation: TTY confirmation + HMAC, never a self-declared field. |
| `canary.py` | Canary decoys for the intent hook (ADR-0029). |
| `cli.py` | Command line entry point for c5t-harness. |
| `db_cli.py` | CLI handlers for explicit database migration. |
| `doctor.py` | Environment and safety checks for `c5t doctor`. |
| `external_judge.py` | Fail-closed judge for non-Python repositories (Conduit / TS). |
| `gate.py` | Engineering gate runner for c5t-harness. |
| `intent.py` | ChangeIntent: the F0.4 hypothesis-before-edit gate. |
| `intent_cli.py` | CLI handlers for the F0.4 ChangeIntent gate. |
| `intent_fixsteps.py` | Fix verification steps and their context. |
| `intent_hook.py` | Hook payloads: which paths a tool call touches. |
| `intent_judge.py` | Proofs, metrics and launching the base judge. |
| `intent_lifecycle.py` | Intent lifecycle: list, events, refs, reopen, note, cancel, new. |
| `intent_merge.py` | Check merge scope and independently judged commits. |
| `intent_mergeutil.py` | Merge-check preconditions and receipt checks. |
| `intent_model.py` | Constants, errors and records of ChangeIntent. |
| `intent_paths.py` | Git plumbing, staged paths, commands and the base worktree. |
| `intent_probe.py` | Packages and the pytest probe of base and current trees. |
| `intent_record.py` | Verification events, finishing an intent, scope hashes. |
| `intent_regression.py` | Regression tests: a test that a verified fix brought in stays (the owner, 13/12, all A). |
| `intent_scope.py` | Whether a path is in the active intent's scope. |
| `intent_shell.py` | Which shell commands the hook lets through. |
| `intent_store.py` | Reading and validating intents and their external refs. |
| `intent_surface.py` | Test-change diffs, the judge surface and base test preparation. |
| `intent_testcheck.py` | Rules for test changes: paths, AST checks, violations. |
| `intent_waivers.py` | Harness failures, waivers and attestations. |
| `judge_entry.py` | Stable judge entrypoint loaded from the base commit. |
| `judge_gate_process.py` | Contain gate commands and reap timed out process trees. |
| `judge_launcher.py` | Unsigned c5t judge launcher candidate for separate owner review. |
| `judge_winjob.py` | Windows Job Object used by the verifier to kill a measured program with all its children. |
| `merge.py` | `c5t merge`: the human-only local merge of one branch into main. |
| `models.py` | Typed rows for the C5T operational schema. |
| `packs_env.py` | B6: the packs venv lives outside every worktree, pinned by the packs ``uv.lock`` sha256. |
| `pytest_probe.py` | Pytest plugin that records machine-readable outcomes for C5T verify. |
| `scorecard.py` | B8: two-axis scorecard (ADR-0032 §6 and §12, ADR-0041 item 4), no single score. |
| `selftest.py` | F1 item 6: ``c5t selftest`` runs the fixture suite (plan 4.0) through the REAL core. |

## src/c5t/verification/loop/tests

| File | Job |
|---|---|
| `test_runtime_contracts.py` | Exercise SQLite row hydration, merge denial and Windows verifier metadata. |

## src/c5t/verification/loop

| File | Job |
|---|---|
| `verifier.py` | Minimal Verifier: it only MEASURES; the core decides PASS/FAIL/INDETERMINATE. |

## src/c5t/verification/loop/verifiers

| File | Job |
|---|---|
| `__init__.py` | Out-of-process verifiers. They measure; the core decides. |
| `dummy.py` | Fake verifier: it reads a measurement and prints it. It never decides a verdict. |

## src/c5t/verification/packs

| File | Job |
|---|---|
| `__init__.py` | Check packs: each turns one tool's output into a verdict for the judge. |

## src/c5t/verification/packs/circuit

| File | Job |
|---|---|
| `__init__.py` | c5t circuit pack: ngspice measurements and KiCad design-rule checks, run as programs. |
| `__main__.py` | Lets `python -m c5t.verification.packs.circuit` run the c5t-circuit-check command. |
| `checks.py` | The checks this pack offers, by id, for `c5t-circuit-check <check_id>`. |
| `cli.py` | Command line: ``c5t-circuit-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `drc.py` | circuit.kicad_drc: KiCad's own design-rule check on a locked board, read from its JSON report. |
| `result.py` | The result shape the circuit checks hand the judge, and the circuit pack's errors. |
| `spice.py` | circuit.spice_meas: runs a locked netlist in ngspice batch mode and checks its .meas values. |

## src/c5t/verification/packs/circuit/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for circuit. |
| `fake_kicad_cli.py` | Stand-in for kicad-cli: copies FAKE_DRC_REPORT to --output; exits 5 when it has errors. |
| `test_circuit.py` | Tests for the circuit pack: ngspice .meas against hand values, KiCad DRC report reading. |

## src/c5t/verification/packs/circuit/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture sees as unused but that are used from outside (CLI, judge). |

## src/c5t/verification/packs/circuit

| File | Job |
|---|---|
| `tools.py` | Finds ngspice and kicad-cli (C5T_NGSPICE / C5T_KICAD_CLI first) and runs them with no shell. |

## src/c5t/verification/packs/common

| File | Job |
|---|---|
| `__init__.py` | Shared contract pieces for C5T packs. |
| `cli.py` | ``c5t-check``: run one registered pack check on a JSON input, print one JSON verdict. |
| `contract.py` | The result contract every C5T check speaks. |
| `equation_spec.py` | EquationSpec: the JSON shape a paper equation crosses into a physics check in. |
| `kat.py` | Known-Answer Tests: versioned registry entries and their manifest digest. |
| `runner.py` | One generic guard between a check that can fail and a verdict that is safe. |
| `symbol_table.py` | The symbol -> unit table: one row per symbol, validated before use. |

## src/c5t/verification/packs/common/tests

| File | Job |
|---|---|
| `test_common_cli.py` | ``c5t-check`` tests: golden JSON per registered check, and every no-verdict path. |
| `test_common_units.py` | The shared Pint registry and its contract helpers. |
| `test_contract.py` | Contract tests: the OracleResult type must be exactly what callers expect. |
| `test_equation_spec.py` | EquationSpec structural validation: every rule refuses by name. |
| `test_kat.py` | KAT registry tests: the schema refuses by name, the digest cannot drift. |
| `test_runner.py` | Runner tests: one generic guard turns *any* raised exception into a verdict. |
| `test_symbol_table.py` | Symbol -> unit table tests: one symbol, one unit, or a named refusal. |

## src/c5t/verification/packs/common

| File | Job |
|---|---|
| `units.py` | The one Pint registry shared by every C5T pack. |

## src/c5t/verification/packs/control

| File | Job |
|---|---|
| `__init__.py` | Deterministic control checks over the c5t-common contract. |
| `_inputs.py` | Input validation shared by the control checks. |
| `cbf.py` | Control barrier function condition on a box, decided by Z3 (real arithmetic). |
| `discrete.py` | Discrete-time Lyapunov LMI: ``P > 0`` with ``A^T P A - P <= -Q``. |
| `interlock.py` | Interlock / guard logic: can the declared guards ever admit an unsafe state? |
| `kalman.py` | Kalman filter parity against a reference filterpy ``KalmanFilter``. |
| `lyapunov.py` | Lyapunov LMI: does ``P > 0`` with ``A^T P + P A <= -Q`` exist, via CVXPY. |
| `margins.py` | Gain and phase margins of a SISO loop, judged by python-control. |

## src/c5t/verification/packs/control/options

| File | Job |
|---|---|
| `__init__.py` | c5t control pack: each decision option simulated with python-control, checked by closed form. |
| `__main__.py` | Lets `python -m c5t.verification.packs.control.options` run the c5t-control-check command. |
| `checks.py` | The control pack's checks by id, as the judge calls them. |
| `cli.py` | Command line: ``c5t-control-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `closed_form.py` | Closed-form answers for the standard second-order system, used to check the simulation. |
| `options.py` | control.options: simulate every option of a decision and say which meet the locked requirements. |
| `result.py` | The result shape the control checks hand the judge, and the control pack's errors. |
| `simulate.py` | Builds the closed loop for one option and reads its step response with python-control. |

## src/c5t/verification/packs/control/options/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for control. |
| `test_multidomain_cases.py` | Okello's MultiDomain notebooks (MIT) as test cases: each saved value against the textbook. |
| `test_options.py` | Decision options: each simulated, checked by a second method, and never picked by the check. |

## src/c5t/verification/packs/control

| File | Job |
|---|---|
| `rank.py` | Rank of the controllability or observability matrix, with two oracles. |
| `stl.py` | Discrete-time robustness of four STL ``always`` properties of a step response. |

## src/c5t/verification/packs/control/tests

| File | Job |
|---|---|
| `test_cbf.py` | CBF checks against real Z3 (no mocks, no network). |
| `test_discrete_lyapunov.py` | Test discrete lyapunov, including stable discrete system passes. |
| `test_interlock.py` | Interlock satisfiability: UNSAT passes, SAT fails with a model, bad input is INDETERMINATE. |
| `test_kalman.py` | Kalman parity: an independent textbook filter must match the filterpy reference. |
| `test_lyapunov.py` | Lyapunov LMI tests against the real CVXPY solver (no mocks, no network). |
| `test_margins.py` | Margin tests: the verdict follows the measured margin, not a guess. |
| `test_rank.py` | Rank tests: full rank passes, defective rank fails, bad shapes never raise. |
| `test_stl.py` | STL robustness against analytic step responses, judged by the isolated rtamt oracle. |

## src/c5t/verification/packs/control/tools

| File | Job |
|---|---|
| `rtamt_runner.py` | Evaluate STL formulas with rtamt. Runs inside the isolated ``.tools/rtamt`` venv. |

## src/c5t/verification/packs/data

| File | Job |
|---|---|
| `__init__.py` | c5t data pack: checks car data against a schema, physical limits and a model. |
| `candump.py` | Use a strict candump subset only for the timestamp, identifier and payload readers. |
| `canopen_source.py` | CANopen reader: decode a node's TPDOs from a CAN log with the node's EDS. |
| `checks.py` | Checks the judge calls: each takes the JSON input and returns a CheckResult. |
| `cli.py` | Command line: ``c5t-data-check <check_id> --input <file.json \| ->``. |
| `criteria.py` | The criteria file (TOML): schema per table, physical limits, residual tolerances. |
| `dataset.py` | The decoded data every check works on: one table per message, plus units. |
| `dcm.py` | Closed-form step response of a DC motor (stand-in for FX-DCM's model). |
| `fixture.py` | Builds the FX-DATA stand-in fixture: a synthetic DC motor CAN log with a DBC. |
| `fixture_canopen.py` | CANopen copy of the FX-DATA stand-in: the same frames as TPDOs of node 5. |
| `free_run.py` | Diagnose transformed free-run errors and attribute squared error to operating regimes. |
| `hashing.py` | Stable hashes for data files and decoded tables. |
| `limits.py` | Physical limits: each signal inside [min, max] and its rate of change bounded. |
| `locks.py` | Compare files with the hashes locked for them (stand-in for Base B locks). |
| `models.py` | Where the model side of a residual comes from. |
| `residual.py` | Residual of measured data against a model, signal by signal. |
| `result.py` | The result shape the data checks hand the judge, and the data pack's errors. |
| `schema.py` | Schema check with pandera: columns present, floats, finite, time increasing. |
| `sources.py` | Readers that turn files into a DataSet. |
| `structure.py` | Tells whether a model's leftover error looks like noise or follows a pattern. |

## src/c5t/verification/packs/data/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for data. |
| `conftest.py` | Shared test helpers. Every test runs with the network blocked. |
| `test_checks.py` | Status rules, readers and the result guard. |
| `test_cli.py` | The c5t-data-check command. |
| `test_dcm.py` | Closed-form DC motor against an independent RK4 integration. |
| `test_free_run.py` | Measure transformed diagnostic rates on oversampled coloured noise and omitted dynamics. |
| `test_fx_data.py` | The FX-DATA stand-in: frozen bytes, expected statuses, mutants. |
| `test_missing_tools.py` | A missing library gives SKIPPED or FAIL tool_missing, never a crash, never PASS. |
| `test_parts.py` | Criteria parsing, schema, limits, residual and units, on small hand-made data. |
| `test_structure.py` | Leftover-error test: planted cases set its limits (right model quiet, missing term flagged). |

## src/c5t/verification/packs/data/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture can't see used. |

## src/c5t/verification/packs/data

| File | Job |
|---|---|
| `units.py` | Unit conversion with Pint (stand-in for the shared registry in common). |

## src/c5t/verification/packs/ecvt

| File | Job |
|---|---|
| `__init__.py` | c5t eCVT pack: the eCVT kernel run as-is by the judge, with unit, seed and re-engage checks. |
| `__main__.py` | Lets `python -m c5t.verification.packs.ecvt` run the c5t-ecvt-check command. |
| `checks.py` | The eCVT pack's checks by id, as the judge calls them. |
| `cli.py` | Command line: ``c5t-ecvt-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `equations.py` | ecvt.equations: each hand-checked (CONFERE) equation line is computed again, with a receipt. |

## src/c5t/verification/packs/ecvt/fixtures/fx_ecvt/kernel

| File | Job |
|---|---|
| `run_kernel.py` | Stand-in eCVT kernel (practice numbers, no eCVT data): one re-engage run as a trace CSV. |

## src/c5t/verification/packs/ecvt

| File | Job |
|---|---|
| `formula.py` | Evaluates one equation's right side with units (Pint): arithmetic and a few functions only. |
| `kernel.py` | Runs the eCVT kernel as it is, as a program: locked files checked, {seed} and {out} filled in. |
| `reengage.py` | ecvt.reengage: after each re-engage request, the response must come within the deadline. |
| `result.py` | The result shape the ecvt checks hand the judge, and the ecvt pack's errors. |
| `seeds.py` | ecvt.seeds: each seed in gates/esperado.json gives the same output bit for bit (sha256 equal). |

## src/c5t/verification/packs/ecvt/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for ecvt. |
| `test_ecvt.py` | eCVT pack on practice data: late re-engage fails, a unit with no source is INDETERMINATE. |
| `test_equations.py` | Equation lines: reproduced and sourced lines become CITED receipts that Anexo A reads. |

## src/c5t/verification/packs/ecvt

| File | Job |
|---|---|
| `units.py` | ecvt.units: every parameter in hardware.toml has a unit Pint knows, the right kind, and a source. |

## src/c5t/verification/packs

| File | Job |
|---|---|
| `entrypoints.py` | Adapt the shared CheckResult API to the keyword-based c5t.checks entry points. |

## src/c5t/verification/packs/field

| File | Job |
|---|---|
| `__init__.py` | c5t field pack: 2D finite-element checks (scikit-fem) judged against closed-form answers. |
| `__main__.py` | Lets `python -m c5t.verification.packs.field` run the c5t-field-check command line. |
| `case_file.py` | Reads a locked case file (the problem and its closed form) and returns the case object. |
| `ccx_beam.py` | field.ccx_beam: a cantilever solved in CalculiX, judged against the closed-form deflection. |
| `ccx_dat.py` | Reads the tip displacements out of a CalculiX .dat file (Rust reader when installed). |
| `checks.py` | The field pack's check for the judge: `field.fem` takes the JSON input, returns a CheckResult. |
| `cli.py` | Command line: `c5t-field-check field.fem --input <file.json \| ->` prints one CheckResult as JSON. |
| `coax.py` | The electrostatic case: the cross-section of a coaxial line with fixed conductor voltages. |
| `convergence.py` | Turns the errors of a mesh refinement study into observed orders and a convergence verdict. |
| `criteria.py` | Reads the locked criteria of a field case (tolerances, convergence rules) and their hash. |
| `hashing.py` | sha256 of files, of a mesh's points and triangles, and of the solver setup. |
| `locks.py` | Compares the case and criteria files with the hashes locked for them (stand-in for Base B). |
| `meshes.py` | Builds the triangle meshes for each case at a given level, with the named boundary nodes. |
| `model_file.py` | Reads the model under test: mesh levels, boundary values and material the worker set up. |
| `poisson.py` | Solves -div(c grad u) = s with fixed values on named nodes, using scikit-fem P1 triangles. |
| `result.py` | The result shape the field checks hand the judge, and the field pack's errors. |

## src/c5t/verification/packs/field/rs/src

| File | Job |
|---|---|
| `lib.rs` | Reads the last number of every "node x y z" row of a CalculiX .dat file, as ccx_dat.py does. |

## src/c5t/verification/packs/field

| File | Job |
|---|---|
| `slab.py` | The heat case: a slab with fixed end temperatures, insulated sides and uniform heat made. |

## src/c5t/verification/packs/field/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for the c5t field pack. |
| `conftest.py` | Shared test helpers: copy the FX-FIELD fixtures to a temp folder and write a locked input. |
| `test_ccx_beam.py` | field.ccx_beam: CalculiX's cantilever against Timoshenko's closed form, with a mesh check. |
| `test_ccx_dat.py` | field.ccx_dat: the .dat reader's rules, and the Rust reader giving the very same numbers. |
| `test_cli_and_missing.py` | Command line, bad input, and what happens when scikit-fem is missing. |
| `test_fx_field.py` | The FX-FIELD bench: both cases PASS with convergence in the receipt, coarse mesh is |
| `test_parts.py` | Tests for the pieces without a solve: cases, file readers, criteria, convergence, locks. |

## src/c5t/verification/packs/field

| File | Job |
|---|---|
| `wire.py` | The magnetostatic case: a round wire carrying current inside a circular boundary held at Az = 0. |

## src/c5t/verification/packs/firmware

| File | Job |
|---|---|
| `__init__.py` | c5t firmware pack. |
| `__main__.py` | Lets `python -m c5t.verification.packs.firmware` run the c5t-firmware command line. |
| `bounds.py` | Error bound for the fixed-point filter, derived from the Q15/Q31 format. |
| `build.py` | Compile the C sources with the host compiler and run the harness. |
| `checks.py` | Checks the judge calls: each takes the JSON input and returns a CheckResult. |
| `cli.py` | Command line: ``c5t-firmware-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `compare.py` | Compare the C output of one signal with the three Python references. |
| `hardware.py` | Stubs for the two runs that need the PC: Renode emulation and the real board. |
| `hashing.py` | SHA-256 of files and of JSON-able values, written ``sha256:<hex>`` as in the other packs. |
| `misra.py` | firmware.misra: cppcheck with its MISRA C:2012 addon; findings need a written deviation. |
| `q15.py` | Q15 format, coefficient design and the bit-exact Python model of the C filter. |
| `readback.py` | Hardware steps read their result back: no read-back is INDETERMINATE, a different one FAIL. |
| `reference.py` | Independent references: the ideal filter in floating point and its closed forms. |
| `renode_run.py` | Run a firmware ELF on Renode with no window and return what one UART printed. |
| `request.py` | Read and validate the JSON input of firmware.back_to_back. |
| `result.py` | The result shape the firmware checks hand the judge, and the firmware pack's errors. |
| `signals.py` | Deterministic Q15 test signals: step, impulse, sine, noise, saturation edges. |

## src/c5t/verification/packs/firmware/tests

| File | Job |
|---|---|
| `__init__.py` | (empty package marker) |
| `conftest.py` | Shared test helpers: the FX-RC input, a compiler marker and source mutation. |
| `test_bounds.py` | The bound is derived, so it must hold for the bit-exact model on any input, and |
| `test_checks.py` | firmware.back_to_back on the real C, compiled with the host compiler. |
| `test_cli.py` | Tests for the firmware command line: one JSON object, exit codes. |
| `test_hardware.py` | Tests for the hardware step: Renode missing or not wired; the board never flashes. |
| `test_mutants.py` | Mutants of the C filter that must FAIL: wrong coefficient, overflow, off-by-one, |
| `test_q15.py` | Tests for the Q15 filter design and model: coefficients, saturation, settling. |
| `test_reference.py` | Tests that the ideal reference matches the closed-form step and impulse answers. |
| `test_renode.py` | Tests for the Renode runner: the draft STM32G474 platform boots and prints over USART2. |
| `test_signals.py` | Tests for the test signals: Q15, named, repeatable, covering the rails. |
| `test_unit_misra_readback.py` | Unity unit tests, the MISRA check and the hardware read-back rule. |

## src/c5t/verification/packs/firmware/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture cannot see being used: dataclass fields read through asdict (they |

## src/c5t/verification/packs/firmware

| File | Job |
|---|---|
| `unit_tests.py` | firmware.unit_tests: build and run the locked Unity tests of the filter, read Unity's summary. |
| `verdict.py` | Shared pieces for building a CheckResult. |

## src/c5t/verification/packs/lean

| File | Job |
|---|---|
| `__init__.py` | Marks the c5t Lean pack (formal proofs of locked equations) and holds its version. |
| `__main__.py` | Lets ``python -m c5t.verification.packs.lean`` run the check command line. |
| `axioms.py` | Reads Lean's ``#print axioms`` answers and checks them against the three allowed axioms. |
| `backends.py` | Runs Lean on a proof text through lake (``lake env lean``) or through LeanInteract's REPL. |
| `checks.py` | Lists the pack's checks by id and runs them: lean.statements (no Lean) and lean.theorem. |
| `claimcheck.py` | Judges one claim: before Lean (file, forbidden words, statement lock) and after Lean runs. |
| `cli.py` | Command line: c5t-lean-check runs one check; c5t-lean-locks prints the statement hashes. |
| `hashing.py` | SHA-256 of bytes, files and text for the lean pack, ``sha256:<hex>``, from the shared core. |
| `leansource.py` | Reads Lean source text: strips comments and strings, splits declarations, finds statements. |
| `proposal.py` | Lets a worker propose a Lean proof for a locked claim; Lean, not a model, accepts or refuses it. |
| `propose_cli.py` | Command line for worker Lean proofs: print the task, or check a proposed proof file. |
| `receipts.py` | Builds one receipt per claim in the receipt v2 shape (stand-in schema from the writing pack). |
| `registry.py` | Loads the claim registry (statements.toml) and computes each claim's statement hash. |
| `request.py` | Reads and validates a check's JSON input into a Request (claims, project, backend, limits). |
| `result.py` | The result shape the Lean checks hand the judge, and the Lean pack's errors. |
| `scan.py` | Finds what a proof file must not contain: sorry, new axioms, escape hatches, foreign imports. |

## src/c5t/verification/packs/lean/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for lean. |
| `conftest.py` | Shared test helpers: a copy of the proof project, a registry copy and a fake Lean backend. |
| `test_axioms.py` | Tests reading #print axioms answers. |
| `test_backends.py` | Tests the Lean runners with a fake lake program and a fake LeanInteract module. |
| `test_checks.py` | Tests both checks' verdicts with a fake Lean, and the statement mutants from the fixtures. |
| `test_cli.py` | Tests the command line: JSON in and out, --claim, exit codes and the locks printer. |
| `test_lean_real.py` | Runs the real proofs with Lean and Mathlib; skipped cleanly when the toolchain isn't there. |
| `test_leansource.py` | Tests the Lean source reader: comment stripping, declarations, statements, imports. |
| `test_proposal.py` | Tests for worker Lean proofs: Lean (here a fake) accepts or refuses, the lock always holds. |
| `test_registry.py` | Tests the claim registry: loading, and that the locks match the bundled proof files. |
| `test_result.py` | Tests the CheckResult rules (reason required, PASS needs a reference, SKIPPED reasons). |
| `test_scan.py` | Tests the forbidden-word scan on the bundled proofs and on small edits. |
| `test_toolchain.py` | Tests the toolchain pins: Lean pin, Mathlib revision and the toolchain hash. |

## src/c5t/verification/packs/lean

| File | Job |
|---|---|
| `toolchain.py` | Describes the pinned toolchain: Lean and Mathlib versions and one hash over the pin files. |

## src/c5t/verification/packs/lean/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture cannot see used: registry fields read only through evidence or by readers. |

## src/c5t/verification/packs/model

| File | Job |
|---|---|
| `__init__.py` | c5t model pack. |
| `after_fail.py` | After a FAIL: a parameter changed without a source is extrapolated, and the old value is rerun. |
| `after_fail_check.py` | Wrap a model check with the after-a-FAIL rule: history, old-value rerun, extrapolated mark. |
| `bench_arm.py` | Enforce two physical proposals and validated delivery in the full c5t worker. |
| `bench_model.py` | Bind a trusted BenchModel template to runner-owned input tables and cached simulations. |
| `bench_probe.py` | Compare fresh rendered BenchModel runs with runtime overrides on development training data. |
| `block_validation.py` | Refit a trusted candidate on each prefix and score its complete free-run validation trace. |
| `blocks.py` | Plan chronological validation blocks and audit half-open fit and score intervals. |
| `checks.py` | Checks the judge calls: each takes the JSON input and returns a CheckResult. |
| `cli.py` | Command line: ``c5t-model-check <check_id> --input <file.json \| ->``. |
| `compare.py` | Error between a run and a reference, or between two runs. |
| `compete.py` | Run two isolated training-only Modelica fits and export the selected model and CV receipt. |
| `conservation.py` | Instrument Silverbox energy states and cross-check them against sampled power. |
| `delivered.py` | A Modelica model delivered by a worker: its file, locked by sha256 before anything runs. |
| `energy.py` | model.energy_balance: energy in = energy out + energy stored, within Base B's tolerance. |
| `fmu_path.py` | FMU path: FMPy runs a Functional Mock-up Unit locked by its SHA-256. |
| `hashing.py` | Stable hashes for model sources and parameter sets. |

## src/c5t/verification/packs/model/library

| File | Job |
|---|---|
| `__init__.py` | Reference models with known closed-form answers, in Python and in Modelica. |
| `dcm.py` | DC motor (FX-DCM): armature circuit coupled to a rotating load, plus two planted mutants. |
| `msd.py` | Mass-spring-damper released from rest at x0, no external force. |
| `rc.py` | Series RC circuit charged by a voltage step at t = 0, capacitor empty at start. |

## src/c5t/verification/packs/model

| File | Job |
|---|---|
| `locked.py` | Locked parameters from Base B, converted with Pint to the units each model declares. |
| `modelica_path.py` | Modelica path: OpenModelica compiles and runs the model through OMPython. |
| `offline.py` | Compile trusted models once per offline session and run the executable without sockets. |
| `operating_ranges.py` | Choose contiguous training-only validation windows by operating-range novelty. |
| `outcome.py` | Build CheckResults for the newer checks: input errors, missing tools and plain verdicts. |
| `paired.py` | Fit a shared parameter vector on two independent records without joining trajectories. |
| `params.py` | Parameter merging shared by every path. |
| `parsimony.py` | Select the lower-complexity fit unless blocked validation justifies extra parameters. |
| `python_path.py` | Python path: equations written in Python, integrated with SciPy solve_ivp. |
| `reference.py` | Closed-form answers for the library models. |
| `registry.py` | Every model check the judge can call, by id. |
| `resample.py` | Validate native solver coverage before putting a trajectory on the requested grid. |
| `result.py` | Result shapes shared by every simulation path and every check. |
| `reuse.py` | Reuse one deterministic Modelica build and bounded validated trajectories per fit. |
| `runner.py` | Turn a JSON request into a run on the right path. |
| `solver.py` | Solver settings recorded in every receipt. |
| `stl.py` | model.requirements: timed requirements as STL, judged with rtamt and read back directly. |

## src/c5t/verification/packs/model/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for model. |
| `conftest.py` | Shared test helpers: a fake OpenModelica session and contexts built on it. |
| `test_after_fail.py` | The after-a-FAIL rule: an unsourced change that alone turns FAIL into PASS is extrapolated. |
| `test_block_validation.py` | Check historical leakage, training isolation, initialization and free-run scoring. |
| `test_checks.py` | Tests for the model checks: verdicts, mutants fail, no reference is indeterminate. |
| `test_cli.py` | Tests for the model command line: from a file, from stdin, bad input. |
| `test_compete.py` | Exercise the table, fit, selection and export path with a deterministic session. |
| `test_coverage.py` | Catch cut-short or corrupt solver output before interpolation can hide it. |
| `test_dcm.py` | FX-DCM: reference, locked units, energy balance and STL requirements, with the mutants. |
| `test_delivered.py` | A worker's Modelica file judged as delivered: hash lock first, then energy balance. |
| `test_fmu_path.py` | Tests for the FMU path: hash checked before running, defaults from the twin. |
| `test_helpers.py` | Tests for model helpers: resampling, comparing with tolerances, parameter hashes. |
| `test_modelica_path.py` | Tests for the Modelica path: twins, session order, solver options, results. |
| `test_multidomain_case.py` | The MultiDomain notebooks' mass-spring-damper (Okello, MIT) run by the model pack. |
| `test_operating_ranges.py` | Prove unseen regimes are preferred and spurious local terms lose on fresh blocks. |
| `test_python_path.py` | Tests for the Python models against closed-form answers and fixture numbers. |
| `test_reuse.py` | Check fit-local session reuse, trajectory isolation and unchanged judge decisions. |
| `test_tournament.py` | Test conservation, archived EMPS score replay, selection boundaries and actual refits. |

## src/c5t/verification/packs/model/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture reports as unused but which are read through dataclasses.asdict |

## src/c5t/verification/packs/model

| File | Job |
|---|---|
| `tournament.py` | Fit two physical candidates with the archived log-prior objective and refit the CV winner. |
| `units_check.py` | model.units: every parameter the model runs with equals its locked Base B value (Pint). |

## src/c5t/verification/packs/optimization

| File | Job |
|---|---|
| `__init__.py` | c5t optimization pack. |
| `check_cma.py` | ``optimization.cma``: CMA-ES on a simulated objective, checked against the exact answer. |
| `check_morris.py` | ``optimization.morris``: Morris effects on a simulated output vs the analytic derivative. |
| `checks.py` | Registry of the checks the judge calls: each takes the JSON input, returns a CheckResult. |
| `cli.py` | Command line: ``c5t-optimization-check <check_id> --input <file.json \| ->``. |
| `cma_search.py` | CMA-ES through pycma, with a fixed seed and the problem's bounds. |
| `exact.py` | Closed-form answers the numerical routes are checked against. |
| `morris_run.py` | Morris elementary effects through SALib, with a fixed seed. |
| `problems.py` | Search problems for ``optimization.cma`` and outputs for ``optimization.morris``. |
| `result.py` | Result shapes and errors shared by the checks. |
| `solver.py` | Integrator settings for the simulated objectives and outputs. |
| `systems.py` | Simulated responses, found by integrating the ODE (never from the closed form). |

## src/c5t/verification/packs/optimization/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for optimization. |
| `conftest.py` | Shared fixtures: mutant search problems and the FX-MSD model. |
| `test_cli.py` | Command line: JSON in, one JSON object out, bit-exact with the seed variables set. |
| `test_cma.py` | optimization.cma: CMA-ES finds zeta = 0.690 on FX-2ND, and the FX-2ND mutants fail. |
| `test_exact.py` | Closed forms: fixture numbers and gradients against finite differences. |
| `test_morris.py` | optimization.morris: Morris on FX-MSD agrees with the analytic derivative; mutants fail. |
| `test_systems.py` | Simulated peaks agree with the closed forms (the routes must be independent). |

## src/c5t/verification/packs/optimization/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Names vulture reports as unused but which are read elsewhere: dataclass fields |

## src/c5t/verification/packs/optimization

| File | Job |
|---|---|
| `tools_info.py` | Versions, licences and determinism facts recorded in every result's evidence. |
| `verdict.py` | Shared pieces for building a CheckResult. |

## src/c5t/verification/packs/paper

| File | Job |
|---|---|
| `__init__.py` | Deterministic paper intake over the c5t-common contract. |
| `batch.py` | Batch identifier lists for ``c5t-paper fetch --from`` (the c5t-candidates handoff). |
| `books.py` | Each book is asked for once: source id -> path of its PDF, in the user's data folder. |
| `citations.py` | Deterministic checks for the ``# EQ:`` traceability convention. |
| `cli.py` | ``c5t-paper`` — deterministic paper intake and equation locking. |
| `cli_reports.py` | Verify, review and export paper evidence and define CLI options. |
| `cli_shared.py` | Define paper command exit codes and validation helpers. |
| `cli_sources.py` | Import papers and read symbol tables. |
| `compare.py` | The comparison screen: the book's equation beside ours, and two buttons. |
| `doi.py` | DOI metadata resolution (Crossref): title, authors and year, never the paper itself. |
| `eprint.py` | Fetching an arXiv e-print and turning its bytes into one ``.tex`` source. |
| `equations.py` | Equations: LaTeX in, a canonical SymPy form out, with its symbols and units. |
| `marker.py` | Marker second extraction path: candidate equation text from a PDF, no approval. |
| `pdf.py` | Reading a local PDF and rendering one page whole, or one region of it. |
| `provenance.py` | ``candidate -> PDF -> ledger`` with provenance checked before anything is recorded. |
| `receipts.py` | Approval receipts: the human's signature on one equation, and its verification. |
| `search.py` | Deterministic search clients for arXiv and Semantic Scholar. |
| `source_records.py` | Validate immutable paper sources and equation records. |
| `sources.py` | The append-only source store: ``<root>/sources.toml`` plus the paper tree. |

## src/c5t/verification/packs/paper/tests

| File | Job |
|---|---|
| `conftest.py` | Paper test setup: the suite plays the human, so agent markers are cleared. |
| `paper_fakes.py` | Test doubles shared by the paper tests (not collected: no ``test_`` prefix). |
| `test_approval_tty.py` | Approval is a terminal human action, and verification exit codes are distinct. |
| `test_batch.py` | Batch id lists: parsing, dedupe, malformed input, and ``fetch --from`` offline. |
| `test_book_check.py` | The easier book check: find the printed number, crop it, compare on a screen, click. |
| `test_bridge.py` | Paper -> phys bridge: export a locked equation as an EquationSpec, check it in phys. |
| `test_citations.py` | Test citations, including valid source and equation reference. |
| `test_cli.py` | CLI tests: ``add`` from a local file and from a fake e-print, then ``list``. |
| `test_cli_errors.py` | CLI error paths: the messages a human reads when something is wrong. |
| `test_crop.py` | v0.2b region crop: bbox refusals, determinism, and binding to the ledger. |
| `test_determinism.py` | Render limits, cross-process determinism, and the no-eval parse path. |
| `test_eprint.py` | E-print tests: bytes in, TeX out — with a fake opener, never the network. |
| `test_eprint_archive_limits.py` | Archive hardening tests: a hostile tar is refused before anything is read. |
| `test_eprint_network.py` | Transport tests: the fetch is bounded, timed, and stays on arXiv. |
| `test_eprint_redirects.py` | Redirect tests: every hop is checked, not just the final URL. |
| `test_equations.py` | Equation tests: the parse, the canonical form, and the symbol/unit table. |
| `test_hash_provenance.py` | Digest tests: the provenance hash describes the bytes, not the decoded text. |
| `test_ledger_integrity.py` | Ledger integrity tests: atomic writes, an exact prefix, and a tamper manifest. |
| `test_ledger_linkage.py` | ``# EQ:`` references and equation provenance checked against a real ledger. |
| `test_ledger_pdf.py` | Ledger tests for v0.1b: PDF/equation blocks, Base B, and the append gate. |
| `test_ledger_shapes.py` | Ledger shapes: a malformed block is refused, and each kind's keys are exact. |
| `test_marker.py` | Marker candidate path: local fixtures only, no network, no monkeypatch. |
| `test_page_cut.py` | A PDF over ``pdf.WHOLE_MAX_PAGES`` pages is stored as the cited page alone (the owner, 14/12). |
| `test_paper_shared_ureg.py` | The consumer uses the one Pint registry from c5t-common. |
| `test_pdf_source.py` | PDF tests: a valid file, the limits, and a render that is the same twice. |
| `test_provenance.py` | Provenance gate for candidate -> PDF -> ledger. Injected transport, no network. |
| `test_receipts.py` | Receipt tests: what was approved, that it cannot be rewritten, and tamper. |
| `test_search.py` | Search clients: parsing, validation and transport, all through a fake opener. |
| `test_sources.py` | Store tests: append-only ledger, safe ids, deterministic labels. |
| `test_toml_hostile.py` | TOML round-trip tests: every hostile string becomes data, never syntax. |
| `test_trusted_exec.py` | N1: bare program names never resolve from the current directory (Windows plants). |
| `test_verify_edges.py` | Verification edge cases: the failure branches a clean run never reaches. |
| `test_view.py` | The equation view: paper \| formula as parsed \| symbol mapping \| tagged code (the owner, 13/12). |
| `test_zotero.py` | Zotero as the PDF library, read-only (plan F2 item 4), on offline test databases. |

## src/c5t/verification/packs/paper

| File | Job |
|---|---|
| `verify.py` | Verification: recompute every hash, and compare the ledger against Base B. |
| `view.py` | One picture per equation: the paper, the parser's formula, the symbol mapping and the code. |
| `zotero.py` | Zotero as the PDF library, read-only (plan F2 item 4). |

## src/c5t/verification/packs/phys

| File | Job |
|---|---|
| `__init__.py` | Physical checks over the c5t-common contract. |
| `convergence.py` | Convergence of a model under three step refinements. |
| `energy.py` | Numeric conservation: energy and power balances. |
| `equations.py` | Equation equivalence: are two SymPy-syntax expressions the same function? |
| `exact.py` | Exact analytical edge cases and a manufactured-solution (MMS) check. |
| `kat.py` | Physics KAT manifest: analytical benchmarks checked with the shared schema and Pint. |

## src/c5t/verification/packs/phys/tests

| File | Job |
|---|---|
| `test_convergence.py` | Convergence-order tests on synthetic errors. Nothing is stubbed or patched. |
| `test_energy.py` | Conservation-check tests: plain arithmetic, same unit, no conversion. |
| `test_equation_equivalence.py` | Equation-equivalence tests: real SymPy, nothing stubbed or patched. |
| `test_equation_spec_phys.py` | check_equation_spec tests: real SymPy and the real common validator. |
| `test_exact.py` | Exact-solution and MMS tests: real math, no network, nothing patched. |
| `test_hypothesis_invariants.py` | Deterministic property tests for the energy and exact-solution invariants (ADR-0032 s.4). |
| `test_kat_manifest.py` | Physics KAT manifest: deterministic, no network, nothing patched. |
| `test_phys_shared_ureg.py` | The consumer uses the one Pint registry from c5t-common. |
| `test_tier1.py` | Tier 1 checks: gaps are INDETERMINATE, mistakes are FAIL, nothing raises. |
| `test_tier2.py` | Tier 2 checks: real inputs, no patching; the environment is passed explicitly. |
| `test_units.py` | Unit-check tests: dimensionality is the question, not scale. |

## src/c5t/verification/packs/phys

| File | Job |
|---|---|
| `tier1.py` | Tier 1 checks for a derived result: exact number, labelled origin, two derivations, limits. |
| `tier2.py` | Tier 2 checks: well-posedness, Lipschitz lower bound, bitwise reproducibility. |
| `units.py` | Dimensional consistency, judged by Pint. |

## src/c5t/verification/packs/reason

| File | Job |
|---|---|
| `__init__.py` | c5t reasoning pack: locked requirements checked by Z3, traces checked by CLIPS rules. |
| `__main__.py` | Run c5t-reason-check as python -m c5t.verification.packs.reason. |
| `checks.py` | The reasoning pack's checks by id, as the judge calls them. |
| `cli.py` | Command line: ``c5t-reason-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `expr.py` | Turn a requirement's text formula into a Z3 term, allowing only arithmetic and logic. |
| `requirements.py` | reason.requirements: can all the locked requirements hold at once (and with the design)? |
| `result.py` | The result shape the reasoning checks hand the judge, and the pack's errors. |
| `rules.py` | reason.rules: run locked CLIPS rules over a trace and report what they flag. |

## src/c5t/verification/packs/reason/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for reason. |
| `test_reason.py` | Z3 finds the clashing requirements and the best bound; CLIPS rules flag the late re-engage. |

## src/c5t/verification/packs/sense

| File | Job |
|---|---|
| `__init__.py` | c5t sense pack: units, energy or mass balance and physical limits, checked with Pint. |
| `__main__.py` | Lets ``python -m c5t.verification.packs.sense <check_id> --input <file>`` run one check. |
| `checks.py` | The three sense checks: units agree, nothing is created, nothing passes a physical limit. |
| `cli.py` | Command line: ``c5t-sense-check <check_id> --input <file.json \| ->`` (runner shared in core). |
| `quantities.py` | Reads quantities ({"value": 3.2, "unit": "kJ"}) with one shared Pint registry. |
| `result.py` | The result shape the sense checks hand the judge, and the sense pack's errors. |

## src/c5t/verification/packs/sense/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for sense. |
| `test_sense.py` | The sense checks: units agree, nothing is created, nothing passes a physical limit. |

## src/c5t/verification/packs/writing

| File | Job |
|---|---|
| `__init__.py` | Marks the c5t writing pack and holds its version. |
| `__main__.py` | Run the writing checks, annex, rendering and build commands. |
| `annex.py` | Builds Anexo A (one row per Base B claim) from judge receipts, as CSV or TeX. |
| `build.py` | Compiles a rendered .tex into a PDF with the style's engine, fixed date and fixed PDF ID. |
| `checks.py` | Lists the pack's checks by id and turns their errors into FAIL or SKIPPED results. |
| `cli.py` | Command line: c5t-writing-check runs one check; c5t-writing builds annex, .tex or PDF. |
| `contract.py` | Checks a .tex against the style contract: class, packages, metadata, sections, annex, figures. |
| `hashing.py` | Makes stable sha256 hashes of files, text and JSON, and tells if a locked file changed. |

## src/c5t/verification/packs/writing/human

| File | Job |
|---|---|
| `__init__.py` | Human-writing checks: Vale, vale-ai-tells, dslop and textstat find AI tells in a draft. |
| `calibrate.py` | Measures the owner's texts with the same tools; writes a profile that their writing passes. |
| `check.py` | The human-writing check: fails a draft, line by line, when AI tells pass its genre's limits. |
| `cli.py` | Command line: `c5t-writing-human check \| calibrate \| revise \| guide \| rules`. |
| `guide.py` | Writes the worker's writing guide from the lexicon and profile the check uses, so they agree. |
| `profile.py` | Reads a genre profile (fiction or technical): which tools run, what may be found, the limits. |
| `rates.py` | Own counts no tool gives: findings per 1,000 words, quotes per section, character-sheet runs. |
| `revise.py` | Send-back loop: the check fails a draft with reasons, the worker rewrites; after 3, the owner. |
| `tools.py` | Runs the ready-made tools on one draft: Vale (AiTells and c5t styles), dslop, textstat. |
| `vale_rules.py` | Renders lexicon.toml into Vale rules (styles C5tHuman and C5tFiction): one source for both. |

## src/c5t/verification/packs/writing

| File | Job |
|---|---|
| `inputs.py` | Reads one check's input JSON: file paths, styles, report, locks and the optional flag. |
| `invariant.py` | Pulls content (numbers, equations, text, annex results) out of a .tex to compare styles. |
| `latex.py` | Escapes text for LaTeX, finds macro arguments, and writes and reads numbers in a style. |
| `parity.py` | Compares the look of two .tex files (class, packages, preamble, annex layout), not content. |
| `prose.py` | Runs Vale on the plain text of each body section and reads its alerts. |
| `receipts.py` | Reads and validates judge receipts (v2 stand-in) and the claims of Base B. |
| `report.py` | Turns a report spec, a style and receipts into one ``.tex`` file. |
| `result.py` | Defines the result a check returns and the errors the pack raises. |
| `scan.py` | Reads body sources for hand-typed numbers, unfinished-work markers and display equations. |
| `style.py` | Reads and validates a style file (how a report looks) into frozen settings. |
| `style_checks.py` | Runs the style.* checks: contract, same content in two styles, reproducible PDF, parity. |

## src/c5t/verification/packs/writing/tests

| File | Job |
|---|---|
| `__init__.py` | Makes tests a package so test files can import shared helpers from conftest. |
| `conftest.py` | Shared test helpers: network blocked, a private copy of FX-WRITE, fake outside tools. |
| `test_annex.py` | Tests for annex.py: rows from receipts, worst result, CSV and TeX bytes. |
| `test_annex_snapshot.py` | Snapshot tests: Anexo A's CSV and TeX bytes for the fixture must not change by accident. |
| `test_build.py` | Tests for build.py with fake engines, plus one real pdflatex build when it is installed. |
| `test_checks.py` | Tests for checks.py and inputs.py: error mapping, locks, evidence. |
| `test_cli.py` | Tests for cli.py: both commands, exit codes, output. |
| `test_contract.py` | Tests for contract.py and parity.py on hand-made documents. |
| `test_fixture.py` | Runs every check on every FX-WRITE input and compares with esperado.json. |
| `test_human.py` | Human-writing checks: tools find AI tells, calibration fits their texts, drafts get sent back. |
| `test_invariant.py` | Tests for invariant.py: content extracted from renders in two styles. |
| `test_latex.py` | Tests for latex.py: escaping, comments, macro args and numbers. |
| `test_prose.py` | Tests for prose.py and writing.prose with a fake Vale (the real one is optional). |
| `test_receipts.py` | Tests for receipts.py: receipt v2 stand-in schema and Base B claims. |
| `test_report.py` | Tests for report.py: spec, receipt numbers, rendering. |
| `test_scan.py` | Tests for scan.py: hand numbers, markers, equations. |
| `test_style.py` | Tests for style.py: schema, defaults, refusals. |

## src/c5t/verification/packs/writing/tools

| File | Job |
|---|---|
| `vulture_whitelist.py` | Lists names vulture can't see used, so it doesn't report them. |

## src/c5t/verification/packs/writing

| File | Job |
|---|---|
| `writing_checks.py` | Runs the writing.* checks: numbers from receipts, no TODOs, locked equations, Vale prose. |

## src/c5t/verification/stress

| File | Job |
|---|---|
| `__init__.py` | c5t stress: runs every stress case in a fixed order and gives one verdict. |
| `__main__.py` | Lets `python -m c5t.verification.stress` run the stress command. |
| `call.py` | Run a pack command-line function by module and name. |
| `cases.py` | Stress cases: the Case record and loading the case files (TOML). |
| `cli.py` | The `c5t-stress` command: load case files, run them in order, write the report, exit. |
| `faults.py` | Breaks the plumbing on purpose for a case: fake tools, hidden modules, no network, bad files. |
| `fingerprint.py` | Fingerprints a run's output for the repeat check, ignoring fields that change every run. |
| `loop.py` | Pushes the whole loop: many code-fix flows with bad diffs, then a decision into memory. |
| `meta.py` | The meta-check: swap every known-bad and mutant tool for an always-PASS fake; each is caught. |
| `needs.py` | Checks whether what a case needs (a program, a module, a folder, a variable) is here. |
| `report.py` | Writes the stress report as JSON (for machines) and Markdown (for the owner). |
| `run.py` | Runs one stress case and decides whether it behaved as its case file says. |
| `stages.py` | Runs the cases stage by stage in a fixed order and gives the one overall verdict. |
| `swap.py` | Swap bench (plan rule 18): swapping a part counts only if the same cases give the same verdicts. |

## src/c5t/verification/stress/tests

| File | Job |
|---|---|
| `__init__.py` | (empty package marker) |
| `conftest.py` | Helpers for the stress tests: fake tools and a short way to build a Case. |
| `test_cases.py` | Tests for reading verdicts and loading case files. |
| `test_catalog_parts.py` | Tests for the parts added with the catalogs: call, inline input, PYTHONPATH, needs, meta. |
| `test_loop.py` | The loop stress runs end to end on the staged repo and every case behaves. |
| `test_run.py` | Tests for running one case: expected verdicts, false PASS, faults and repeats. |
| `test_stages_cli.py` | Tests for the stage order, the overall verdict and the command line. |
| `test_swap.py` | Swap bench (rule 18): same verdicts on both sides keeps the swap; one difference refuses it. |

## src/c5t/verification/stress/tools

| File | Job |
|---|---|
| `make_cases.py` | Write the stress case catalogs (cases/*.toml) from each pack's expected verdicts and mutants. |

## src/c5t/verification/stress

| File | Job |
|---|---|
| `verdict.py` | The four verdict words and reading a verdict out of a tool's or judge's output. |

## src/c5t/verification/workerbench

| File | Job |
|---|---|
| `__init__.py` | c5t worker bench: compare workers and router picks on FX-BUG with Inspect AI. |
| `__main__.py` | Run the c5t-workerbench command line with python -m c5t.verification.workerbench. |
| `cli.py` | Command line: c5t-workerbench run (one worker over FX-BUG) and compare (all logs in a folder). |
| `compare.py` | Compare workers from Inspect eval logs: solved, cheats refused, router picks and tokens. |
| `extract.py` | Pull the unified diff out of a worker's answer: a ```diff block, or a bare diff. |
| `prompt.py` | What a worker sees for one bug: the bench's task text and every project file, tests read-only. |
| `scorer.py` | Inspect scorer: the bug bench (pytest), never the worker or another model, grades each diff. |
| `task.py` | The Inspect task: one sample per FX-BUG bug, the worker writes a diff, the bench scores it. |

## src/c5t/verification/workerbench/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for workerbench. |
| `conftest.py` | Put the bug bench on the path and give each test its own copy of FX-BUG. |
| `test_workerbench.py` | End to end with Inspect's mock model: real fixes solve, cheats and junk are refused. |

## src/c5t/visuals

| File | Job |
|---|---|
| `__init__.py` | Visuals layer: screens, traces and notebooks across the machines. |

## src/c5t/visuals/notebooks

| File | Job |
|---|---|
| `__init__.py` | c5t notebooks (Marimo): interactive views of checks beside Rerun; they show, never judge. |
| `cli.py` | Command line: `c5t-notebooks list` names the notebooks; `c5t-notebooks open NAME` opens one. |

## src/c5t/visuals/notebooks/pages

| File | Job |
|---|---|
| `anexo.py` | Marimo notebook: Anexo A rows from receipts, filterable, with where each number came from. |
| `book.py` | Marimo notebook: the book's equation crop beside the number a receipt claims for it. |
| `zeta.py` | Marimo notebook: move the damping ratio and see the step response, overshoot and verdict. |

## src/c5t/visuals/notebooks

| File | Job |
|---|---|
| `runner.py` | Runs a c5t check command with JSON on stdin and returns its JSON, for the notebooks. |

## src/c5t/visuals/notebooks/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for notebooks. |
| `test_notebooks.py` | Notebooks run headless (marimo export) and show what the checks say; the runner copes. |

## src/c5t/visuals/trace

| File | Job |
|---|---|
| `__init__.py` | c5t traces: the worst violation of a rule in a trace, saved as a Rerun recording. |
| `__main__.py` | Lets `python -m c5t.visuals.trace` run the trace command line. |
| `cli.py` | Command line: `c5t-trace worst TRACE --rule RULE [--rrd OUT]` says where the rule breaks. |
| `from_result.py` | Turns a pack check result into a Rerun recording: its trace with the worst point, or series. |
| `recording.py` | Writes a trace and its worst point as a Rerun recording (.rrd) the gallery opens in Rerun. |

## src/c5t/visuals/trace/tests

| File | Job |
|---|---|
| `__init__.py` | Tests for trace. |
| `test_trace.py` | Worst point of a trace and its Rerun recording. |

## src/c5t/visuals/trace

| File | Job |
|---|---|
| `worst.py` | Finds where a trace breaks its rule worst: a limit on a signal, or a response deadline. |

## tests

| File | Job |
|---|---|
| `_cached.py` | Build a test directory (git repo, seeded tree) once per process, copy it per test. |
| `_fx2nd.py` | FX-2ND test decision: PI gains for G(s) = 1/(s + 3) by coefficient matching. |
| `_pids.py` | Process liveness checks shared by the process-tree kill tests. |
| `conftest.py` | Session-scoped fixtures shared by the C5T test suite. |

## tests/memory

| File | Job |
|---|---|
| `_memory.py` | Items and paths shared by the memory tests. |
| `conftest.py` | Share the existing memory configuration and store fixtures. |
| `make_workflow_fixture.py` | Rebuild workflow/ (items.json, questions.json, glossary.toml) from workflow_source. |
| `test_memory_config_cli.py` | Test memory config cli, including example config loads. |
| `test_memory_context.py` | Test memory context behavior with shared fixtures. |
| `test_memory_items.py` | Test memory items, including verified needs judge or decision. |
| `test_memory_lookup.py` | Test memory lookup behavior with shared fixtures. |
| `test_memory_receipts.py` | Test memory receipts behavior with shared fixtures. |
| `test_memory_regression.py` | The 165 work-style questions as a regression set. |
| `test_memory_store.py` | Test memory store behavior with shared fixtures. |
| `test_memory_text_glossary.py` | Test memory text glossary, including tokens drop stopwords and full stops. |
| `workflow_source.py` | Source of the work-style regression set (SYNTHETIC, 2026-12-22). |

## tests/pc-packs

| File | Job |
|---|---|
| `test_gate_script.py` | Tests for the advisory reports in tools/pc-packs/gate.py. |

## tests

| File | Job |
|---|---|
| `test_annex.py` | B7: ``c5t annex`` builds Annex A only from stored receipts, byte-deterministic. |
| `test_antigaming.py` | B8 anti-gaming: one mutant per rule => FAIL at the right line; a clean diff => PASS. |
| `test_antigaming_verify.py` | B8 anti-gaming in verify (the owner's choice A, 13/12): a finding holds for their signature. |
| `test_branch_check.py` | tools/branch_check.sh fails closed: an error never turns into a smaller test run. |
| `test_canary.py` | Tests for the ADR-0029 canary: deny first, never touch the decoy. |
| `test_cli_attest.py` | CLI coverage for `c5t attest`: failure branches and the interactive success path. |
| `test_cli_registry.py` | W0: extra subcommands load from cli.COMMAND_MODULES and fail closed. |
| `test_d1_attest_paths.py` | Direct coverage for the staged-path rule behind the D1 attestation commit. |
| `test_d1_attestation_units.py` | Unit coverage for the D1 attestation and waiver rules (attest.py and the intent.py checks). |
| `test_d1_base_probe_contract.py` | Red-first contract for D1: a base without c5t cannot use S's probe. |
| `test_d1_surface_all_kinds.py` | D1 for every kind: a judge-surface change never verifies without a human attestation. |
| `test_db.py` | Test db, including wal and pragmas. |
| `test_db_migrate.py` | Test db migrate, including apply requires backup. |
| `test_db_pending.py` | Test db pending, including pending migrations is read only. |
| `test_decisions.py` | Test decisions, including migration creates decision tables. |
| `test_decisions_cli.py` | B10: ``c5t decision`` show / ready / assume / reevaluate / decide on FX-2ND. |
| `test_doctor.py` | Test doctor, including doctor ok. |
| `test_external_judge.py` | Test external judge, including happy path receipt and tree. |
| `test_gate.py` | Test gate, including command timeout is eight minutes. |
| `test_gate_coverage.py` | Test gate coverage, including coverage command parallel outside xdist. |
| `test_gate_partial.py` | Test gate partial, including run gate no tests is partial. |
| `test_gate_size.py` | Test gate size, including real pylint blocks 801 lines and ignores repo pylintrc. |
| `test_h1a2_judge.py` | Test h1a2 judge, including base judge runs red in base and green in staged tree. |
| `test_h1a3_launcher.py` | Test h1a3 launcher, including launcher hash is pinned in main. |
| `test_h1a_judge.py` | Test h1a judge, including run probe uses explicit judge source. |
| `test_h1b_d1_judge_surface.py` | D1: the judge comes from the base and its surface cannot be edited by the branch. |
| `test_h1b_min.py` | Test h1b min, including merge timeout scales per commit. |
| `test_hook_bin.py` | F0 item 1: the hook runs only the fixed bin outside every worktree, and fails closed. |
| `test_hooks_fail_closed.py` | Test hooks fail closed, including check paths short circuits first denial. |
| `test_intent.py` | Test intent, including new intent persists and logs. |
| `test_intent_atomic.py` | Test intent atomic, including replace records reason and events. |
| `test_intent_base_tests.py` | Test intent base tests, including fix verify accepts committed test change. |
| `test_intent_bound_names.py` | Test intent bound names, including function and class names. |
| `test_intent_branch.py` | Test intent branch, including new intent records branch and filters queries. |
| `test_intent_failed_scope.py` | Test intent failed scope, including failed verify records failed scope. |
| `test_intent_lifecycle.py` | Test intent lifecycle, including note preserves state and returns event. |
| `test_intent_refactor.py` | Test intent refactor, including test paths are case insensitive. |
| `test_intent_s3.py` | Test intent s3, including external ref set appends event without touching intent. |
| `test_intent_staging.py` | Test intent staging, including staged paths detects deleted. |
| `test_judge_bases.py` | A fix may be judged from main or a branch main's HARNESS_GATES.yaml trusts (the owner, 13/12, A). |
| `test_judge_rules.py` | The judge rules of the plan, one test each (c5t Step 1, item 5). |
| `test_kind_policy.py` | Test kind policy, including chore production is rejected. |
| `test_merge_check.py` | Test merge check, including merge check accepts verified scope. |
| `test_merge_wrapper.py` | Test merge wrapper, including merge fast forwards main and tags the branch tip. |
| `test_migration_007.py` | Test migration 007, including 007 preserves rows events and allows canceled. |
| `test_migration_guard.py` | Test migration guard, including rebuild migrations are registered. |
| `test_migrations_immutable.py` | Static immutability gate for published migrations. |
| `test_oss_provenance.py` | Test oss provenance, including registry rows exist and have source. |
| `test_packs_env.py` | B6: packs env outside the worktree, pinned by the packs uv.lock; no network (uv is faked). |
| `test_paths.py` | Test paths, including data dir override. |
| `test_pytest_probe.py` | Test pytest probe, including prefixed modules skips none entry. |
| `test_receipt_schema.py` | The one versioned schema: receipts v1 and v2, and the records once checked by hand. |
| `test_regression_tests.py` | A test a verified fix brought in stays: listed automatically, held if removed or edited. |
| `test_rpc.py` | B10/F1.1: ``c5t rpc`` JSON-RPC 2.0 over stdio, fuzzed per ADR-0017 item 5. |
| `test_run_command.py` | The declared test command runs as argv, never through a shell. |
| `test_scope_pycache.py` | Bytecode caches are not "dirty outside scope" (the owner, 13/12); anything else still is. |
| `test_scorecard.py` | B8 scorecard: rows grouped by the Base B ``axis``, validation state shown, no single score. |
| `test_selftest.py` | F1 item 6: ``c5t selftest`` judges tiny synthetic fixtures through the real core. |
| `test_verifier.py` | Acceptance tests for the minimal Verifier: it measures, the core decides. |
| `test_verifier_receipt.py` | B4: Annex A receipt fields, pack status only downgrades, receipt determinism. |

## tools

| File | Job |
|---|---|
| `c5t_hook.py` | C5T hook wrapper core, copied into the fixed bin by tools/install_hook_bin.py. |
| `install_hook_bin.py` | Install or relock the fixed C5T hook bin. Human-only: the owner runs it, never an agent. |
| `install_packs_env.py` | Install the fixed C5T packs env. Human-only: the owner runs it, never an agent. |

## tools/pc-packs

| File | Job |
|---|---|
| `gate.py` | The repo's own gate: what "green" means here. |
