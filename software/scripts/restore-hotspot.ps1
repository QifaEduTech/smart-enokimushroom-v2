# 恢复 Wi-Fi 自动获取 IP（DHCP），以便连接热点上网
$ErrorActionPreference = 'Stop'
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes(@'
Remove-NetIPAddress -InterfaceAlias WLAN -AddressFamily IPv4 -Confirm:$false -ErrorAction SilentlyContinue
Set-NetIPInterface -InterfaceAlias WLAN -Dhcp Enabled -ErrorAction SilentlyContinue
Write-Host 'WLAN restored to DHCP.'
'@))
Write-Host '正在提权恢复 DHCP（请在弹出的窗口点“是”）…'
$proc = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile', '-EncodedCommand', $encoded
if ($proc.ExitCode -eq 0) { Write-Host '完成。请在 Windows 里把 Wi-Fi 连回你的热点。' -ForegroundColor Green }
else { Write-Host "恢复失败（退出码 $($proc.ExitCode)）。" -ForegroundColor Red }
