<#
.SYNOPSIS
    Remove the SessionGuard service.
.DESCRIPTION
    Stops and deletes the service and removes <InstallDir>.
    <DataDir> (config, state, logs) is kept unless -RemoveData or -purge is given.
    -purge also removes the following after a confirmation (registry keys in HKCU are kept):
    - <DataDir>
    - %LOCALAPPDATA%\SessionGuard of all users
    - Python 3.15 (asked separately, because other programs may use it)
    Asks for administrator rights with UAC if needed.
#>
param(
    [string]$InstallDir = "C:\Program Files\SessionGuard",
    [string]$DataDir = (Join-Path $env:ProgramData "SessionGuard"),
    [string]$Python = "C:\Program Files\Python315\python.exe",
    [switch]$RemoveData,
    [switch]$purge
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "elevate.ps1")
if (-not (Test-Administrator)) { exit (Invoke-Elevated $PSCommandPath $PSBoundParameters) }

$ServiceName = "SessionGuard"
$Wrapper = Join-Path $InstallDir "SessionGuard.exe"

# Removes the error log that the toast helper leaves in a user's profile
function Remove-UserData([string]$ProfilePath) {
    # The user controls this folder, so do not delete recursively or follow links as administrator
    $dir = Join-Path $ProfilePath "AppData\Local\$ServiceName"
    $item = Get-Item -LiteralPath $dir -Force -ErrorAction SilentlyContinue
    if (-not $item) { return }
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        Write-Warning "$dir is a link. Skipped."
        return
    }
    $log = Join-Path $dir "notify-error.log"
    if (Test-Path -LiteralPath $log) { Remove-Item -LiteralPath $log -Force }
    if (Get-ChildItem -LiteralPath $dir -Force) {
        Write-Warning "$dir contains other files. Kept."
    } else {
        Remove-Item -LiteralPath $dir -Force
        Write-Host "Removed $dir"
    }
}

$removePython = $false
if ($purge) {
    $RemoveData = $true
    Write-Host "This removes the service and ALL SessionGuard data, including config.toml and usage records:" -ForegroundColor Yellow
    Write-Host "  $InstallDir"
    Write-Host "  $DataDir"
    Write-Host "  %LOCALAPPDATA%\$ServiceName of all users"
    if ((Read-Host "Continue? [y/N]") -ne "y") {
        Write-Host "Cancelled. Nothing was changed."
        exit 1
    }
    if (Test-Path $Python) {
        Write-Host "Python 3.15 may be used by other programs and virtual environments (.venv)." -ForegroundColor Yellow
        $removePython = (Read-Host "Uninstall Python 3.15 too? [y/N]") -eq "y"
    }
}

$svc = Get-Service $ServiceName -ErrorAction SilentlyContinue
if ($svc) {
    if ($svc.Status -ne "Stopped") { Stop-Service $ServiceName }
    if (Test-Path $Wrapper) { & $Wrapper uninstall } else { sc.exe delete $ServiceName }
    if ($LASTEXITCODE -ne 0) { throw "Failed to delete the service (exit code $LASTEXITCODE)" }
    Write-Host "Service deleted."
}
if (Test-Path $InstallDir) {
    Remove-Item -Recurse -Force $InstallDir
    Write-Host "Removed $InstallDir"
}
if ($RemoveData -and (Test-Path $DataDir)) {
    Remove-Item -Recurse -Force $DataDir
    Write-Host "Removed $DataDir"
}
if ($purge) {
    foreach ($p in Get-CimInstance Win32_UserProfile -Filter "Special = FALSE") {
        try {
            Remove-UserData $p.LocalPath
        } catch {
            Write-Warning "Could not clean up $($p.LocalPath): $_"
        }
    }
}
if ($removePython) {
    Write-Host "Uninstalling Python 3.15 ..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        & winget uninstall --id Python.Python.3.15 -e --silent --accept-source-agreements
    }
    if (Test-Path $Python) {
        Write-Warning "Python is still installed. Uninstall it from Settings > Apps."
    }
}
