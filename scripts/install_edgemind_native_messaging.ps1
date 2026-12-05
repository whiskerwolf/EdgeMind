<#
.SYNOPSIS
    Installs and registers the EdgeMind Chrome Native Messaging Host.

.DESCRIPTION
    - Resolves the actual installation directory and native host executable path.
    - Supports custom installation directories, executable paths, and directories containing spaces.
    - Discovers all installed EdgeMind Chrome extension IDs across all Chrome profiles
      (supporting both unpacked developer loads and packed Chrome Web Store installs),
      or validates explicitly provided -ExtensionId value(s).
    - Guarantees exact extension origin formatting without wildcards.
    - Generates valid UTF-8 JSON without BOM for the native host manifest and verifies it on disk.
    - Registers the installed manifest in HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host
      (no Administrator privileges required for HKCU; explicit permission error handling if targeting HKLM).
    - Reads back the registry value after writing to confirm registration integrity.
    - Supports automated test isolation via -NoRegistry, -RegistryKey, or -ChromeUserDataDir parameters.
#>

[CmdletBinding()]
param (
    [string]$ExtensionId = "",
    [string]$ExecutablePath = "",
    [string]$ManifestDir = "",
    [string]$RegistryKey = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host",
    [string]$ChromeUserDataDir = "",
    [switch]$NoRegistry,
    [switch]$NoCompile,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path "$ScriptDir\..").Path

if (-not $Quiet) {
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host " EdgeMind Native Messaging Host Installer" -ForegroundColor Cyan
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host "Project Root : $ProjectRoot"
}

function Add-UniqueId {
    param (
        [System.Collections.Generic.List[string]]$List,
        [string]$Candidate
    )
    if ($Candidate -and (-not $List.Contains($Candidate))) {
        $List.Add($Candidate)
    }
}

# 0. Early Validation: If ExtensionId is explicitly passed, parse and validate format immediately
$resolvedIds = New-Object 'System.Collections.Generic.List[string]'
if ($ExtensionId) {
    $rawTokens = $ExtensionId.Split(',')
    foreach ($rawToken in $rawTokens) {
        $trimmed = $rawToken.Trim().ToLowerInvariant()
        if (-not $trimmed -or ($trimmed -notmatch '^[a-p]{32}$')) {
            Write-Error "Invalid Extension ID format: '$rawToken'. Each ID must be exactly 32 lowercase letters [a-p] with zero wildcards."
            exit 1
        }
        Add-UniqueId -List $resolvedIds -Candidate $trimmed
    }
}

# 1. Resolve Executable Path (supports spaces and arbitrary Windows user/install directories)
if ($ExecutablePath) {
    if (-not (Test-Path $ExecutablePath)) {
        Write-Error "Specified executable not found at: $ExecutablePath"
        exit 1
    }
    $targetExe = (Resolve-Path $ExecutablePath).Path
} else {
    $targetExe = Join-Path $ScriptDir "edgemind_native_host.exe"
}

# Compile if missing and -NoCompile is not specified
if ((-not (Test-Path $targetExe)) -and (-not $NoCompile)) {
    $csSource = Join-Path $ScriptDir "edgemind_native_host.cs"
    $csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if (-not (Test-Path $csc)) {
        $csc = "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
    }
    if ((Test-Path $csSource) -and (Test-Path $csc)) {
        if (-not $Quiet) {
            Write-Host "Compiling native host executable: $targetExe..." -ForegroundColor Cyan
        }
        $compileProc = Start-Process -FilePath $csc -ArgumentList "/nologo /target:exe /out:`"$targetExe`" `"$csSource`"" -Wait -NoNewWindow -PassThru
        if ($compileProc.ExitCode -ne 0) {
            Write-Warning "Compilation returned exit code $($compileProc.ExitCode)."
        }
    }
}

if (-not (Test-Path $targetExe)) {
    Write-Error "Native host executable could not be found or built at: $targetExe"
    exit 1
}

$canonicalExePath = (Resolve-Path $targetExe).Path
if (-not $Quiet) {
    Write-Host "Native Host  : $canonicalExePath"
}

# 2. Discover Installed EdgeMind Chrome Extension ID(s) across all profiles (unpacked & packaged)
if ($resolvedIds.Count -eq 0) {
    $userDataRoot = if ($ChromeUserDataDir) {
        $ChromeUserDataDir
    } else {
        Join-Path $env:LOCALAPPDATA "Google\Chrome\User Data"
    }

    if (Test-Path $userDataRoot) {
        $profileDirs = New-Object 'System.Collections.Generic.List[string]'
        foreach ($priorityName in @("Default", "Profile 7")) {
            $priorityDir = Join-Path $userDataRoot $priorityName
            if ((Test-Path $priorityDir) -and (-not $profileDirs.Contains($priorityDir))) {
                $profileDirs.Add($priorityDir)
            }
        }
        $otherProfiles = Get-ChildItem -Path $userDataRoot -Directory -Filter "Profile *" -ErrorAction SilentlyContinue | Sort-Object Name
        foreach ($prof in $otherProfiles) {
            if (-not $profileDirs.Contains($prof.FullName)) {
                $profileDirs.Add($prof.FullName)
            }
        }

        foreach ($profDir in $profileDirs) {
            foreach ($prefName in @("Secure Preferences", "Preferences")) {
                $prefFile = Join-Path $profDir $prefName
                if (-not (Test-Path $prefFile)) {
                    continue
                }
                try {
                    $json = Get-Content -Raw -Path $prefFile -Encoding UTF8 | ConvertFrom-Json
                    if (-not ($json -and $json.extensions -and $json.extensions.settings)) {
                        continue
                    }
                    $exts = $json.extensions.settings
                    foreach ($prop in $exts.PSObject.Properties) {
                        $extIdCandidate = $prop.Name
                        if ($extIdCandidate -notmatch '^[a-p]{32}$') {
                            continue
                        }
                        $entry = $prop.Value
                        $extPath = if ($entry.path) { [string]$entry.path } else { "" }
                        $extName = if ($entry.manifest -and $entry.manifest.name) { [string]$entry.manifest.name } else { "" }
                        $isUnpacked = ($entry.location -eq 4)
                        $matchesPath = ($extPath -match '(?i)(^|[\\/])edgemind([\\/]|$)|extension[\\/]edgemind')
                        $matchesName = ($extName -eq "EdgeMind")

                        if ($matchesName -or ($matchesPath -and ((-not $isUnpacked) -or (Test-Path $extPath)))) {
                            $wasNew = -not $resolvedIds.Contains($extIdCandidate)
                            Add-UniqueId -List $resolvedIds -Candidate $extIdCandidate
                            if ($wasNew -and (-not $Quiet)) {
                                $profLabel = Split-Path -Leaf $profDir
                                Write-Host "[DETECTED] Chrome profile '$profLabel' ($prefName): $extIdCandidate" -ForegroundColor Green
                            }
                        }
                    }
                } catch {
                    # Ignore malformed/locked preference files and continue scanning
                }
            }
        }
    }
}

if ($resolvedIds.Count -eq 0) {
    Write-Error (
        "No installed EdgeMind extension was detected in Chrome profiles under '$userDataRoot'. " +
        "Load extension/edgemind in chrome://extensions first, or pass -ExtensionId <32-char-id> explicitly."
    )
    exit 1
}

[string[]]$allowedOrigins = @($resolvedIds | ForEach-Object { "chrome-extension://$_/" })
foreach ($origin in $allowedOrigins) {
    if ($origin -notmatch '^chrome-extension://[a-p]{32}/$') {
        Write-Error "Invalid Chrome origin constructed: '$origin'."
        exit 1
    }
}

# 3. Resolve Target Manifest Directory
if ($ManifestDir) {
    $targetManifestDir = $ManifestDir
} else {
    $targetManifestDir = Join-Path $env:LOCALAPPDATA "EdgeMind"
}

if (-not (Test-Path $targetManifestDir)) {
    New-Item -Path $targetManifestDir -ItemType Directory -Force | Out-Null
}

$installedManifestPath = Join-Path $targetManifestDir "com.edgemind.native_host.json"

# 4. Generate Valid JSON Structure (Clean serialization via ConvertTo-Json)
$manifestObj = [ordered]@{
    name            = "com.edgemind.native_host"
    description     = "EdgeMind Native Messaging Host for Backend Management"
    path            = $canonicalExePath
    type            = "stdio"
    allowed_origins = $allowedOrigins
}

$manifestJson = $manifestObj | ConvertTo-Json -Depth 5
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($installedManifestPath, $manifestJson, $utf8NoBom)

# Read back and verify generated manifest JSON
$parsedManifest = Get-Content -Raw -Path $installedManifestPath -Encoding UTF8 | ConvertFrom-Json
if (($parsedManifest.name -ne "com.edgemind.native_host") -or ($parsedManifest.type -ne "stdio") -or (-not (Test-Path $parsedManifest.path))) {
    Write-Error "Generated Native Messaging manifest failed validation at: $installedManifestPath"
    exit 1
}

if (-not $Quiet) {
    Write-Host "[SUCCESS] Written native messaging manifest to: $installedManifestPath" -ForegroundColor Green
    Write-Host "Allowed Origins: $($allowedOrigins -join ', ')"
}

# 5. Register in Windows Registry (HKCU by default; no admin rights required) unless -NoRegistry
if (-not $NoRegistry) {
    try {
        if (-not (Test-Path $RegistryKey)) {
            New-Item -Path $RegistryKey -Force | Out-Null
        }
        Set-ItemProperty -Path $RegistryKey -Name "(Default)" -Value $installedManifestPath -ErrorAction Stop

        # Verify read-back from registry
        $regProps = Get-ItemProperty -Path $RegistryKey -ErrorAction Stop
        $actualRegValue = $regProps.'(default)'
        if ($actualRegValue -ne $installedManifestPath) {
            throw "Registry verification failed. Expected '$installedManifestPath', got '$actualRegValue'."
        }

        if (-not $Quiet) {
            Write-Host "[SUCCESS] Registered and verified in Registry:" -ForegroundColor Green
            Write-Host "  Key   : $RegistryKey" -ForegroundColor Green
            Write-Host "  Value : $actualRegValue" -ForegroundColor Green

            $hklmKey = "HKLM:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host"
            if (($RegistryKey -notlike "HKLM:*") -and (Test-Path $hklmKey)) {
                $hklmVal = (Get-ItemProperty -Path $hklmKey -ErrorAction SilentlyContinue).'(default)'
                if ($hklmVal -and ($hklmVal -ne $installedManifestPath)) {
                    Write-Warning "Machine-wide HKLM entry also exists at '$hklmKey' -> '$hklmVal'."
                }
            }
        }
    } catch [System.UnauthorizedAccessException], [System.Security.SecurityException] {
        Write-Error (
            "Permission denied writing registry key '$RegistryKey'. " +
            "Per-user registration under HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host " +
            "does NOT require Administrator permissions; HKLM:\ registrations require an elevated Administrator PowerShell."
        )
        exit 1
    } catch {
        Write-Error "Failed to register Native Messaging Host at '$RegistryKey': $($_.Exception.Message)"
        exit 1
    }
}

# 6. Diagnostic Self-Check (Skipped if -Quiet)
if (-not $Quiet) {
    Write-Host "`nRunning native host self-check..." -ForegroundColor Cyan
    try {
        $selfCheck = Start-Process -FilePath $canonicalExePath -ArgumentList "--check" -Wait -NoNewWindow -PassThru
        if ($selfCheck.ExitCode -eq 0) {
            Write-Host "[VERIFIED] Native messaging host self-check passed." -ForegroundColor Green
        } else {
            Write-Host "[WARN] Self-check returned exit code $($selfCheck.ExitCode)." -ForegroundColor Yellow
        }
    } catch {
        Write-Host "[WARN] Self-check could not execute '$canonicalExePath': $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

if (-not $Quiet) {
    Write-Host "`n====================================================" -ForegroundColor DarkCyan
    Write-Host " EdgeMind Native Messaging Installation Complete!" -ForegroundColor Green
    Write-Host "====================================================" -ForegroundColor DarkCyan
}
