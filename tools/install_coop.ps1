# Blood Root Co-op Mod — One-Click Lazy Installer
# Detects/installs 64-bit Python 3.10-3.14, installs runtime deps into local
# _dev\python_modules (with China PyPI mirror fallback), verifies runtime_probe,
# and optionally launches 启动联机.vbs immediately.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$devDir = Join-Path $root '_dev'
$moduleDir = Join-Path $devDir 'python_modules'
$logFile = Join-Path $devDir 'install.log'
New-Item -ItemType Directory -Force -Path $devDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'

function Log-Line([string]$text) {
    $ts = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value "[$ts] $text"
    Write-Host $text
}

Write-Host '============================================================' -ForegroundColor Cyan
Write-Host '        Blood Root 双人联机 Mod — 懒人一键安装程序' -ForegroundColor Cyan
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ''

# 1. Check game directory placement
$exePath = Join-Path $root 'Blood root.exe'
$datPath = Join-Path $root 'Blood root.dat'
if (-not (Test-Path -LiteralPath $exePath) -or -not (Test-Path -LiteralPath $datPath)) {
    Write-Host '[警告] 当前目录未同时找到 Blood root.exe 与 Blood root.dat！' -ForegroundColor Yellow
    Write-Host "       当前目录：$root" -ForegroundColor Yellow
    Write-Host '       请确保把补丁解压到游戏根目录（与 Blood root.exe 同一文件夹）。' -ForegroundColor Yellow
    Write-Host '       （你可以先继续安装运行环境，装完后再把补丁文件移到游戏根目录。）' -ForegroundColor DarkYellow
    Write-Host ''
} else {
    Log-Line "[1/4] 已检测到游戏本体：$exePath"
}

# 2. Locate a usable 64-bit Python 3.10..3.14 with tkinter
function Find-SuitablePython {
    $bundled = Join-Path $root 'python\python.exe'
    $probeCode = 'import sys, struct, tkinter; ok = (3,10) <= sys.version_info[:2] <= (3,14) and struct.calcsize("P") == 8; print(sys.executable if ok else "")'
    $candidates = @()
    if (Test-Path -LiteralPath $bundled) {
        $candidates += @{ Cmd = $bundled; Prefix = @() }
    }
    foreach ($ver in @('-3.13', '-3.12', '-3.14', '-3.11', '-3.10', '-3')) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $candidates += @{ Cmd = 'py'; Prefix = @($ver) }
        }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $candidates += @{ Cmd = 'python'; Prefix = @() }
    }
    foreach ($c in $candidates) {
        try {
            $out = @(& $c.Cmd @($c.Prefix) -B -c $probeCode 2>$null)
            if ($LASTEXITCODE -eq 0 -and $out.Count -ge 1) {
                $p = $out[0].Trim()
                if ($p -and (Test-Path -LiteralPath $p)) {
                    return $p
                }
            }
        } catch {}
    }
    return $null
}

$pyExe = Find-SuitablePython
if (-not $pyExe) {
    Log-Line '[2/4] 未检测到可用的 64 位 Python（3.10–3.14，含 tkinter）。'
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $ans = Read-Host '是否尝试通过 Windows 自带 winget 自动安装 Python 3.13（64位）？输入 Y 安装，回车跳过'
        if ($ans -match '^[Yy]') {
            Log-Line '正在通过 winget 安装 Python 3.13（64位）...'
            & winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
            # Refresh PATH for current session
            $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
            $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
            $env:Path = "$userPath;$machinePath"
            $pyExe = Find-SuitablePython
        }
    }
    if (-not $pyExe) {
        Write-Host ''
        Write-Host '[需要安装 Python]' -ForegroundColor Red
        Write-Host '请下载安装 64 位 Python 3.13（安装时务必勾选 Add python.exe to PATH 与 tcl/tk）：' -ForegroundColor Yellow
        Write-Host '  https://www.python.org/downloads/release/python-3132/' -ForegroundColor Cyan
        Write-Host '装完后重新双击 一键安装.bat 即可。' -ForegroundColor Yellow
        exit 1
    }
}
Log-Line "[2/4] 已找到 64 位 Python：$pyExe"

# 3. Install requirements-friend.txt into project-local _dev\python_modules
$reqFile = Join-Path $root 'requirements-friend.txt'
if (-not (Test-Path -LiteralPath $reqFile)) {
    throw "缺少依赖清单：$reqFile"
}
$env:PYTHONPATH = $moduleDir + [IO.Path]::PathSeparator + $env:PYTHONPATH
$probeScript = Join-Path $root 'tools\runtime_probe.py'
$needInstall = $true
try {
    $probeOut = @(& $pyExe -B $probeScript 2>$null)
    if ($LASTEXITCODE -eq 0 -and $probeOut.Count -ge 1) {
        & $pyExe -B -c "import cryptography" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $needInstall = $false
            Log-Line '[3/4] 检测到运行依赖（numpy / frida / cryptography）已就绪，跳过重复下载。'
        }
    }
} catch {}

if ($needInstall) {
    New-Item -ItemType Directory -Force -Path $moduleDir | Out-Null
    $mirrors = @(
        @{ Name = '清华镜像源'; Url = 'https://pypi.tuna.tsinghua.edu.cn/simple' },
        @{ Name = '阿里云镜像源'; Url = 'https://mirrors.aliyun.com/pypi/simple/' },
        @{ Name = 'PyPI 官方源'; Url = 'https://pypi.org/simple' }
    )
    $installed = $false
    foreach ($m in $mirrors) {
        Log-Line "[3/4] 正在使用 $($m.Name) 安装联机依赖到 _dev\python_modules ..."
        try {
            & $pyExe -m pip install --upgrade --no-warn-script-location --target $moduleDir -r $reqFile -i $m.Url 2>&1 | Tee-Object -FilePath $logFile -Append | Out-Host
            if ($LASTEXITCODE -eq 0) {
                $installed = $true
                break
            }
        } catch {
            Log-Line "镜像 $($m.Name) 安装失败：$($_.Exception.Message)"
        }
    }
    if (-not $installed) {
        throw '依赖安装失败，请检查网络连接或查看 _dev\install.log。'
    }
}

# 4. Final runtime verification
Log-Line '[4/4] 正在校验运行环境（frida / numpy / cryptography / tkinter）...'
$verifyCode = @"
import sys, numpy, frida, cryptography, tkinter
print(f'OK: Python {sys.version.split()[0]} | numpy {numpy.__version__} | frida {frida.__version__} | cryptography {cryptography.__version__}')
"@
$verifyOut = @(& $pyExe -B -c $verifyCode 2>&1)
if ($LASTEXITCODE -ne 0) {
    Log-Line ($verifyOut -join "`n")
    throw '环境校验未通过，请查看 _dev\install.log。'
}
Log-Line ($verifyOut -join ' ')
$probeFinal = @(& $pyExe -B $probeScript 2>&1)
if ($LASTEXITCODE -ne 0) {
    Log-Line ($probeFinal -join "`n")
    throw 'tools/runtime_probe.py 校验失败。'
}

Write-Host ''
Write-Host '============================================================' -ForegroundColor Green
Write-Host '  安装完成！以后直接双击 启动联机.vbs 即可开始联机。' -ForegroundColor Green
Write-Host '  ※ 遇到问题可双击 一键导出日志.bat 生成脱敏诊断包。' -ForegroundColor Green
Write-Host '  ※ 游玩前请务必先看：MOD玩之前读我！！！！！使用须知.txt' -ForegroundColor Yellow
Write-Host '============================================================' -ForegroundColor Green
Write-Host ''
$go = Read-Host '按回车键立即打开联机启动器（输入 N 退出）'
if ($go -notmatch '^[Nn]') {
    $vbs = Join-Path $root '启动联机.vbs'
    if (Test-Path -LiteralPath $vbs) {
        Start-Process -FilePath 'wscript.exe' -ArgumentList @('//nologo', $vbs) -WorkingDirectory $root
    }
}
