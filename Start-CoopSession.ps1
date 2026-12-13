# Continuous campaign candidate. Open and load both games manually first.
param(
    [ValidateSet('host','client')][string]$Role = 'host',
    [int]$GamePid = 0,
    [string]$HostAddress = '127.0.0.1',
    [string]$JoinCode,
    [ValidateRange(1,65535)][int]$Port = 18772,
    [ValidateSet('1','2','3')][string]$Profile = '1'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$relativeExe = if ($Role -eq 'host') { 'Blood root.exe' } else { '_dev\native-client-game\Blood root.exe' }
$expectedExe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot $relativeExe))
if (-not $GamePid) {
    $games = @(Get-Process | Where-Object { $_.ProcessName -eq 'Blood root' -and $_.Path -eq $expectedExe })
    if ($games.Count -ne 1) { throw 'Open one game for this role and enter an actual map, or supply -GamePid.' }
    $GamePid = $games[0].Id
}
if ((Get-Process -Id $GamePid).Path -ne $expectedExe) { throw 'Game PID does not match the selected role.' }
if ($Role -eq 'client' -and -not $JoinCode) { throw 'Supply the host join code with -JoinCode.' }
$arguments = @('-B', (Join-Path $PSScriptRoot 'tools\campaign_session.py'), '--role', $Role, '--pid', $GamePid,
    '--host', $HostAddress, '--port', $Port, '--profile', $Profile)
if ($JoinCode) { $arguments += @('--join-code', $JoinCode) }
Write-Host 'Continuous campaign candidate. Game input and visual checks remain manual.'
Write-Host 'Ctrl+C requests cleanup. Keep the map running until the helper confirms that cleanup is complete.'
& $pythonExe @arguments
if ($LASTEXITCODE -ne 0) { throw 'Campaign stopped; inspect _dev/coop-session. Do not layer another adapter over an unclean session.' }
