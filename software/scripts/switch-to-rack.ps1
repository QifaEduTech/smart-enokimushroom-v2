# 连接种植架网络 jzg123 并把本机设为 192.168.31.6（供 start.cmd 一键调用）
$ErrorActionPreference = 'Stop'
$iface = 'WLAN'
$targetIp = '192.168.31.6'
$targetSsid = 'jzg123'

function Get-CurrentSsid {
    $raw = (netsh wlan show interfaces | Out-String)
    $m = [regex]::Match($raw, '^\s*SSID\s*:\s*(.+)\s*$', 'Multiline')
    if ($m.Success) { return $m.Groups[1].Value.Trim() }
    return ''
}

# 1. 未连接 jzg123 时自动连接并等待
$ssid = Get-CurrentSsid
if ($ssid -ne $targetSsid) {
    Write-Host "当前 Wi-Fi：$ssid。正在切换到 $targetSsid …"
    netsh wlan connect name="$targetSsid" | Out-Null
    $connected = $false
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Seconds 1
        if ((Get-CurrentSsid) -eq $targetSsid) { $connected = $true; break }
    }
    if (-not $connected) {
        Write-Host "无法连接到 $targetSsid（热点不存在或信号弱）。平台仍会启动，但设备暂时无法接入。" -ForegroundColor Yellow
        exit 2
    }
}
Write-Host "当前 Wi-Fi：$(Get-CurrentSsid)"

# 2. 提权设置静态 IP（Base64 编码命令，避免引号问题）
$elevated = @'
Set-NetIPInterface -InterfaceAlias WLAN -Dhcp Disabled -ErrorAction SilentlyContinue
Remove-NetIPAddress -InterfaceAlias WLAN -AddressFamily IPv4 -Confirm:$false -ErrorAction SilentlyContinue
New-NetIPAddress -InterfaceAlias WLAN -IPAddress 192.168.31.6 -PrefixLength 24 -ErrorAction Stop
Write-Host 'WLAN static IP 192.168.31.6 configured.'
'@
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($elevated))
Write-Host '正在提权设置 IP（请在弹出的窗口点“是”）…'
$proc = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile', '-EncodedCommand', $encoded
if ($proc.ExitCode -ne 0) {
    Write-Host "IP 设置失败（退出码 $($proc.ExitCode)）。" -ForegroundColor Red
    exit 1
}

# 3. 回读确认
$ip = Get-NetIPAddress -InterfaceAlias $iface -AddressFamily IPv4 -ErrorAction SilentlyContinue |
      Where-Object IPAddress -eq $targetIp
if ($ip) {
    Write-Host "完成：WLAN 已设为 $targetIp。" -ForegroundColor Green
    exit 0
}
Write-Host '未检测到目标 IP，请截图告诉我报错内容。' -ForegroundColor Red
exit 1
