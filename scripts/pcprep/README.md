# c5t-pcprep

Two helpers for the PC session, standard library only, Windows and Pop.

    c5t-pcprep check [--python PACKS_PYTHON] [--json]
    c5t-pcprep walk --staging STAGING_FOLDER --packs-python PACKS_PYTHON        prints the plan
    c5t-pcprep walk --do --staging ... --packs-python ...                       walks it

- `check` changes nothing. It lists each thing PC-CHECKLIST.md needs, whether it's there
  (with its version), and whether the owner already approved it or still has to say yes.
- `walk` goes through PC-CHECKLIST.md in order. Read-only checks run by themselves. A step
  that installs or changes something shows its command and runs only after the owner types
  `yes`. Their own steps (sign-ins, signatures, the key touch, the merge) are shown and the walk
  waits for `done`, `skip` or `stop`. It never signs anything. Progress is kept in
  `~/.c5t/pcprep/walk.json`, so a second run carries on where the first stopped; a failed
  step stops the walk.
- The lists live in `items.toml` and `steps.toml`, so a change to the checklist is a change
  to those two files.

Tested in the cloud with fake programs and a fake input; 11 tests, 98% coverage. The two Windows
setup scripts the walk calls were run for real with PowerShell 7 in the cloud (see ui-rs/README.md).
