#!/usr/bin/env python3
"""PreToolUse hook：提交墙（2026-12-30 用户要求「提交时触发代码质量检测」）。

拦截提交类命令（git commit / git push / push_sop.py——本仓正道提交口），
先跑质量检查，不过则 deny：
  1. py_compile 全部 git 改动中的 .py（秒级）
  2. ruff 静态检查（增量：只查改动 .py；规则 F/E9/B——抓真 bug 不抓风格；
     2026-12-30 用户采纳，规则取向参考 mirdan 的 AI-slop/安全清单，依赖不引入）
  3. hunter-cli 全量单测（venv python，~12s）

说明：push_sop.py 内部的 git commit/push 是子进程，Bash hook 看不到——
所以在 push_sop.py 调用本身上拦。vault 自动备份在 Claude Code 外运行，不受影响。
ruff 安装：hunter-cli/.venv/bin/pip install ruff（缺失时本墙 fail-closed 并提示）。
"""
import json
import py_compile
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VENV_BIN = REPO / "hunter-cli" / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
VENV_PY = VENV_BIN / "python"
VENV_RUFF = VENV_BIN / "ruff"
RUFF_SELECT = "F,E9,B"  # pyflakes 未用/未定义 + 语法 + bugbear 陷阱；风格类不拦


def is_commit_command(toks) -> bool:
    for i, t in enumerate(toks[:-1]):
        if t == "git" and toks[i + 1] in ("commit", "push"):
            return True
    # push_sop.py 只有被「执行」（前一个 token 是解释器）才算提交动作；
    # 作为 grep/cat/编辑器的参数出现不算（2026-12-30 实测误报：grep 它的源码被拦）。
    py_starters = {"python", "python3", "py", "uv", "uvx"}
    for i, t in enumerate(toks):
        if str(t).endswith("push_sop.py") and i > 0:
            prev = str(toks[i - 1])
            if prev in py_starters or prev.endswith(("python", "python3", "python.exe")):
                return True
    return False


def changed_py_files():
    r = subprocess.run(["git", "status", "--porcelain"], cwd=REPO,
                       capture_output=True, text=True, timeout=15)
    files = []
    for line in r.stdout.splitlines():
        p = line[3:].strip().strip('"').split(" -> ")[-1]
        if p.endswith(".py"):
            files.append(REPO / p)
    return files


def run_checks():
    """返回 (ok, 消息)。ok=True 时消息是检查清单，False 时是失败原因。"""
    log = []
    pys = [f for f in changed_py_files() if f.exists()]
    for f in pys:
        try:
            py_compile.compile(str(f), doraise=True)
        except Exception as e:  # noqa: BLE001
            return False, f"py_compile FAIL: {f.name}: {e}"
        log.append(f"compile ✓ {f.name}")
    # ruff 增量层（2026-12-30）：只查本次改动，F/E9/B 真问题集
    if pys:
        if not VENV_RUFF.exists():
            return False, f"ruff 缺失：{VENV_RUFF}——先 hunter-cli/.venv/bin/pip install ruff 再提交"
        r = subprocess.run([str(VENV_RUFF), "check", "--select", RUFF_SELECT,
                            "--output-format", "concise", *[str(f) for f in pys]],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return False, f"ruff FAIL（改动文件 {len(pys)} 个）：\n{(r.stdout or r.stderr)[-1200:]}"
        log.append(f"ruff ✓（F/E9/B，{len(pys)} 个改动文件）")
    if not VENV_PY.exists():
        return False, "hunter-cli/.venv 缺失跑不了单测——先按 INSTALL.md 装环境再提交"
    try:
        r = subprocess.run([str(VENV_PY), "-m", "unittest", "discover", "-s", "tests"],
                           cwd=REPO / "hunter-cli", capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        return False, "单测超时（>150s）——按失败处理，先自查"
    if r.returncode != 0:
        tail = "\n".join(((r.stderr or "") + (r.stdout or "")).splitlines()[-15:])
        return False, f"单测 FAIL（尾部输出）：\n{tail}"
    log.append("unittest ✓（hunter-cli 全量）")
    return True, "\n".join(log)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        sys.exit(0)  # hook 自身故障不应阻塞工作
    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()
    if not is_commit_command(toks):
        sys.exit(0)
    ok, msg = run_checks()
    if ok:
        sys.exit(0)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"【提交墙】代码质量检测未过，提交被拦：\n{msg}\n先修复再提交。",
        }
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
