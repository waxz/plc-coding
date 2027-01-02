<#
.SYNOPSIS
  Sets up the bridge on the TIA PC: from the repository, or from the unpacked release (plc-proof-bridge-<version>-windows.zip).
.DESCRIPTION
  Runs workbench\build-windows.ps1 without its tests: checks TIA Portal and Python, compiles tia.exe unless it is in
  the release already, installs it, and makes the bridge's folders and its token. install.exe does this from a window.
  An option that is not given stays that script's default; the port stays as it was.
  Unpack the release to a folder that stays: the bridge runs from there. It starts nothing.
  In the repository tia.exe is always compiled. -Tests runs the C# and Python tests too.
.EXAMPLE
  .\scripts\install-bridge.ps1      # in the repository
.EXAMPLE
  .\install-bridge.cmd
.EXAMPLE
  .\install-bridge.cmd -Destination D:\Tools\tia -Root "D:\tia-remote;D:\Projects"
#>
param(
    [string] $Destination, [string] $Root, [string] $TiaVersion, [string] $Python, [ValidateRange(0, 65535)] [int] $Port,
    [switch] $RotateToken, [switch] $SkipPlcLibraries, [switch] $Tests
)
$ErrorActionPreference = 'Stop'
$workbench = Join-Path $PSScriptRoot 'workbench'
$released = Test-Path $workbench   # a release has this file beside workbench, the repository in scripts
if ($released) {
    if ($Tests) { throw 'The release has no tests: -Tests is for the repository.' }
    Get-ChildItem $PSScriptRoot -Recurse -File | Unblock-File   # Windows marks what came from the internet
    $start = Join-Path $PSScriptRoot 'start-bridge.cmd'
}
else {
    $workbench = Join-Path (Split-Path $PSScriptRoot -Parent) 'workbench'
    $start = Join-Path $PSScriptRoot 'start-bridge.ps1'
}
$build = Join-Path $workbench 'build-windows.ps1'
if (-not (Test-Path $build)) { throw "$build is missing: unpack the whole zip into a folder first." }
$prebuilt = $released -and (Test-Path (Join-Path $workbench 'bin\Release\net48\tia.core.dll'))
[void]$PSBoundParameters.Remove('Tests')
& $build -SkipTests:(-not $Tests) -Prebuilt:$prebuilt @PSBoundParameters
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host "Start the bridge with: $start" -ForegroundColor Cyan
