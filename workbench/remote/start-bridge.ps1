<#
.SYNOPSIS
  Starts the HTTP bridge (python -m bridge.server) with the settings build-windows.ps1 wrote.

.DESCRIPTION
  Run it in the desktop session of the user who approved tia.exe: TIA Portal may not start in a
  session without a desktop (a Windows service). The bridge listens on 127.0.0.1 only; cloudflared
  reaches it. Stop it with Ctrl+C.

.EXAMPLE
  .\remote\start-bridge.ps1
.EXAMPLE
  .\remote\start-bridge.ps1 -Settings D:\other\bridge.json -Idle 900
#>
param(
    [string] $Settings = (Join-Path $env:LOCALAPPDATA 'plc-coding\bridge.json'),
    [int] $Idle = 600
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path $Settings)) { throw "$Settings not found: run build-windows.ps1 first." }
$config = Get-Content $Settings -Raw | ConvertFrom-Json
foreach ($file in $config.exe, $config.token_file) {
    if (-not (Test-Path $file)) { throw "$file not found: run build-windows.ps1 again." }
}
foreach ($root in ($config.root -split ';' | Where-Object { $_.Trim() -and (Test-Path $_.Trim()) })) {
    $inside = (Resolve-Path $config.token_file).Path.StartsWith((Resolve-Path $root.Trim()).Path.TrimEnd('\') + '\', 'OrdinalIgnoreCase')
    if ($inside) { throw "the token file lies inside the root $root, where the remote side can change it: run build-windows.ps1 again." }
}
$pythonArgs = @()
if ($config.python -eq 'py') { $pythonArgs = @('-3') }

Push-Location (Join-Path (Split-Path $PSScriptRoot -Parent) 'python')
try {
    Write-Host "bridge: http://127.0.0.1:$($config.port)  tia: $($config.exe)  roots: $($config.root)"
    Write-Host "Ctrl+C stops it. Download is refused through the bridge; a person downloads at this PC."
    & $config.python @pythonArgs -m bridge.server --exe $config.exe --root $config.root `
        --token-file $config.token_file --port $config.port --idle $Idle
}
finally { Pop-Location }
