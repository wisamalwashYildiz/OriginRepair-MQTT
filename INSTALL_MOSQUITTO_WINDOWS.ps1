$ErrorActionPreference = "Stop"
Write-Host "=== OriginRepair-MQTT Mosquitto Windows setup (v2.1.2 pinned) ==="

$MosquittoVersion = "2.1.2"
$InstallerName = "mosquitto-$MosquittoVersion-install-windows-x64.exe"
$OfficialUrl = "https://mosquitto.org/files/binary/win64/$InstallerName"
$ExpectedBytes = 27068694
$DownloadDir = Join-Path $env:TEMP "OriginRepair-MQTT"
$InstallerPath = Join-Path $DownloadDir $InstallerName

function Find-Mosquitto {
    $candidates = @(
        "C:\Program Files\mosquitto\mosquitto.exe",
        "C:\Program Files\Mosquitto\mosquitto.exe",
        "C:\Program Files (x86)\mosquitto\mosquitto.exe",
        "C:\Program Files (x86)\Mosquitto\mosquitto.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    $cmd = Get-Command mosquitto.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

$existing = Find-Mosquitto
if ($existing) {
    Write-Host "Mosquitto already installed: $existing" -ForegroundColor Green
    & $existing -h 2>&1 | Select-Object -First 3
    exit 0
}

# Prefer winget when it exists, but do not require it.
$winget = Get-Command winget.exe -ErrorAction SilentlyContinue
if ($winget) {
    Write-Host "winget detected. Trying EclipseFoundation.Mosquitto $MosquittoVersion..."
    & $winget.Source install --id EclipseFoundation.Mosquitto --exact --version $MosquittoVersion --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -eq 0) {
        Start-Sleep -Seconds 2
        $installed = Find-Mosquitto
        if ($installed) {
            Write-Host "Mosquitto installed: $installed" -ForegroundColor Green
            & $installed -h 2>&1 | Select-Object -First 3
            Write-Host "Now run: .\RUN_ORIGINREPAIR_C4A.ps1" -ForegroundColor Cyan
            exit 0
        }
    }
    Write-Host "winget path did not complete successfully. Falling back to the official Eclipse Mosquitto installer." -ForegroundColor Yellow
} else {
    Write-Host "winget is not available. Using the official Eclipse Mosquitto installer directly." -ForegroundColor Yellow
}

New-Item -ItemType Directory -Force -Path $DownloadDir | Out-Null

if (Test-Path $InstallerPath) {
    $existingBytes = (Get-Item $InstallerPath).Length
    if ($existingBytes -ne $ExpectedBytes) {
        Write-Host "Removing an incomplete/incorrect cached installer ($existingBytes bytes)." -ForegroundColor Yellow
        Remove-Item -Force $InstallerPath
    }
}

if (-not (Test-Path $InstallerPath)) {
    Write-Host "Downloading official Eclipse Mosquitto $MosquittoVersion x64 installer..."
    Write-Host "Source: $OfficialUrl"

    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    } catch {
        # Modern PowerShell/.NET already negotiates a suitable TLS version.
    }

    try {
        Invoke-WebRequest -Uri $OfficialUrl -OutFile $InstallerPath -UseBasicParsing
    } catch {
        $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
        if (-not $curl) {
            throw "Automatic download failed and curl.exe is unavailable. Download $InstallerName manually from https://mosquitto.org/download/ and run it, then rerun C4A. Original error: $($_.Exception.Message)"
        }
        Write-Host "Invoke-WebRequest failed; retrying with curl.exe..." -ForegroundColor Yellow
        & $curl.Source -L --fail --retry 3 --output $InstallerPath $OfficialUrl
        if ($LASTEXITCODE -ne 0) {
            throw "curl.exe could not download the official Mosquitto installer."
        }
    }
}

$downloadedBytes = (Get-Item $InstallerPath).Length
if ($downloadedBytes -ne $ExpectedBytes) {
    throw "Downloaded installer size is $downloadedBytes bytes, expected $ExpectedBytes bytes for the pinned official 2.1.2 x64 installer. Delete '$InstallerPath' and retry, or install manually from https://mosquitto.org/download/."
}

$sha256 = (Get-FileHash -Path $InstallerPath -Algorithm SHA256).Hash
Write-Host "Downloaded installer: $InstallerPath"
Write-Host "Size: $downloadedBytes bytes"
Write-Host "SHA-256: $sha256"

# Authenticode is an additional integrity signal. Do not reject solely because a
# Windows trust store is offline/outdated; the download is pinned to the official
# HTTPS URL and exact published file size above.
try {
    $sig = Get-AuthenticodeSignature -FilePath $InstallerPath
    Write-Host "Authenticode status: $($sig.Status)"
    if ($sig.SignerCertificate) {
        Write-Host "Signer: $($sig.SignerCertificate.Subject)"
    }
    if ($sig.Status -ne "Valid") {
        Write-Host "WARNING: Windows did not report a Valid Authenticode status. If SmartScreen also warns that the publisher cannot be verified, cancel and install manually from mosquitto.org." -ForegroundColor Yellow
    }
} catch {
    Write-Host "Authenticode check unavailable: $($_.Exception.Message)" -ForegroundColor Yellow
}

Write-Host "Installing Mosquitto silently. Windows may show one UAC approval prompt." -ForegroundColor Cyan
try {
    $proc = Start-Process -FilePath $InstallerPath -ArgumentList "/S" -Verb RunAs -Wait -PassThru
} catch {
    throw "Mosquitto installation was not started. If a UAC prompt appeared, approve it and rerun this script. Error: $($_.Exception.Message)"
}

if ($proc.ExitCode -ne 0) {
    throw "Mosquitto installer exited with code $($proc.ExitCode)."
}

Start-Sleep -Seconds 3
$installed = Find-Mosquitto
if (-not $installed) {
    throw "The installer completed but mosquitto.exe was not found in the expected locations. Check Windows Apps/Installed Apps for Eclipse Mosquitto, then rerun this script."
}

# C4A launches isolated brokers with generated configurations. Stop the optional
# machine service if the installer enabled it so it cannot interfere with replay.
$service = Get-Service -Name mosquitto -ErrorAction SilentlyContinue
if ($service -and $service.Status -eq "Running") {
    try {
        Stop-Service -Name mosquitto -Force -ErrorAction Stop
        Write-Host "Stopped the default Mosquitto Windows service; C4A will launch isolated broker processes." -ForegroundColor DarkGray
    } catch {
        Write-Host "Could not stop the default Mosquitto service. C4A uses separate ports, so continue unless the replay reports a port conflict." -ForegroundColor Yellow
    }
}

Write-Host "Mosquitto installed successfully: $installed" -ForegroundColor Green
& $installed -h 2>&1 | Select-Object -First 3
Write-Host ""
Write-Host "Installation checkpoint: PASS" -ForegroundColor Green
Write-Host "Now run: .\RUN_ORIGINREPAIR_C4A.ps1" -ForegroundColor Cyan
