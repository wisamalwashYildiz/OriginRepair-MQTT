$ErrorActionPreference = "Stop"
$env:PYTHONHASHSEED = "0"

Write-Host "=== OriginRepair-MQTT C4A real Mosquitto hand-case checkpoint ==="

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
        "C:\Program Files (x86)\mosquitto\mosquitto.exe"
    )
    foreach ($candidate in $common) {
        if (Test-Path $candidate) { $mosq = $candidate; break }
    }
}
if (-not $mosq) {
    Write-Host ""
    Write-Host "Eclipse Mosquitto is not installed/found." -ForegroundColor Yellow
    Write-Host "Run this once, then rerun C4A:" -ForegroundColor Yellow
    Write-Host "  .\INSTALL_MOSQUITTO_WINDOWS.ps1" -ForegroundColor Cyan
    exit 3
}

$env:ORIGINREPAIR_MOSQUITTO = $mosq
Write-Host "Mosquitto: $mosq"

& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# Stage 5.3 authoritative retry directory. Never overwrite earlier diagnostic attempts.
$out = "results/c4a_mosquitto_handcases_v053"
if (Test-Path (Join-Path $PSScriptRoot $out)) {
    throw "Refusing to overwrite $out. Preserve it as evidence; use a new versioned run directory for another retry."
}

& $python -m experiments.run_c4a_mosquitto_handcases --out $out --mosquitto $mosq
exit $LASTEXITCODE
