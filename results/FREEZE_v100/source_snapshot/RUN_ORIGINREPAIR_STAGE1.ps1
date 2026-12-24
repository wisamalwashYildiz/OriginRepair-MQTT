$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONHASHSEED = "0"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "ERROR: .venv not found. Run .\SETUP_ORIGINREPAIR.ps1 first." -ForegroundColor Red
    exit 1
}

Write-Host "=== OriginRepair-MQTT Stage 1 semantic regression ===" -ForegroundColor Cyan
& $python -m pytest -q tests/test_topic_matching.py tests/test_authorization.py tests/test_bridge_mapping.py tests/test_delivery.py tests/test_serialization.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $python -m experiments.run_microcases --out results/microcases
exit $LASTEXITCODE
