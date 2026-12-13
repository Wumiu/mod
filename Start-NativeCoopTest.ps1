# User-operated bounded player-replication test; load both games manually first.
param([ValidateRange(15, 300)][int]$Seconds = 300, [int]$HostPid = 0, [int]$ClientPid = 0)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$mainExe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'Blood root.exe'))
$clientExe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '_dev\native-client-game\Blood root.exe'))
$games = @(Get-Process | Where-Object { $_.ProcessName -eq 'Blood root' })
if (-not $HostPid) {
    $matches = @($games | Where-Object { $_.Path -eq $mainExe })
    if ($matches.Count -ne 1) { throw 'Load the original game, or supply -HostPid.' }
    $HostPid = $matches[0].Id
}
if (-not $ClientPid) {
    $matches = @($games | Where-Object { $_.Path -eq $clientExe })
    if ($matches.Count -ne 1) { throw 'Load the isolated test-copy game, or supply -ClientPid.' }
    $ClientPid = $matches[0].Id
}
Write-Host ('Host PID: ' + $HostPid + '; test-copy PID: ' + $ClientPid)
& $pythonExe -B (Join-Path $PSScriptRoot 'tools\run_native_coop_test.py') --host-pid $HostPid --client-pid $ClientPid --seconds $Seconds
if ($LASTEXITCODE -ne 0) { throw 'Native player-replication test stopped; inspect its reported log directory.' }
