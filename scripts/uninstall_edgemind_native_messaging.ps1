<#
.SYNOPSIS
    Uninstalls the EdgeMind Chrome Native Messaging Host.

.DESCRIPTION
    - Removes the registry key HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host.
    - Removes installed com.edgemind.native_host.json.
    - Safely leaves project files, backend scripts, and extension intact.
    - Supports automated testing via -ManifestDir, -RegistryKey, and -NoRegistry.
#>

[CmdletBinding()]
param (
    [string]$ManifestDir = "",
    [string]$RegistryKey = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host",
    [switch]$NoRegistry,
    [switch]$Quiet
)

$ErrorActionPreference = "Continue"

if (-not $Quiet) {
    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host " EdgeMind Native Messaging Uninstaller" -ForegroundColor Cyan
    Write-Host "====================================================" -ForegroundColor DarkCyan
}

# 1. Remove Registry Key unless -NoRegistry
if (-not $NoRegistry) {
    if (Test-Path $RegistryKey) {
        try {
            Remove-Item -Path $RegistryKey -Recurse -Force -ErrorAction Stop
            if (-not $Quiet) {
                Write-Host "[SUCCESS] Removed registry key: $RegistryKey" -ForegroundColor Green
            }
        } catch [System.UnauthorizedAccessException], [System.Security.SecurityException] {
            Write-Error (
                "Permission denied removing registry key '$RegistryKey'. " +
                "HKLM:\ removals require an elevated Administrator PowerShell; HKCU:\ removals use standard user rights."
            )
            exit 1
        } catch {
            Write-Error "Failed to remove registry key '$RegistryKey': $($_.Exception.Message)"
            exit 1
        }
    } else {
        if (-not $Quiet) {
            Write-Host "[INFO] Registry key was not present: $RegistryKey" -ForegroundColor Cyan
        }
    }
}

# 2. Resolve Manifest Directory to clean up
if ($ManifestDir) {
    $targetDir = $ManifestDir
} else {
    $targetDir = Join-Path $env:LOCALAPPDATA "EdgeMind"
}

$installedManifest = Join-Path $targetDir "com.edgemind.native_host.json"
if (Test-Path $installedManifest) {
    Remove-Item -Path $installedManifest -Force
    if (-not $Quiet) {
        Write-Host "[SUCCESS] Removed manifest file: $installedManifest" -ForegroundColor Green
    }
}

# Clean up directory if empty
if ((Test-Path $targetDir) -and ((Get-ChildItem -Path $targetDir).Count -eq 0)) {
    Remove-Item -Path $targetDir -Force
    if (-not $Quiet) {
        Write-Host "[SUCCESS] Removed empty directory: $targetDir" -ForegroundColor Green
    }
}

if (-not $Quiet) {
    Write-Host "`n[DONE] Native messaging integration uninstalled cleanly." -ForegroundColor Green
}
