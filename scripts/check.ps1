# Runs the project quality checks used in completion reports:
#   ruff lint, ruff format check, pytest with coverage, then wall-clock budget tests
#   (marker `timing`) without coverage, because coverage tracing distorts timings.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\check.ps1
$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)

$results = [ordered]@{}

Write-Host "== ruff check ==" -ForegroundColor Cyan
uv run ruff check .
$results["ruff check"] = $LASTEXITCODE

Write-Host "== ruff format --check ==" -ForegroundColor Cyan
uv run ruff format --check .
$results["ruff format"] = $LASTEXITCODE

Write-Host "== pytest ==" -ForegroundColor Cyan
uv run pytest -q --cov=jarvis --cov-report=term-missing -m "not timing"
$results["pytest"] = $LASTEXITCODE

Write-Host "== pytest timing (no coverage) ==" -ForegroundColor Cyan
uv run pytest -q -s -m timing -rs
$results["pytest timing"] = $LASTEXITCODE

Write-Host ""
Write-Host "== summary ==" -ForegroundColor Cyan
$failed = $false
foreach ($k in $results.Keys) {
    $status = if ($results[$k] -eq 0) { "PASS" } else { "FAIL (exit $($results[$k]))"; $failed = $true }
    Write-Host ("{0,-14} {1}" -f $k, $status)
}
if ($failed) { exit 1 } else { exit 0 }
