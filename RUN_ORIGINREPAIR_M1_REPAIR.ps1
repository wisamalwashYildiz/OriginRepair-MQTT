$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$env:PYTHONHASHSEED = "0"
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment not found. Run .\SETUP_ORIGINREPAIR.ps1 first."
}

Write-Host "=== OriginRepair-MQTT M1 origin-repair pilot ==="
& $Python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $Python -m experiments.run_m1_repair --out results/m1_repair
exit $LASTEXITCODE
