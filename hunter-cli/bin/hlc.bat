@echo off
REM Hunter Liepin CLI for Windows
REM 自动检测脚本位置，支持从任意目录调用

setlocal

REM 获取脚本所在目录
set "SCRIPT_DIR=%~dp0"
set "PROJECT_DIR=%SCRIPT_DIR%.."

REM 设置 PYTHONPATH
set "PYTHONPATH=%PROJECT_DIR%;%PYTHONPATH%"

REM 优先用项目 .venv，否则用系统 python
if exist "%PROJECT_DIR%\.venv\Scripts\python.exe" (
    "%PROJECT_DIR%\.venv\Scripts\python.exe" -m hlc %*
) else (
    python -m hlc %*
)
