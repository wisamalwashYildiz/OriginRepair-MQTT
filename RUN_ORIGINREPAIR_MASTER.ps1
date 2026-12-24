$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONHASHSEED = "0"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "ERROR: .venv not found. Run .\SETUP_ORIGINREPAIR.ps1 first." -ForegroundColor Red
    exit 1
}

& $python .\ORIGINREPAIR_MASTER_RUN.py
exit $LASTEXITCODE
