<#
.SYNOPSIS
  Installs the PLC Proof extension on Windows. Options are install.py's: --list, --only NAME, --all.
  With several editors found and no option, it asks which.
.EXAMPLE
  .\vscode\install.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File vscode\install.ps1 --list
#>
$ErrorActionPreference = 'Continue'   # a missing or stub Python writes to stderr: try the next one

# py (the Python launcher) first: a bare "python" may be the Microsoft Store stub
foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
    $command = $candidate[0]
    $first = @($candidate | Select-Object -Skip 1)
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) { continue }
    & $command @first -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>$null
    if ($LASTEXITCODE -ne 0) { continue }
    & $command @first (Join-Path $PSScriptRoot 'install.py') @args
    exit $LASTEXITCODE
}
Write-Host 'Python 3.9 or newer is needed:  winget install Python.Python.3.12' -ForegroundColor Red
exit 1
