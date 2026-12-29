# Windows PowerShell 5.1; functions also used by isolated deployment verification.
function Initialize-Deployment([string]$Root) {
    $script:DeployRoot = [IO.Path]::GetFullPath($Root)
    $script:DownloadRoot = Join-Path $script:DeployRoot 'runtime/cache/downloads'
    New-Item -ItemType Directory -Force $script:DownloadRoot | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $script:ProgressPreference = 'SilentlyContinue'
}
function Get-Download([string]$Url, [string]$Name, [int]$Attempts = 3, [int]$TimeoutSeconds = 900, [bool]$ShowProgress = $false) {
    $target = Join-Path $script:DownloadRoot $Name
    if (Test-Path -LiteralPath $target) { return $target }
    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        try {
            Write-Host "Downloading $Name (attempt $attempt/$Attempts)..."
            $curl = Join-Path $env:SystemRoot 'System32/curl.exe'
            if (Test-Path -LiteralPath $curl) {
                $display = if ($ShowProgress) { '--progress-bar' } else { '--silent' }
                & $curl --fail --location $display --show-error --connect-timeout 20 --max-time $TimeoutSeconds --output "$target.part" $Url
                if ($LASTEXITCODE -ne 0) { throw "Download transport failed ($LASTEXITCODE)." }
            } else {
                $options = @{UseBasicParsing=$true; Uri=$Url; OutFile="$target.part"; TimeoutSec=$TimeoutSeconds}
                if ($env:HTTPS_PROXY) { $options.Proxy = $env:HTTPS_PROXY }
                Invoke-WebRequest @options
            }
            Move-Item -LiteralPath "$target.part" -Destination $target -Force
            return $target
        } catch {
            if ($attempt -eq $Attempts) { throw "Download failed: $Url. Check Internet access and rerun setup.cmd. $($_.Exception.Message)" }
            Start-Sleep -Seconds 2
        }
    }
}
function Get-VerifiedDownload([string[]]$Urls, [string]$Name, [string]$ExpectedHash) {
    $target = Join-Path $script:DownloadRoot $Name
    if (Test-Path -LiteralPath $target) {
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $ExpectedHash) { return $target }
        Move-Item -LiteralPath $target -Destination "$target.bad-$([guid]::NewGuid().ToString('N'))"
        Write-Host "Cached $Name failed SHA256 verification; downloading again."
    }
    foreach ($url in $Urls) {
        try {
            Write-Host "Trying download source: $url"
            $archive = Get-Download $url $Name 1 300 $true
            if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $ExpectedHash) {
                Move-Item -LiteralPath $archive -Destination "$archive.bad-$([guid]::NewGuid().ToString('N'))"
                throw 'SHA256 mismatch.'
            }
            return $archive
        } catch {
            Write-Host "Download source failed: $($_.Exception.Message)"
        }
    }
    throw "All download sources failed for $Name. Check Internet access and rerun setup.cmd."
}
function Get-CheckedArchive([string]$Url, [string]$Name, [string]$ChecksumUrl, [string]$Algorithm = 'SHA256') {
    $checks = Get-Download $ChecksumUrl "$Name.checksums"
    $line = Get-Content -LiteralPath $checks | Where-Object { $_ -match [regex]::Escape($Name) } | Select-Object -First 1
    if (!$line) { $line = Get-Content -LiteralPath $checks | Select-Object -First 1 }
    $expected = ($line.Trim() -split '\s+')[0]
    $length = if ($Algorithm -eq 'MD5') { 32 } else { 64 }
    if ($expected -notmatch "^[a-fA-F0-9]{$length}$") { throw "Invalid official checksum for $Name" }
    $archive = Get-Download $Url $Name
    if ((Get-FileHash -LiteralPath $archive -Algorithm $Algorithm).Hash -ne $expected) {
        Move-Item -LiteralPath $archive -Destination "$archive.bad-$([guid]::NewGuid().ToString('N'))"
        throw "Checksum mismatch: $Name. Rerun setup.cmd to retry."
    }
    return $archive
}
function Install-Archive([string]$Archive, [string]$RelativeDestination, [string]$InnerDirectory = '') {
    $destination = Join-Path $script:DeployRoot $RelativeDestination
    if (Test-Path -LiteralPath $destination) { throw "Incomplete tool directory preserved: $destination" }
    $stage = Join-Path $script:DeployRoot ('env/.stage-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Force $stage | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32/tar.exe'
    if (Test-Path -LiteralPath $tar) {
        & $tar -xf $Archive -C $stage
        if ($LASTEXITCODE -ne 0) { throw 'Archive extraction failed; final tool directory was not changed.' }
    } else {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $stage)
    }
    $source = if ($InnerDirectory) { Join-Path $stage $InnerDirectory } else { $stage }
    New-Item -ItemType Directory -Force (Split-Path $destination -Parent) | Out-Null
    Move-Item -LiteralPath $source -Destination $destination
}
function Find-Uv {
    $local = Join-Path $script:DeployRoot 'env/uv/uv.exe'
    $command = Get-Command uv -ErrorAction SilentlyContinue
    $candidates = @($local)
    if ($command) { $candidates += $command.Source }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            $version = & $candidate --version 2>$null
            if ($LASTEXITCODE -eq 0 -and "$version" -match '^uv (\d+\.\d+\.\d+)' -and [version]$Matches[1] -ge [version]'0.9.5') { return $candidate }
        }
    }
    # The PyPI wheel is a ZIP containing standalone executables; no Python needed.
    $packagePath = 'packages/af/14/0f07d0b2e561548b4e3006208480a5fce8cdaae5247d85efbfb56e8e596b/uv-0.9.5-py3-none-win_amd64.whl'
    $urls = @("https://mirrors.aliyun.com/pypi/$packagePath", "https://files.pythonhosted.org/$packagePath")
    $archive = Get-VerifiedDownload $urls 'uv-0.9.5-win_amd64.zip' '48a12390421f91af8a8993cf15c38297c0bb121936046286e287975b2fbf1789'
    Install-Archive $archive 'env/uv' 'uv-0.9.5.data/scripts'
    & $local --version | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Downloaded uv cannot run.' }
    return $local
}
function Find-Node {
    $local = Join-Path $script:DeployRoot 'env/node/node.exe'
    $command = Get-Command node -ErrorAction SilentlyContinue
    $candidates = @($local)
    if ($command) { $candidates += $command.Source }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            $version = & $candidate --version 2>$null
            if ($LASTEXITCODE -eq 0 -and "$version" -match '^v(\d+)\.' -and [int]$Matches[1] -ge 22 -and (Test-Path (Join-Path (Split-Path $candidate) 'npm.cmd'))) { return $candidate }
        }
    }
    $name = 'node-v22.16.0-win-x64.zip'
    # SHA256 from the official Node.js v22.16.0 SHASUMS256.txt.
    $urls = @("https://npmmirror.com/mirrors/node/v22.16.0/$name", "https://nodejs.org/dist/v22.16.0/$name")
    $archive = Get-VerifiedDownload $urls $name '21c2d9735c80b8f86dab19305aa6a9f6f59bbc808f68de3eef09d5832e3bfbbd'
    Install-Archive $archive 'env/node' 'node-v22.16.0-win-x64'
    return $local
}
function Ensure-VCRuntime {
    $key = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if ($key -and $key.Installed -eq 1 -and [version]$key.Version.TrimStart('v') -ge [version]'14.40') { return }
    $installer = Get-Download 'https://aka.ms/vs/17/release/vc_redist.x64.exe' 'vc_redist.x64.exe'
    $signature = Get-AuthenticodeSignature -FilePath $installer
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { throw 'Microsoft runtime signature verification failed.' }
    Write-Host 'Installing Microsoft VC++ runtime. Accept the Windows administrator prompt if shown.'
    $process = Start-Process -FilePath $installer -ArgumentList '/install','/quiet','/norestart' -Verb RunAs -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -eq 3010) { throw 'Windows restart required. Restart, then rerun setup.cmd.' }
    if ($process.ExitCode -notin @(0,1638)) { throw "VC++ installation failed: $($process.ExitCode)" }
}
function Ensure-MySQL([string]$Source) {
    $mysql = Join-Path $script:DeployRoot 'env/mysql/bin/mysqld.exe'
    if (!(Test-Path -LiteralPath $mysql) -and !$Source) {
        $name = 'mysql-8.4.5-winx64.zip'
        $url = "https://cdn.mysql.com/archives/mysql-8.4/$name"
        # Oracle publishes MD5 here: HTTPS + official MD5 verify transfer integrity.
        $archive = Get-CheckedArchive $url $name "$url.md5" 'MD5'
        Install-Archive $archive 'env/mysql' 'mysql-8.4.5-winx64'
    }
    $probe = if (Test-Path -LiteralPath $mysql) { $mysql } else { Join-Path $Source 'bin/mysqld.exe' }
    $version = & $probe --version
    if ($LASTEXITCODE -ne 0 -or "$version" -notmatch 'Ver 8\.4\.') { throw 'MySQL 8.4 x64 program check failed.' }
    Write-Host $version
}
