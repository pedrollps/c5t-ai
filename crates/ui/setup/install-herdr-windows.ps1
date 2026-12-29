# Installs Herdr 0.9.5 on Windows: the pinned release zip, checked by sha256, unpacked into
# %LOCALAPPDATA%\Programs\Herdr\0.9.5. Without -Yes it only prints what it would do.
# Run it only after the owner says yes. -AddToPath also puts that folder on the user PATH.
[CmdletBinding()]
param([switch]$Yes, [switch]$AddToPath)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Version = "0.9.5"
$Url = if ($env:C5T_HERDR_URL) { $env:C5T_HERDR_URL } else { "https://github.com/herdrdev/herdr/releases/download/v$Version/herdr-windows-x86_64.zip" }
$Sha256 = if ($env:C5T_HERDR_SHA256) { $env:C5T_HERDR_SHA256 } else { "d2c6c9c971c43a0bfdde8c692a9a1a7a45c3e4807cd01ae45662b4734fac1cbf" }
$Dest = Join-Path $env:LOCALAPPDATA "Programs\Herdr\$Version"

Write-Output "Herdr $Version for Windows"
Write-Output "  download: $Url"
Write-Output "  sha256:   $Sha256 (from Herdr's own release manifest, checked again here)"
Write-Output "  unpack:   $Dest (herdr.exe and its ConPTY files; no admin rights)"
Write-Output ("  PATH:     " + $(if ($AddToPath) { "add $Dest to the user PATH" } else { "unchanged" }))
if (-not $Yes) {
    Write-Output "Nothing done. Run again with -Yes to install."
    exit 0
}

$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("herdr-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $zip = Join-Path $tmp "herdr.zip"
    & curl.exe --fail --silent --show-error --location --proto "=https" --output $zip $Url
    if ($LASTEXITCODE -ne 0) { throw "download failed" }
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
    if ($actual -ne $Sha256) { throw "sha256 does not match: expected $Sha256, got $actual. Nothing installed." }
    if (Test-Path -LiteralPath $Dest) { throw "$Dest already exists; remove it first if you want to reinstall." }
    Expand-Archive -LiteralPath $zip -DestinationPath $Dest
    if (-not (Test-Path -LiteralPath (Join-Path $Dest "herdr.exe"))) { throw "the zip has no herdr.exe" }
    Write-Output "Installed $Dest\herdr.exe."
    if ($AddToPath) {
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if (($userPath -split ";") -notcontains $Dest) {
            [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $Dest), "User")
            Write-Output "Added $Dest to the user PATH (new terminals see it)."
        }
    }
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
