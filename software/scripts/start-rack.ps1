# 菇智未来平台 一键启动（种植架模式）：连 jzg123 → 设 IP → 启动平台 → 打开页面
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$env:PYTHONUTF8 = '1'
$py = Join-Path $root '.venv\Scripts\python.exe'

Write-Host '============================================'
Write-Host ' 菇智未来平台 一键启动（种植架模式）'
Write-Host '============================================'
Write-Host ''

if (-not (Test-Path $py)) {
    Write-Host '未找到 .venv，请先运行 scripts\setup.cmd 完成部署。' -ForegroundColor Red
    Read-Host '按回车退出'
    exit 1
}

Write-Host '[1/3] 连接种植架网络 jzg123 并设置本机 IP（弹出的 UAC 请点“是”）...'
& (Join-Path $PSScriptRoot 'switch-to-rack.ps1')
$netExit = $LASTEXITCODE
if ($netExit -eq 2) { Write-Host '（提示：种植架网络未就绪，平台仍会启动；其他设备暂时无法接入）' -ForegroundColor Yellow }
elseif ($netExit -ne 0) { Write-Host '（警告：本机 IP 设置失败，其他设备暂时无法访问平台）' -ForegroundColor Yellow }

Write-Host ''
Write-Host '[2/3] 启动项目数据库与应用...'
& $py (Join-Path $root 'scripts\manage.py') start
if ($LASTEXITCODE -ne 0) {
    Write-Host '启动失败，请查看上方提示与 runtime\logs 日志。' -ForegroundColor Red
    Read-Host '按回车退出'
    exit 1
}

Write-Host ''
Write-Host '[3/3] 打开平台页面...'
if (-not $env:ENOKI_NO_BROWSER) { & $py (Join-Path $root 'scripts\manage.py') open-browser }

Write-Host ''
Write-Host '启动完成。关闭平台请双击 scripts\stop.cmd；恢复上网请双击 scripts\restore-hotspot.cmd。'
Read-Host '按回车关闭本窗口'
