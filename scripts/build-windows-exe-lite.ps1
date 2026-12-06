param(
    [switch]$SkipBackendBuild,
    [switch]$SkipFrontendBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

Write-Host "=== AutoReel Studio Lite Windows .exe Build Pipeline ===" -ForegroundColor Cyan

# 1. Verify bundled FFmpeg binaries
$FfmpegExe = Join-Path $RepoRoot "build-assets\bin\ffmpeg.exe"
$FfprobeExe = Join-Path $RepoRoot "build-assets\bin\ffprobe.exe"
if (-not (Test-Path $FfmpegExe) -or -not (Test-Path $FfprobeExe)) {
    throw "Thieu ffmpeg.exe hoac ffprobe.exe trong build-assets\bin\. Hay copy 2 file nay vao build-assets\bin\ truoc khi dong goi."
}
Write-Host "[OK] Bundled FFmpeg & FFprobe found in build-assets\bin\" -ForegroundColor Green

# 2. Build PyInstaller Backend (.exe onedir)
if (-not $SkipBackendBuild) {
    Write-Host "[1/3] Building Python FastAPI backend via PyInstaller..." -ForegroundColor Yellow
    Push-Location (Join-Path $RepoRoot "backend")
    try {
        & ".\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean "anhtonton-backend.spec"
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller build failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
    Write-Host "[OK] Backend built: backend\dist\anhtonton-backend\anhtonton-backend.exe" -ForegroundColor Green
} else {
    Write-Host "[SKIP] Skipping backend PyInstaller build." -ForegroundColor DarkGray
}

# 3. Build Frontend (Vite + Electron TS)
if (-not $SkipFrontendBuild) {
    Write-Host "[2/3] Building Frontend (React + Vite + Electron TS)..." -ForegroundColor Yellow
    & npm --prefix frontend run typecheck
    if ($LASTEXITCODE -ne 0) { throw "Frontend typecheck failed" }
    & npm --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    Write-Host "[OK] Frontend build succeeded." -ForegroundColor Green
} else {
    Write-Host "[SKIP] Skipping frontend build." -ForegroundColor DarkGray
}

# 4. Package NSIS Installer via electron-builder (Lite config)
Write-Host "[3/3] Packaging Windows Installer (Lite .exe) via electron-builder..." -ForegroundColor Yellow
Push-Location (Join-Path $RepoRoot "frontend")
try {
    & ".\node_modules\.bin\electron-builder.cmd" --win --x64 --config electron-builder.lite.yml
    if ($LASTEXITCODE -ne 0) {
        throw "electron-builder failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$Installer = Get-ChildItem -Path (Join-Path $RepoRoot "release") -Filter "AutoReel-Studio-Lite-Setup-*.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($Installer) {
    $SizeMB = [math]::Round($Installer.Length / 1MB, 1)
    Write-Host "=== BUILD HOAN TAT ===" -ForegroundColor Green
    Write-Host "File cai dat: $($Installer.FullName) ($SizeMB MB)" -ForegroundColor Cyan
} else {
    Write-Host "Build hoan tat! Kiem tra thu muc release\" -ForegroundColor Green
}
