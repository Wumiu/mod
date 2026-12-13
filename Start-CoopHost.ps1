# LAN diagnostic entry. The user loads the original game/map first.
param(
    [ValidateRange(15,300)][int]$Seconds = 300,
    [ValidateRange(1,65535)][int]$Port = 18772,
    [int]$HostPid = 0
)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$expectedExe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'Blood root.exe'))
if (-not $HostPid) {
    $games = @(Get-Process | Where-Object { $_.ProcessName -eq 'Blood root' -and $_.Path -eq $expectedExe })
    if ($games.Count -ne 1) { throw 'Load one original game and enter the map, or supply -HostPid.' }
    $HostPid = $games[0].Id
}
if ((Get-Process -Id $HostPid).Path -ne $expectedExe) { throw 'Host PID must be the original game in this project.' }
$report = Join-Path $PSScriptRoot ('_dev\lan-host-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff') + '.json')
Write-Host 'Bounded LAN diagnostic: partner joins with your IPv4 address and the code printed below.'
Write-Host 'Keep the current map running. Ctrl+C requests safe native cleanup; do not force-kill the helper.'
& $pythonExe -B (Join-Path $PSScriptRoot 'tools\local_player_probe.py') --pid $HostPid --combat --vitals --network-host --listen 0.0.0.0 --port $Port --seconds $Seconds --ticks 18000 --output $report
if ($LASTEXITCODE -ne 0) { throw ('LAN host stopped with an error; inspect ' + $report) }
