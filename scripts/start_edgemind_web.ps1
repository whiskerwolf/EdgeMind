<#
.SYNOPSIS
    Starts the EdgeMind Web Dashboard frontend server as an independent detached process.

.DESCRIPTION
    - Resolves project root and web/ directory dynamically.
    - Validates Node.js runtime, local Vite CLI (web/node_modules/vite/bin/vite.js), and package dependencies.
    - Enforces exact expected port (default 5173 with --strictPort) so browser URLs never drift silently.
    - Checks port readiness first: if EdgeMind dashboard is already healthy, reuses it without duplicate spawns.
    - Detects third-party port conflicts and fails safely without terminating unrelated processes.
    - Launches Vite detached via Win32_Process (SW_HIDE) with stdout/stderr redirected to logs/edgemind-web*.log.
    - Detects unexpected early termination and polls http://127.0.0.1:5173/ until confirmed HTTP 200 ready.
#>

[CmdletBinding()]
param (
    [int]$Port = 5173,
    [string]$HostAddress = "127.0.0.1",
    [ValidateSet("dev", "preview")]
    [string]$Mode = "dev",
    [int]$TimeoutSeconds = 20,
    [switch]$Silent
)

$ErrorActionPreference = "Stop"

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path "$ScriptDir\..").Path
$WebDir      = Join-Path $ProjectRoot "web"
$ViteBin     = Join-Path $WebDir "node_modules\vite\bin\vite.js"
$LogsDir     = Join-Path $ProjectRoot "logs"
$PidFile     = Join-Path $LogsDir "edgemind-web.pid"
$OutLog      = Join-Path $LogsDir "edgemind-web.log"
$ErrLog      = Join-Path $LogsDir "edgemind-web-error.log"
$TargetUrl   = "http://$HostAddress`:$Port/"

if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null
}

if (-not $Silent) {
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host " EdgeMind Frontend Launcher (Vite / React)" -ForegroundColor Cyan
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host "Project Root : $ProjectRoot"
    Write-Host "Web Dir      : $WebDir"
    Write-Host "Target URL   : $TargetUrl"
    Write-Host "Mode         : $Mode (strictPort=$Port)"
}

# 1. Validate Web Directory, Node.js, and Local Dependencies
if (-not (Test-Path $WebDir)) {
    Write-Host "[ERROR] Frontend directory not found at: $WebDir" -ForegroundColor Red
    exit 1
}

$NodeCmd = Get-Command "node.exe" -ErrorAction SilentlyContinue
if (-not $NodeCmd) {
    $NodeCmd = Get-Command "node" -ErrorAction SilentlyContinue
}
if (-not $NodeCmd) {
    Write-Host "[ERROR] Node.js executable not found in PATH." -ForegroundColor Red
    Write-Host "Install Node.js 18+ and run 'npm install' inside '$WebDir'." -ForegroundColor Yellow
    exit 1
}
$NodeExe = $NodeCmd.Source

if (-not (Test-Path $ViteBin)) {
    Write-Host "[ERROR] Local Vite binary not found at: $ViteBin" -ForegroundColor Red
    Write-Host "Run 'cd web && npm install' before starting the EdgeMind dashboard." -ForegroundColor Yellow
    exit 1
}

if ($Mode -eq "preview") {
    $DistIndex = Join-Path $WebDir "dist\index.html"
    if (-not (Test-Path $DistIndex)) {
        Write-Host "[ERROR] Production bundle not found at: $DistIndex" -ForegroundColor Red
        Write-Host "Run 'cd web && npm run build' before starting preview mode." -ForegroundColor Yellow
        exit 1
    }
}

function Test-DashboardReady {
    param ([string]$Uri)
    try {
        $resp = Invoke-WebRequest -Uri $Uri -Method Get -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -eq 200 -and $resp.Content -match "EdgeMind") {
            return $true
        }
    } catch {}
    return $false
}

# 2. Check If Port Is Already Occupied
$existingConn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($existingConn) {
    $owningPid = $existingConn.OwningProcess
    if (Test-DashboardReady -Uri $TargetUrl) {
        Set-Content -Path $PidFile -Value $owningPid -Encoding utf8
        if (-not $Silent) {
            Write-Host "[ALREADY RUNNING] EdgeMind frontend is already responding on $TargetUrl" -ForegroundColor Green
            Write-Host "  PID : $owningPid" -ForegroundColor Green
            Write-Host "Reusing existing dashboard instance." -ForegroundColor Cyan
        }
        exit 0
    }

    $conflictingProc = Get-Process -Id $owningPid -ErrorAction SilentlyContinue
    $procName = if ($conflictingProc) { $conflictingProc.ProcessName } else { "Unknown" }
    $cmdLine = ""
    try {
        $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $owningPid" -ErrorAction SilentlyContinue
        if ($cim) { $cmdLine = $cim.CommandLine }
    } catch {}

    if ($cmdLine -and $cmdLine -match "vite" -and ($cmdLine -match "EdgeMind" -or $cmdLine -match [regex]::Escape($WebDir))) {
        Write-Host "[WARNING] Port $Port is held by an unresponsive EdgeMind/Vite process (PID: $owningPid)." -ForegroundColor Yellow
        Write-Host "Run .\scripts\stop_edgemind_web.ps1 first, then start again." -ForegroundColor Yellow
        exit 1
    }

    Write-Host "[PORT CONFLICT] Port $Port is already occupied by another process." -ForegroundColor Red
    Write-Host "  PID     : $owningPid" -ForegroundColor Red
    Write-Host "  Process : $procName" -ForegroundColor Red
    if ($cmdLine) {
        Write-Host "  Command : $cmdLine" -ForegroundColor DarkGray
    }
    Write-Host "EdgeMind will NOT terminate unrelated processes. Free port $Port and retry." -ForegroundColor Yellow
    exit 1
}

# 3. Clean Stale PID File if Port Is Free
if (Test-Path $PidFile) {
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
}

# 4. Rotate Logs > 5 MB
$maxLogBytes = 5 * 1024 * 1024
foreach ($logFile in @($OutLog, $ErrLog)) {
    if (Test-Path $logFile) {
        $fileItem = Get-Item $logFile
        if ($fileItem.Length -gt $maxLogBytes) {
            Move-Item -Path $logFile -Destination "$logFile.old" -Force -ErrorAction SilentlyContinue
        }
    }
}

# 5. Spawn Detached Vite Process via Win32_Process (SW_HIDE)
if (-not $Silent) {
    Write-Host "Launching detached Vite ($Mode) server on $TargetUrl..." -ForegroundColor Cyan
}

$viteArgs = if ($Mode -eq "preview") {
    "preview --host $HostAddress --port $Port --strictPort"
} else {
    "--host $HostAddress --port $Port --strictPort"
}

$launchCmd = "cmd.exe /c `"`"$NodeExe`" `"$ViteBin`" $viteArgs >> `"$OutLog`" 2>> `"$ErrLog`"`""

$retCode = 1
$spawnedLauncherPid = 0
try {
    $wmiProcess = [wmiclass]"Win32_Process"
    $wmiStartup = [wmiclass]"Win32_ProcessStartup"
    $startupInfo = $wmiStartup.CreateInstance()
    $startupInfo.ShowWindow = 0

    $createResult = $wmiProcess.Create($launchCmd, $WebDir, $startupInfo)
    $retCode = $createResult.ReturnValue
    $spawnedLauncherPid = $createResult.ProcessId
} catch {
    $createResult = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = $launchCmd
        CurrentDirectory = $WebDir
    }
    $retCode = $createResult.ReturnValue
    $spawnedLauncherPid = $createResult.ProcessId
}

if ($retCode -ne 0) {
    Write-Host "[ERROR] Failed to create Vite process (Win32 return code: $retCode)." -ForegroundColor Red
    exit 1
}

# 6. Poll HTTP Readiness (Also Detect Early Unexpected Termination)
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$isReady = $false
$serverPid = 0
$earlyExitDetected = $false

while ($sw.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    Start-Sleep -Milliseconds 400

    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        $serverPid = $conn.OwningProcess
    }

    if (Test-DashboardReady -Uri $TargetUrl) {
        $isReady = $true
        break
    }

    if ($spawnedLauncherPid -gt 0 -and -not $conn) {
        $alive = Get-Process -Id $spawnedLauncherPid -ErrorAction SilentlyContinue
        if (-not $alive) {
            Start-Sleep -Milliseconds 200
            if (-not (Test-DashboardReady -Uri $TargetUrl)) {
                $earlyExitDetected = $true
                break
            }
        }
    }
}

$sw.Stop()

# 7. Finalize Readiness Status
if ($isReady) {
    if ($serverPid -eq 0) {
        $finalConn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($finalConn) { $serverPid = $finalConn.OwningProcess }
    }
    if ($serverPid -gt 0) {
        Set-Content -Path $PidFile -Value $serverPid -Encoding utf8
    }
    if (-not $Silent) {
        Write-Host "[SUCCESS] EdgeMind dashboard is online and responding!" -ForegroundColor Green
        Write-Host "  URL        : $TargetUrl" -ForegroundColor Green
        Write-Host "  PID        : $serverPid" -ForegroundColor Green
        Write-Host "  Log File   : $OutLog" -ForegroundColor DarkGray
        Write-Host "  Error Log  : $ErrLog" -ForegroundColor DarkGray
    }
    exit 0
} else {
    if ($earlyExitDetected) {
        Write-Host "[ERROR] EdgeMind frontend process terminated unexpectedly before port $Port became ready." -ForegroundColor Red
    } else {
        Write-Host "[ERROR] EdgeMind frontend failed to respond at $TargetUrl within $TimeoutSeconds seconds." -ForegroundColor Red
    }
    if (Test-Path $ErrLog) {
        $recentErrors = Get-Content -Path $ErrLog -Tail 25 -ErrorAction SilentlyContinue
        if ($recentErrors) {
            Write-Host "--- Recent Frontend Error Log ---" -ForegroundColor Yellow
            $recentErrors | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
        }
    }
    if (Test-Path $OutLog) {
        $recentOut = Get-Content -Path $OutLog -Tail 20 -ErrorAction SilentlyContinue
        if ($recentOut) {
            Write-Host "--- Recent Frontend Output Log ---" -ForegroundColor DarkGray
            $recentOut | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }
        }
    }
    exit 1
}
