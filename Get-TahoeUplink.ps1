# Return the preferred active physical IPv4 uplink without changing Windows routes.
$ErrorActionPreference = 'Stop'
$routes = @(Get-NetRoute -PolicyStore ActiveStore -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue)
$uplinks = foreach ($adapter in Get-NetAdapter -Physical) {
    if ($adapter.Status -ne 'Up') { continue }
    $ipInterface = Get-NetIPInterface -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
    if ($ipInterface.ConnectionState -ne 'Connected') { continue }
    foreach ($route in $routes) {
        if ($route.InterfaceIndex -ne $adapter.ifIndex -or $route.NextHop -eq '0.0.0.0') { continue }
        [pscustomobject]@{
            InterfaceAlias = $adapter.Name
            InterfaceIndex = $adapter.ifIndex
            InterfaceGuid = $adapter.InterfaceGuid
            Gateway = $route.NextHop
            Metric = [int]$route.RouteMetric + [int]$ipInterface.InterfaceMetric
        }
    }
}
$ranked = @($uplinks | Sort-Object Metric, InterfaceIndex)
if ($ranked.Count -eq 0) { return }
$best = $ranked[0]
$ties = @($ranked | Where-Object Metric -eq $best.Metric)
if ($ties.Count -gt 1) {
    # This is a local route lookup. It does not send a packet.
    $windowsRoute = Find-NetRoute -RemoteIPAddress '1.1.1.1' -ErrorAction SilentlyContinue |
        Where-Object DestinationPrefix -eq '0.0.0.0/0' | Select-Object -First 1
    $windowsChoice = $ties | Where-Object {
        $_.InterfaceIndex -eq $windowsRoute.InterfaceIndex -and $_.Gateway -eq $windowsRoute.NextHop
    } | Select-Object -First 1
    if ($windowsChoice) { $best = $windowsChoice }
}
$best
