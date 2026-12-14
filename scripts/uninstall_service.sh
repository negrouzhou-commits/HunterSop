#!/usr/bin/env bash
# 卸载后台服务。
set -euo pipefail
LABEL="com.hunter.capture"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
pkill -f "server/server.py" 2>/dev/null || true
echo "✓ 已卸载后台服务，抓取功能停止。重新启用请运行 scripts/install_service.sh"
