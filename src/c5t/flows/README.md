# c5t-flows: fixed workflows that chain the machines

The old plan asked for 4 or 5 fixed workflows that combine the machines. Each flow is a list of
steps in `src/c5t/flows/definitions/<name>/flow.toml`. A step is a command (a pack check, the bug
bench, the meeting, the trace writer), a copy of practice data into the run folder, or a
question for the owner. The runner never judges: each step's status is the checking tool's own
word, and the flow stops wherever a status isn't one it was written to go on from.

    c5t-flows list
    c5t-flows show physics-to-decision
    c5t-flows start physics-to-decision --run runs/2026-12-24 --root <repo>
    c5t-flows answer runs/2026-12-24 pick O2 --by the owner --reason "keeps margin"
    c5t-flows resume runs/2026-12-24          # also the next day, after a fix
    c5t-flows status runs/2026-12-24

| Flow | Steps (machine) |
|---|---|
| `physics-to-decision` | units and equations (verification), three damping options simulated (decision), Rerun recording (visuals), receipts carried to the meeting, meeting opened, requirement drafted, proposals posted, **The owner picks**, decision signed with their key and the requirement locked, decision saved as memory items (memory) |
| `code-fix` | bug as a task, a worker's diff (execution; the practice worker hands in the known fix), the bug bench judges with the criteria lock and remembers failed tries (verification) |
| `technical-writing` | numbers, equations and unfinished markers checked against receipts, Anexo A as .tex and as a table |
| `ecvt-reengage` | re-engage trace against the locked rule (the practice kernel comes 0.592 s late, so FAIL), then the Rerun recording with the worst point |

A run folder keeps `state.json`, each step's output and the hash of the flow. Resume refuses a
run whose flow changed or whose saved outputs were edited. Answers need a name (`--by`) and,
where the flow lists them, one of the allowed choices; the flow never answers for the owner.

All four run end to end here on practice data (invented, labelled as such). On the PC they
run through the real judge, with `--path` pointing at the real data and the signing key typed
by the owner. Not built: the fiction-writing flow (the plan keeps it advisory, outside the gate)
and a search step (needs network and their Zotero). No extra installs: only the standard
library. 20 tests, 98 % coverage.
