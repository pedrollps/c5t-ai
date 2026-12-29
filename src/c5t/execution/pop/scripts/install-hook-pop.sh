#!/bin/sh
# the owner's command: install the c5t hook and shim into ~/.local/share/c5t on Pop, from local wheels.
#
#   sh install-hook-pop.sh WHEEL_DIR [PACKAGE ...]      (default: c5t-harness c5t-pop)
#
# Makes ~/.local/share/c5t/venv with python3 -m venv, installs only from WHEEL_DIR (--no-index,
# so nothing comes from the internet), links c5t-hook-shim (and c5t-hook when a package ships it)
# into ~/.local/share/c5t/bin, makes them read-only, and locks their sha256. No sudo. Exit 2 on
# any failure. The wheels come from a clone on the Pop disk, never from /mnt/c.
set -eu
here=$(dirname -- "$0")
. "$here/lib-pop.sh"

[ $# -ge 1 ] || die "usage: install-hook-pop.sh WHEEL_DIR [PACKAGE ...]"
wheels=$(realpath -- "$1") || die "no wheel folder $1"
shift
[ $# -ge 1 ] || set -- c5t-harness c5t-pop
refuse_agent
refuse_shared "$wheels"
refuse_shared "$C5T_DATA"
ls "$wheels"/*.whl >/dev/null 2>&1 || die "no .whl files in $wheels"

echo "Installs into $C5T_DATA from $wheels: $*"
challenge
venv="$C5T_DATA/venv"
python3 -m venv "$venv" || die "python3 -m venv failed"
"$venv/bin/pip" install --quiet --no-index --find-links "$wheels" "$@" || die "pip install failed"
mkdir -p "$C5T_BIN"
for name in c5t-hook-shim c5t-hook; do
    [ -x "$venv/bin/$name" ] || continue
    [ ! -e "$C5T_BIN/$name" ] || chmod u+w "$C5T_BIN/$name"
    cp -- "$venv/bin/$name" "$C5T_BIN/$name" || die "copy of $name failed"
    chmod 0555 "$C5T_BIN/$name"
    lock_file "$C5T_BIN/$name" "$name"
done
[ -x "$C5T_BIN/c5t-hook-shim" ] || die "c5t-hook-shim was not in the wheels"
for whl in "$wheels"/*.whl; do lock_file "$whl" "wheel-$(basename -- "$whl")"; done
echo "Installed. Locks in $C5T_LOCKS:"
ls -- "$C5T_LOCKS"
