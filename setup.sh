#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PY=python3.12
command -v "$PY" >/dev/null 2>&1 || PY=python3
echo "使用 Python: $($PY --version)"

if [ ! -d server/.venv ]; then
  "$PY" -m venv server/.venv
fi
server/.venv/bin/pip install --upgrade pip >/dev/null
server/.venv/bin/pip install -r server/requirements.txt

# 生成插件图标
"$PY" scripts/make_icons.py

echo
echo "依赖安装完成。下一步："
echo "  1. 配置 API 凭据：编辑 server/.env（参照 server/.env.example）"
echo "  2. 安装后台服务（推荐，开机自启、无需手动启动）： ./scripts/install_service.sh"
echo "     （或临时前台运行： ./start.sh）"
echo "  3. 浏览器加载扩展： chrome://extensions → 开发者模式 → 加载已解压的扩展程序 → 选择 extension/ 目录"
