<#
.SYNOPSIS
    Starts EdgeMind services in order (Backend API on :8000, Web Dashboard on :5173)
    and opens the dashboard only after readiness is confirmed.

.DESCRIPTION
    - Avoids duplicate processes by checking health/readiness before launching.
    - Starts FastAPI backend (:8000) first (unless -SkipBackend is set); reports clear
      diagnostics if the backend has a port conflict or fails to start, while keeping local
      dashboard rendering decoupled from backend outages unless -RequireBackend is set.
    - Starts Vite frontend (:5173 strictPort) and confirms HTTP 200 readiness before opening browser.
    - Never opens a browser tab if the dashboard failed to respond.
#>

[CmdletBinding()]
param (
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [string]$HostAddress = "127.0.0.1",
    [ValidateSet("light", "dark", "system")]
    [string]$Theme = "",
    [ValidateSet("dev", "preview")]
    [string]$Mode = "dev",
    [switch]$SkipBackend,
    [switch]$RequireBackend,
    [switch]$NoBrowser,
    [switch]$Silent
)

$ErrorActionPreference = "Stop"

$ScriptDir     = Split-Path -Parent $MyInvocation.MyCommand.Path
$StartApiPs1   = Join-Path $ScriptDir "start_edgemind_api.ps1"
$StartWebPs1   = Join-Path $ScriptDir "start_edgemind_web.ps1"
$DashboardBase = "http://$HostAddress`:$FrontendPort/"
$DashboardUrl  = if ($Theme) { "${DashboardBase}?theme=$Theme" } else { $DashboardBase }

if (-not $Silent) {
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host " EdgeMind Unified Dashboard Launcher" -ForegroundColor Cyan
    Write-Host "====================================================" -ForegroundColor DarkCyan
}

# 1. Start / Reuse Backend API (Ordered first)
$backendReady = $false
if (-not $SkipBackend) {
    if (-not (Test-Path $StartApiPs1)) {
        Write-Host "[WARNING] Backend launcher script not found at $StartApiPs1" -ForegroundColor Yellow
        if ($RequireBackend) { exit 1 }
    } else {
        $apiArgs = @{
            Port        = $BackendPort
            HostAddress = $HostAddress
        }
        if ($Silent) { $apiArgs["Silent"] = $true }
        try {
            & $StartApiPs1 @apiArgs
            if ($LASTEXITCODE -eq 0) {
                $backendReady = $true
            } else {
                Write-Host "[WARNING] Backend startup exited with code $LASTEXITCODE. Dashboard will still boot with disconnected-backend diagnostics." -ForegroundColor Yellow
                if ($RequireBackend) { exit $LASTEXITCODE }
            }
        } catch {
            Write-Host "[WARNING] Backend launcher threw error: $($_.Exception.Message)" -ForegroundColor Yellow
            if ($RequireBackend) { exit 1 }
        }
    }
}

# 2. Start / Reuse Frontend Dashboard Server
if (-not (Test-Path $StartWebPs1)) {
    Write-Host "[ERROR] Frontend launcher script not found at $StartWebPs1" -ForegroundColor Red
    exit 1
}

$webArgs = @{
    Port        = $FrontendPort
    HostAddress = $HostAddress
    Mode        = $Mode
}
if ($Silent) { $webArgs["Silent"] = $true }

& $StartWebPs1 @webArgs
$webExit = $LASTEXITCODE
if ($webExit -ne 0) {
    Write-Host "[ERROR] Dashboard frontend is NOT ready. Browser will not be opened." -ForegroundColor Red
    exit $webExit
}

# 3. Verify HTTP 200 Readiness Explicitly Before Opening Browser
try {
    $check = Invoke-WebRequest -Uri $DashboardBase -Method Get -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
    if ($check.StatusCode -ne 200 -or $check.Content -notmatch "EdgeMind") {
        Write-Host "[ERROR] Unexpected response from $DashboardBase (HTTP $($check.StatusCode)). Browser will not be opened." -ForegroundColor Red
        exit 1
    }
} catch {
    Write-Host "[ERROR] Readiness verification failed for ${DashboardBase}: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

if (-not $Silent) {
    Write-Host "[READY] EdgeMind Dashboard verified at $DashboardUrl" -ForegroundColor Green
    if (-not $SkipBackend -and -not $backendReady) {
        Write-Host "  Note: Backend API is currently offline; dashboard UI renders in local-resilient mode." -ForegroundColor Yellow
    }
}

# 4. Open Browser Only After Confirmed Readiness
if (-not $NoBrowser) {
    try {
        Start-Process $DashboardUrl
    } catch {
        Write-Host "[ERROR] Failed to open browser for ${DashboardUrl}: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
}

exit 0
