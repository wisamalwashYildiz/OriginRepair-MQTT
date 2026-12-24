$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C4B generated real Mosquitto checkpoint ==="

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run SETUP_ORIGINREPAIR.ps1 first."
}

$mosq = $null
if ($env:ORIGINREPAIR_MOSQUITTO -and (Test-Path $env:ORIGINREPAIR_MOSQUITTO)) {
    $mosq = $env:ORIGINREPAIR_MOSQUITTO
}
if (-not $mosq) {
    $cmd = Get-Command mosquitto.exe -ErrorAction SilentlyContinue
    if ($cmd) { $mosq = $cmd.Source }
}
if (-not $mosq) {
    $common = @(
        "C:\Program Files\mosquitto\mosquitto.exe",
        "C:\Program Files\Mosquitto\mosquitto.exe",
        "C:\Program Files (x86)\mosquitto\mosquitto.exe"
    )
    foreach ($candidate in $common) {
        if (Test-Path $candidate) { $mosq = $candidate; break }
    }
}
if (-not $mosq) {
    throw "Eclipse Mosquitto was not found. C4A previously required Mosquitto 2.x; restore that installation before C4B."
}

$env:ORIGINREPAIR_MOSQUITTO = $mosq
Write-Host "Mosquitto: $mosq"
Write-Host "Running full regression suite before the 100-scenario real-broker replay..."

& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$out = "results/c4b_mosquitto_generated_v060"
if (Test-Path (Join-Path $PSScriptRoot $out)) {
    throw "Refusing to overwrite $out. Preserve any partial/completed run as evidence; use a new versioned directory after diagnosis if retry is required."
}

Write-Host ""
Write-Host "Starting C4B. Expected order: 100 scenarios, 200 fresh broker deployments, 400 flow decisions." -ForegroundColor Cyan
Write-Host "The script prints elapsed time and ETA after every completed scenario." -ForegroundColor Cyan

& $python -m experiments.run_c4b_mosquitto_generated --out $out --mosquitto $mosq --timeout 1.25
exit $LASTEXITCODE
