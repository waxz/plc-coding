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
.EXAMPLE
  .\remote\start-bridge.ps1 -Downloads     # also downloads: PLCSIM directly, a real PLC after you confirm here
.EXAMPLE
  .\remote\start-bridge.ps1 -Downloads -RemoteApproval totp
  # a real PLC may also be allowed from the editor, with the code from an authenticator app on your phone
#>
param(
    [string] $Settings = (Join-Path $env:LOCALAPPDATA 'plc-coding\bridge.json'),
    [int] $Idle = 600,
    [switch] $Downloads,
    [ValidateSet('off', 'totp', 'open')] [string] $RemoteApproval = 'off',
    [ValidateSet('all', 'real')] [string] $Confirm = 'all',
    # 'auto': no OPC UA write is confirmed, at a real PLC either. With 'ask' each user can switch that in the editor, confirmed once
    [ValidateSet('ask', 'auto')] [string] $OpcUaWrites = 'ask',
    # the same for S7 writes (PUT)
    [ValidateSet('ask', 'auto')] [string] $S7Writes = 'ask',
    # what the bridge's own token may do: it names no person. 'viewer' makes everybody who changes something log in
    [ValidateSet('viewer', 'engineer', 'commissioner')] [string] $TokenRole = 'commissioner'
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
    Write-Host "Ctrl+C stops it. Writes to a real PLC wait for you to confirm in a window on this screen."
    $extra = @('--opcua-writes', $OpcUaWrites, '--s7-writes', $S7Writes, '--remote-approval', $RemoteApproval, '--confirm', $Confirm, '--token-role', $TokenRole)
    if ($Confirm -eq 'real') { Write-Host "PLCSIM goes ahead without confirmation (-Confirm real); real PLCs are still confirmed." -ForegroundColor Yellow }
    if ($OpcUaWrites -eq 'auto') { Write-Host "WARNING: OPC UA writes are NOT confirmed by anybody, at real PLCs either (-OpcUaWrites auto)." -ForegroundColor Red }
    if ($S7Writes -eq 'auto') { Write-Host "WARNING: S7 writes are NOT confirmed by anybody, at real PLCs either (-S7Writes auto)." -ForegroundColor Red }
    if ($RemoteApproval -eq 'totp') {
        $totp = Join-Path $env:LOCALAPPDATA 'plc-coding\approval.totp'
        if (-not (Test-Path $totp)) {
            Write-Host "First start with -RemoteApproval totp: a new authenticator secret, kept on this PC only." -ForegroundColor Yellow
            & $config.python @pythonArgs -m bridge.totp new $totp
            & icacls $totp /inheritance:r /grant:r "$($env:USERNAME):(R,W,D)" "*S-1-5-18:(F)" "*S-1-5-32-544:(F)" | Out-Null
            Read-Host "Add the key to the authenticator app on your phone, then press Enter"
        }
        $extra += @('--totp-file', $totp)
        Write-Host "Confirmations for a real PLC: here, or in the editor with the code from your phone." -ForegroundColor Yellow
    }
    elseif ($RemoteApproval -eq 'open') {
        Write-Host "WARNING: the editor may allow changes to a real PLC WITHOUT a code: anyone with the bridge's tokens," -ForegroundColor Red
        Write-Host "         an AI agent on the editor's machine included. Prefer -RemoteApproval totp." -ForegroundColor Red
    }
    if ($Downloads) {
        $extra += '--downloads'
        Write-Host "Downloads ON: $(if ($Confirm -eq 'real') { 'PLCSIM directly; ' } else { 'each one waits for a person, PLCSIM too; ' })a real PLC only after you type its address in the window that appears here." -ForegroundColor Yellow
    }
    & $config.python @pythonArgs -m bridge.server --exe $config.exe --root $config.root `
        --token-file $config.token_file --port $config.port --idle $Idle @extra
}
finally { Pop-Location }
