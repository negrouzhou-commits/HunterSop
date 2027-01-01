"""命令级浏览器阶段硬超时（2027-01-02 加）。

起因：绵阳科创投副总案 R2 搜索，CDP 会话僵死——进程 0 CPU 挂 2 小时零输出，
对 agent 完全不可见（见该案档案 §3 回填与 2027-01-02 工程事件记录）。
search/resume/greet 的单点 wait 都有显式 timeout，但 CDP 半死时
协议层调用（contexts 枚举、事件等待等）可无限阻塞——这里给整个
浏览器交互窗兜底：到点把「无声挂死」变成明确报错。

节奏等待（长歇/退避）发生在 attach 之前，不消耗本 deadline；
deadline 只在 browser.open_browser / close_tabs / list_tabs 的
浏览器交互窗内计时，退出即解除。

- POSIX：SIGALRM + setitimer，到点在主线程抛 BrowserDeadlineExceeded
- Windows：无 SIGALRM，看门狗线程到点打印错误并 os._exit(3)
  （同步 Playwright 卡在协议调用时线程异常救不出来，只能硬退；
  好过无声挂死——外层脚本/resume_batch_parallel 本就按非零退出码处理）

配置：limits.browser_deadline_s（默认 900；<=0 关闭）。
"""
from __future__ import annotations

import os
import signal
import sys
import threading

_HAS_SIGALRM = hasattr(signal, "SIGALRM")
_TIMER: threading.Timer | None = None


class BrowserDeadlineExceeded(RuntimeError):
    pass


def _posix_handler(signum, frame):  # noqa: ARG001
    raise BrowserDeadlineExceeded(
        "浏览器交互超时（CDP 会话疑似僵死）：到点强停。"
        "处置：重跑前先 `hlc risk` + `hlc daemon status` 核验；"
        "反复出现才 `hlc daemon stop && hlc daemon start`（会丢登录态，最后手段）"
    )


def _win_bail(seconds: int) -> None:
    print(
        f"[deadline] 浏览器交互超时 {seconds}s（CDP 疑似僵死），硬退出 exit=3——"
        "重跑前先 `hlc risk` + `hlc daemon status` 核验",
        file=sys.stderr,
        flush=True,
    )
    os._exit(3)


def arm(seconds: int) -> None:
    """武装浏览器阶段硬超时；seconds<=0 直接跳过。重复调用以后者为准。"""
    global _TIMER
    if seconds <= 0:
        return
    if _HAS_SIGALRM:
        try:
            signal.signal(signal.SIGALRM, _posix_handler)
            signal.setitimer(signal.ITIMER_REAL, seconds)
        except (ValueError, OSError):
            # 非主线程等场景无法用信号——静默降级（外层批量脚本自带看门狗）
            pass
        return
    disarm()
    _TIMER = threading.Timer(seconds, _win_bail, args=(seconds,))
    _TIMER.daemon = True
    _TIMER.start()


def disarm() -> None:
    """解除（正常退出浏览器交互窗时调用；未武装时无操作）。"""
    global _TIMER
    if _HAS_SIGALRM:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        except (ValueError, OSError):
            pass
    if _TIMER is not None:
        _TIMER.cancel()
        _TIMER = None


def arm_from_config(cfg: dict) -> None:
    limits = (cfg or {}).get("limits") or {}
    try:
        arm(int(limits.get("browser_deadline_s", 900)))
    except (TypeError, ValueError):
        arm(900)
