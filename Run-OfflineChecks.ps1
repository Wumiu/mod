# Safe when the user cannot operate the game: this never runs a native game test.
param([switch]$VerifyAbi)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
. (Join-Path $PSScriptRoot 'tools\select-python.ps1')
$pythonExe = Get-CoopPython
$nodeExe = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe'
if (-not (Test-Path -LiteralPath $nodeExe)) {
    $nodeExe = (Get-Command node -ErrorAction Stop).Source
}
$arguments = @('-B', (Join-Path $PSScriptRoot 'tools\offline_checks.py'), '--node', $nodeExe)
if ($VerifyAbi) { $arguments += '--verify-abi' }
& $pythonExe @arguments
if ($LASTEXITCODE -ne 0) { throw 'Offline verification failed; inspect its reported log directory.' }
