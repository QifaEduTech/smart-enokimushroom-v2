# Standalone Windows deployment: no project dependencies are required.
$ErrorActionPreference = 'Stop'
$model = 'qwen3:4b'
$base = 'http://127.0.0.1:11434'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Test-Ollama {
    try {
        $version = Invoke-RestMethod -Uri "$base/api/version" -TimeoutSec 5 -Proxy $null
        $null = Invoke-RestMethod -Uri "$base/api/tags" -TimeoutSec 5 -Proxy $null
        return [bool]$version.version
    } catch { return $false }
}

function Find-Ollama {
    $command = Get-Command ollama.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $locations = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
        (Join-Path $env:LOCALAPPDATA 'Ollama\ollama.exe')
    )
    foreach ($location in $locations) {
        if (Test-Path -LiteralPath $location -PathType Leaf) { return $location }
    }
    return $null
}

function Install-Ollama {
    $installer = Join-Path ([IO.Path]::GetTempPath()) ("OllamaSetup-" + [guid]::NewGuid().ToString('N') + '.exe')
    try {
        Write-Host 'Downloading the official Ollama Windows installer...'
        $previousProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'
        try {
            Invoke-WebRequest -Uri 'https://ollama.com/download/OllamaSetup.exe' -OutFile $installer -UseBasicParsing
        } finally { $ProgressPreference = $previousProgress }
        $signature = Get-AuthenticodeSignature -LiteralPath $installer
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(^|, )O=Ollama Inc\.(,|$)') {
            throw 'Ollama installer signature verification failed. Installer was not run.'
        }
        Write-Host 'Installing Ollama...'
        $process = Start-Process -FilePath $installer -ArgumentList '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES' -WindowStyle Hidden -PassThru
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) { throw "Ollama installer failed with exit code $($process.ExitCode)." }
    } finally {
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
}

function Pull-Model {
    Write-Host "Downloading $model (about 2.5 GB). Keep this window open."
    $request = [Net.HttpWebRequest]::Create("$base/api/pull")
    $request.Method = 'POST'
    $request.ContentType = 'application/json'
    $request.Proxy = $null
    $request.Timeout = 600000
    $request.ReadWriteTimeout = 600000
    $bytes = [Text.Encoding]::UTF8.GetBytes((@{ model = $model; stream = $true } | ConvertTo-Json -Compress))
    $request.ContentLength = $bytes.Length
    $requestStream = $request.GetRequestStream()
    try { $requestStream.Write($bytes, 0, $bytes.Length) } finally { $requestStream.Dispose() }
    $response = $request.GetResponse()
    $reader = New-Object IO.StreamReader($response.GetResponseStream())
    $success = $false
    $lastProgress = [DateTime]::MinValue
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if (-not $line) { continue }
            $item = $line | ConvertFrom-Json
            if ($item.error) { throw "Model download failed: $($item.error)" }
            if ($item.status -eq 'success') { $success = $true }
            if ($item.total -gt 0 -and ([DateTime]::Now - $lastProgress).TotalSeconds -ge 5) {
                Write-Host ('Downloaded {0:N1} / {1:N1} MB' -f ($item.completed / 1MB), ($item.total / 1MB))
                $lastProgress = [DateTime]::Now
            }
        }
    } finally { $reader.Dispose(); $response.Dispose() }
    if (-not $success) { throw 'Download did not finish. Run the script again to retry.' }
}

try {
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
        throw 'This script supports Windows x64 only.'
    }
    Write-Host '[1/3] Checking local Ollama service...'
    if (-not (Test-Ollama)) {
        $tcp = New-Object Net.Sockets.TcpClient
        try { $tcp.Connect('127.0.0.1', 11434); $occupied = $true } catch { $occupied = $false } finally { $tcp.Dispose() }
        if ($occupied) { throw 'Port 11434 is occupied by an unavailable or non-Ollama service. It was not changed.' }
        $exe = Find-Ollama
        if (-not $exe) {
            Install-Ollama
            $exe = Find-Ollama
        }
        if (-not (Test-Ollama) -and $exe) {
            Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
        }
        for ($i = 0; $i -lt 60 -and -not (Test-Ollama); $i++) { Start-Sleep -Seconds 1 }
        if (-not (Test-Ollama)) { throw 'Ollama service did not start. Check the installation and port 11434, then retry.' }
    }
    Write-Host '[2/3] Checking Qwen3 4B...'
    $tags = Invoke-RestMethod -Uri "$base/api/tags" -TimeoutSec 10 -Proxy $null
    if (-not @($tags.models | Where-Object { $_.name -eq $model }).Count) { Pull-Model }
    else { Write-Host "$model is already available; download skipped." }
    $tags = Invoke-RestMethod -Uri "$base/api/tags" -TimeoutSec 10 -Proxy $null
    if (-not @($tags.models | Where-Object { $_.name -eq $model }).Count) { throw 'Model was not found after download.' }
    Write-Host '[3/3] Running a small inference check; first load may take a while...'
    $body = @{ model = $model; messages = @(@{ role = 'user'; content = 'What is 1+1?' }); stream = $false; options = @{ num_predict = 2048; num_ctx = 4096 } } | ConvertTo-Json -Depth 6 -Compress
    $reply = Invoke-RestMethod -Uri "$base/api/chat" -Method Post -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 600 -Proxy $null
    if (-not $reply.done -or [string]::IsNullOrWhiteSpace($reply.message.content)) { throw 'Model inference did not return a complete answer.' }
    Write-Host "Deployment succeeded. Model: $model; API: $base"
    Write-Host 'To chat from a terminal with Ollama on PATH: ollama run qwen3:4b'
    Write-Host 'This script does not change the project assistant configuration.'
} catch {
    Write-Host "Deployment failed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
