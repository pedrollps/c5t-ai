# c5t-pop: c5t on Pop!_OS

What c5t needs on Pop that Windows does another way. Standard library only. Written and tested
in the cloud on Linux; nothing here is installed on the PC.

| Windows | Pop (this piece) |
|---|---|
| Job Object: memory, process count, CPU time, kill the whole tree on close | `limits.py` + `runner.py`: a systemd user scope (`MemoryMax`, `MemorySwapMax=0`, `TasksMax`) when the user's systemd answers, else rlimits; CPU seconds, file size, open files and no core dumps by rlimit either way; the process group and the scope are killed when the run ends |
| `%LOCALAPPDATA%\c5t\bin` for the hook and shim | `~/.local/share/c5t/bin` (XDG), locks in `~/.local/share/c5t/locks`, config in `~/.config/c5t`, run state in `~/.local/state/c5t` (`places.py`) |
| (no shared disk) | `mounts.py` refuses `/mnt/c` and any ntfs, fuseblk, vfat, exfat or network disk for the worktree, the hook and the locks, because Windows can change files there under the judge |
| (no equivalent) | optional bubblewrap sandbox (`sandbox.py`): the whole system read-only, only the worktree, the tool's own home and a fresh `/tmp` writable |
| launcher `.ps1` | `scripts/c5t-launch-pop.sh` |
| hook install `.ps1` | `scripts/install-hook-pop.sh` (the owner runs it; installs from local wheels only) |
| signing `.ps1` scripts | helpers in `scripts/lib-pop.sh`; the scripts themselves are ported on the PC (see `PORT-PLAN.md`) |

## Commands

```
c5t-pop where [--worktree PATH]       the fixed folders, and any that sit on a Windows disk
c5t-pop check-path PATH               exit 2 when PATH is on /mnt/c or a Windows disk
c5t-pop run --worktree PATH [--memory 8G] [--tasks 512] [--cpu-seconds N] [--file-size 1G]
            [--timeout S] [--no-systemd] [--bwrap] [--writable DIR] -- COMMAND ...
```

`run` prints a JSON record: exit code, timed out or not, which way capped it (`systemd-scope`
or `rlimit`), whether bubblewrap was used, and `not_capped`, the caps it was asked for but could
not set (tree memory and task count need the systemd way; the record says so instead of
pretending).

## Scripts (the owner runs these on Pop, not an agent)

- `install-hook-pop.sh WHEEL_DIR [PACKAGE ...]`: makes `~/.local/share/c5t/venv`, installs only
  from the local wheel folder (`--no-index`), copies `c5t-hook-shim` (and `c5t-hook` when a
  package has it) into `~/.local/share/c5t/bin` read-only, and locks the sha256 of each program
  and wheel. Refuses inside an agent run (C5T_WORKER, CLAUDECODE and the other markers), without
  a terminal, or when a folder is on a Windows disk; then asks them to type a word back.
- `c5t-launch-pop.sh WORKTREE [run options] -- COMMAND ...`: refuses a worktree on a Windows
  disk or one that is not a git worktree, sets `COPILOT_HOME` to the c5t copy outside every
  worktree, clears `COPILOT_CUSTOM_INSTRUCTIONS_DIRS`, puts the c5t bin first on PATH, sets
  `C5T_WORKER=1`, and runs the command through `c5t-pop run`.
- `lib-pop.sh`: `refuse_shared`, `refuse_agent`, `challenge`, `lock_file`, for the ported
  signing scripts.

## Checks run here

- 24 tests pass (93% coverage). They cover: mountinfo parsing and the Windows-disk refusal;
  the XDG folders; CPU, file-size and memory caps that really stop a child; a leftover child
  killed after the run; the timeout; bubblewrap keeping writes inside the worktree and the home
  read-only (bubblewrap 0.9.0, cloud only); the scripts' refusals; and a full hook install driven
  through a pseudo-terminal with a small test wheel.
- The real install (c5t-core, c5t-harness, c5t-pop and jsonschema wheels) and a launcher run
  were also tried once in a throwaway home: the shim landed read-only in the c5t bin with its
  locks, and the launched command saw the c5t `COPILOT_HOME`, the shim first on PATH and
  `C5T_WORKER=1`. The install refused to run at first because this cloud session is itself an
  agent run (CLAUDECODE is set), which is the point of that check.
- ruff, lizard (complexity 10, 50 lines) and vulture: clean.

## Not checked here

- The systemd scope way: this cloud machine has no user systemd manager, so only the argv was
  tested. On Pop, `c5t-pop run` uses it by itself when `systemctl --user` answers.
- Bubblewrap as a normal user on Pop: Ubuntu-based systems can block unprivileged user
  namespaces through AppArmor. `c5t-pop run --bwrap` tries once and stops with a clear error if
  it is blocked; nothing falls back silently.
- The agent markers other than C5T_WORKER and CLAUDECODE are what the other CLIs are expected
  to set; check each on the installed versions.
