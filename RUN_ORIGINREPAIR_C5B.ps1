$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C5B heterogeneous randomized benchmark checkpoint ==="

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run SETUP_ORIGINREPAIR.ps1 first."
}

Write-Host "Running full regression suite before the 80-scenario heterogeneous benchmark..."
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$out = "results/c5b_heterogeneous_main_v080"
if (Test-Path (Join-Path $PSScriptRoot $out)) {
    throw "Refusing to overwrite $out. Preserve any partial/completed run as evidence; use a new versioned directory after diagnosis if retry is required."
}

Write-Host ""
Write-Host "Starting C5B: 80 structurally heterogeneous scenarios, six methods, 10 paired seeds, random DAGs up to 16 brokers/100 publishers." -ForegroundColor Cyan
Write-Host "This stage is designed to remove the fixed-structure-across-seeds limitation of C5A before 250/500-publisher scale runs." -ForegroundColor Cyan
Write-Host "The script writes durable partial tables after every scenario and prints a live ETA." -ForegroundColor Cyan

& $python -m experiments.run_c5b_heterogeneous --out $out
exit $LASTEXITCODE
