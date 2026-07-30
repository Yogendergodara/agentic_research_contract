# Build all production container images using Podman from the repository root.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root

Write-Host "Building Production Container Images with Podman..." -ForegroundColor Cyan

Write-Host "`n[1/7] Building retrieval-mcp / db-migrate base image..." -ForegroundColor Yellow
podman build -t retrieval-mcp -t infra_retrieval-mcp -t infra_db-migrate -f infra/Dockerfile .

Write-Host "`n[2/7] Building crawler-worker / crawler-beat image..." -ForegroundColor Yellow
podman build -t crawler-worker -t infra_crawler-worker -t infra_crawler-beat -f infra/Dockerfile.crawler .

Write-Host "`n[3/7] Building legal-ai-platform (Gateway)..." -ForegroundColor Yellow
podman build -t legal-ai-platform -t infra_legal-ai-platform -f infra/Dockerfile.platform .

Write-Host "`n[4/7] Building document-mcp..." -ForegroundColor Yellow
podman build -t document-mcp -t infra_document-mcp -f infra/Dockerfile.document .

Write-Host "`n[5/7] Building reasoning-mcp..." -ForegroundColor Yellow
podman build -t reasoning-mcp -t infra_reasoning-mcp -f legal_ai_reasoning/Dockerfile legal_ai_reasoning

Write-Host "`n[6/7] Building Java backend..." -ForegroundColor Yellow
podman build -t legalai-java-backend -t infra_java-backend -f client/legalai-backend/Dockerfile client/legalai-backend

Write-Host "`n[7/7] Building Frontend UI..." -ForegroundColor Yellow
podman build -t legalai-frontend -t infra_frontend -f client/legalai-frontend/Dockerfile client/legalai-frontend

Write-Host "`nAll container images built and tagged successfully!" -ForegroundColor Green
Write-Host "You can now run: podman-compose -f infra/docker-compose.yml up -d --no-build" -ForegroundColor Green
