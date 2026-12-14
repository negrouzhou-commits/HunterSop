@echo off
setlocal
cd /d "%~dp0"
title Hunter Capture 安装程序

echo ============================================
echo    Hunter Capture - 候选人抓取工具 安装
echo ============================================
echo.

echo [1/4] 检测 Python...
set "PYEXE="
py -3 --version >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  python --version >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  echo.
  echo 未检测到 Python 3。
  echo 请先安装 Python 3.10 或更高版本: https://www.python.org/downloads/
  echo 安装时务必勾选 "Add Python to PATH"，装好后重新运行本文件。
  echo.
  pause
  exit /b 1
)
%PYEXE% --version
echo.

echo [2/4] 安装依赖（首次约 1 分钟，请稍候）...
if not exist ".venv\Scripts\python.exe" (
  %PYEXE% -m venv .venv
)
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r "server\requirements.txt"
if errorlevel 1 (
  echo 依赖安装失败，请检查网络后重试。
  pause
  exit /b 1
)
echo.

echo [3/4] 配置 API Key...
if not exist "server\.env" (
  copy "server\.env.example" "server\.env" >nul
  echo 即将打开配置文件：把 OPENAI_API_KEY= 后面替换成你的 key，
  echo 保存并关闭记事本后，安装会自动继续。
  echo （装好后也可随时用浏览器打开 http://127.0.0.1:8765/ 改配置）
  echo.
  notepad "server\.env"
) else (
  echo 已存在 server\.env，跳过配置。
)
echo.

echo [4/4] 设置开机自启并启动服务...
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
> "HunterCapture.bat" echo @echo off
>> "HunterCapture.bat" echo start "" "%CD%\.venv\Scripts\pythonw.exe" "%CD%\server\server.py"
copy /Y "HunterCapture.bat" "%STARTUP%\HunterCapture.bat" >nul
start "" "%CD%\.venv\Scripts\pythonw.exe" "%CD%\server\server.py"
echo 服务已在后台启动。

echo.
echo ============================================
echo   安装完成！
echo ============================================
echo.
echo  服务已运行，并已设置为开机自动启动。
echo.
echo  最后一步：安装 Chrome 插件
echo   1. 浏览器打开  chrome://extensions
echo   2. 右上角开启「开发者模式」
echo   3. 点「加载已解压的扩展程序」
echo   4. 选择本文件夹里的  extension  文件夹
echo.
echo  之后打开简历页面，点浏览器工具栏图标即可抓取。
echo  档案保存在本文件夹的 candidates 目录下。
echo.
pause
