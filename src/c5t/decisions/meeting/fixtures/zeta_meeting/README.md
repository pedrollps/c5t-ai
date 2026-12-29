# Fixture: the F3 "done when" meeting (SYNTHETIC)

Written on 2026-12-23 to exercise the decisions cycle; not real project data.

The plan's F3 test: a meeting on "what damping ratio keeps the step overshoot at or under
5 %?" gives options with sources, the verdicts match the formula the statement simulates,
DRAFT changes without a decision, LOCKED doesn't, and changing the requirement inside the
worktree doesn't change the verdict.

| File | What it is |
|---|---|
| `seats.json` | the owner (chair), two model seats, the read-only helper seat |
| `envelopes.json` | round 1: three proposals and three challenges; round 2: rebuttals (O1 withdrawn), a helper note, both models ready |
| `receipt-index.json` | stand-in for the judge: receipt id to verdict, from Mp = exp(-pi zeta / sqrt(1 - zeta^2)) against 5 % |
| `R-OS.toml` | the overshoot requirement's criteria.toml block |
| `R-OS-tampered.toml` | the same block with the limit changed to 8 %, as an agent might edit it in the worktree |

Rebuild byte for byte: `python tools/make_zeta_fixture.py fixtures/zeta_meeting`
(tested by `tests/test_fixture.py`). The model names are placeholders, not the models that
will sit at the real table (still open in the plan).
