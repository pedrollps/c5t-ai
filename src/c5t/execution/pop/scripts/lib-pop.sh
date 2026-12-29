#!/bin/sh
# Shared helpers for the c5t Pop scripts: fixed folders, Windows-disk refusal, agent refusal, locks.
# Sourced, never run. Every failure exits 2, like the hook.

C5T_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/c5t"
case "${XDG_DATA_HOME:-}" in /*|"") ;; *) C5T_DATA="$HOME/.local/share/c5t" ;; esac
C5T_BIN="$C5T_DATA/bin"
C5T_LOCKS="$C5T_DATA/locks"

die() { echo "c5t: $*" >&2; exit 2; }

# Refuse a path on /mnt/c or on a disk Windows can also write (ntfs, fuseblk, vfat, exfat, shares).
refuse_shared() {
    _p=$(realpath -m -- "$1") || die "cannot resolve $1"
    case "$_p" in /mnt/c|/mnt/c/*) die "$1 is under /mnt/c (Windows C:, shared with Pop)" ;; esac
    _d="$_p"
    while [ ! -e "$_d" ]; do _d=$(dirname -- "$_d"); done
    _t=$(stat -f -c %T -- "$_d" 2>/dev/null) || die "cannot read the filesystem of $1"
    case "$_t" in
        ntfs*|fuseblk|msdos|vfat|exfat|fuse|9p|cifs|smb2|smb3|smbfs)
            die "$1 is on $_t, a disk Windows can also write" ;;
    esac
}

# Signing and installing are the owner's steps: refuse inside an agent run or without a terminal.
# C5T_WORKER is set by c5t itself; the others are what the vendor CLIs are known or expected to
# set (check each on the installed versions before relying on it).
refuse_agent() {
    for _v in C5T_WORKER CLAUDECODE CODEX_SANDBOX COPILOT_AGENT_SESSION_ID GEMINI_CLI PI_CODING_AGENT; do
        eval "_x=\${$_v:-}"
        [ -z "$_x" ] || die "refused: $_v is set, so this looks like an agent run"
    done
    [ -t 0 ] && [ -t 1 ] || die "refused: run this yourself in a terminal"
}

# Ask the owner to type a word back, as the second layer after the agent check.
challenge() {
    _w="c5t-$(od -An -N2 -tu2 /dev/urandom | tr -d ' ')"
    printf 'Type %s to go on: ' "$_w"
    read -r _a || die "no answer"
    [ "$_a" = "$_w" ] || die "answer did not match, nothing changed"
}

# Write the sha256 of a file into the locks folder: locks/<name>.sha256 (read-only after).
lock_file() {
    mkdir -p "$C5T_LOCKS" || die "cannot make $C5T_LOCKS"
    _out="$C5T_LOCKS/$2.sha256"
    [ ! -e "$_out" ] || chmod u+w "$_out"
    sha256sum -- "$1" > "$_out" || die "cannot hash $1"
    chmod 0444 "$_out"
}
