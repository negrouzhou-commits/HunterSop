#!/bin/bash
# 每日认知学习提醒：由 launchd 每天 15:03 触发，弹 macOS 系统通知。
osascript -e 'display notification "打开 Claude Code 说声「来一篇」" with title "学习提醒" subtitle "今天的猎头认知文章" sound name "Glass"'
