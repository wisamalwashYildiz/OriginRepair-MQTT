$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "=== OriginRepair-MQTT v1.0 final experimental evidence freeze ==="
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment Python not found at $Python"
}
$env:PYTHONHASHSEED = "0"

Write-Host "Running the complete regression suite before freezing evidence..."
& $Python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Regression suite failed; refusing to freeze." }

$Out = "results/FREEZE_v100"
$Zip = "results/OriginRepair-MQTT-FREEZE_v100.zip"
if ((Test-Path $Out) -or (Test-Path $Zip)) {
    throw "Refusing to overwrite an existing final freeze. Archive/rename it only if you intentionally need a new freeze version."
}

& $Python -m experiments.run_final_freeze --out $Out --zip $Zip
if ($LASTEXITCODE -ne 0) { throw "Final evidence consolidation failed." }
