"""浏览器层：Patchright 驱动系统 Chrome（有头、独立持久 profile）。

两种模式（2026-12-19 起支持常驻）：
- 常驻模式（优先）：`hlc daemon start` 后，所有命令 connect_over_cdp 复用同一 Chrome
  ——冷启动更少、窗口常开可见登录态；由守护直接拉起的真人 Chrome 零自动化指纹
- 回退模式：无常驻守护时，每条命令 launch_persistent_context 拉起→执行→关闭
- profile 始终持久化在 state/profile/，登录态跨命令/跨模式共享
"""

import random
import sys
import time
from contextlib import contextmanager

from patchright.sync_api import sync_playwright

from . import config, risk

CHROME_HINTS = [
    # macOS
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    # Windows
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files\\Chromium\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Chromium\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
    # Linux
    "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
    "/snap/bin/chromium",
]


def find_system_chrome() -> str | None:
    import os
    import platform

    system = platform.system()

    # Windows: check common install paths
    if system == "Windows":
        for p in CHROME_HINTS[3:9]:  # Windows paths
            if os.path.exists(p):
                return p
        # Also check PATH
        for exe in ["chrome", "chromium", "msedge"]:
            try:
                import subprocess
                result = subprocess.run(["where", exe], capture_output=True, text=True)
                if result.returncode == 0:
                    return result.stdout.strip().split("\n")[0]
            except Exception:
                pass
        return None

    # macOS/Linux: check hints
    for p in CHROME_HINTS:
        if os.path.exists(p):
            return p
    return None


def captcha_check(page):
    """检测猎聘验证码/安全拦截页（safe.liepin.com … captcha…）。

    命中返回该 URL（调用方应 risk.stop 刹车并给明确报错），否则 None。
    注意：不自动跳过/绕过验证码——平台风控的正当响应是停，不是绕。
    """
    url = page.url or ""
    if "safe.liepin.com" in url or "captcha" in url.lower():
        return url
    return None


@contextmanager
def open_browser(command: str, accept_slower_launch: bool = True, keep_open: bool = False):
    """打开浏览器页面；常驻守护在则 CDP 复用，否则拉起临时持久上下文。

    用法：with open_browser("search") as (page, ctx)
    常驻模式下默认只关自己的标签页（浏览器保留）；keep_open=True 时连标签页也不关
    （细抓/浏览场景：页面常驻=长驻留+长连接，也供人工随时复核）。
    回退模式整段拉起→关闭（keep_open 无效，进程退出上下文即关）。
    """
    risk.guard(command)
    config.load_config()
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    from . import daemon  # 函数内导入，避免与 daemon → browser 的环

    info = daemon.status()
    if info.get("running"):
        pw = sync_playwright().start()
        page = None
        conn = None
        try:
            print(f"复用常驻浏览器 127.0.0.1:{info['port']}", file=sys.stderr)
            # 2026-12-29：加 timeout——CDP 端口僵死时曾整体挂起（audit B-16）
            conn = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['port']}", timeout=15000)
            ctx = conn.contexts[0] if conn.contexts else conn.new_context()
            page = ctx.new_page()
            yield page, ctx
        except Exception as e:
            risk.stop(command, f"常驻浏览器连接异常：{type(e).__name__}: {e}")
            raise
        finally:
            closers = [lambda: conn.close()]
            if not keep_open:
                closers.insert(0, lambda: page.close())
            for closer in closers:
                try:
                    closer()
                except Exception:  # noqa: BLE001, S110
                    pass
            try:
                pw.stop()
            except Exception:  # noqa: BLE001, S110
                pass
        return

    # —— 回退：无常驻守护，老逻辑（拉起→执行→关闭）——
    chrome = find_system_chrome()
    pw = sync_playwright().start()
    try:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(config.PROFILE_DIR),
            headless=False,
            executable_path=chrome,          # 系统 Chrome 优先；None 则用内核自带
            viewport=None,                    # 使用窗口实际大小，避免 1280x720 指纹
            args=["--start-maximized"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        yield page, ctx
    except Exception as e:
        risk.stop(command, f"浏览器会话异常：{type(e).__name__}: {e}")
        raise
    finally:
        try:
            pw.stop()
        except Exception:  # noqa: BLE001, S110
            pass


def close_tabs(res_ids: list[str]) -> list[str]:
    """按 res_id_encode 关闭常驻 Chrome 里对应的简历标签页（评分不过线清场用）。

    返回实际关闭的 res_id 列表；无常驻浏览器时返回空并提示。
    """
    from . import daemon  # 函数内导入，避免环

    info = daemon.status()
    if not info.get("running"):
        print("无常驻浏览器在运行，无标签页可关", file=sys.stderr)
        return []
    closed = []
    pw = sync_playwright().start()
    try:
        conn = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['port']}", timeout=15000)
        ctx = conn.contexts[0] if conn.contexts else None
        if not ctx:
            return []
        for rid in res_ids:
            target = None
            for pg in ctx.pages:
                if f"res_id_encode={rid}" in (pg.url or ""):
                    target = pg
                    break
            if target is not None:
                try:
                    # 注意：本版 Playwright 的 Page.close() 不接受 timeout 参数，
                    # 传了会 TypeError 且被下面的 except 静默吞掉（2026-12-20 实测清页 0 的根因）
                    target.close()
                    closed.append(rid)
                except Exception:  # noqa: BLE001, S110
                    pass
        conn.close()
    finally:
        pw.stop()
    return closed


def human_pause(cfg: dict, multiplier: float = 1.0) -> None:
    pace = cfg.get("pace", {})
    lo = float(pace.get("min_delay_s", 0.6)) * multiplier
    hi = float(pace.get("max_delay_s", 1.8)) * multiplier
    time.sleep(random.uniform(lo, hi))


def type_like_human(page, selector: str, text: str) -> None:
    """逐字输入，带随机间隔。"""
    page.click(selector)
    for ch in text:
        page.keyboard.type(ch, delay=random.randint(60, 180))
    page.keyboard.press("Enter")
