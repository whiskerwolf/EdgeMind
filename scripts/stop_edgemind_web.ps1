<#
.SYNOPSIS
    Safely stops only verified EdgeMind frontend Vite processes on port 5173.

.DESCRIPTION
    - Inspects logs/edgemind-web.pid and active listener on port 5173.
    - Verifies command line matches Node/Vite running inside EdgeMind before stopping.
    - Never terminates unrelated Node.js or third-party servers.
#>

[CmdletBinding()]
param (
    [int]$Port = 5173,
    [int]$MaxWaitSeconds = 5
)

$ErrorActionPreference = "Stop"

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path "$ScriptDir\..").Path
$LogsDir     = Join-Path $ProjectRoot "logs"
$PidFile     = Join-Path $LogsDir "edgemind-web.pid"

Write-Host "====================================================" -ForegroundColor DarkCyan
Write-Host " EdgeMind Frontend Shutdown Utility" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor DarkCyan

$targetPids = [System.Collections.Generic.List[int]]::new()

if (Test-Path $PidFile) {
    try {
        $savedPidText = (Get-Content -Path $PidFile -Raw).Trim()
        if ($savedPidText -match "^\d+$") {
            $savedPid = [int]$savedPidText
            if (Get-Process -Id $savedPid -ErrorAction SilentlyContinue) {
                $targetPids.Add($savedPid)
            }
        }
    } catch {}
}

$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn -and -not $targetPids.Contains($conn.OwningProcess)) {
    $targetPids.Add($conn.OwningProcess)
}

if ($targetPids.Count -eq 0) {
    Write-Host "[INFO] No running EdgeMind frontend detected on port $Port." -ForegroundColor Yellow
    if (Test-Path $PidFile) {
        Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    }
    exit 0
}

$pidsToKill = [System.Collections.Generic.List[int]]::new()
foreach ($tPid in $targetPids) {
    $cmdLine = ""
    try {
        $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $tPid" -ErrorAction SilentlyContinue
        if ($cim) { $cmdLine = $cim.CommandLine }
    } catch {}

    if ($cmdLine -and ($cmdLine -match "EdgeMind" -and $cmdLine -match "vite")) {
        $pidsToKill.Add($tPid)
        try {
            $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $tPid" -ErrorAction SilentlyContinue
            foreach ($child in $children) {
                if (-not $pidsToKill.Contains($child.ProcessId)) {
                    $pidsToKill.Add($child.ProcessId)
                }
            }
        } catch {}
        try {
            if ($cim -and $cim.ParentProcessId) {
                $parentProc = Get-CimInstance Win32_Process -Filter "ProcessId = $($cim.ParentProcessId)" -ErrorAction SilentlyContinue
                if ($parentProc -and $parentProc.Name -eq "cmd.exe" -and $parentProc.CommandLine -match "vite") {
                    if (-not $pidsToKill.Contains($parentProc.ProcessId)) {
                        $pidsToKill.Add($parentProc.ProcessId)
                    }
                }
            }
        } catch {}
    } else {
        Write-Host "[WARNING] Process $tPid on port $Port does not match EdgeMind Vite signature." -ForegroundColor Red
        if ($cmdLine) { Write-Host "  Command: $cmdLine" -ForegroundColor DarkGray }
        Write-Host "Refusing to stop unrelated process." -ForegroundColor Yellow
    }
}

if ($pidsToKill.Count -eq 0) {
    Write-Host "[WARNING] No verified EdgeMind Vite processes found to stop." -ForegroundColor Yellow
    exit 1
}

foreach ($kPid in $pidsToKill) {
    try {
        if (Get-Process -Id $kPid -ErrorAction SilentlyContinue) {
            Write-Host "Stopping EdgeMind Vite process (PID: $kPid)..." -ForegroundColor Cyan
            Stop-Process -Id $kPid -Force -ErrorAction SilentlyContinue
        }
    } catch {}
}

if (Test-Path $PidFile) {
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
}

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$released = $false
while ($sw.Elapsed.TotalSeconds -lt $MaxWaitSeconds) {
    if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
        $released = $true
        break
    }
    Start-Sleep -Milliseconds 300
}

if ($released) {
    Write-Host "[SUCCESS] EdgeMind frontend stopped cleanly. Port $Port is free." -ForegroundColor Green
    exit 0
} else {
    Write-Host "[WARNING] Processes signaled, but port $Port is still occupied." -ForegroundColor Yellow
    exit 1
}
