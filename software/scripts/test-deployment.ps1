$ErrorActionPreference='Stop'
. "$PSScriptRoot/deployment-tools.ps1"
$taskRepo=Split-Path $PSScriptRoot -Parent
$taskTest=Join-Path $taskRepo ('runtime/deployment-tests/'+[guid]::NewGuid().ToString('N'))
Initialize-Deployment $taskTest
$results=@{}
$payload=Join-Path $taskTest 'payload'
New-Item -ItemType Directory -Force $payload | Out-Null
Set-Content (Join-Path $payload 'tool.txt') 'verified content'
$zip=Join-Path $script:DownloadRoot 'tool.zip'
Compress-Archive -Path "$payload/*" -DestinationPath $zip
$hash=(Get-FileHash $zip -Algorithm SHA256).Hash
Set-Content "$zip.checksums" "$hash  tool.zip"
$verified=Get-CheckedArchive 'https://unused.invalid/tool.zip' 'tool.zip' 'https://unused.invalid/sums'
$results.cached_checksum=($verified -eq $zip)
Install-Archive $verified 'env/test'
$results.extracted=(Test-Path (Join-Path $taskTest 'env/test/tool.txt'))
try { Install-Archive $verified 'env/test'; throw 'Unexpected overwrite' } catch {
    if ($_.Exception.Message -notmatch 'Incomplete tool directory preserved') { throw }
    $results.existing_tool_preserved=((Get-Content (Join-Path $taskTest 'env/test/tool.txt')).Trim() -eq 'verified content')
}
Set-Content "$zip.checksums" (('0'*64)+'  tool.zip')
try { Get-CheckedArchive 'https://unused.invalid/tool.zip' 'tool.zip' 'https://unused.invalid/sums'; throw 'Unexpected success' } catch {
    if ($_.Exception.Message -notmatch 'Checksum mismatch') { throw }
    $results.corrupt_archive_quarantined=(!(Test-Path $zip) -and @(Get-ChildItem "$zip.bad-*").Count -eq 1)
}
$mirrorResults = & {
    $script:sourceCalls = @()
    $script:sourceMode = 'transport'
    function Get-Download([string]$Url, [string]$Name, [int]$Attempts, [int]$TimeoutSeconds, [bool]$ShowProgress) {
        $script:sourceCalls += $Url
        $file = Join-Path $script:DownloadRoot $Name
        if ($Url -eq 'mirror' -and $script:sourceMode -eq 'transport') { throw 'Simulated timeout' }
        if ($Url -eq 'mirror') { Set-Content -LiteralPath $file 'corrupt' } else { Set-Content -LiteralPath $file 'correct' }
        return $file
    }
    $good = Join-Path $script:DownloadRoot 'good-fixture'
    Set-Content -LiteralPath $good 'correct'
    $expected = (Get-FileHash -LiteralPath $good -Algorithm SHA256).Hash
    $file = Get-VerifiedDownload @('mirror','official') 'mirror-test' $expected
    $transportFallback = ($script:sourceCalls.Count -eq 2 -and $script:sourceCalls[1] -eq 'official')
    $script:sourceCalls = @()
    $cached = Get-VerifiedDownload @('mirror','official') 'mirror-test' $expected
    $cacheReused = ($cached -eq $file -and $script:sourceCalls.Count -eq 0)
    Remove-Item -LiteralPath $file
    $script:sourceMode = 'corrupt'
    $file = Get-VerifiedDownload @('mirror','official') 'mirror-test' $expected
    $corruptFallback = ($script:sourceCalls.Count -eq 2 -and (Get-FileHash $file -Algorithm SHA256).Hash -eq $expected -and @(Get-ChildItem "$file.bad-*").Count -eq 1)
    Remove-Item -LiteralPath $file
    $script:sourceCalls = @()
    try { Get-VerifiedDownload @('mirror') 'mirror-test' $expected; throw 'Unexpected success' } catch {
        if ($_.Exception.Message -notmatch 'All download sources failed') { throw }
        $corruptRejected = !(Test-Path -LiteralPath $file)
    }
    @{mirror_transport_fallback=$transportFallback; mirror_corrupt_fallback=$corruptFallback; verified_cache_reused=$cacheReused; corrupt_download_rejected=$corruptRejected}
}
foreach ($key in $mirrorResults.Keys) { $results[$key] = $mirrorResults[$key] }
foreach ($scriptFile in @('bootstrap.ps1','deployment-tools.ps1')) {
    $parseErrors=$null
    [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot $scriptFile),[ref]$null,[ref]$parseErrors) | Out-Null
    if ($parseErrors) { throw "$scriptFile parse failure: $parseErrors" }
    $results["parse_$scriptFile"]=$true
}
$results | ConvertTo-Json | Set-Content (Join-Path $taskRepo 'runtime/deployment-unit-results.json')
$results | ConvertTo-Json
if ($results.Values -contains $false) { exit 1 }
