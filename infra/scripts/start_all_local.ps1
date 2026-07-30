# Start the whole local stack detached, each service logging to infra/scripts/logs.
# Postgres must be reachable first (start_postgres_podman.ps1 handles that).
#
#   .\start_all_local.ps1            # start everything
#   .\start_all_local.ps1 -Status    # health-check only
#   .\start_all_local.ps1 -Stop      # kill everything this script started
param(
    [switch]$Status,
    [switch]$Stop,
    [switch]$SkipJava,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Infra = Split-Path -Parent $PSScriptRoot
$Root = Split-Path -Parent $Infra
$Venv = Join-Path $Root ".venv\Scripts\python.exe"
$LogDir = Join-Path $PSScriptRoot "logs"
$PidDir = Join-Path $PSScriptRoot "pids"
$LauncherDir = Join-Path $PSScriptRoot "launchers"

New-Item -ItemType Directory -Force -Path $LogDir, $PidDir, $LauncherDir | Out-Null

$Services = @(
    @{ Name = "document-mcp";  Port = 8003 },
    @{ Name = "reasoning-mcp"; Port = 8004 },
    @{ Name = "retrieval-mcp"; Port = 8001 },
    @{ Name = "gateway";       Port = 8080 },
    @{ Name = "java-backend";  Port = 8081 },
    @{ Name = "frontend";      Port = 3000 }
)

function Get-PortPids {
    param([int]$Port)
    $found = @()
    netstat -ano | Select-String ":$Port\s.*LISTENING" | ForEach-Object {
        $parts = ($_.Line -split '\s+') | Where-Object { $_ }
        if ($parts[-1] -match '^\d+$') { $found += [int]$parts[-1] }
    }
    return ($found | Select-Object -Unique)
}

function Stop-Port {
    param([int]$Port)
    foreach ($p in (Get-PortPids -Port $Port)) {
        Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 500
}

# Body is written to its own .ps1 file — passing multi-line script text through
# powershell -Command mangles every embedded quote.
function Start-Detached {
    param([string]$Name, [string]$Body)
    $launcher = Join-Path $LauncherDir "$Name.ps1"
    $prelude = @'
function Import-EnvFile([string]$Path) {
    if (-not (Test-Path $Path)) { return }
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $pair = $line.Split("=", 2)
            Set-Item -Path ("env:" + $pair[0].Trim()) -Value $pair[1]
        }
    }
}
'@
    Set-Content -Path $launcher -Value ($prelude + "`n" + $Body) -Encoding UTF8

    $out = Join-Path $LogDir "$Name.log"
    $err = Join-Path $LogDir "$Name.err.log"
    $proc = Start-Process -FilePath "powershell.exe" `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $launcher) `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $proc.Id | Set-Content -Path (Join-Path $PidDir "$Name.pid") -Encoding ascii
    Write-Host ("  {0,-14} launched (pid {1})" -f $Name, $proc.Id)
}

if ($Stop) {
    Write-Host "Stopping local stack ..."
    foreach ($svc in $Services) {
        $pids = Get-PortPids -Port $svc.Port
        if ($pids) {
            Stop-Port -Port $svc.Port
            Write-Host ("  {0,-14} stopped (pid {1})" -f $svc.Name, ($pids -join ", "))
        }
    }
    exit 0
}

if (-not $Status) {
    Write-Host "Ensuring Postgres ..."
    & (Join-Path $PSScriptRoot "start_postgres_podman.ps1") -StartPodmanMachine | Out-Null

    Write-Host "Starting services ..."

    Stop-Port -Port 8003
    Start-Detached -Name "document-mcp" -Body @"
Import-EnvFile '$Root\document_core\.env'
`$env:PYTHONPATH = '$Root\document_core;$Infra'
`$env:DOCUMENT_MCP_BUILD_ID = 'local-dev'
Set-Location '$Infra'
& '$Venv' -m uvicorn mcp.document_server.main:app --host 0.0.0.0 --port 8003
"@

    Stop-Port -Port 8004
    Start-Detached -Name "reasoning-mcp" -Body @"
Import-EnvFile '$Root\legal_ai_reasoning\.env'
Set-Location '$Root\legal_ai_reasoning'
& '$Venv' -m uvicorn legal_ai_reasoning.main:app --host 0.0.0.0 --port 8004
"@

    Stop-Port -Port 8001
    Start-Detached -Name "retrieval-mcp" -Body @"
Import-EnvFile '$Infra\.env'
`$env:PYTHONPATH = '$Infra;$Root\document_core'
Set-Location '$Infra'
& '$Venv' -m uvicorn mcp.retrieval_server.main:app --host 0.0.0.0 --port 8001
"@

    Stop-Port -Port 8080
    Start-Detached -Name "gateway" -Body @"
Import-EnvFile '$Root\legal_ai_platform\.env'
Set-Location '$Root\legal_ai_platform'
& '$Venv' -m uvicorn legal_ai_platform.gateway.app:app --host 0.0.0.0 --port 8080
"@

    if (-not $SkipJava) {
        Stop-Port -Port 8081
        Start-Detached -Name "java-backend" -Body @"
Import-EnvFile '$Root\client\legalai-backend\.env'
Set-Location '$Root\client\legalai-backend'
mvn spring-boot:run '-Dspring-boot.run.arguments=--server.port=8081'
"@
    }

    if (-not $SkipFrontend) {
        Stop-Port -Port 3000
        Start-Detached -Name "frontend" -Body @"
Set-Location '$Root\client\legalai-frontend'
npm run dev
"@
    }

    Write-Host ""
    Write-Host "Warming up (embedding models + Spring context take a while) ..."
    Start-Sleep -Seconds 45
}

Write-Host ""
Write-Host "Status:"
foreach ($svc in $Services) {
    $pids = Get-PortPids -Port $svc.Port
    $state = if ($pids) { "UP   (pid $($pids -join ', '))" } else { "DOWN" }
    Write-Host ("  {0,-14} :{1,-5} {2}" -f $svc.Name, $svc.Port, $state)
}
Write-Host ""
Write-Host "Logs: $LogDir"
