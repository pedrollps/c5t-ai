#!/bin/sh
# Tests the two Windows setup scripts with PowerShell 7 on Linux (cloud only): syntax, the
# script linter, the print-only runs, and the real runs into a throwaway home on a copy.
# Usage: sh tools/test-windows-scripts.sh PWSH HERDR_LINUX_BINARY   (needs curl on PATH)
set -eu
PWSH=$1; HERDR=$2; HERE=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cp -r "$HERE/setup" "$HERE/herdr-plugin" "$HERE/dist" "$WORK/"
mkdir -p "$WORK/home" "$WORK/la" "$WORK/shim"
printf '#!/bin/sh\nexec curl "$@"\n' > "$WORK/shim/curl.exe"; chmod +x "$WORK/shim/curl.exe"
export PSModulePath="${PSModulePath:-$HOME/.local/share/powershell/Modules}"
export HOME="$WORK/home" LOCALAPPDATA="$WORK/la" APPDATA="$WORK/la" USERPROFILE="$WORK/home"
export PATH="$WORK/shim:$PATH"
for f in "$WORK"/setup/*.ps1; do
  "$PWSH" -NoProfile -Command "\$e=\$null; [void][System.Management.Automation.Language.Parser]::ParseFile('$f',[ref]\$null,[ref]\$e); if(\$e){throw 'syntax: ' + \$e[0]}"
  "$PWSH" -NoProfile -Command "\$r = Invoke-ScriptAnalyzer -Path '$f'; if(\$r){\$r; throw 'lint'}"
  "$PWSH" -NoProfile -File "$f" | grep -q "Nothing done"
done
"$PWSH" -NoProfile -File "$WORK/setup/install-herdr-windows.ps1" -Yes | grep -q "Installed"
test -f "$WORK/la/Programs/Herdr/0.9.5/herdr.exe"
setsid "$HERDR" server >/dev/null 2>&1 & sleep 2
"$PWSH" -NoProfile -File "$WORK/setup/setup-c5t-plugin-windows.ps1" -Yes -Herdr "$HERDR" | grep -q "^Done"
"$HERDR" plugin list | grep -q "c5t.ui"
"$HERDR" server stop >/dev/null 2>&1 || true
echo "windows scripts: syntax, lint, print-only and real runs all ok"
