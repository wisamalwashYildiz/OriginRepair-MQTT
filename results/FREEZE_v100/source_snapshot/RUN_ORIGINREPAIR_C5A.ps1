$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C5A medium main benchmark checkpoint ==="

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run SETUP_ORIGINREPAIR.ps1 first."
}

Write-Host "Running full regression suite before the 100-scenario synthetic benchmark..."
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$out = "results/c5a_medium_main_v070"
if (Test-Path (Join-Path $PSScriptRoot $out)) {
    throw "Refusing to overwrite $out. Preserve any partial/completed run as evidence; use a new versioned directory after diagnosis if retry is required."
}

Write-Host ""
Write-Host "Starting C5A: 100 scenarios, six methods, 10 paired seeds, up to 16 brokers and 100 publishers." -ForegroundColor Cyan
Write-Host "The script writes durable partial tables after every scenario and prints a live ETA." -ForegroundColor Cyan

& $python -m experiments.run_c5a_main_benchmark --out $out
exit $LASTEXITCODE
