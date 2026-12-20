$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv\Scripts\Activate.ps1"
if (-not (Test-Path $venv)) { throw "Environnement Python absent : $venv" }
. $venv

$app = Join-Path $root "app"
$dist = Join-Path $app "dist"
if (-not (Test-Path (Join-Path $dist "index.html"))) {
    Push-Location $app
    npm.cmd run build
    Pop-Location
}

# Réutilise une instance compatible, sinon retire une ancienne instance
# `studio-sync serve` qui pourrait encore occuper le port avec un code obsolète.
$port = 8765
$listener = Get-NetTCPConnection -LocalAddress "127.0.0.1" -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    $compatible = $false
    try {
        $manifestProbe = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/manifest" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        $authProbe = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/auth/status" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        $compatible = ($manifestProbe.StatusCode -eq 200 -and $authProbe.StatusCode -eq 200)
    } catch {
        $compatible = $false
    }
    if ($compatible) {
        Start-Process "http://127.0.0.1:$port/"
        Write-Host "Studio Offline est déjà disponible sur http://127.0.0.1:$port/."
        exit 0
    }
    $listener | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
        Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 300
}

$server = Start-Process -FilePath (Join-Path $root ".venv\Scripts\python.exe") `
    -ArgumentList "-m", "studio_sync.cli", "serve", "--port", "$port" -WorkingDirectory (Join-Path $root "sync") `
    -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:$port/"
Write-Host "Studio Offline est disponible sur http://127.0.0.1:$port/ (PID $($server.Id))."
