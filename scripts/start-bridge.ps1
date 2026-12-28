<#
.SYNOPSIS
  Starts the HTTP bridge on the TIA PC (workbench\remote\start-bridge.ps1).
.DESCRIPTION
  Without options: -Downloads -RemoteApproval totp -Confirm all. Downloads are on, every write and
  download to a PLC or PLCSIM waits for a person, and that person may also allow from the editor with
  the code from an authenticator app. With options, only those are passed on.
.EXAMPLE
  .\scripts\start-bridge.ps1
.EXAMPLE
  .\scripts\start-bridge.ps1 -Confirm all      # no downloads, confirmations on this screen only
#>
$ErrorActionPreference = 'Stop'
$bridge = Join-Path (Split-Path $PSScriptRoot -Parent) 'workbench\remote\start-bridge.ps1'
if ($args.Count) { & $bridge @args }
else { & $bridge -Downloads -RemoteApproval totp -Confirm all }
