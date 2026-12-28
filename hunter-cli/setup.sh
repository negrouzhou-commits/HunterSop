#!/bin/zsh
# hlc 一键初始化：装环境 + 装依赖 + 登录猎聘
# 用法：cd hunter-cli && ./setup.sh

set -e  # 遇到错误立即退出

echo "=== hlc 初始化 ==="
echo ""

# 检查 Python
if ! command -v python3 &> /dev/null; then
    echo "✗ 未找到 python3，请先安装 Python 3.10+"
    exit 1
fi

PYTHON_VERSION=$(python3 --version 2>&1 | awk '{print $2}')
PYTHON_MAJOR=$(echo $PYTHON_VERSION | cut -d. -f1)
PYTHON_MINOR=$(echo $PYTHON_VERSION | cut -d. -f2)

if [ "$PYTHON_MAJOR" -lt 3 ] || ([ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 10 ]); then
    echo "✗ 需要 Python 3.10+，当前版本: $PYTHON_VERSION"
    exit 1
fi
echo "✓ Python $PYTHON_VERSION"

# 检查 Chrome
CHROME_PATH=""
if [ -f "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]; then
    CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    echo "✓ 找到 Google Chrome"
elif [ -f "/Applications/Chromium.app/Contents/MacOS/Chromium" ]; then
    CHROME_PATH="/Applications/Chromium.app/Contents/MacOS/Chromium"
    echo "✓ 找到 Chromium"
elif [ -f "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" ]; then
    CHROME_PATH="/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
    echo "✓ 找到 Microsoft Edge"
else
    echo "✗ 未找到 Chrome/Chromium/Edge，请先安装"
    echo "  下载：https://www.google.com/chrome/"
    exit 1
fi

# 创建虚拟环境
if [ ! -d ".venv" ]; then
    echo ""
    echo "创建虚拟环境..."
    python3 -m venv .venv
fi

# 激活虚拟环境并安装依赖
echo ""
echo "安装依赖..."
.venv/bin/pip install -q -r requirements.txt

# 安装 patchright 浏览器
if ! .venv/bin/python -c "from patchright.sync_api import sync_playwright" 2>/dev/null; then
    echo ""
    echo "安装 patchright 浏览器..."
    .venv/bin/python -m patchright install chromium
fi

# 初始化目录
echo ""
echo "初始化目录..."
mkdir -p state/profile config

# 创建默认配置（如果不存在）
if [ ! -f "config/hliepin.json" ]; then
    cat > config/hliepin.json << 'JSONEOF'
{
  "base_url": "https://h.liepin.com",
  "login_url": "https://h.liepin.com/account/login",
  "search": {
    "page": "https://h.liepin.com/search/getConditionItem",
    "input_selectors": ["input[placeholder*='搜索']", "input[placeholder*='关键字']", "input[type='text']"],
    "card_selectors": [".new-resume-card tr"],
    "api_patterns": ["search-resumes", "searchfront4r.h.search"],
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
fi

echo ""
echo "✓ 环境就绪"
echo ""

# 询问是否立即登录
read -p "是否现在登录猎聘？(y/n) " -n 1 -r
echo ""
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo ""
    echo "正在打开登录页，请在浏览器中扫码或输入账号密码..."
    ./bin/hlc login
    echo ""
    echo "✓ 登录完成"
else
    echo ""
    echo "稍后可运行 ./bin/hlc login 登录"
fi

echo ""
echo "=== 初始化完成 ==="
echo ""
echo "使用方式："
echo "  ./bin/hlc search '关键词'    # 搜索"
echo "  ./bin/hlc resume <url>       # 读简历"
echo "  ./bin/hlc daemon start       # 启动常驻浏览器（推荐）"
echo ""
echo "或把 bin/ 加入 PATH 后直接用 hlc 命令"
