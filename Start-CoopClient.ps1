# Current-original-role LAN client. Run this on the second computer.
param(
    [string]$InviteCode = '',
    [string]$HostAddress = '',
    [string]$JoinCode = '',
    [ValidateRange(1,65535)][int]$Port = 18773,
    [ValidateRange(0,2147483647)][int]$ClientPid = 0,
    [ValidateSet('1','2','3','4')][string]$CoopSlot = '1',
    [switch]$LaunchSandbox
)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
try {
    . (Join-Path $PSScriptRoot 'tools\select-python.ps1')
    $pythonExe = Get-CoopPython
    if (-not $InviteCode -and -not $HostAddress) {
        $rawInput = Read-Host '粘贴房主邀请码（BR1:...）或直接输入房主地址'
        if ($rawInput -match '^(?i)br1[:/]') { $InviteCode = $rawInput } else { $HostAddress = $rawInput }
    }
    if ($InviteCode) {
        $parsedJson = & $pythonExe -B -c "import sys,json; from tools.invite_code import parse_invite; print(json.dumps(parse_invite(sys.argv[1])))" $InviteCode
        if ($LASTEXITCODE -ne 0) { throw '邀请码解析失败。' }
        $parsed = $parsedJson | ConvertFrom-Json
        $HostAddress = [string]$parsed.host
        $Port = [int]$parsed.port
        $JoinCode = [string]$parsed.join_code
    }
    if (-not $JoinCode) { $JoinCode = Read-Host '主机界面显示的加入码' }
    if (-not $HostAddress.Trim()) { throw '主机地址不能为空。' }
    if ($JoinCode.Length -lt 8 -or $JoinCode.Length -gt 256) { throw '加入码必须为 8 至 256 个字符。' }
    $expectedExe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'Blood root.exe'))
    if (-not (Test-Path -LiteralPath $expectedExe -PathType Leaf)) {
        throw '未找到客机原版 Blood root.exe；请将完整 mod 文件夹放在游戏目录内。'
    }
    if (-not $ClientPid) {
        $games = @(Get-Process | Where-Object {
            $_.ProcessName -eq 'Blood root' -and $_.Path -and
            [IO.Path]::GetFullPath($_.Path) -eq $expectedExe
        })
        if ($LaunchSandbox -or $games.Count -eq 0) {
            $sandboxScript = Join-Path $PSScriptRoot 'tools\save_sandbox.py'
            $launchScript = Join-Path $PSScriptRoot 'tools\launch_sandboxed_game.py'
            $summaryJson = & $pythonExe -B $sandboxScript status --coop-slot $CoopSlot --root $PSScriptRoot
            if ($LASTEXITCODE -ne 0) { throw '检查客机独立存档状态失败。' }
            $summary = $summaryJson | ConvertFrom-Json
            $clientSavCount = @($summary.client.files | Where-Object { $_.name -match '\.sav$' }).Count
            $vanillaSavCount = @($summary.vanilla.files | Where-Object { $_.name -match '\.sav$' }).Count
            if ($clientSavCount -eq 0 -and $vanillaSavCount -gt 0) {
                $ans = Read-Host ("客机独立联机档位 $CoopSlot 为空，是否从本机 data/ 只读导入已有存档？[Y/n]")
                if (-not $ans -or $ans.Trim().ToLowerInvariant().StartsWith('y')) {
                    & $pythonExe -B $sandboxScript import-vanilla --coop-slot $CoopSlot --role client --root $PSScriptRoot | Out-Null
                    if ($LASTEXITCODE -ne 0) { throw '导入本机原版存档失败。' }
                    Write-Host "已将原版存档只读复制到客机联机档位 $CoopSlot。"
                }
            }
            $launchDir = Join-Path $PSScriptRoot '_dev\save-launch'
            New-Item -ItemType Directory -Force -Path $launchDir | Out-Null
            $readyFile = Join-Path $launchDir ("remote-client-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + ".ready.json")
            Write-Host "正在以独立联机档（槽位 $CoopSlot）启动客机游戏..."
            Start-Process -FilePath $pythonExe -ArgumentList @(
                '-B', ('"' + $launchScript + '"'),
                '--role', 'client',
                '--coop-slot', $CoopSlot,
                '--exe', ('"' + $expectedExe + '"'),
                '--root', ('"' + $PSScriptRoot + '"'),
                '--ready-file', ('"' + $readyFile + '"')
            ) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden | Out-Null
            $deadline = (Get-Date).AddSeconds(15)
            $ready = $null
            while ((Get-Date) -lt $deadline) {
                if (Test-Path -LiteralPath $readyFile -PathType Leaf) {
                    try {
                        $raw = Get-Content -LiteralPath $readyFile -Raw -Encoding UTF8
                        if ($raw) { $ready = $raw | ConvertFrom-Json; break }
                    } catch {}
                }
                Start-Sleep -Milliseconds 200
            }
            if (Test-Path -LiteralPath $readyFile) { Remove-Item -LiteralPath $readyFile -Force -ErrorAction SilentlyContinue }
            if (-not $ready -or -not $ready.ok) {
                $errMsg = if ($ready -and $ready.error) { $ready.error } else { '等待游戏启动超时' }
                throw ('客机独立存档游戏启动失败：' + $errMsg)
            }
            $ClientPid = [int]$ready.pid
            Read-Host ("已启动客机游戏（PID $ClientPid，独立存档槽位 $CoopSlot）。请在游戏窗口里读档并进入实际地图，然后按 Enter 连接主机") | Out-Null
        } elseif ($games.Count -ne 1) {
            throw '检测到多个 Blood root.exe 窗口；请只保留一个，或用 -ClientPid 指定。'
        } else {
            $ClientPid = $games[0].Id
        }
    }
    $process = Get-Process -Id $ClientPid
    if (-not $process.Path -or [IO.Path]::GetFullPath($process.Path) -ne $expectedExe) {
        throw 'ClientPid 必须对应客机项目根目录下的原版 Blood root.exe。'
    }

    Write-Host '正在连接主机。请先启动主机，再保持客机游戏处于实际地图。'
    Write-Host '本入口使用当前双人角色、独立原生存档隔离与持续切图；剧情保存策略由主机选择的同步模式控制。'
    $agent = Join-Path $PSScriptRoot 'tools\remote_role_agent.py'
    & $pythonExe -B -u $agent --pid $ClientPid --host $HostAddress --port $Port "--join-code=$($JoinCode.Trim())"
    if ($LASTEXITCODE -ne 0) { throw '客机联机异常结束；请查看上方错误与清理状态。' }
    Write-Host '客机已停止，原生清理已完成。'
} catch {
    Write-Host ('错误：' + $_.Exception.Message) -ForegroundColor Red
    $global:LASTEXITCODE = 1
} finally {
    if ($Host.UI.RawUI.WindowTitle -ne $null) { Read-Host '按 Enter 关闭客机窗口' | Out-Null }
}
exit $LASTEXITCODE
