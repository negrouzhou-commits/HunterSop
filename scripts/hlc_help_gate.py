#!/usr/bin/env python3
"""PreToolUse hook：「先查能力再动手」的机器墙（2026-12-30 三环案砌）。

拦截包含 `hlc search` 的 Bash 命令：6 小时内没跑过 `hlc search --help` 就 deny，
提示先查能力；跑 --help 时在 hunter-cli/state/last_search_help.json 盖章。

stdin 收 Claude Code hook JSON；输出 PreToolUse permissionDecision=deny 的 JSON。
非 hlc search 命令一律放行（exit 0 无输出）。python3 纯标准库，三平台可用。
"""
import json
import shlex
import sys
import time
from pathlib import Path

STATE = Path(__file__).resolve().parents[1] / "hunter-cli" / "state" / "last_search_help.json"
FRESH_S = 6 * 3600  # --help 盖章有效期


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        sys.exit(0)  # 解析失败不挡路（hook 自身故障不应阻塞工作）
    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    # 只认「真实命令位置」的 hlc search：shlex 分词后，token 序列里出现 hlc/hlc.exe
    # 紧跟 search 才算执行——引号内的字样（commit message / echo / JSON 载荷）是单个
    # token，天然不算（当天两轮误报实测：分隔符切分不认引号，shlex 才对）。
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()

    def _find_search(tokens):
        """返回 hlc search 的 token 下标，找不到返回 None。"""
        for i, t in enumerate(tokens[:-1]):
            if t in ("hlc", "hlc.exe", "./hlc") and tokens[i + 1] == "search":
                return i
        return None

    idx = _find_search(toks)
    if idx is None:
        sys.exit(0)
    is_help = idx + 2 < len(toks) and toks[idx + 2] in ("-h", "--help")
    if is_help:
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"ts": time.time()}))
        except Exception:  # noqa: BLE001
            pass
        sys.exit(0)
    fresh = False
    try:
        st = json.loads(STATE.read_text())
        fresh = time.time() - float(st.get("ts", 0)) < FRESH_S
    except Exception:  # noqa: BLE001
        fresh = False
    if fresh:
        sys.exit(0)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "【先查能力再动手】6 小时内未运行 `hlc search --help`，已拦截本次搜索。"
                "请先执行 hlc search --help 核对当前参数（会自动盖章），再重试本命令。"
                "（hooks 由 settings.json 配置，规矩不靠自觉；详见 CLAUDE.md 工程任务路由）"
            ),
        }
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
