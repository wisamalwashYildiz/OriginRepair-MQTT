$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C3 solver-correctness checkpoint ==="

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    throw "Missing .venv. Run SETUP_ORIGINREPAIR.ps1 first."
}

& .\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& .\.venv\Scripts\python.exe -m experiments.run_m1_repair --out results/m1_repair_v04
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& .\.venv\Scripts\python.exe -m experiments.run_c2_hypothesis --out results/c2_hypothesis_v04
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& .\.venv\Scripts\python.exe -m experiments.run_c3_solver_correctness --out results/c3_solver_correctness
exit $LASTEXITCODE
