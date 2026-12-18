# Start the local PostGIS database and check it is ready.
# Run from the repo root with the env active:
#   conda activate stroller-buddy
#   .\scripts\db_up.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# .env is optional: docker-compose.yml and db.py fall back to the same local defaults
if (-not (Test-Path .env) -and (Test-Path .env.example)) {
    Copy-Item .env.example .env
    Write-Host "Created .env from .env.example"
}

docker compose up -d db
if ($LASTEXITCODE -ne 0) { throw "docker compose failed: is Docker Desktop running?" }

Write-Host "Waiting for the database to be healthy..."
for ($i = 0; $i -lt 60; $i++) {
    $status = docker inspect -f "{{.State.Health.Status}}" stroller-buddy-db
    if ($status -eq "healthy") { break }
    Start-Sleep -Seconds 2
}
if ($status -ne "healthy") { throw "database not healthy after 2 minutes (status: $status)" }

python -m stroller_buddy.db check
if ($LASTEXITCODE -ne 0) { throw "database check failed" }
