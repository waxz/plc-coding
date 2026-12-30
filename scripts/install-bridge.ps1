<#
.SYNOPSIS
  Sets up the bridge on the TIA PC, from the unpacked release (plc-proof-bridge-<version>-windows.zip).
.DESCRIPTION
  Runs workbench\build-windows.ps1 without its tests: checks TIA Portal and Python, compiles tia.exe unless it is in
  the release already, installs it, and makes the bridge's folders and its token. install.exe does this from a window.
  An option that is not given stays that script's default; the port stays as it was.
  Unpack the release to a folder that stays: the bridge runs from there.
.EXAMPLE
  .\install-bridge.cmd
.EXAMPLE
  .\install-bridge.cmd -Destination D:\Tools\tia -Root "D:\tia-remote;D:\Projects"
#>
param(
    [string] $Destination, [string] $Root, [string] $TiaVersion, [string] $Python, [ValidateRange(0, 65535)] [int] $Port,
    [switch] $RotateToken, [switch] $SkipPlcLibraries
)
$ErrorActionPreference = 'Stop'
$workbench = Join-Path $PSScriptRoot 'workbench'
if (-not (Test-Path $workbench)) { throw 'This script belongs to an unpacked release. In the repository, run workbench\build-windows.ps1.' }
Get-ChildItem $PSScriptRoot -Recurse -File | Unblock-File   # Windows marks what came from the internet
$prebuilt = Test-Path (Join-Path $workbench 'bin\Release\net48\tia.core.dll')
& (Join-Path $workbench 'build-windows.ps1') -SkipTests -Prebuilt:$prebuilt @PSBoundParameters
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host "Start the bridge with: $(Join-Path $PSScriptRoot 'start-bridge.cmd')" -ForegroundColor Cyan
