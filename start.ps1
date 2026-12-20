$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root ".venv\Scripts\Activate.ps1"
if (-not (Test-Path $venv)) { throw "Environnement Python absent : $venv" }
. $venv

$app = Join-Path $root "app"
$dist = Join-Path $app "dist\index.html"
$sources = @(
    (Join-Path $app "src"),
    (Join-Path $app "index.html"),
    (Join-Path $app "package.json"),
    (Join-Path $app "vite.config.ts")
)
$rebuild = -not (Test-Path $dist)
if (-not $rebuild) {
    $distTime = (Get-Item $dist).LastWriteTimeUtc
    foreach ($source in $sources) {
        if (-not (Test-Path $source)) { continue }
        $newest = Get-Item $source
        if ($newest.PSIsContainer) {
            $newest = Get-ChildItem $source -Recurse -File | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
        }
        if ($newest -and $newest.LastWriteTimeUtc -gt $distTime) { $rebuild = $true; break }
    }
}
if ($rebuild) {
    Push-Location $app
    npm.cmd run build
    Pop-Location
}

$port = 8765
$listeners = Get-NetTCPConnection -LocalAddress "127.0.0.1" -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($listeners) {
    $listeners | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
        $processId = $_
        $command = (Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction SilentlyContinue).CommandLine
        if (-not $command -or $command -notmatch "studio_sync") {
            throw "Le port $port est occupé par un autre programme (PID $processId)."
        }
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 400
}

$server = Start-Process -FilePath (Join-Path $root ".venv\Scripts\python.exe") `
    -ArgumentList "-m", "studio_sync.cli", "serve", "--port", "$port" -WorkingDirectory (Join-Path $root "sync") `
    -PassThru -WindowStyle Hidden
$ready = $false
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    try {
        $probe = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/manifest" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($probe.StatusCode -eq 200) { $ready = $true; break }
    } catch {
        Start-Sleep -Milliseconds 250
    }
}
if (-not $ready) { throw "Studio Offline n'a pas démarré sur le port $port." }
Start-Process "http://127.0.0.1:$port/"
Write-Host "Studio Offline est disponible sur http://127.0.0.1:$port/ (PID $($server.Id))."
