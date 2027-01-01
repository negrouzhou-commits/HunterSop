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
from typing import Optional

from patchright.sync_api import sync_playwright

from . import config, deadline, risk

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


def find_system_chrome() -> Optional[str]:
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
    """检测平台拦截页（按当前平台分流；2026-12-31 双平台化）。

    猎聘：safe.liepin.com / captcha。
    LinkedIn（深读笔记发现 2+8，顺序不可乱）：
      ① host whole-match 校验（防 evil-linkedin.com / 代理劫持页误判成平台信号）；
      ② 拦截路由 /login /authwall /checkpoint /challenge /uas/… /login-restriction。
    命中返回该 URL（调用方应 risk.stop 刹车并给明确报错），否则 None。
    注意：不自动跳过/绕过验证码——平台风控的正当响应是停，不是绕。
    """
    url = page.url or ""
    if config.current_platform() == "linkedin":
        if not _is_linkedin_host(url):
            return None  # 不是 LinkedIn 域（如扩展页/空白页），不判拦截
        from urllib.parse import urlsplit
        path = (urlsplit(url).path or "").rstrip("/")
        for route in _LINKEDIN_BLOCKER_PREFIXES:
            if path == route or path.startswith(route + "/"):
                return url
        return None
    if "safe.liepin.com" in url or "captcha" in url.lower():
        return url
    return None


# LinkedIn 拦截/认证路由前缀（深读笔记发现 2；含账号受限专用路由 /login/login-restriction）
_LINKEDIN_BLOCKER_PREFIXES = (
    "/login",                      # 含 /login/login-restriction（账号受限，见发现 3）
    "/authwall",
    "/checkpoint",
    "/challenge",
    "/uas/login",
    "/uas/consumer-email-challenge",
)

# LinkedIn 域 whole-match 见 _is_linkedin_host（发现 8：evil-linkedin.com / linkedin.com.evil.test 都不能骗过）


def _is_linkedin_host(url: str) -> bool:
    """URL host 是否真为 linkedin.com 及其子域（whole-match，非子串）。"""
    from urllib.parse import urlsplit
    try:
        host = (urlsplit(url).hostname or "").removesuffix(".").lower()
    except ValueError:
        return False
    if not host:
        return False
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def linkedin_throttle_check(page) -> dict:
    """LinkedIn 节流证据（深读笔记发现 1+9）：session 级响应监听的 429/999 计数。

    LinkedIn 用 429 与 999（Request denied，判定非人类流量）表达节流；带 Retry-After
    头时读出秒数。本函数只读不罚——证据进回执 throttle_events 字段喂台账，
    是否触发停机由调用方按「触发即停」纪律决定（与猎聘验证码同等待遇）。
    需要在 page 上先装 _install_linkedin_throttle_listener。
    """
    return getattr(page, "_hlc_throttle_record", {"count": 0, "statuses": [], "retry_after": None})


def _install_linkedin_throttle_listener(page) -> None:
    """装响应监听器：记录本次命令期间所有 LinkedIn 域的 429/999（发现 1/9）。

    只读 status + URL path + 数字 Retry-After；不读 body、不 raise、不自动重试。
    成功的命令证据静默保留在 page._hlc_throttle_record，失败时调用方取用。
    """
    from urllib.parse import urlsplit

    def _on_response(resp):
        try:
            if int(resp.status) not in (429, 999):
                return
            if not _is_linkedin_host(resp.url or ""):
                return  # 他域 429（代理/captive portal）不算平台的信号
            rec = getattr(page, "_hlc_throttle_record", None)
            if rec is None:
                rec = {"count": 0, "statuses": [], "retry_after": None, "paths": []}
                page._hlc_throttle_record = rec
            rec["count"] += 1
            if int(resp.status) not in rec["statuses"]:
                rec["statuses"].append(int(resp.status))
            try:
                ra = int(resp.headers.get("retry-after", "") or 0)
                if ra > 0 and (rec["retry_after"] or 0) < ra:
                    rec["retry_after"] = ra
            except (ValueError, TypeError):
                pass
            rec["paths"].append((urlsplit(resp.url).path or "/")[:120])
            rec["paths"] = rec["paths"][-10:]
        except Exception:  # noqa: BLE001, S110  证据收集永不 raise 进主流程
            pass

    try:
        page.on("response", _on_response)
    except Exception:  # noqa: BLE001, S110
        pass


@contextmanager
def open_browser(command: str, accept_slower_launch: bool = True, keep_open: bool = False):
    """打开浏览器页面；常驻守护在则 CDP 复用，否则拉起临时持久上下文。

    用法：with open_browser("search") as (page, ctx)
    常驻模式下默认只关自己的标签页（浏览器保留）；keep_open=True 时连标签页也不关
    （细抓/浏览场景：页面常驻=长驻留+长连接，也供人工随时复核）。
    回退模式整段拉起→关闭（keep_open 无效，进程退出上下文即关）。
    """
    risk.guard(command)
    cfg = config.load_config()
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    from . import daemon  # 函数内导入，避免与 daemon → browser 的环

    # 2027-01-02：浏览器阶段硬超时兜底——CDP 半死时协议调用可无限阻塞（本案 R2 挂 2h 实证），
    # 单点 wait 的 timeout 管不到这里。节奏等待（长歇/退避）在 attach 前，不吃本额度。
    deadline.arm_from_config(cfg)

    info = daemon.status()
    if info.get("running"):
        pw = sync_playwright().start()
        page = None
        conn = None
        try:
            print(f"复用常驻浏览器 127.0.0.1:{info['port']}（平台 {config.current_platform()}）", file=sys.stderr)
            # 2026-12-29：加 timeout——CDP 端口僵死时曾整体挂起（audit B-16）
            conn = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['port']}", timeout=15000)
            ctx = conn.contexts[0] if conn.contexts else conn.new_context()
            page = ctx.new_page()
            if config.current_platform() == "linkedin":
                _install_linkedin_throttle_listener(page)  # 429/999 证据监听（发现 1/9）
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
            deadline.disarm()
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
        if config.current_platform() == "linkedin":
            _install_linkedin_throttle_listener(page)
        yield page, ctx
    except Exception as e:
        risk.stop(command, f"浏览器会话异常：{type(e).__name__}: {e}")
        raise
    finally:
        try:
            pw.stop()
        except Exception:  # noqa: BLE001, S110
            pass
        deadline.disarm()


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
    deadline.arm_from_config(config.load_config())  # 2027-01-02：CDP 枚举同属僵死家族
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
        deadline.disarm()
        pw.stop()
    return closed


def list_tabs() -> list[dict]:
    """枚举常驻 Chrome 已开标签页（零平台访问、零配额——纯 CDP 枚举，不导航不刷新）。

    2027-01-01 加：起因「打开 X」类请求不查存量重复烧配额（B 组细抓后 30 分钟，
    同 5 人又被 resume 重开一遍，白烧 5 次）。任何批量开页前先跑这个对账。
    返回 [{url, title, rid?, slug?}]；无常驻浏览器返回空列表。
    """
    from . import daemon  # 函数内导入，避免环

    info = daemon.status()
    if not info.get("running"):
        print("无常驻浏览器在运行（hlc daemon status 看详情）", file=sys.stderr)
        return []
    out: list[dict] = []
    pw = sync_playwright().start()
    deadline.arm_from_config(config.load_config())  # 2027-01-02：CDP 枚举同属僵死家族
    try:
        conn = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['port']}", timeout=15000)
        import re as _re
        for ctx in conn.contexts:
            for pg in ctx.pages:
                url = pg.url or ""
                if not url.startswith("http"):
                    continue
                item = {"url": url, "title": ""}
                try:
                    item["title"] = pg.title() or ""
                except Exception:  # noqa: BLE001
                    pass
                m = _re.search(r"res_id_encode=([A-Za-z0-9]+)", url)
                if m:
                    item["rid"] = m.group(1)
                m = _re.search(r"linkedin\.com/in/([A-Za-z0-9._%-]+)", url)
                if m:
                    item["slug"] = m.group(1)
                out.append(item)
        conn.close()
    finally:
        deadline.disarm()
        pw.stop()
    return out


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
