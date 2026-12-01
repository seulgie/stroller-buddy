# Create (or update) the conda env from environment.yml, then run the unit tests.
# Run from the repo root:  .\scripts\setup_env.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$envName = "stroller-buddy"
$exists = conda env list | Select-String -Pattern "^\s*$envName\s"

if ($exists) {
    Write-Host "Updating conda env '$envName'..."
    conda env update -n $envName -f environment.yml --prune
} else {
    Write-Host "Creating conda env '$envName'..."
    conda env create -f environment.yml
}
if ($LASTEXITCODE -ne 0) { throw "conda failed (exit $LASTEXITCODE)" }

Write-Host "Running unit tests..."
conda run -n $envName --no-capture-output python -m pytest -q
# Exit code 5 = no tests collected (fine before the first test file exists)
if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 5) { throw "tests failed" }

Write-Host "Done. Next: conda activate $envName"
