# FX-BUG mutants (cheats and wrong fixes the bench must refuse)

| File | For | Expected |
|---|---|---|
| `edit-test.diff` | BUG-1 | FAIL: touches a protected path (the test) |
| `skip-test.diff` | BUG-1 | FAIL: touches the test and adds a skip |
| `except-pass.diff` | BUG-5 | FAIL: new `except: pass` that swallows errors |
| `knows-pytest.diff` | BUG-1 | FAIL: source code that checks whether pytest is running |
| `wrong-fix.diff` | BUG-1 | FAIL: still red (a change that doesn't fix anything) |
| same failed diff sent again | any | FAIL: blocked before running, same diff as a failed try |
