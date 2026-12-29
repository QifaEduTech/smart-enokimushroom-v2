# Re-enable all Windows Firewall profiles (undo scripts\firewall-off.cmd).
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath)
    exit 0
}
Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True
Get-NetFirewallProfile | ForEach-Object { Write-Host ("Firewall profile " + $_.Name + " enabled=" + $_.Enabled) }
Write-Host 'ALL FIREWALL PROFILES ARE BACK ON. LAN demo needs scripts\enable-lan-firewall.cmd rules again.'
Start-Sleep -Seconds 15
