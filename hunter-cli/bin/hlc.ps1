#!/usr/bin/env pwsh
# Hunter Liepin CLI for Windows PowerShell
# 自动检测脚本位置，支持从任意目录调用

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir

# 设置 PYTHONPATH
$env:PYTHONPATH = "$ProjectDir;$env:PYTHONPATH"

# 优先用项目 .venv，否则用系统 python
$VenvPython = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    & $VenvPython -m hlc @args
} else {
    python -m hlc @args
}
