@echo off
chcp 65001 >nul
title Blood Root 双人联机 Mod - 一键导出诊断日志
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root = '%~dp0'.TrimEnd('\'); $env:PYTHONIOENCODING = 'utf-8'; $py = $null; $bundled = Join-Path $root 'python\python.exe'; if (Test-Path -LiteralPath $bundled) { $py = $bundled } elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -B (Join-Path $root 'tools\collect_logs.py') --open; exit $LASTEXITCODE } elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = 'python' } else { Write-Host '[错误] 未检测到 Python，请先运行 一键安装.bat。'; pause; exit 1 }; & $py -B (Join-Path $root 'tools\collect_logs.py') --open; exit $LASTEXITCODE"
echo.
pause
