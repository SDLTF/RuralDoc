param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$runtimePath = Join-Path $projectRoot 'var'
$pidPath = Join-Path $runtimePath 'workbench.pid'
$appUrl = 'http://127.0.0.1:8765/workbench'

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Create .venv with Python 3.13, then install requirements-demo.txt first. See DEMO.md.'
}
New-Item -ItemType Directory -Force -Path $runtimePath | Out-Null
$ready = $false
try {
    $info = Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/bootstrap' -TimeoutSec 2
    $ready = $null -ne $info.scenarios -and $null -ne $info.thinking
} catch {}
if (-not $ready) {
    $occupied = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    if ($occupied) { throw 'Port 8765 is used by another application. Stop it or run uvicorn on another port.' }
    $server = Start-Process -FilePath $pythonPath -ArgumentList @(
        '-m', 'uvicorn', 'app.server:app', '--host', '127.0.0.1', '--port', '8765'
    ) -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $runtimePath 'server.out.log') `
        -RedirectStandardError (Join-Path $runtimePath 'server.err.log')
    Set-Content -LiteralPath $pidPath -Value $server.Id -Encoding ascii
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $info = Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/bootstrap' -TimeoutSec 1
            if ($null -ne $info.scenarios) { $ready = $true; break }
        } catch {}
        $server.Refresh()
        if ($server.HasExited) { throw 'Server did not start. Read var/server.err.log.' }
        Start-Sleep -Milliseconds 300
    }
    if (-not $ready) { throw 'Server startup timed out. Read var/server.err.log.' }
}
if (-not $NoBrowser) { Start-Process $appUrl }
Write-Output "MedRAGPlus is ready: $appUrl"
