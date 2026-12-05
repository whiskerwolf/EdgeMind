<#
.SYNOPSIS
    Checks readiness and health of the EdgeMind Web Dashboard frontend server.

.DESCRIPTION
    - Verifies whether port 5173 (or custom -Port) has an active TCP listener.
    - Performs HTTP GET verification on http://127.0.0.1:5173/ confirming EdgeMind HTML renders.
    - Reports Connected, Port Conflict, or Offline with actionable diagnostics.
#>

[CmdletBinding()]
param (
    [int]$Port = 5173,
    [string]$HostAddress = "127.0.0.1",
    [int]$TimeoutSeconds = 3
)

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path "$ScriptDir\..").Path
$ErrLog      = Join-Path $ProjectRoot "logs\edgemind-web-error.log"
$TargetUrl   = "http://$HostAddress`:$Port/"

Write-Host "====================================================" -ForegroundColor DarkCyan
Write-Host " EdgeMind Frontend Readiness Check" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor DarkCyan

$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $conn) {
    Write-Host "[STATUS] Offline" -ForegroundColor Red
    Write-Host "  Reason   : Port $Port is not listening." -ForegroundColor Yellow
    Write-Host "  Solution : Start the frontend using:" -ForegroundColor Yellow
    Write-Host "             powershell -ExecutionPolicy Bypass -File .\scripts\start_edgemind_web.ps1" -ForegroundColor Cyan
    exit 2
}

$owningPid = $conn.OwningProcess
$cmdLine = ""
try {
    $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $owningPid" -ErrorAction SilentlyContinue
    if ($cim) { $cmdLine = $cim.CommandLine }
} catch {}

try {
    $resp = Invoke-WebRequest -Uri $TargetUrl -Method Get -UseBasicParsing -TimeoutSec $TimeoutSeconds -ErrorAction Stop
    if ($resp.StatusCode -eq 200 -and $resp.Content -match "EdgeMind") {
        Write-Host "[STATUS] Ready" -ForegroundColor Green
        Write-Host "  URL      : $TargetUrl" -ForegroundColor Green
        Write-Host "  HTTP     : $($resp.StatusCode)" -ForegroundColor Green
        Write-Host "  PID      : $owningPid" -ForegroundColor Green
        if ($cmdLine) {
            Write-Host "  Command  : $cmdLine" -ForegroundColor DarkGray
        }
        exit 0
    } else {
        Write-Host "[STATUS] Port Conflict / Unexpected Content" -ForegroundColor Red
        Write-Host "  Port $Port returned HTTP $($resp.StatusCode) without EdgeMind document markers." -ForegroundColor Yellow
        if ($cmdLine) {
            Write-Host "  Process Command: $cmdLine" -ForegroundColor DarkGray
        }
        exit 1
    }
} catch {
    Write-Host "[STATUS] Error" -ForegroundColor Red
    Write-Host "  Port $Port is listening (PID: $owningPid), but HTTP check failed:" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Yellow
    if (Test-Path $ErrLog) {
        $recentErrors = Get-Content -Path $ErrLog -Tail 10 -ErrorAction SilentlyContinue
        if ($recentErrors) {
            Write-Host "--- Recent Frontend Errors ---" -ForegroundColor Yellow
            $recentErrors | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
        }
    }
    exit 1
}
