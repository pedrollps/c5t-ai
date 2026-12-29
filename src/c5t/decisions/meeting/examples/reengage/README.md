# Example: finding the eCVT re-engage point through the plan stage

The owner's example (2026-12-25): find the re-engage point step by step, first in a simulation that
is shown to match reality, then in the real car, with everything checked and nothing taken on a
model's word. `walkthrough.py` runs it on practice data (the packs' fixtures, labelled
SYNTHETIC or invented):

| Step | What happens |
|---|---|
| Meeting | memory is asked first; each check is asked as a question; ideas kept as notes |
| Requirements | four drafts, each with its reason, then locked by the owner: the motor model matches the measured log (`data.residual`), the simulation matches a closed form (`model.reference`), runs repeat bit for bit (`ecvt.seeds`), re-engage within 0.5 s of DRIVE (their judgment plus the rule's source) |
| Plan | built from the four locked requirements, approved by the owner |
| Execution | the `ecvt-reengage` workflow runs; the judge checks each requirement |
| Result | three PASS, re-engage FAIL (the practice kernel is 0.592 s late), so not met: the owner steps back to the meeting to rework the algorithm, with every requirement still locked |

On the real car the same requirement is judged again: point `R-REENGAGE`'s `input` at the
car's trace, make the plan again and let the judge run. When memory has nothing, the next ask
is search (`c5t-search find`), which goes to the internet; it is left out here because the
cloud run has no network for it.

    python walkthrough.py OUT_FOLDER
