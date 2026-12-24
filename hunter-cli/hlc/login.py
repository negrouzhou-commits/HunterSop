"""登录：打开 h.liepin.com 登录页，等你扫码/输密码；已登录则直接复用。"""

import sys
import time

from . import browser, config, risk
from .browser import human_pause


def _looks_logged_in(page, base_url: str) -> bool:
    """粗判：URL 已离开 /account/login 且 cookie 里有会话键。"""
    url = page.url or ""
    if "/account/login" in url or "passport" in url:
        return False
    if not url.startswith(base_url):
        return False
    try:
        cookies = page.context.cookies(base_url)
        return any(c.get("name", "").lower() in ("ss_lastLogin", " __uuid", "ss_token", "lt_token", "ab_sr") or "token" in c.get("name", "").lower() or "session" in c.get("name", "").lower() for c in cookies)
    except Exception:  # noqa: BLE001
        return True


def run_login() -> dict:
    cfg = config.load_config()
    limits = cfg.get("limits", {})
    risk.check_login_quota(int(limits.get("max_interactive_logins_per_24h", 3)))

    with browser.open_browser("login") as (page, _ctx):
        print(f"打开登录页：{cfg['login_url']}", file=sys.stderr)
        page.goto(cfg["login_url"], wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg)
        if _looks_logged_in(page, cfg["base_url"]):
            risk.record_login()  # 计一次交互式登录（保守口径）
            return {"ok": True, "reused": True, "message": "登录态仍有效，直接复用"}

        print(f"请在打开的浏览器窗口完成登录（扫码或账号密码），最长等待 {limits.get('login_timeout_s', 180)} 秒…", file=sys.stderr)
        deadline = time.time() + int(limits.get("login_timeout_s", 180))
        while time.time() < deadline:
            try:
                if _looks_logged_in(page, cfg["base_url"]):
                    risk.record_login()
                    return {"ok": True, "reused": False, "message": "登录成功，登录态已存入本地 profile"}
            except Exception:  # noqa: BLE001, S110
                pass  # 页面跳转瞬间可能取不到，继续等
            time.sleep(2)
        return {"ok": False, "message": "等待登录超时；登录态未建立"}
