<#
.SYNOPSIS
    Remove the SessionGuard service.
.DESCRIPTION
    Stops and deletes the service and removes <InstallDir>.
    <DataDir> (config, state, logs) is kept unless -RemoveData is given.
    Asks for administrator rights with UAC if needed.
#>
param(
    [string]$InstallDir = "C:\Program Files\SessionGuard",
    [string]$DataDir = (Join-Path $env:ProgramData "SessionGuard"),
    [switch]$RemoveData
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "elevate.ps1")
if (-not (Test-Administrator)) { exit (Invoke-Elevated $PSCommandPath $PSBoundParameters) }

$ServiceName = "SessionGuard"
$Wrapper = Join-Path $InstallDir "SessionGuard.exe"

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
