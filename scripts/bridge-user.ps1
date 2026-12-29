<#
.SYNOPSIS
  Who may log in to the bridge with a user name and password, and what they may do. Run it on the TIA PC.
.DESCRIPTION
  viewer: looks at projects and PLCs. engineer: also changes TIA projects and simulators.
  commissioner: also real PLCs. Every change here is in the activity log.
.EXAMPLE
  .\scripts\bridge-user.ps1 add anna engineer       # asks for the password twice; again for a new password
.EXAMPLE
  .\scripts\bridge-user.ps1 role anna commissioner
.EXAMPLE
  .\scripts\bridge-user.ps1 list
.EXAMPLE
  .\scripts\bridge-user.ps1 remove anna    # and ends that user's logins
#>
param(
    [Parameter(Mandatory)] [ValidateSet('add', 'role', 'list', 'remove')] [string] $Action,
    [string] $Name,
    [ValidateSet('viewer', 'engineer', 'commissioner')] [string] $Role
)
$ErrorActionPreference = 'Stop'
$settings = Join-Path $env:LOCALAPPDATA 'plc-coding\bridge.json'
if (-not (Test-Path $settings)) { throw "$settings not found: run workbench\build-windows.ps1 first." }
$config = Get-Content $settings -Raw | ConvertFrom-Json
$pythonArgs = @()
if ($config.python -eq 'py') { $pythonArgs = @('-3') }
$words = @($Action)
if ($Name) { $words += $Name }
if ($Role) { $words += @('--role', $Role) }
Push-Location (Join-Path (Split-Path $PSScriptRoot -Parent) 'workbench\python')
try { & $config.python @pythonArgs -m bridge.users @words }
finally { Pop-Location }
