#!/bin/sh
# Starts a vendor CLI for c5t on Pop: worktree on the Pop disk, fixed tool homes, capped run.
#
#   sh c5t-launch-pop.sh WORKTREE [--memory 8G] [--tasks 512] [--bwrap] -- COMMAND ...
#
# Refuses a worktree under /mnt/c or on a Windows disk. Sets COPILOT_HOME to the c5t copy (outside
# every worktree), clears COPILOT_CUSTOM_INSTRUCTIONS_DIRS so no extra instruction folders load,
# puts ~/.local/share/c5t/bin first on PATH, then runs the command through `c5t-pop run` (a
# systemd scope with memory and task caps, or rlimits, and the whole tree killed at the end).
set -eu
here=$(dirname -- "$0")
. "$here/lib-pop.sh"

[ $# -ge 1 ] || die "usage: c5t-launch-pop.sh WORKTREE [c5t-pop run options] -- COMMAND ..."
work=$(realpath -- "$1") || die "no worktree $1"
shift
refuse_shared "$work"
[ -d "$work/.git" ] || [ -f "$work/.git" ] || die "$work is not a git worktree"
[ -x "$C5T_BIN/c5t-hook-shim" ] || die "hook shim missing: run install-hook-pop.sh first"
[ -x "$C5T_DATA/venv/bin/python" ] || die "c5t venv missing: run install-hook-pop.sh first"

export COPILOT_HOME="${C5T_COPILOT_HOME:-$C5T_DATA/copilot-home}"
refuse_shared "$COPILOT_HOME"
unset COPILOT_CUSTOM_INSTRUCTIONS_DIRS
export PATH="$C5T_BIN:$PATH"
export C5T_WORKER=1

runs="${XDG_STATE_HOME:-$HOME/.local/state}/c5t/runs"
mkdir -p "$runs"
stamp=$(date +%Y%m%d-%H%M%S)-$$
exec "$C5T_DATA/venv/bin/python" -m c5t.execution.pop run --worktree "$work" \
    --out "$runs/$stamp.out" --err "$runs/$stamp.err" "$@"
