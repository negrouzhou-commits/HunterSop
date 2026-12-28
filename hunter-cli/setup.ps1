#!/usr/bin/env pwsh
# hlc Windows PowerShell 初始化脚本
# 用法：cd hunter-cli && .\setup.ps1

$ErrorActionPreference = "Stop"

Write-Host "=== hlc 初始化 ===" -ForegroundColor Cyan
Write-Host ""

# 检查 Python
try {
    $PythonVersion = python --version 2>&1 | ForEach-Object { $_.ToString() }
    if ($PythonVersion -match "Python (\d+)\.(\d+)") {
        $Major = [int]$Matches[1]
        $Minor = [int]$Matches[2]
        if ($Major -lt 3 -or ($Major -eq 3 -and $Minor -lt 10)) {
            Write-Host "✗ 需要 Python 3.10+，当前版本: $PythonVersion" -ForegroundColor Red
            exit 1
        }
        Write-Host "✓ $PythonVersion" -ForegroundColor Green
    } else {
        Write-Host "✗ 未找到 python，请先安装 Python 3.10+" -ForegroundColor Red
        Write-Host "  下载：https://www.python.org/downloads/" -ForegroundColor Yellow
        exit 1
    }
} catch {
    Write-Host "✗ 未找到 python，请先安装 Python 3.10+" -ForegroundColor Red
    Write-Host "  下载：https://www.python.org/downloads/" -ForegroundColor Yellow
    exit 1
}

# 检查 Chrome
$ChromePaths = @(
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
)

$ChromeFound = $false
foreach ($path in $ChromePaths) {
    if (Test-Path $path) {
        Write-Host "✓ 找到 Chrome/Edge" -ForegroundColor Green
        $ChromeFound = $true
        break
    }
}

if (-not $ChromeFound) {
    # 尝试从 PATH 找
    try {
        $chrome = Get-Command chrome -ErrorAction SilentlyContinue
        if ($chrome) {
            Write-Host "✓ 找到 Chrome (PATH)" -ForegroundColor Green
            $ChromeFound = $true
        }
    } catch {}
}

if (-not $ChromeFound) {
    Write-Host "✗ 未找到 Chrome/Edge，请先安装" -ForegroundColor Red
    Write-Host "  下载：https://www.google.com/chrome/" -ForegroundColor Yellow
    exit 1
}

# 创建虚拟环境
if (-not (Test-Path ".venv")) {
    Write-Host ""
    Write-Host "创建虚拟环境..." -ForegroundColor Cyan
    python -m venv .venv
}

# 激活虚拟环境并安装依赖
Write-Host ""
Write-Host "安装依赖..." -ForegroundColor Cyan
& .\.venv\Scripts\Activate.ps1
pip install -q -r requirements.txt

# 初始化目录
Write-Host ""
Write-Host "初始化目录..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "state\profile" | Out-Null
New-Item -ItemType Directory -Force -Path "config" | Out-Null

# 创建默认配置
if (-not (Test-Path "config\hliepin.json")) {
    Write-Host "创建默认配置..." -ForegroundColor Cyan
    $Config = @{
        base_url = "https://h.liepin.com"
        login_url = "https://h.liepin.com/account/login"
        search = @{
            page = "https://h.liepin.com/search/getConditionItem"
            input_selectors = @("input[placeholder*='搜索']", "input[placeholder*='关键字']", "input[type='text']")
            card_selectors = @(".new-resume-card tr")
            api_patterns = @("search-resumes", "searchfront4r.h.search")
            wait_results_s = 8
        }
        pace = @{
            min_delay_s = 0.6
            max_delay_s = 1.8
            search_min_interval_s = 15
            batch_rest_every = 3
            batch_rest_min_s = 360
            batch_rest_max_s = 720
            captcha_backoff_min_s = 1800
            captcha_backoff_max_s = 3600
            resume_min_interval_s = 30
            resume_max_interval_s = 90
            resume_daily_limit = 150
            greet_min_interval_s = 120
            greet_max_interval_s = 300
            greet_daily_limit = 50
        }
        limits = @{
            max_interactive_logins_per_24h = 3
            login_timeout_s = 180
            max_daily_activity = 150
        }
    }
    $Config | ConvertTo-Json -Depth 10 | Out-File -FilePath "config\hliepin.json" -Encoding UTF8
}

Write-Host ""
Write-Host "✓ 环境就绪" -ForegroundColor Green
Write-Host ""

# 询问是否登录
$LoginNow = Read-Host "是否现在登录猎聘？(y/n)"
if ($LoginNow -eq "y" -or $LoginNow -eq "Y") {
    Write-Host ""
    Write-Host "正在打开登录页，请在浏览器中扫码或输入账号密码..." -ForegroundColor Cyan
    & .\.venv\Scripts\python.exe -m hlc login
    Write-Host ""
    Write-Host "✓ 登录完成" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "稍后可运行 .\.venv\Scripts\python.exe -m hlc login 登录" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "=== 初始化完成 ===" -ForegroundColor Cyan
Write-Host ""
Write-Host "使用方式："
Write-Host "  .\.venv\Scripts\python.exe -m hlc search `"关键词`""
Write-Host "  .\.venv\Scripts\python.exe -m hlc resume <url>"
Write-Host "  .\.venv\Scripts\python.exe -m hlc daemon start"
Write-Host ""
Write-Host "或把 .venv\Scripts 加入 PATH 后直接用 hlc 命令" -ForegroundColor Yellow
