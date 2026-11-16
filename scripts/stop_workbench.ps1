$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pidPath = Join-Path $projectRoot 'var\workbench.pid'
if (-not (Test-Path -LiteralPath $pidPath)) {
    Write-Output 'No workbench process was started by the launcher.'
    exit 0
}
$serverId = [int](Get-Content -LiteralPath $pidPath -Raw).Trim()
$server = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId"
$expectedPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if ($server -and $server.ExecutablePath -eq $expectedPython -and
    $server.CommandLine -match 'uvicorn app.server:app --host 127.0.0.1 --port 8765') {
    Stop-Process -Id $serverId
    Write-Output 'MedRAGPlus stopped. Patient records remain in var/medragplus.db.'
} elseif ($server) {
    throw 'The recorded process belongs to another command; it was not stopped.'
}
Remove-Item -LiteralPath $pidPath
