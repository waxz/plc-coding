<#
.SYNOPSIS
  Builds tia.exe (tia-cli) and prepares the HTTP bridge on the Windows PC with TIA Portal.

.DESCRIPTION
  1. Checks: Windows PowerShell 5.1 or PowerShell 7, the .NET SDK, TIA Portal V<TiaVersion> with
     Openness, the "Siemens TIA Openness" group, Python 3.9 or newer.
  2. Builds tia.exe and tia.core.dll (Release), and runs the C# tests (tests\, no TIA Portal needed).
  3. Runs the Python tests (python\test_*.py), with a stand-in for tia.exe: no TIA Portal, no network.
  4. Installs tia.exe to -Destination with install.ps1, so TIA's approval stays across updates.
  4b. Installs asyncua and python-snap7 (tag access over OPC UA and S7), unless -SkipPlcLibraries.
  5. Creates the bridge's folders and, once, its token (readable by you only), in
     %LOCALAPPDATA%\plc-coding, outside the folders the remote side may use.

  It starts nothing and changes no firewall, service or Cloudflare setting. Start the bridge with
  remote\start-bridge.ps1; set up the tunnel as docs\design\deploy.md says, after the site has approved it.

.EXAMPLE
  .\build-windows.ps1
.EXAMPLE
  .\build-windows.ps1 -Destination D:\Tools\tia -Root "D:\tia-remote;D:\Projects" -SkipPythonTests
.EXAMPLE
  .\build-windows.ps1 -SkipTests -RotateToken     # a new bridge token; the old one stops working at the bridge's restart
#>
param(
    [string] $Destination = 'C:\Tools\tia',
    [string] $Root = 'C:\tia-remote;C:\Projects',
    [string] $TiaVersion = '21',
    [string] $Python = '',
    [ValidateRange(0, 65535)] [int] $Port = 0,   # of the bridge; 0: as before, or 8765
    [switch] $SkipTests,
    [switch] $SkipPythonTests,
    [switch] $RotateToken,
    [switch] $SkipPlcLibraries,
    [switch] $Prebuilt     # tia.exe and tia.core.dll are there already (a release made on a TIA PC): no .NET SDK needed
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$failures = New-Object System.Collections.Generic.List[string]

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "   ok    $text" -ForegroundColor Green }
function Warn($text) { Write-Host "   note  $text" -ForegroundColor Yellow }
function Fail($text) { Write-Host "   FAIL  $text" -ForegroundColor Red; $failures.Add($text) }

# ---------------------------------------------------------------- 1. prerequisites
Step 'Prerequisites'

if (-not $Prebuilt) {
    $dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
    if (-not $dotnet) { throw 'The .NET SDK is missing: install it from https://dotnet.microsoft.com/download (SDK, not only the runtime).' }
    $sdks = & dotnet --list-sdks
    if (-not $sdks) { throw 'dotnet is there, but no .NET SDK: install the SDK, not only the runtime.' }
    Ok ".NET SDK $((($sdks | Select-Object -Last 1) -split ' ')[0])"
}

$net48 = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full' -ErrorAction SilentlyContinue
if (-not $net48 -or $net48.Release -lt 528040) { throw '.NET Framework 4.8 is missing (TIA Portal V21 needs it too).' }
Ok '.NET Framework 4.8'

$tiaKey = "HKLM:\SOFTWARE\Siemens\Automation\_InstalledSW\TIAP$TiaVersion\Global"
$tia = Get-ItemProperty $tiaKey -ErrorAction SilentlyContinue
if (-not $tia -or -not $tia.Path) { throw "TIA Portal V$TiaVersion is not installed (no $tiaKey)." }
$api = Join-Path $tia.Path "PublicAPI\V$TiaVersion\net48"
if (-not (Test-Path (Join-Path $api 'Siemens.Engineering.Base.dll'))) {
    throw "TIA Portal V$TiaVersion has no Openness API at $($api). Install the Openness option with TIA Portal."
}
Ok "TIA Portal V$TiaVersion with Openness: $($tia.Path)"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$inGroup = ([Security.Principal.WindowsPrincipal]$identity).IsInRole("$env:COMPUTERNAME\Siemens TIA Openness")
if ($inGroup) { Ok "$($identity.Name) is in 'Siemens TIA Openness'" }
else { Fail "$($identity.Name) is not in the 'Siemens TIA Openness' group: add it (Computer Management > Local Users and Groups), then sign out and in" }

if (-not $Python) {
    foreach ($candidate in 'py', 'python') {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) { $Python = $candidate; break }
    }
}
$pythonArgs = @()
if ($Python -eq 'py') { $pythonArgs = @('-3') }
if (-not $Python) { throw 'Python 3.9 or newer is missing: install it from https://www.python.org (tick "Add to PATH").' }
$version = & $Python @pythonArgs -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$version -lt [version]'3.9') { throw "Python $version is too old: 3.9 or newer is needed." }
Ok "Python $version ($Python)"

# ---------------------------------------------------------------- PLC libraries for the bridge
if (-not $SkipPlcLibraries) {
    Step 'Python libraries for tag access (OPC UA: asyncua, S7: python-snap7)'
    & $Python @pythonArgs -m pip install --user --upgrade --quiet asyncua python-snap7
    if ($LASTEXITCODE -eq 0) { Ok 'asyncua and python-snap7 installed' }
    else { Fail 'pip could not install asyncua and python-snap7: tag access through the bridge will not work' }
}

# ---------------------------------------------------------------- 2. build and C# tests
Step $(if ($Prebuilt) { 'tia.exe: as it came' } else { 'Build tia.exe (Release)' })
Push-Location $here
try {
    if (-not $Prebuilt) {
        & dotnet build OpennessCli.csproj -c Release -p:TiaVersion=$TiaVersion -nologo -v:minimal
        if ($LASTEXITCODE -ne 0) { throw 'dotnet build failed (see above).' }
    }
    $built = Join-Path $here 'bin\Release\net48'
    foreach ($file in 'tia.exe', 'tia.core.dll') {
        if (-not (Test-Path (Join-Path $built $file))) { throw "$file is not in $built" }
    }
    Ok "$built\tia.exe and tia.core.dll"

    if (-not ($SkipTests -or $Prebuilt)) {
        Step 'C# tests (tests\, no TIA Portal started)'
        & dotnet build tests\OpennessCli.Tests.csproj -c Release -p:TiaVersion=$TiaVersion -nologo -v:minimal
        if ($LASTEXITCODE -ne 0) { Fail 'the C# tests do not build' }
        else {
            $runner = Get-ChildItem -Recurse -Filter 'tia-tests.exe' (Join-Path $here 'tests\bin\Release') | Select-Object -First 1
            if (-not $runner) { throw 'tia-tests.exe not found after the build' }
            & $runner.FullName
            if ($LASTEXITCODE -eq 0) { Ok 'C# tests pass' } else { Fail "C# tests: exit code $LASTEXITCODE" }
        }
    }
}
finally { Pop-Location }

# ---------------------------------------------------------------- 3. Python tests
if (-not ($SkipTests -or $SkipPythonTests)) {
    Step 'Python tests (stand-in for tia.exe: no TIA Portal, no network beyond 127.0.0.1)'
    Push-Location (Join-Path $here 'python')
    $agent = $env:CLAUDECODE
    try {
        Remove-Item Env:CLAUDECODE -ErrorAction SilentlyContinue  # the tests check the guard themselves
        # no 2>&1 here: Windows PowerShell 5.1 would stop at the first line unittest writes to stderr
        & $Python @pythonArgs -m unittest discover -s . -p 'test_*.py'
        if ($LASTEXITCODE -eq 0) { Ok 'Python tests pass' } else { Fail "Python tests: exit code $LASTEXITCODE" }
    }
    finally {
        if ($agent) { $env:CLAUDECODE = $agent }
        Pop-Location
    }
}

# ---------------------------------------------------------------- 4. install
Step "Install to $Destination"
& (Join-Path $here 'install.ps1') -Destination $Destination
$exe = Join-Path $Destination 'tia.exe'
& $exe info
if ($LASTEXITCODE -ne 0) { Warn 'tia info did not succeed: see its message (approval, user group, licence)' }

# ---------------------------------------------------------------- 5. bridge folders and token
Step 'Bridge: folders and token'
$roots = $Root -split ';' | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }
foreach ($folder in $roots) {
    New-Item -ItemType Directory -Force $folder | Out-Null
    Ok "folder $folder"
}
# Token and settings live outside the roots: the remote side may write inside them, and bridge.json
# names the program start-bridge.ps1 runs.
$settingsDir = Join-Path $env:LOCALAPPDATA 'plc-coding'
New-Item -ItemType Directory -Force $settingsDir | Out-Null
$tokenFile = Join-Path $settingsDir 'bridge.token'
$settingsFile = Join-Path $settingsDir 'bridge.json'
foreach ($name in 'bridge.token', 'bridge.json') {  # from an earlier version, inside the work folder
    $old = Join-Path $roots[0] $name
    if (Test-Path $old) {
        # the earlier version gave its owner read and write only; moving or removing needs delete too
        if ($name -eq 'bridge.token') { & icacls $old /grant "$($identity.Name):(D)" | Out-Null }
        if ($name -eq 'bridge.token' -and -not (Test-Path $tokenFile)) { Move-Item $old $tokenFile; Warn "moved $old to $tokenFile" }
        else { Remove-Item $old; Warn "removed $old (inside a root, where the remote side could change it)" }
    }
}
if ($RotateToken -and (Test-Path $tokenFile)) {
    & icacls $tokenFile /grant "$($identity.Name):(D)" | Out-Null  # earlier versions granted read and write only
    Remove-Item $tokenFile
    Warn "old token removed: restart the bridge, then give clients the new one (python -m bridge login <url>)"
}
if (Test-Path $tokenFile) {
    Ok "token kept: $tokenFile (a new one: -RotateToken)"
}
else {
    Push-Location (Join-Path $here 'python')
    try { $token = & $Python @pythonArgs -m bridge.server --new-token $tokenFile }
    finally { Pop-Location }
    # only this user (and SYSTEM, administrators) may read it
    & icacls $tokenFile /inheritance:r /grant:r "$($identity.Name):(R,W,D)" "*S-1-5-18:(F)" "*S-1-5-32-544:(F)" | Out-Null
    Ok "token written to $tokenFile (readable by you only)"
    Write-Host "`n   The bridge token, shown once. Keep it in a password manager; the client needs it as PLC_BRIDGE_TOKEN:"
    Write-Host "   $token" -ForegroundColor White
}
if (-not $Port) {
    $Port = 8765
    if (Test-Path $settingsFile) { try { $kept = (Get-Content $settingsFile -Raw | ConvertFrom-Json).port; if ($kept) { $Port = $kept } } catch { Warn "$settingsFile could not be read: port 8765" } }
}
$config = [ordered]@{ exe = $exe; root = $Root; token_file = $tokenFile; port = $Port; python = $Python }
$config | ConvertTo-Json | Set-Content -Encoding UTF8 $settingsFile
Ok "port $Port, settings for start-bridge.ps1: $settingsFile"

# ---------------------------------------------------------------- summary
Step 'Next'
Write-Host @"
   1. At this desktop, once: $exe info
      and answer TIA Portal's Openness question with "Yes to all" (it cannot be answered remotely).
   2. Start the bridge (in this desktop session):
      $(Join-Path $here 'remote\start-bridge.ps1')
   3. Cloudflare Tunnel and Access: https://github.com/waxz/plc-coding/blob/main/docs/design/deploy.md part C, after the site's IT/OT owner has agreed.
"@
if ($failures.Count) {
    Write-Host "`n$($failures.Count) problem(s):" -ForegroundColor Red
    $failures | ForEach-Object { Write-Host "   - $_" -ForegroundColor Red }
    exit 1
}
Write-Host "`nDone." -ForegroundColor Green
