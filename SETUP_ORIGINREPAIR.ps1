$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT deterministic setup ===" -ForegroundColor Cyan

if (-not (Test-Path ".venv")) {
    py -3.12 -m venv .venv
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "ERROR: Python 3.12 venv could not be created." -ForegroundColor Red
    exit 1
}

& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt

Write-Host "\nSetup complete. Running semantic checks + full M1 repair pilot now..." -ForegroundColor Green
& $python .\ORIGINREPAIR_MASTER_RUN.py
exit $LASTEXITCODE
