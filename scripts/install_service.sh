#!/usr/bin/env bash
# 把抓取服务注册为 macOS 后台服务（launchd）：开机自启、崩溃自动重启。
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$PROJECT_DIR/server/.venv/bin/python"
SERVER="$PROJECT_DIR/server/server.py"
LOG="$PROJECT_DIR/server/service.log"
LABEL="com.hunter.capture"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ ! -x "$PY" ]; then
  echo "找不到 $PY，请先运行 ./setup.sh"; exit 1
fi
if [ ! -f "$PROJECT_DIR/server/.env" ]; then
  echo "警告：server/.env 不存在，服务将无法调用 API。请先配置 key。"
fi

# 停掉手动启动的进程，避免端口冲突
pkill -f "server/server.py" 2>/dev/null || true
sleep 1

# 卸载旧服务（若已存在）
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null || true

# 写 LaunchAgent plist
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$SERVER</string>
  </array>
  <key>WorkingDirectory</key><string>$PROJECT_DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF

# 加载并启动
launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl load -w "$PLIST"
sleep 2

echo "✓ 已注册后台服务：$LABEL"
echo "  开机自动启动，崩溃自动重启，无需手动 ./start.sh"
echo "  日志：$LOG"
echo "--- 健康检查 ---"
curl -s -m 3 http://127.0.0.1:8765/health && echo || echo "  (服务可能仍在启动，稍等几秒再试)"
