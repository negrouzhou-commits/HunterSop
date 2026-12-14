#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
  echo "提示：未检测到 ANTHROPIC_API_KEY。"
  echo "  方式一：export ANTHROPIC_API_KEY=sk-ant-..."
  echo "  方式二：ant auth login（登录后 SDK 自动读取凭据）"
  echo "继续启动（若无凭据，抓取时会报认证错误）…"
  echo
fi

exec server/.venv/bin/python server/server.py
