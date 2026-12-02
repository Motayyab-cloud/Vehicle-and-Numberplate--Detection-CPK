# One command to run KST on the KST laptop:  .\start.ps1
#   1. Postgres in Docker (waits until healthy)   2. database migrations
#   3. builds the React UI if needed              4. backend + UI on http://localhost:8080
# Flags:  -Rebuild  rebuild the UI   ·   -Lan  listen on 0.0.0.0 (other PCs can open the UI)
param([switch]$Rebuild, [switch]$Lan)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .env)) { throw ".env is missing: copy .env.example to .env and set the passwords" }
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv: see README.md > Setup" }

Write-Host "Starting Postgres (Docker)..."
docker compose up -d db | Out-Null
if ($LASTEXITCODE -ne 0) { throw "docker compose failed: is Docker Desktop running?" }
for ($i = 0; $i -lt 60; $i++) {
    $h = docker inspect -f "{{.State.Health.Status}}" kst-postgres 2>$null
    if ($h -eq "healthy") { break }
    Start-Sleep -Seconds 1
}
if ($h -ne "healthy") { throw "Postgres did not become healthy (docker logs kst-postgres)" }

Write-Host "Migrating the database..."
Push-Location backend
& "..\$py" -m alembic upgrade head
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { throw "alembic upgrade failed" }

if ($Rebuild -or -not (Test-Path frontend\dist\index.html)) {
    Write-Host "Building the UI..."
    Push-Location frontend
    if (-not (Test-Path node_modules)) { npm ci }
    npm run build
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { throw "UI build failed" }
}

$hostAddr = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
Write-Host "KST: http://localhost:8080   (API docs: /api/docs)"
& $py -m uvicorn backend.app.main:app --host $hostAddr --port 8080 --workers 1
