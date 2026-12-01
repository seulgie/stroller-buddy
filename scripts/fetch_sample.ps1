# Download one raw snapshot of every HTTP source into data\raw\.
# Run from the repo root with the env active:
#   conda activate stroller-buddy
#   .\scripts\fetch_sample.ps1
# GTFS is about 140 MB, so the first run takes a minute or two.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

python -m stroller_buddy.ingest.fetch_raw --all
if ($LASTEXITCODE -ne 0) { throw "at least one source failed, see [FAIL] lines above" }

Write-Host ""
Write-Host "Snapshots:"
Get-ChildItem data\raw -Recurse -Filter _manifest.json | ForEach-Object { $_.Directory.FullName }
