#!/usr/bin/env bash
# Branch check before merging into the integration branch (Desktop plan 12.10):
# the full gate, plus only the tests the change touches (pytest-testmon). Falls back to the
# full suite (-n auto, all cores, and serial) when the change touches something testmon cannot trace:
# any non-.py file, any conftest, any judge-surface file, or no baseline data.
# Usage, from the branch worktree root: tools/branch_check.sh <base-ref> [baseline .testmondata]
set -u
base=${1:?usage: tools/branch_check.sh <base-ref> [baseline .testmondata]}
data=${2:-}
py=.venv/Scripts/python.exe
[ -x "$py" ] || py=.venv/bin/python
# Fail closed: an error here must never shrink the test run to "nothing changed".
changed=$( { git diff --name-only "$base"...HEAD && git diff --name-only HEAD; } ) ||
  { echo "branch_check: git diff against $base failed" >&2; exit 2; }
changed=$(printf '%s\n' "$changed" | sort -u)

# Judge-surface list comes from the judge itself, so it never drifts from this script.
untraceable=$(printf '%s\n' "$changed" | "$py" -c '
import sys
from c5t import intent
for p in filter(None, map(str.strip, sys.stdin)):
    if not p.endswith(".py") or p.rsplit("/", 1)[-1] == "conftest.py" or intent._is_judge_surface(p):
        print(p)
') || { echo "branch_check: cannot classify the changed files" >&2; exit 2; }
# The classifier above is the branch's own intent.py, so a change to it always gets the full suite.
printf '%s\n' "$changed" | grep -qx 'c5t/intent.py' && untraceable="$untraceable c5t/intent.py"

"$py" -m c5t.cli gate --repo .
gate=$?
echo "gate exit=$gate"

if [ -n "$untraceable" ] || [ -z "$data" ] || [ ! -f "$data" ]; then
  echo "FULL suite: ${untraceable:+untraceable changes: $(echo $untraceable)}${data:+}${data:-no baseline data}"
  "$py" -m pytest -p no:cacheprovider -o addopts="" -q -n auto --dist loadgroup; par=$?
  "$py" -m pytest -p no:cacheprovider -o addopts="" -q; ser=$?
  echo "gate=$gate par=$par serial=$ser"
  [ "$gate" -eq 0 ] && [ "$par" -eq 0 ] && [ "$ser" -eq 0 ]
else
  cp "$data" .testmondata
  echo "AFFECTED tests only (testmon), changed: $(echo $changed)"
  "$py" -m pytest -p no:cacheprovider -o addopts="" -q --testmon; aff=$?
  [ "$aff" -eq 5 ] && aff=0  # 5 = no tests selected: nothing the change touches is tested
  echo "gate=$gate affected=$aff"
  [ "$gate" -eq 0 ] && [ "$aff" -eq 0 ]
fi
