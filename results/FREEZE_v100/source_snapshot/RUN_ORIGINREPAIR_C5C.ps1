$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C5C scale-stress checkpoint ==="

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run SETUP_ORIGINREPAIR.ps1 first."
}

Write-Host "Running full regression suite before the 40-case 250/500-publisher scale tier..."
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$out = "results/c5c_scale_stress_v091"
if (Test-Path (Join-Path $PSScriptRoot $out)) {
    throw "Refusing to overwrite $out. Preserve any partial/completed run as evidence; use a new versioned directory after diagnosis if retry is required."
}

Write-Host ""
Write-Host "Starting C5C: 40 scale cases, 10 seeds per profile, exact Proposed vs exact B4." -ForegroundColor Cyan
Write-Host "Scale: up to 32 brokers and 500 publishers. Each exact solver runs in a fresh process; peak RSS is sampled inside the actual Python solver worker (v0.9.1 memory fix)." -ForegroundColor Cyan
Write-Host "A 600-second per-solver watchdog prevents silent hangs; any timeout is recorded and fails the scale gate." -ForegroundColor Cyan
Write-Host "This can take substantially longer than C5B; keep the laptop plugged in and avoid sleep/hibernation." -ForegroundColor Cyan

& $python -m experiments.run_c5c_scale --out $out --timeout-sec 600
exit $LASTEXITCODE
