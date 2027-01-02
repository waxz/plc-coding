<#
.SYNOPSIS
  Updates this checkout on the TIA PC: git pull, install the bridge (install-bridge.ps1), start it.
.DESCRIPTION
  Stops at the first step that fails, except the extension: the bridge does not need it. Stop a running bridge (Ctrl+C) first.
  The bridge starts with scripts\start-bridge.ps1's defaults.
.EXAMPLE
  .\scripts\update.ps1
.EXAMPLE
  .\scripts\update.ps1 -Extension      # also reinstall the VS Code extension
.EXAMPLE
  .\scripts\update.ps1 -NoBridge       # pull and install only
#>
param(
    [switch] $Extension,
    [switch] $NoBridge,
    [switch] $Tests        # run the C# and Python tests while building (skipped otherwise)
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$shell = (Get-Process -Id $PID).Path   # this PowerShell: each step runs in its own, with its own exit code

function Run($title, $script, $options) {
    Write-Host "`n== $title" -ForegroundColor Cyan
    & $shell -NoProfile -ExecutionPolicy Bypass -File $script @options
    if ($LASTEXITCODE -ne 0) { Write-Host "$title failed: stopped here." -ForegroundColor Red; exit 1 }
}

Write-Host "`n== git pull" -ForegroundColor Cyan
& git -C $root pull --ff-only
if ($LASTEXITCODE -ne 0) { Write-Host "git pull failed: stopped here." -ForegroundColor Red; exit 1 }

$build = @()
if ($Tests) { $build += '-Tests' }
Run 'install the bridge' (Join-Path $PSScriptRoot 'install-bridge.ps1') $build

if ($Extension) {
    Write-Host "`n== install the VS Code extension" -ForegroundColor Cyan
    # py first: a bare "python" may be the Microsoft Store's stub
    $python = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
    $installed = $false
    try { & $python (Join-Path $PSScriptRoot 'install-extension.py'); $installed = $LASTEXITCODE -eq 0 } catch { Write-Host $_ }
    if (-not $installed) { Write-Host 'The extension was not installed. The bridge does not need it and starts anyway.' -ForegroundColor Red }
}

if (-not $NoBridge) {
    Write-Host "`n== start the bridge" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'start-bridge.ps1')
}
