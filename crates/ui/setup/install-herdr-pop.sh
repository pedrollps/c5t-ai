#!/bin/sh
# Installs Herdr 0.9.5 on Pop!_OS: one pinned binary, checked by sha256, into ~/.local/bin.
# Without --yes it only prints what it would do. Run it only after the owner says yes.
set -eu

VERSION=0.9.5
URL=${C5T_HERDR_URL:-https://github.com/herdrdev/herdr/releases/download/v$VERSION/herdr-linux-x86_64}
SHA256=${C5T_HERDR_SHA256:-14d9e8bc8b4a9e0118d77c32266f76d461f09b40342eb23752960bd89f59929d}
DEST_DIR=${HERDR_INSTALL_DIR:-$HOME/.local/bin}
YES=0
[ "${1:-}" = "--yes" ] && YES=1

echo "Herdr $VERSION for Pop!_OS"
echo "  download: $URL"
echo "  sha256:   $SHA256 (from Herdr's own release manifest, checked again here)"
echo "  install:  $DEST_DIR/herdr (no sudo, no system files, no PATH change)"
if [ "$YES" -ne 1 ]; then
  echo "Nothing done. Run again with --yes to install."
  exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --proto '=https,file' -o "$tmp/herdr" "$URL"
actual=$(sha256sum "$tmp/herdr" | cut -d' ' -f1)
if [ "$actual" != "$SHA256" ]; then
  echo "sha256 does not match: expected $SHA256, got $actual. Nothing installed." >&2
  exit 1
fi
mkdir -p "$DEST_DIR"
install -m 755 "$tmp/herdr" "$DEST_DIR/herdr"
echo "Installed $DEST_DIR/herdr."
case ":$PATH:" in
  *":$DEST_DIR:"*) ;;
  *) echo "Note: $DEST_DIR is not on PATH; run it as $DEST_DIR/herdr." ;;
esac
