$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Missing .venv. Run SETUP_ORIGINREPAIR.ps1 first." }
Write-Host "=== OriginRepair-MQTT C2 controlled hypothesis pilot ==="
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m experiments.run_m1_repair --out results/m1_repair_v03
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m experiments.run_c2_hypothesis --out results/c2_hypothesis
exit $LASTEXITCODE
