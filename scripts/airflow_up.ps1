# Build the Airflow image (first time: ~10 min) and start the whole platform.
# Run from the repo root:  .\scripts\airflow_up.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path .env)) { Copy-Item .env.example .env }

docker compose build
if ($LASTEXITCODE -ne 0) { throw "image build failed" }

docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

Write-Host "Waiting for the Airflow API server..."
for ($i = 0; $i -lt 90; $i++) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:8080/api/v2/monitor/health
        if ($r.StatusCode -eq 200) { break }
    } catch { Start-Sleep -Seconds 2 }
}
if ($i -ge 90) { throw "Airflow did not answer on http://localhost:8080 after 3 minutes" }

Write-Host "Checking the DAGs inside the image..."
docker compose exec airflow-scheduler airflow dags list-import-errors
docker compose exec airflow-scheduler airflow dags list --output table
# The pipeline env must import only its own packages, have osm2pgsql, and reach the DB
docker compose exec airflow-scheduler bash -c '$SB_PYTHON -m stroller_buddy.envcheck && $SB_PYTHON -m stroller_buddy.db check'
if ($LASTEXITCODE -ne 0) { throw "pipeline env check failed" }

Write-Host ""
Write-Host "Airflow is up: http://localhost:8080 (no login, local only)."
Write-Host "DAGs start paused: unpause sb_weather first, it is the fastest to see working."
