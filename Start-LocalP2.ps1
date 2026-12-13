# Experimental local movement only. Enter the lower entrance map first.
param([ValidateRange(1, 60)][int]$Seconds = 60)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$reportDirectory = Join-Path $PSScriptRoot '_dev'
$reportName = 'p2-keyboard-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json'
$reportPath = Join-Path $reportDirectory $reportName
Write-Host 'Local P2 movement experiment: J = left, L = right, I = jump, F10 = stop.'
Write-Host 'Focus the game window. Keep this map open. Combat and multiplayer are not implemented.'
& $pythonExe -B (Join-Path $PSScriptRoot 'tools\local_player_probe.py') --mode keyboard --ticks 3600 --seconds $Seconds --output $reportPath
if ($LASTEXITCODE -ne 0) { throw ('P2 experiment failed; see report: ' + $reportPath) }
