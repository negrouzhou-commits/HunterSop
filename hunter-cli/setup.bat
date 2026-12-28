@echo off
REM hlc Windows 初始化脚本
REM 用法：cd hunter-cli && setup.bat

echo === hlc 初始化 ===
echo.

REM 检查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ✗ 未找到 python，请先安装 Python 3.10+
    echo   下载：https://www.python.org/downloads/
    exit /b 1
)

for /f "tokens=2" %%i in ('python --version 2^>^&1') do set PYTHON_VERSION=%%i
echo ✓ Python %PYTHON_VERSION%

REM 检查 Chrome
set "CHROME_FOUND="
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    set "CHROME_FOUND=1"
    echo ✓ 找到 Google Chrome
) else if exist "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" (
    set "CHROME_FOUND=1"
    echo ✓ 找到 Google Chrome
) else if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" (
    set "CHROME_FOUND=1"
    echo ✓ 找到 Microsoft Edge
) else if exist "C:\Program Files\Microsoft\Edge\Application\msedge.exe" (
    set "CHROME_FOUND=1"
    echo ✓ 找到 Microsoft Edge
) else (
    echo ✗ 未找到 Chrome/Edge，请先安装
    echo   下载：https://www.google.com/chrome/
    exit /b 1
)

REM 创建虚拟环境
if not exist ".venv" (
    echo.
    echo 创建虚拟环境...
    python -m venv .venv
)

REM 安装依赖
echo.
echo 安装依赖...
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt

REM 初始化目录
echo.
echo 初始化目录...
if not exist "state\profile" mkdir "state\profile"
if not exist "config" mkdir "config"

REM 创建默认配置
if not exist "config\hliepin.json" (
    echo 创建默认配置...
    (
        echo {
        echo   "base_url": "https://h.liepin.com",
        echo   "login_url": "https://h.liepin.com/account/login",
        echo   "search": {
        echo     "page": "https://h.liepin.com/search/getConditionItem",
        echo     "input_selectors": ["input[placeholder*='搜索']", "input[placeholder*='关键字']", "input[type='text']"],
        echo     "card_selectors": [".new-resume-card tr"],
        echo     "api_patterns": ["search-resumes", "searchfront4r.h.search"],
        echo     "wait_results_s": 8
        echo   },
        echo   "pace": {
        echo     "min_delay_s": 0.6,
        echo     "max_delay_s": 1.8,
        echo     "search_min_interval_s": 15,
        echo     "batch_rest_every": 3,
        echo     "batch_rest_min_s": 360,
        echo     "batch_rest_max_s": 720,
        echo     "captcha_backoff_min_s": 1800,
        echo     "captcha_backoff_max_s": 3600,
        echo     "resume_min_interval_s": 30,
        echo     "resume_max_interval_s": 90,
        echo     "resume_daily_limit": 150,
        echo     "greet_min_interval_s": 120,
        echo     "greet_max_interval_s": 300,
        echo     "greet_daily_limit": 50
        echo   },
        echo   "limits": {
        echo     "max_interactive_logins_per_24h": 3,
        echo     "login_timeout_s": 180,
        echo     "max_daily_activity": 150
        echo   }
        echo }
    ) > config\hliepin.json
)

echo.
echo ✓ 环境就绪
echo.

REM 询问是否登录
set /p "LOGIN_NOW=是否现在登录猎聘？(y/n) "
if /i "%LOGIN_NOW%"=="y" (
    echo.
    echo 正在打开登录页，请在浏览器中扫码或输入账号密码...
    call .venv\Scripts\python.exe -m hlc login
    echo.
    echo ✓ 登录完成
) else (
    echo.
    echo 稍后可运行 .venv\Scripts\python.exe -m hlc login 登录
)

echo.
echo === 初始化完成 ===
echo.
echo 使用方式：
echo   .venv\Scripts\python.exe -m hlc search "关键词"
echo   .venv\Scripts\python.exe -m hlc resume ^<url^>
echo   .venv\Scripts\python.exe -m hlc daemon start
echo.
echo 或把 .venv\Scripts 加入 PATH 后直接用 hlc 命令
