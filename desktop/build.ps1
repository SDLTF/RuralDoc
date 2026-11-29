param([switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    if (-not (Test-Path '.venv-desktop/Scripts/python.exe')) { py -3.13 -m venv .venv-desktop; if ($LASTEXITCODE) { throw 'Python environment failed' } }
    if (-not $SkipInstall) {
        & .venv-desktop/Scripts/python.exe -m pip install -r requirements-desktop-lock.txt
        if ($LASTEXITCODE) { throw 'Python dependencies failed' }
        Push-Location desktop
        try {
            npm ci --no-audit --no-fund
            if ($LASTEXITCODE) { throw 'Node dependencies failed' }
            if (-not (Test-Path 'node_modules/electron/dist/electron.exe')) { node node_modules/electron/install.js; if ($LASTEXITCODE) { throw 'Electron download failed' } }
        } finally { Pop-Location }
    }
    & .venv-desktop/Scripts/python.exe desktop/make_assets.py
    if ($LASTEXITCODE) { throw 'Asset preparation failed' }
    node --test desktop/tests/*.test.cjs
    if ($LASTEXITCODE) { throw 'Shell checks failed' }
    & .venv-desktop/Scripts/python.exe -m PyInstaller desktop/service.spec --distpath build/desktop-backend --workpath build/pyinstaller --noconfirm
    if ($LASTEXITCODE) { throw 'Service packaging failed' }
    Push-Location desktop
    try { npm run dist; if ($LASTEXITCODE) { throw 'Installer build failed' } } finally { Pop-Location }
    $releaseVersion = (Get-Content desktop/package.json -Raw | ConvertFrom-Json).version
    $releaseDir = Join-Path $repoRoot "releases/windows/$releaseVersion"
    Copy-Item -LiteralPath 'docs/windows/使用指南.html' -Destination $releaseDir
    Copy-Item -LiteralPath 'docs/windows/THIRD-PARTY-NOTICES.txt' -Destination $releaseDir
    $hashLines = Get-ChildItem -LiteralPath $releaseDir -File | Where-Object { $_.Extension -in '.exe','.zip' } | ForEach-Object { "{0}  {1}" -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $_.Name }
    $hashLines | Set-Content -LiteralPath (Join-Path $releaseDir 'SHA256SUMS.txt') -Encoding utf8
    Write-Output "Release artifacts: $releaseDir"
} finally { Pop-Location }
