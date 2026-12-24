"""简历详情页 → 纯文本（交给上层 candidate-profile / Claude 结构化，CLI 不做判断）。

2026-12-20 起：常驻模式下页面**保持打开**（keep_open）+ 取文本前随机驻留/滚动拟真
（真人看简历：驻留 8-25s、滚 1-3 次——短而均匀的驻留+零滚动是典型机器人特征）。
"""

import random
import time

from . import browser, config, risk
from .browser import captcha_check, human_pause


def run_resume(url: str) -> dict:
    cfg = config.load_config()
    if not url or not url.startswith("http"):
        return {"ok": False, "error": f"无效的简历 URL：{url!r}（应来自 search 结果里的 detail_url）"}
    with browser.open_browser("resume", keep_open=True) as (page, _ctx):
        alerts: list[str] = []

        def on_dialog(dialog):
            try:
                alerts.append(f"[{dialog.type}] {dialog.message}")
                dialog.dismiss()
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("dialog", on_dialog)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.0)  # 等动态内容
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：请先 `hlc login`"}
        cap_url = captcha_check(page)
        if cap_url or any(k in "".join(alerts) for k in ("账号异常", "异常", "风险", "违规")):
            risk.stop("resume", f"安全拦截/风控弹窗：{cap_url or ''}；弹窗：{alerts}")
            return {"ok": False, "error": f"账号被平台标记（{cap_url or '弹窗'}；弹窗：{alerts}）。今天停，"
                                          "人工在浏览器处理后再 `hlc risk --clear`。"}
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass
        # 2026-12-24 修复：登录失效时跳 /account/login 发生在 goto 之后、wait 期间，
        # 上面的 page.url 早检查抓不到 → 会把登录页正文当 ok:true 简历返回（A24–A26 假 ok）。
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：跳转到登录页（登录态失效），请先 `hlc login`"}
        # 拟真阅读：随机驻留 + 滚动（8-25s 总驻留，1-3 次滚动，偶尔回滚）
        for _ in range(random.randint(1, 3)):
            page.mouse.wheel(0, random.randint(300, 900))
            time.sleep(random.uniform(2.5, 7.0))
        if random.random() < 0.5:
            page.mouse.wheel(0, -random.randint(200, 600))
            time.sleep(random.uniform(1.5, 3.5))
        text = page.inner_text("body")
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "dialogs": alerts,
            "text": text[:60000],
        }
