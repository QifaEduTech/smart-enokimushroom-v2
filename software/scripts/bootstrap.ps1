param([string]$MySqlSource, [switch]$SkipEmbedding)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $taskRoot
. (Join-Path $PSScriptRoot 'deployment-tools.ps1')
Initialize-Deployment $taskRoot
New-Item -ItemType Directory -Force (Join-Path $taskRoot 'runtime/logs'),(Join-Path $taskRoot 'runtime/cache/temp') | Out-Null
$env:TEMP = $env:TMP = Join-Path $taskRoot 'runtime/cache/temp'
$env:UV_CACHE_DIR = Join-Path $taskRoot 'runtime/cache/uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $taskRoot '.runtime/python'
$env:UV_PYTHON_BIN_DIR = Join-Path $taskRoot 'env/python-bin'
$env:PYTHONUTF8 = '1'
$env:UV_HTTP_TIMEOUT = '120'
$log = Join-Path $taskRoot ('runtime/logs/setup-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
Start-Transcript -Path $log | Out-Null
$setupLock = $null
try {
    $setupLock = [IO.File]::Open((Join-Path $taskRoot 'runtime/setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    if (![Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'Windows x64 is required.' }
    if (![Environment]::Is64BitProcess) { throw 'Run setup.cmd using 64-bit Windows PowerShell.' }
    Write-Host '[1/6] 检查并准备运行工具，保留已有数据库和密码。'
    $python = Join-Path $taskRoot '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $python) {
        & $python -c 'import sys,typing,ssl; assert sys.version_info[:2] == (3,12)' 2>$null
        if ($LASTEXITCODE -ne 0) { throw 'Existing Python environment is broken. It was preserved; repair it before setup.' }
        if ((Test-Path 'runtime/app-process.json') -or (Test-Path 'runtime/app.pid')) {
            & $python scripts/manage.py stop-app
            if ($LASTEXITCODE -ne 0) { throw 'Cannot stop existing application safely.' }
        }
    }
    $taskUv = Find-Uv
    Ensure-VCRuntime
    Ensure-MySQL $MySqlSource
    Write-Host '[2/6] 准备 Python 3.12 和项目依赖，首次下载可能需要几分钟……'
    # PowerShell 5.1 treats native stderr as an error when redirected.
    $ErrorActionPreference = 'Continue'
    & $taskUv python find 3.12 --no-python-downloads 2>$null | Out-Null
    $pythonFound = $LASTEXITCODE -eq 0
    $ErrorActionPreference = 'Stop'
    if (!$pythonFound) {
        & $taskUv python install 3.12
        if ($LASTEXITCODE -ne 0) { throw 'Python download failed.' }
    }
    & $taskUv sync --frozen --python 3.12
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    Write-Host '[3/6] 安装并构建手机端与电脑端页面……'
    $node = Find-Node
    $env:PATH = (Split-Path $node) + ';' + $env:PATH
    $npm = Join-Path (Split-Path $node) 'npm.cmd'
    Push-Location (Join-Path $taskRoot 'mobile')
    try {
        $installed = $false
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            & $npm ci --cache .npm-cache --no-audit --no-fund --fetch-retries=3 --fetch-timeout=120000
            if ($LASTEXITCODE -eq 0) { $installed = $true; break }
            Write-Host "Mobile dependency download interrupted ($attempt/3); retrying with cached packages..."
            if ($attempt -lt 3) { Start-Sleep -Seconds 2 }
        }
        if (!$installed) { throw 'Mobile dependency installation failed after 3 attempts. Check network and rerun setup.cmd.' }
        & $npm run build:h5
        if ($LASTEXITCODE -ne 0 -or !(Test-Path 'dist/build/h5/index.html')) { throw 'Mobile H5 build failed.' }
    } finally { Pop-Location }
    Push-Location (Join-Path $taskRoot 'desktop')
    try {
        & $npm ci --cache .npm-cache --no-audit --no-fund --fetch-retries=3 --fetch-timeout=120000
        if ($LASTEXITCODE -ne 0) { throw 'Desktop dependency installation failed. Rerun setup.cmd.' }
        & $npm run build
        if ($LASTEXITCODE -ne 0 -or !(Test-Path 'dist/index.html')) { throw 'Desktop build failed.' }
    } finally { Pop-Location }
    Write-Host '[4/6] 准备本地知识检索模型……'
    if (!$SkipEmbedding) {
        & $python scripts/prepare_embedding.py
        if ($LASTEXITCODE -ne 0) { throw 'Embedding download/probe failed. Rerun setup.cmd to resume.' }
    } else { Write-Host 'Embedding explicitly skipped; retrieval may use keyword fallback.' }
    Write-Host '[5/6] 初始化项目数据库、表结构和账号……'
    $taskArgs = @('scripts/manage.py','setup')
    if ($MySqlSource) { $taskArgs += @('--mysql-source',$MySqlSource) }
    & $python @taskArgs
    if ($LASTEXITCODE -ne 0) { throw 'Database setup failed. Existing data was not reset.' }
    Write-Host '[6/6] 部署完成！请双击 scripts\start.cmd 启动，浏览器会自动打开。'
    Write-Host '登录账号和密码：runtime/login.local.txt，请勿对外分享此文件。'
} catch {
    Write-Host "部署失败： $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "日志：$log"
    exit 1
} finally {
    if ($setupLock) { $setupLock.Dispose() }
    Stop-Transcript | Out-Null
}
