param([switch]$NoPause)

$ErrorActionPreference = 'Continue'
$log = New-Object System.Collections.Generic.List[string]
$log.Add("时间: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")

function Test-Bind([int]$Port) {
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
    $listener.Server.ExclusiveAddressUse = $true
    try { $listener.Start(); $listener.Stop(); return $true }
    catch { return $false }
}

foreach ($name in 'asus_framework', 'ArmourySocketServer', 'ArmourySwAgent', 'ArmouryCrate') {
    foreach ($p in Get-Process -Name $name -ErrorAction SilentlyContinue) {
        try { Stop-Process -Id $p.Id -Force -ErrorAction Stop; $log.Add("已结束进程 $name ($($p.Id))") }
        catch { $log.Add("结束 $name ($($p.Id)) 失败: $($_.Exception.Message)") }
    }
}

$task = Get-ScheduledTask -TaskPath '\ASUS\' -ErrorAction SilentlyContinue |
    Where-Object { $_.TaskName -like '*Armoury*' }
foreach ($t in $task) {
    try {
        Disable-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -ErrorAction Stop | Out-Null
        $log.Add("已禁用计划任务 $($t.TaskPath)$($t.TaskName)")
    } catch { $log.Add("禁用任务 $($t.TaskName) 失败: $($_.Exception.Message)") }
}

foreach ($name in 'ArmouryCrateService', 'asus', 'AsusROGLSLService') {
    $svc = Get-Service -Name $name -ErrorAction SilentlyContinue
    if (-not $svc) { continue }
    $before = $svc.StartType
    try {
        Set-Service -Name $name -StartupType Manual -ErrorAction Stop
        Stop-Service -Name $name -Force -ErrorAction SilentlyContinue
        $now = Get-Service -Name $name
        $log.Add("服务 $name：启动类型 $before -> $($now.StartType)，状态 $($now.Status)")
    } catch { $log.Add("服务 $name 变更失败: $($_.Exception.Message)") }
}

Start-Sleep -Seconds 2
$taskNow = Get-ScheduledTask -TaskPath '\ASUS\' -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like '*Armoury*' }
$taskOk = [bool]($taskNow) -and (($taskNow | Where-Object { $_.State -ne 'Disabled' }).Count -eq 0)
$svcNow = Get-Service -Name 'ArmouryCrateService' -ErrorAction SilentlyContinue
$svcOk = $svcNow -and $svcNow.StartType -eq 'Manual'
$portOk = Test-Bind 8088
$log.Add("校验：计划任务已禁用=$taskOk，服务启动类型=手动$svcOk，8088可绑定=$portOk")

$target = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime\logs\disable-armoury.log'
$log | Set-Content -Path $target -Encoding utf8 -ErrorAction SilentlyContinue
$log | ForEach-Object { Write-Host $_ }

Write-Host ''
if ($taskOk -and $svcOk -and $portOk) {
    Write-Host '结果：奥创自启已关闭，8088 已空出。' -ForegroundColor Green
} else {
    Write-Host '结果：未全部完成。上面写着哪一项失败；多半是没有以管理员身份运行。' -ForegroundColor Yellow
    Write-Host '请右键本文件所在目录的 disable-armoury.cmd，选“以管理员身份运行”。' -ForegroundColor Yellow
}
if (-not $NoPause -and -not $env:ENOKI_NO_PAUSE) { Read-Host '按回车关闭' }
