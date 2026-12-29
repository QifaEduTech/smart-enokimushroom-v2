param([int[]]$Ports = @(8088, 1883, 500), [string]$StatusFile = '')
# Add inbound firewall rules limited to the local subnet for the given TCP ports.
# Requires administrator rights; UAC is prompted once when not elevated.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    if (-not $StatusFile) { $StatusFile = Join-Path $env:TEMP ('enoki-fw-' + [guid]::NewGuid().ToString('N') + '.txt') }
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Ports') + $Ports + @('-StatusFile', $StatusFile)
    Start-Process powershell -Verb RunAs -Wait -ArgumentList $argList
    if (Test-Path $StatusFile) {
        Get-Content -Raw $StatusFile
        Remove-Item $StatusFile -Force
        exit 0
    }
    Write-Error 'Elevated process did not write a status file.'
    exit 1
}

$results = @()
foreach ($Port in $Ports) {
    try {
        $name = "Enoki Platform $Port LAN Inbound"
        $rule = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
        if (-not $rule) {
            New-NetFirewallRule -DisplayName $name -Description "Allow LAN computers/devices to access platform on TCP $Port" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any -RemoteAddress LocalSubnet -ErrorAction Stop | Out-Null
            $action = 'Created'
        } else {
            Set-NetFirewallRule -DisplayName $name -Enabled True -Action Allow -ErrorAction Stop
            $action = 'Enabled'
        }
        $rule = Get-NetFirewallRule -DisplayName $name -ErrorAction Stop
        $filter = $rule | Get-NetFirewallPortFilter -ErrorAction Stop
        $results += "OK $action TCP $Port (scope $($rule.RemoteAddress))"
    } catch {
        $results += "FAILED TCP ${Port}: $($_.Exception.Message)"
    }
}
$message = $results -join [Environment]::NewLine
if ($StatusFile) { Set-Content -Path $StatusFile -Value $message -Encoding ASCII }
Write-Host $message
if (($results | Where-Object { $_.StartsWith('FAILED') })) { exit 1 }
