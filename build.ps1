# Root build script for Legal AI Platform
param(
    [switch]$Start
)

$ErrorActionPreference = "Stop"

Write-Host "========== [1/3] Cleaning up old containers ==========" -ForegroundColor Cyan
podman stop -a 2>$null
podman rm -f -a 2>$null
podman pod rm -f -a 2>$null

Write-Host "`n========== [2/3] Building all production images ==========" -ForegroundColor Cyan
& "$PSScriptRoot/infra/scripts/build_podman_images.ps1"

if ($Start -or $PSCmdlet.MyInvocation.BoundParameters.ContainsKey("Start")) {
    Write-Host "`n========== [3/3] Starting Podman Stack ==========" -ForegroundColor Cyan
    podman-compose -f "$PSScriptRoot/infra/docker-compose.yml" up -d --no-build
} else {
    Write-Host "`nTo start the stack, run:" -ForegroundColor Green
    Write-Host "  podman-compose -f infra/docker-compose.yml up -d --no-build" -ForegroundColor Yellow
    Write-Host "Or run:" -ForegroundColor Green
    Write-Host "  .\build.ps1 -Start" -ForegroundColor Yellow
}
