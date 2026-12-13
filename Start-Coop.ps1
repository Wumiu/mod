# Opens manual controls only. No game is started or attached on opening.
# Double-clicking a .ps1 does not run it under the default Windows policy.
# Use Start-Coop.vbs (hidden, no terminal) or Start-Coop.cmd instead.
param([switch]$ClientMode, [switch]$HostMode, [switch]$SakuraMode)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$logDir = Join-Path $root '_dev'
$log = Join-Path $logDir 'launcher-start.log'
try {
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $env:PYTHONIOENCODING = 'utf-8'
    . (Join-Path $root 'tools\select-python.ps1')
    $pythonExe = Get-CoopPython
    $launcher = Join-Path $root 'tools\coop_launcher.py'
    if (-not (Test-Path -LiteralPath $launcher)) { throw "launcher is missing: $launcher" }
    $quotedLauncher = '"' + $launcher + '"'
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $stdoutLog = Join-Path $logDir ("launcher-ui-$stamp.stdout.log")
    $stderrLog = Join-Path $logDir ("launcher-ui-$stamp.stderr.log")
    $launcherArgs = @('-B', $quotedLauncher)
    if ($ClientMode) { $launcherArgs += '--client-mode' }
    elseif ($SakuraMode) { $launcherArgs += '--sakura-host' }
    elseif ($HostMode) { $launcherArgs += '--host-mode' }
    $process = Start-Process -FilePath $pythonExe -ArgumentList $launcherArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    Start-Sleep -Milliseconds 1200
    if ($process.HasExited) {
        throw "launcher exited during startup with code $($process.ExitCode). See $stderrLog."
    }
    Add-Content -LiteralPath $log -Encoding UTF8 -Value ("{0} launcher started pid={1} python={2} stdout={3} stderr={4}" -f (Get-Date).ToString('s'), $process.Id, $pythonExe, $stdoutLog, $stderrLog)
} catch {
    $message = $_.Exception.Message
    Add-Content -LiteralPath $log -Encoding UTF8 -Value ("{0} START FAILED: {1}" -f (Get-Date).ToString('s'), $message)
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $nl = [Environment]::NewLine
        [System.Windows.Forms.MessageBox]::Show(
            ("启动器没有打开。" + $nl + $nl + $message + $nl + $nl + "日志：" + $log + $nl + $nl + "请把日志内容发给开发者。"),
            'Blood Root 启动失败',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
    } catch { Write-Host $message }
}
