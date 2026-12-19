<#
.SYNOPSIS
    Helper for install.ps1 / uninstall.ps1: re-run a script as administrator (shows the UAC prompt).
#>
function Test-Administrator {
    $principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# Runs the script in a new elevated window, waits for it and returns its exit code.
function Invoke-Elevated([string]$ScriptPath, [Collections.IDictionary]$Parameters) {
    $quote = { param($s) "'" + ([string]$s).Replace("'", "''") + "'" }
    $scriptArgs = foreach ($p in $Parameters.GetEnumerator()) {
        if ($p.Value -is [switch]) { "-$($p.Key):`$$([bool]$p.Value)" } else { "-$($p.Key) $(& $quote $p.Value)" }
    }
    # The new window would close immediately, so keep it open until the result has been read
    $command = @"
`$code = 0
try {
    Set-Location -LiteralPath $(& $quote (Get-Location -PSProvider FileSystem).ProviderPath)
    & $(& $quote $ScriptPath) $($scriptArgs -join ' ')
} catch {
    `$code = 1
    Write-Host "ERROR: `$_" -ForegroundColor Red
}
[void](Read-Host 'Press Enter to close')
exit `$code
"@
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    $shell = (Get-Process -Id $PID).Path
    Write-Host "Administrator rights are required. Continuing in a new window ..."
    try {
        $process = Start-Process $shell -Verb RunAs -Wait -PassThru -ErrorAction Stop -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", (Get-ExecutionPolicy), "-EncodedCommand", $encoded)
    } catch {
        throw "Could not get administrator rights (UAC prompt was declined?): $_"
    }
    $process.ExitCode
}
