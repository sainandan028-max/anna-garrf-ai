$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$NextGenDir = Split-Path -Parent $ScriptDir
Set-Location $NextGenDir

Write-Host "Starting Prof. GARRF-Anna NextGen on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
