# Lists PLCSIM Advanced instances, or changes the operating state of one. Simulators only:
# the API of PLCSIM Advanced cannot reach a real PLC.
param([ValidateSet('list', 'start', 'stop', 'restart')][string]$Action = 'list', [string]$Name)
$ErrorActionPreference = 'Stop'
$api = Get-ChildItem "${env:CommonProgramFiles(x86)}\Siemens\PLCSIMADV\API\*\Siemens.Simatic.Simulation.Runtime.Api.x64.dll" |
    Sort-Object { [version]$_.Directory.Name } | Select-Object -Last 1
if (-not $api) { throw 'PLCSIM Advanced is not installed' }
Add-Type -Path $api.FullName
$manager = [Siemens.Simatic.Simulation.Runtime.SimulationRuntimeManager]
function Read-Instance($registered) {
    $plc = $manager::CreateInterface($registered.Name)
    try {
        $ips = @($plc.ControllerIPSuite4 | ForEach-Object { $_.IPAddress.IPString } | Where-Object { $_ -ne '0.0.0.0' })
        [pscustomobject]@{ name = $registered.Name; state = "$($plc.OperatingState)"; addresses = $ips }
    } finally { $plc.Dispose() }
}
if ($Action -ne 'list') {
    $plc = $manager::CreateInterface($Name)
    try {
        if ($Action -in 'stop', 'restart') { $plc.Stop() }
        if ($Action -in 'start', 'restart') {
            $plc.Run()
            # Run() returns before the CPU is in RUN: wait for it, so that the list below says how it is
            $until = (Get-Date).AddSeconds(15)
            while ("$($plc.OperatingState)" -ne 'Run' -and (Get-Date) -lt $until) { Start-Sleep -Milliseconds 200 }
        }
    } finally { $plc.Dispose() }
}
ConvertTo-Json -Depth 4 @($manager::RegisteredInstanceInfo | ForEach-Object { Read-Instance $_ })
