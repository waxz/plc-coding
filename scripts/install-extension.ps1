<#
.SYNOPSIS
  Installs the VS Code extension (vscode\install.ps1). Options: --list, --only NAME, --all.
.EXAMPLE
  .\scripts\install-extension.ps1
#>
& (Join-Path (Split-Path $PSScriptRoot -Parent) 'vscode\install.ps1') @args
exit $LASTEXITCODE
