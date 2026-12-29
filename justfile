# C5T core developer commands.
# Thin wrappers only: the gate and verify remain authoritative.

set shell := ["bash", "-c"]

bin := if os_family() == "windows" { "./.venv/Scripts" } else { "./.venv/bin" }

# Fast local feedback; pytest-testmon is dev-only (not gate/verify).
fast:
    {{bin}}/python -m pytest -q -x --testmon

# Full suite without coverage, for diagnosis only.
test:
    {{bin}}/python -m pytest -q

# Parallel local feedback; the gate's coverage run uses the same grouping.
test-parallel:
    {{bin}}/python -m pytest -q -n 4 --dist loadgroup

# Acceptance gate. Always runs the complete suite.
gate:
    {{bin}}/c5t gate
