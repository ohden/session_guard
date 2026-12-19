<#
.SYNOPSIS
    Install or update the SessionGuard service (hosted by WinSW).
.DESCRIPTION
    - Installs Python 3.15 for all users with winget if it is missing
    - Downloads WinSW (pinned version, SHA-256 verified) as <InstallDir>\SessionGuard.exe
    - Installs the sessionguard package and its dependencies into <InstallDir>\lib (pip --target).
      If the dependencies have not changed since the last install, only the sessionguard package
      is replaced (fast update). Use -Clean to force a full reinstall.
    - Copies the launcher script and the WinSW configuration to <InstallDir>
    - Creates <DataDir> (SYSTEM / Administrators only) and config.toml if missing
    - Registers (or re-registers) the service and starts it
    Run:  .\deploy\install.ps1  (asks for administrator rights with UAC if needed)
#>
param(
    [string]$Python = "C:\Program Files\Python315\python.exe",
    [string]$InstallDir = "C:\Program Files\SessionGuard",
    [string]$DataDir = (Join-Path $env:ProgramData "SessionGuard"),
    # To upgrade WinSW, change both values (hashes are listed on the GitHub release page)
    [string]$WinSWVersion = "v2.15.0",
    [string]$WinSWSha256 = "224bc2a25e9a7897cd465fa77e1e042d8fe317e48ab45c6f8ae1f15452f8f99a",
    # Reinstall all dependencies even if they have not changed
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "elevate.ps1")
if (-not (Test-Administrator)) { exit (Invoke-Elevated $PSCommandPath $PSBoundParameters) }

$ProgressPreference = "SilentlyContinue"
$ServiceName = "SessionGuard"
$RepoDir = Split-Path -Parent $PSScriptRoot
$Wrapper = Join-Path $InstallDir "SessionGuard.exe"

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') failed (exit code $LASTEXITCODE)" }
}

function Test-Sha256([string]$Path, [string]$Expected) {
    (Test-Path $Path) -and ((Get-FileHash $Path -Algorithm SHA256).Hash -eq $Expected.ToUpperInvariant())
}

# Python (all users)
if (-not (Test-Path $Python)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Python not found: $Python, and winget is not available. Install Python 3.15 for all users first."
    }
    Write-Host "Python not found. Installing Python 3.15 for all users with winget ..."
    & winget install --id Python.Python.3.15 -e --source winget --scope machine --silent `
        --accept-package-agreements --accept-source-agreements `
        --override "/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Python)) {
        throw ("Python installation failed (exit code $LASTEXITCODE) or $Python was not created. " +
            "If Python 3.15 is installed per-user, remove it first: winget uninstall --id Python.Python.3.15 --scope user")
    }
}

# Build the sessionguard wheel before stopping the service (keeps downtime short)
$build = Join-Path ([IO.Path]::GetTempPath()) "sessionguard-build"
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
Write-Host "Building sessionguard package ..."
Invoke-Native $Python @("-m", "pip", "wheel", "--disable-pip-version-check", "--quiet", "--no-deps",
    "--wheel-dir", $build, $RepoDir)
$wheel = (Get-ChildItem $build -Filter "sessionguard-*.whl" | Select-Object -First 1).FullName

# Fingerprint of the dependencies (Python version + [project].dependencies in pyproject.toml)
$fingerprint = & $Python -I -c "import sys, json, hashlib, tomllib; deps = tomllib.load(open(sys.argv[1], 'rb'))['project']['dependencies']; print(hashlib.sha256(json.dumps([sys.version, sorted(deps)]).encode()).hexdigest())" (Join-Path $RepoDir "pyproject.toml")
if ($LASTEXITCODE -ne 0) { throw "Failed to read dependencies from pyproject.toml" }

# Stop the running service before replacing files
$svc = Get-Service $ServiceName -ErrorAction SilentlyContinue
if ($svc -and $svc.Status -ne "Stopped") {
    Write-Host "Stopping service..."
    Stop-Service $ServiceName
}

New-Item -ItemType Directory -Force $InstallDir | Out-Null

# WinSW
if (Test-Sha256 $Wrapper $WinSWSha256) {
    Write-Host "WinSW $WinSWVersion is already in place."
} else {
    $url = "https://github.com/winsw/winsw/releases/download/$WinSWVersion/WinSW-x64.exe"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) "WinSW-x64-$WinSWVersion.exe"
    Write-Host "Downloading $url ..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
    if (-not (Test-Sha256 $tmp $WinSWSha256)) {
        Remove-Item $tmp -Force
        throw "SHA-256 mismatch for $url. Aborting."
    }
    Move-Item $tmp $Wrapper -Force
}

# Application files
$lib = Join-Path $InstallDir "lib"
$marker = Join-Path $lib ".sessionguard-deps"
$pipArgs = @("-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location", "--quiet", "--target", $lib)
$depsUnchanged = (-not $Clean) -and (Test-Path $marker) -and ((Get-Content $marker -Raw).Trim() -eq $fingerprint)
if ($depsUnchanged) {
    Write-Host "Dependencies unchanged. Replacing the sessionguard package only ..."
    Get-ChildItem $lib -Filter "sessionguard*" | Remove-Item -Recurse -Force
    Invoke-Native $Python ($pipArgs + @("--no-deps", $wheel))
} else {
    Write-Host "Installing sessionguard and all dependencies into $lib ..."
    if (Test-Path $lib) { Remove-Item -Recurse -Force $lib }
    Invoke-Native $Python ($pipArgs + @($wheel))
    Set-Content -Path $marker -Value $fingerprint -Encoding ASCII
}
# pip --target moves files out of a private temp folder and keeps its permissions, so Users cannot
# read them. Reset to the inherited permissions: the toast helper runs as the target user.
Invoke-Native "icacls.exe" @($lib, "/reset", "/T", "/Q")
Remove-Item -Recurse -Force $build
Copy-Item (Join-Path $PSScriptRoot "sessionguard_service.py") $InstallDir -Force
$xml = (Get-Content (Join-Path $PSScriptRoot "SessionGuard.xml") -Raw).Replace("__PYTHON__", $Python)
Set-Content -Path (Join-Path $InstallDir "SessionGuard.xml") -Value $xml -Encoding UTF8

# Data directory: accessible only by SYSTEM and Administrators
New-Item -ItemType Directory -Force (Join-Path $DataDir "logs") | Out-Null
Invoke-Native "icacls.exe" @($DataDir, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F")
$config = Join-Path $DataDir "config.toml"
if (-not (Test-Path $config)) {
    Copy-Item (Join-Path $RepoDir "config.example.toml") $config
    Write-Host "Created $config from config.example.toml. Edit it for your users." -ForegroundColor Yellow
}

# Service registration (re-register on update so XML changes such as startmode take effect)
if ($svc) {
    Invoke-Native "sc.exe" @("delete", $ServiceName)
    # Wait until the SCM has actually removed the old registration
    for ($i = 0; $i -lt 20 -and (Get-Service $ServiceName -ErrorAction SilentlyContinue); $i++) {
        Start-Sleep -Milliseconds 500
    }
    if (Get-Service $ServiceName -ErrorAction SilentlyContinue) {
        throw "Service is marked for deletion. Close services.msc / Event Viewer and run this script again."
    }
}
Invoke-Native $Wrapper @("install")

Invoke-Native $Wrapper @("start")
Invoke-Native $Wrapper @("status")
Write-Host "Logs: $(Join-Path $DataDir 'logs')"
