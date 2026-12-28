#!/bin/zsh
# hlc 一键初始化脚本
# 用法：cd hunter-cli && ./setup.sh

echo "=== hlc 初始化 ==="
echo ""

# 检查 Python 版本
PYTHON_VERSION=$(python3 --version 2>&1 | awk '{print $2}')
PYTHON_MAJOR=$(echo $PYTHON_VERSION | cut -d. -f1)
PYTHON_MINOR=$(echo $PYTHON_VERSION | cut -d. -f2)

if [ "$PYTHON_MAJOR" -lt 3 ] || ([ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 10 ]); then
    echo "✗ 需要 Python 3.10+，当前版本: $PYTHON_VERSION"
    exit 1
fi
echo "✓ Python $PYTHON_VERSION"

# 检查 Chrome
if [ -f "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]; then
    echo "✓ 找到 Google Chrome"
elif [ -f "/Applications/Chromium.app/Contents/MacOS/Chromium" ]; then
    echo "✓ 找到 Chromium"
elif [ -f "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" ]; then
    echo "✓ 找到 Microsoft Edge"
else
    echo "✗ 未找到 Chrome/Chromium/Edge，请先安装"
    exit 1
fi

# 创建虚拟环境
if [ ! -d ".venv" ]; then
    echo ""
    echo "创建虚拟环境..."
    python3 -m venv .venv
fi

# 安装依赖
echo ""
echo "安装依赖..."
.venv/bin/pip install -r requirements.txt

# 安装 patchright 浏览器（如果需要）
echo ""
echo "检查 patchright 浏览器..."
.venv/bin/python -c "from patchright.sync_api import sync_playwright; print('✓ patchright 可用')" 2>/dev/null || {
    echo "安装 patchright 浏览器..."
    .venv/bin/python -m patchright install chromium
}

# 初始化 state 目录
echo ""
echo "初始化目录..."
mkdir -p state/profile state
mkdir -p config

# 检查配置文件
if [ ! -f "config/hliepin.json" ]; then
    echo "⚠️  配置文件不存在，创建默认配置..."
    cat > config/hliepin.json << 'JSONEOF'
{
  "base_url": "https://h.liepin.com",
  "login_url": "https://h.liepin.com/account/login",
  "search": {
    "page": "https://h.liepin.com/search/getConditionItem",
    "input_selectors": [
      "input[placeholder*='搜索']",
      "input[placeholder*='关键字']",
      "input[type='text']"
    ],
    "card_selectors": [
      ".new-resume-card tr"
    ],
    "api_patterns": [
      "search-resumes",
      "searchfront4r.h.search"
    ],
    "wait_results_s": 8
  },
  "pace": {
    "min_delay_s": 0.6,
    "max_delay_s": 1.8,
    "search_min_interval_s": 15,
    "batch_rest_every": 3,
    "batch_rest_min_s": 360,
    "batch_rest_max_s": 720,
    "captcha_backoff_min_s": 1800,
    "captcha_backoff_max_s": 3600,
    "resume_min_interval_s": 30,
    "resume_max_interval_s": 90,
    "resume_daily_limit": 150,
    "greet_min_interval_s": 120,
    "greet_max_interval_s": 300,
    "greet_daily_limit": 50
  },
  "limits": {
    "max_interactive_logins_per_24h": 3,
    "login_timeout_s": 180,
    "max_daily_activity": 150
  }
}
JSONEOF
    echo "✓ 已创建默认配置"
else
    echo "✓ 配置文件已存在"
fi

echo ""
echo "=== 初始化完成 ==="
echo ""
echo "下一步："
echo "  1. 运行 hlc login 登录猎聘账号"
echo "  2. 运行 hlc daemon start 启动常驻浏览器（可选）"
echo "  3. 开始使用：hlc search '关键词'"
echo ""
echo "常用命令："
echo "  hlc login          # 登录"
echo "  hlc daemon start   # 启动常驻浏览器"
echo "  hlc search '嵌入式'  # 搜索"
echo "  hlc resume <url>   # 读简历"
echo "  hlc risk           # 查看风控状态"
