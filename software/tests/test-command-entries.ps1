# Exercise the actual CMD wrappers in an isolated project layout. Substituted
# executables record their working directory and arguments without side effects.
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$parent = Join-Path $repo 'runtime/cache/command-entry-tests'
New-Item -ItemType Directory -Force -Path $parent | Out-Null
$parent = (Resolve-Path $parent).Path
$fixture = Join-Path $parent ('fixture with spaces ' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixture | Out-Null
$fixture = (Resolve-Path $fixture).Path
if (-not $fixture.StartsWith($parent + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Fixture path outside test directory' }
$oldPath = $env:PATH
$oldPause = $env:ENOKI_NO_PAUSE
$oldBrowser = $env:ENOKI_NO_BROWSER
$oldLog = $env:CMD_TEST_LOG
$oldExit = $env:CMD_TEST_EXIT
try {
    $scriptDir = Join-Path $fixture 'scripts'
    $pythonDir = Join-Path $fixture '.venv/Scripts'
    $fakeBin = Join-Path $fixture 'fake-bin'
    New-Item -ItemType Directory -Force -Path $scriptDir, $pythonDir, $fakeBin | Out-Null
    Copy-Item -Path (Join-Path $repo 'scripts/*.cmd') -Destination $scriptDir
    $source = @'
using System;
using System.IO;
public class FixtureProgram {
    public static int Main(string[] args) {
        File.AppendAllText(Environment.GetEnvironmentVariable("CMD_TEST_LOG"),
            Environment.CurrentDirectory + "|" + string.Join(" ", args) + "\n");
        return int.Parse(Environment.GetEnvironmentVariable("CMD_TEST_EXIT") ?? "0");
    }
}
'@
    $stub = Join-Path $pythonDir 'python.exe'
    Add-Type -TypeDefinition $source -OutputAssembly $stub -OutputType ConsoleApplication
    Copy-Item -LiteralPath $stub -Destination (Join-Path $fakeBin 'powershell.exe')
    $env:PATH = "$fakeBin;$oldPath"
    $env:ENOKI_NO_PAUSE = '1'
    $env:ENOKI_NO_BROWSER = '1'
    $env:CMD_TEST_LOG = Join-Path $fixture 'invocations.log'
    $env:CMD_TEST_EXIT = '0'
    $cases = @{
        'setup.cmd' = @('scripts\bootstrap.ps1', '-SkipEmbedding')
        'start.cmd' = @('scripts\manage.py', 'start')
        'stop.cmd' = @('scripts\manage.py', 'stop')
        'doctor.cmd' = @('scripts\manage.py', 'doctor')
        'backup.cmd' = @('scripts\manage.py', 'stop-app', 'scripts\manage.py', 'backup')
        'restore.cmd' = @('scripts\manage.py', 'restore', '--target-database', 'test_db')
        'seed-demo.cmd' = @('scripts\seed_demo.py')
        'setup-agent.cmd' = @('scripts\student_agent.py', 'setup')
        'start-agent.cmd' = @('scripts\student_agent.py', 'start')
        'stop-agent.cmd' = @('scripts\student_agent.py', 'stop')
        'deploy-qwen3-4b.cmd' = @((Join-Path $scriptDir 'deploy-qwen3-4b.ps1'))
    }
    foreach ($entry in $cases.GetEnumerator()) {
        if (Test-Path -LiteralPath $env:CMD_TEST_LOG) { Remove-Item -LiteralPath $env:CMD_TEST_LOG }
        $arguments = @(switch ($entry.Key) {
            'setup.cmd' { @('-SkipEmbedding') }
            'restore.cmd' { @('--target-database', 'test_db', '--confirm-empty') }
            default { @() }
        })
        & (Join-Path $scriptDir $entry.Key) @arguments | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "$($entry.Key) failed with exit code $LASTEXITCODE" }
        $log = Get-Content -LiteralPath $env:CMD_TEST_LOG -Raw
        foreach ($expected in $entry.Value) {
            if (-not $log.Contains($expected)) { throw "$($entry.Key) did not pass $expected; got $log" }
        }
        if ($entry.Key -ne 'deploy-qwen3-4b.cmd') {
            foreach ($line in ($log -split "`n" | Where-Object { $_ })) {
                if (($line -split '\|', 2)[0] -ne $fixture) { throw "$($entry.Key) did not set the project root as working directory" }
            }
        }
        Write-Output "PASS $($entry.Key)"
    }
    $env:CMD_TEST_EXIT = '7'
    & (Join-Path $scriptDir 'start.cmd') | Out-Null
    if ($LASTEXITCODE -eq 0) { throw 'start.cmd hid the failure exit code' }
    Write-Output 'PASS failure exit code'
} finally {
    $env:PATH = $oldPath
    $env:ENOKI_NO_PAUSE = $oldPause
    $env:ENOKI_NO_BROWSER = $oldBrowser
    $env:CMD_TEST_LOG = $oldLog
    $env:CMD_TEST_EXIT = $oldExit
    if ((Test-Path -LiteralPath $fixture) -and $fixture.StartsWith($parent + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $fixture -Recurse -Force
    }
}
