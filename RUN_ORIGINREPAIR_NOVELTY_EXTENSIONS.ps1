$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot
$env:PYTHONHASHSEED = "0"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Project virtual environment not found at $python. Do not recreate the project; use the existing .venv from OriginRepair-MQTT."
}

$freeze = Join-Path $PSScriptRoot "results\FREEZE_v100"
if (-not (Test-Path $freeze)) {
    throw "Authoritative FREEZE_v100 was not found at $freeze. The v1.1 extension intentionally derives from the frozen evidence and will not run without it."
}

$out = Join-Path $PSScriptRoot "results\novelty_extensions_v110"
if (Test-Path $out) {
    throw "Refusing to overwrite $out. Preserve completed evidence; rename/archive the directory before a fresh rerun."
}

Write-Host "=== OriginRepair-MQTT v1.1 post-freeze novelty extensions ==="
Write-Host "FREEZE_v100 remains read-only. This stage adds ORF/slack diagnostics, evidence certificates, and concrete Mosquitto ACL patch artifacts."
Write-Host ""
Write-Host "Running the complete regression suite first..."
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Regression suite failed. Novelty extensions were not executed." }

Write-Host ""
Write-Host "Running post-freeze extension analysis..."
& $python -m experiments.run_novelty_extensions --out "results/novelty_extensions_v110" --freeze "results/FREEZE_v100"
if ($LASTEXITCODE -ne 0) { throw "Novelty-extension analysis failed." }

Write-Host ""
Write-Host "Stage 11 completed. FREEZE_v100 was not modified."
Write-Host "New evidence: $out"
