@echo off
chcp 65001 >nul
title Blood Root 双人联机 Mod - 懒人一键安装
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_coop.ps1"
if errorlevel 1 (
    echo.
    echo [提示] 安装过程未完全成功，请查看上方提示或 _dev\install.log。
    pause
)
