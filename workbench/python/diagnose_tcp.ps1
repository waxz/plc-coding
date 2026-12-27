# Facts for a TCP connection between a PLC and a server on this PC, as JSON. Reads only.
#   diagnose_tcp.ps1 -Plc 192.168.10.20 -Server 192.168.10.2 -Port 2000
param([string]$Plc, [string]$Server = "", [int]$Port = 0)
$ErrorActionPreference = "SilentlyContinue"

function Route($address) {
    if (-not $address) { return $null }
    $r = Find-NetRoute -RemoteIPAddress $address | Select-Object -First 2
    $ip = $r | Where-Object { $_.IPAddress } | Select-Object -First 1
    $route = $r | Where-Object { $_.DestinationPrefix } | Select-Object -First 1
    [pscustomobject]@{ address = $address; interface = $route.InterfaceAlias; source = $ip.IPAddress;
                       prefix = $route.DestinationPrefix; metric = $route.RouteMetric }
}

$adapters = Get-NetAdapter | Where-Object Status -eq "Up" | ForEach-Object {
    $alias = $_.Name
    $profile = Get-NetConnectionProfile -InterfaceAlias $alias
    [pscustomobject]@{
        name = $alias; description = $_.InterfaceDescription; mac = $_.MacAddress
        addresses = @(Get-NetIPAddress -InterfaceAlias $alias -AddressFamily IPv4 | ForEach-Object { "$($_.IPAddress)/$($_.PrefixLength)" })
        category = if ($profile) { [string]$profile.NetworkCategory } else { "none (counts as Public)" }
    }
}

$listeners = @()
if ($Port) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $Port | ForEach-Object {
        $process = Get-Process -Id $_.OwningProcess
        [pscustomobject]@{ address = $_.LocalAddress; pid = $_.OwningProcess; process = $process.ProcessName; path = $process.Path }
    }
}

$profiles = Get-NetFirewallProfile | ForEach-Object {
    [pscustomobject]@{ name = [string]$_.Name; enabled = [string]$_.Enabled; inbound = [string]$_.DefaultInboundAction }
}

$rules = @()
foreach ($program in ($listeners | ForEach-Object path | Where-Object { $_ } | Select-Object -Unique)) {
    $rules += Get-NetFirewallApplicationFilter -Program $program | Get-NetFirewallRule |
        Where-Object Direction -eq "Inbound" | ForEach-Object {
            [pscustomobject]@{ name = $_.DisplayName; program = $program; action = [string]$_.Action;
                               enabled = [string]$_.Enabled; profile = [string]$_.Profile }
        }
}
if ($Port) {
    $rules += Get-NetFirewallPortFilter -Protocol TCP | Where-Object { $_.LocalPort -contains "$Port" } |
        Get-NetFirewallRule | Where-Object Direction -eq "Inbound" | ForEach-Object {
            [pscustomobject]@{ name = $_.DisplayName; port = $Port; action = [string]$_.Action;
                               enabled = [string]$_.Enabled; profile = [string]$_.Profile }
        }
}

$neighbor = Get-NetNeighbor -IPAddress $Plc | ForEach-Object {
    [pscustomobject]@{ interface = $_.InterfaceAlias; mac = $_.LinkLayerAddress; state = [string]$_.State }
}

[pscustomobject]@{
    plc = $Plc; server = $Server; port = $Port
    adapters = @($adapters); to_plc = (Route $Plc); to_server = (Route $Server)
    listeners = @($listeners); firewall = @($profiles); rules = @($rules); neighbors = @($neighbor)
} | ConvertTo-Json -Depth 5
