# Links the c5t screens into Herdr on Windows: checks the prebuilt c5t-ui.exe against SHA256SUMS,
# copies it to herdr-plugin\bin, links the plugin, and copies ui.toml to its config folder.
# Without -Yes it only prints what it would do. Run it only after the owner says yes.
[CmdletBinding()]
param([switch]$Yes, [string]$UiToml = "", [string]$Herdr = "herdr")
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $PSScriptRoot
$Bin = Join-Path $Here "dist\c5t-ui-windows-x86_64.exe"
$Plugin = Join-Path $Here "herdr-plugin"

Write-Output "c5t screens for Herdr (Windows)"
Write-Output "  binary:  $Bin -> $Plugin\bin\c5t-ui.exe (checked against dist\SHA256SUMS)"
Write-Output "  plugin:  $Herdr plugin link $Plugin"
Write-Output ("  config:  " + $(if ($UiToml) { "copy $UiToml to the plugin's config folder" } else { "no ui.toml given; copy one later" }))
if (-not $Yes) {
    Write-Output "Nothing done. Run again with -Yes to set it up."
    exit 0
}

$line = Get-Content -LiteralPath (Join-Path $Here "dist\SHA256SUMS") | Where-Object { $_ -match " c5t-ui-windows-x86_64\.exe$" }
if (-not $line) { throw "dist\SHA256SUMS has no line for the Windows binary; nothing done." }
$want = ($line -split " ")[0]
$got = (Get-FileHash -Algorithm SHA256 -LiteralPath $Bin).Hash.ToLowerInvariant()
if ($want -ne $got) { throw "c5t-ui.exe does not match dist\SHA256SUMS; nothing done." }
New-Item -ItemType Directory -Force -Path (Join-Path $Plugin "bin") | Out-Null
Copy-Item -LiteralPath $Bin -Destination (Join-Path $Plugin "bin\c5t-ui.exe") -Force
$linked = & $Herdr plugin link $Plugin 2>&1
if ($LASTEXITCODE -ne 0) { throw "herdr plugin link failed: $linked" }
if ($UiToml) {
    $configDir = (& $Herdr plugin config-dir c5t.ui | Select-Object -Last 1).Trim()
    New-Item -ItemType Directory -Force -Path $configDir | Out-Null
    Copy-Item -LiteralPath $UiToml -Destination (Join-Path $configDir "ui.toml") -Force
    Write-Output "Copied $UiToml to $configDir\ui.toml."
}
Write-Output 'Done. In Herdr, run the action "c5t: open the c5t layout" (or bind it: herdr-plugin\keys.example.toml).'
