#!/bin/zsh
# hlc 一键初始化：装环境 + 装依赖（+ 可选登录）
# 用法：人类   cd hunter-cli && ./setup.sh
#       agent  cd hunter-cli && ./setup.sh --auto   （跳过交互提问）

set -e

# 非交互判定：--auto 参数 或 stdin 不是 TTY（agent/管道执行）
INTERACTIVE=1
if [[ "$1" == "--auto" ]] || [[ ! -t 0 ]]; then
    INTERACTIVE=0
fi

echo "=== hlc 初始化 ==="
echo ""

# 检查 Python：自动挑 3.10+ 的解释器（python3.13 > 3.12 > 3.11 > 3.10 > python3）
PY_BIN=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$cand" &> /dev/null; then
        v=$("$cand" --version 2>&1 | awk '{print $2}')
        major=${v%%.*}
        minor=$(echo "$v" | cut -d. -f2)
        if [ "$major" -ge 3 ] && [ "$minor" -ge 10 ]; then
            PY_BIN="$cand"
            echo "✓ Python $v（$cand）"
            break
        fi
    fi
done
if [ -z "$PY_BIN" ]; then
    echo "✗ 未找到 Python 3.10+，请安装（https://www.python.org/downloads/）"
    exit 1
fi

# 检查 Chrome
CHROME_FOUND=0
for p in \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
    "/Applications/Chromium.app/Contents/MacOS/Chromium" \
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
    if [ -f "$p" ]; then
        CHROME_FOUND=1
        echo "✓ 找到 $(basename "$(dirname "$(dirname "$p")")")"
        break
    fi
done
if [ $CHROME_FOUND -eq 0 ]; then
    echo "✗ 未找到 Chrome/Chromium/Edge，请先安装（https://www.google.com/chrome/）"
    exit 1
fi

# 创建虚拟环境
if [ ! -d ".venv" ]; then
    echo ""
    echo "创建虚拟环境..."
    "$PY_BIN" -m venv .venv
fi

# 安装依赖
echo ""
echo "安装依赖..."
.venv/bin/pip install -q -r requirements.txt

# 初始化目录 + 默认配置
echo ""
echo "初始化目录..."
mkdir -p state/profile config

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

# 仅交互模式询问登录；agent 模式提示手动跑
if [[ $INTERACTIVE == 1 ]]; then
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
else
    echo "[agent 模式] 跳过交互登录。首次使用需人工执行一次：./bin/hlc login（扫码）"
fi

echo ""
echo "=== 初始化完成 ==="
echo ""
echo "使用："
echo "  ./bin/hlc login            # 登录（首次需人工扫码）"
echo "  ./bin/hlc daemon start     # 启动常驻浏览器"
echo "  ./bin/hlc search '关键词'  # 搜索"
