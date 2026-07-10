$ErrorActionPreference = "Stop"
# 脚本位于 scripts/ 目录，回退一层到项目根再进 backend
$RepoRoot = Split-Path $PSScriptRoot -Parent
$backendDir = Join-Path $RepoRoot "backend"
Set-Location $backendDir

Write-Host "=== Vehicle Error Viz ===" -ForegroundColor Cyan
Write-Host "Backend dir: $backendDir"

Write-Host ""
Write-Host "[1/3] Checking Python..." -ForegroundColor Yellow
python --version
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Python not found" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host ""
Write-Host "[2/3] Installing dependencies..." -ForegroundColor Yellow
python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: pip install failed" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host ""
Write-Host "[3/3] Starting server..." -ForegroundColor Yellow
Write-Host "  Local: http://127.0.0.1:8888" -ForegroundColor Green
Write-Host "  LAN:   http://your-lan-ip:8888" -ForegroundColor Green
Write-Host "  Stop:  Ctrl+C" -ForegroundColor Green
Write-Host ""

$env:PYTHONUTF8 = "1"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8888

Write-Host ""
Write-Host "Server stopped."
Read-Host "Press Enter to close"
