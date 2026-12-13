# Bounded native combat prototype. Keep the verified frame-9 map open.
param([ValidateRange(1, 300)][int]$Seconds = 300)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$reportDirectory = Join-Path $PSScriptRoot '_dev'
$reportPath = Join-Path $reportDirectory ('p2-native-combat-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
Write-Host 'Local P2: J/L = move, I = jump, U = one native returning attack, F10 = finish.'
Write-Host 'P2 has independent HP, an overhead health bar and common enemy damage. Stay on this map.'
Write-Host 'Full abilities, status effects, revival and networking are pending.'
& $pythonExe -B (Join-Path $PSScriptRoot 'tools\local_player_probe.py') --combat --vitals --mode keyboard --ticks 18000 --seconds $Seconds --output $reportPath
if ($LASTEXITCODE -ne 0) { throw ('P2 native combat experiment failed; see report: ' + $reportPath) }
