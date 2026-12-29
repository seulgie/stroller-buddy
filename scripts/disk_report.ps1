# Read-only: shows what stroller-buddy uses on disk. Deletes nothing.
#   cd C:\dev\stroller-buddy
#   .\scripts\disk_report.ps1

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot

function Size-Of($path) {
    if (-not (Test-Path $path)) { return 0 }
    (Get-ChildItem $path -Recurse -File -Force -ErrorAction SilentlyContinue |
        Measure-Object Length -Sum).Sum
}
function Fmt($bytes) { "{0,8:N2} GB" -f ($bytes / 1GB) }

Write-Host "`n== 1. Repo folders ==" -ForegroundColor Cyan
foreach ($p in "data\raw", "notebooks", "dbt\target", "dbt\logs", "logs", ".pytest_cache") {
    Write-Host ("{0}  {1}" -f (Fmt (Size-Of (Join-Path $repo $p))), $p)
}

Write-Host "`n== 2. Raw snapshots per source (newest first) ==" -ForegroundColor Cyan
Get-ChildItem (Join-Path $repo "data\raw") -Directory -ErrorAction SilentlyContinue | ForEach-Object {
    $source = $_
    $snaps = Get-ChildItem $source.FullName -Directory -Filter "fetched_at=*" | Sort-Object Name -Descending
    if ($snaps) {
        $i = 0
        foreach ($s in $snaps) {
            $tag = if ($i -eq 0) { "keep (latest)" } else { "older" }
            Write-Host ("{0}  {1}\{2}  [{3}]" -f (Fmt (Size-Of $s.FullName)), $source.Name, $s.Name, $tag)
            $i++
        }
    } else {
        Write-Host ("{0}  {1}  [cache, not a snapshot]" -f (Fmt (Size-Of $source.FullName)), $source.Name)
    }
}

Write-Host "`n== 3. Databases inside the Docker container ==" -ForegroundColor Cyan
docker exec stroller-buddy-db psql -U sb -d stroller_buddy -At -F "  " -c `
  "select pg_size_pretty(pg_database_size(datname)), datname from pg_database where datname like 'stroller%' order by 2"
Write-Host "-- biggest tables in stroller_buddy:"
docker exec stroller-buddy-db psql -U sb -d stroller_buddy -At -F "  " -c `
  "select pg_size_pretty(pg_total_relation_size(c.oid)), n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind = 'r' and n.nspname not in ('pg_catalog','information_schema') order by pg_total_relation_size(c.oid) desc limit 8"

Write-Host "`n== 4. Docker (images, volumes, build cache) ==" -ForegroundColor Cyan
docker system df

Write-Host "`n== 5. Docker Desktop disk file on C: (only shrinks when compacted) ==" -ForegroundColor Cyan
Get-ChildItem "$env:LOCALAPPDATA\Docker\wsl" -Recurse -Filter *.vhdx -ErrorAction SilentlyContinue |
    ForEach-Object { Write-Host ("{0}  {1}" -f (Fmt $_.Length), $_.FullName) }

Write-Host "`n== 6. Conda ==" -ForegroundColor Cyan
$condaBase = (conda info --base) 2>$null
if ($condaBase) {
    Write-Host ("{0}  {1}" -f (Fmt (Size-Of (Join-Path $condaBase "pkgs"))), "conda package cache (pkgs)")
    Write-Host ("{0}  {1}" -f (Fmt (Size-Of (Join-Path $condaBase "envs\stroller-buddy"))), "env stroller-buddy (keep for v1.1)")
}
Write-Host ("{0}  {1}" -f (Fmt (Size-Of "$env:LOCALAPPDATA\pip\Cache")), "pip cache")
Write-Host ""