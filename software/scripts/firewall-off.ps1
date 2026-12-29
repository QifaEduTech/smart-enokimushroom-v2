# Disable all Windows Firewall profiles for the LAN demo. Reversible: run scripts\firewall-on.cmd later.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath)
    exit 0
}
Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled False
Get-NetFirewallProfile | ForEach-Object { Write-Host ("Firewall profile " + $_.Name + " enabled=" + $_.Enabled) }
Write-Host 'ALL FIREWALL PROFILES ARE NOW OFF. Restore later with scripts\firewall-on.cmd'
Start-Sleep -Seconds 15
