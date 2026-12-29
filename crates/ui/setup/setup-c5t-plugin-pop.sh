#!/bin/sh
# Links the c5t screens into Herdr on Pop!_OS: checks the prebuilt c5t-ui against SHA256SUMS,
# copies it to herdr-plugin/bin, links the plugin, and copies ui.toml to its config folder.
# Usage: setup-c5t-plugin-pop.sh [--yes] [path/to/ui.toml]. Without --yes it only prints.
set -eu

HERE=$(cd "$(dirname "$0")/.." && pwd)
HERDR=${HERDR_BIN:-herdr}
YES=0
if [ "${1:-}" = "--yes" ]; then YES=1; shift; fi
UI_TOML=${1:-}
BIN="$HERE/dist/c5t-ui-linux-x86_64"
PLUGIN="$HERE/herdr-plugin"

echo "c5t screens for Herdr (Pop!_OS)"
echo "  binary:  $BIN -> $PLUGIN/bin/c5t-ui (checked against dist/SHA256SUMS)"
echo "  plugin:  $HERDR plugin link $PLUGIN"
echo "  config:  ${UI_TOML:-(no ui.toml given; copy one later to \`$HERDR plugin config-dir c5t.ui\`)}"
if [ "$YES" -ne 1 ]; then
  echo "Nothing done. Run again with --yes to set it up."
  exit 0
fi

want=$(grep " c5t-ui-linux-x86_64\$" "$HERE/dist/SHA256SUMS" | cut -d' ' -f1)
got=$(sha256sum "$BIN" | cut -d' ' -f1)
if [ -z "$want" ] || [ "$want" != "$got" ]; then
  echo "c5t-ui does not match dist/SHA256SUMS; nothing done." >&2
  exit 1
fi
mkdir -p "$PLUGIN/bin"
install -m 755 "$BIN" "$PLUGIN/bin/c5t-ui"
"$HERDR" plugin link "$PLUGIN"
if [ -n "$UI_TOML" ]; then
  config_dir=$("$HERDR" plugin config-dir c5t.ui | tail -n 1)
  mkdir -p "$config_dir"
  cp "$UI_TOML" "$config_dir/ui.toml"
  echo "Copied $UI_TOML to $config_dir/ui.toml."
fi
echo "Done. In Herdr, run the action \"c5t: open the c5t layout\" (or bind it: herdr-plugin/keys.example.toml)."
