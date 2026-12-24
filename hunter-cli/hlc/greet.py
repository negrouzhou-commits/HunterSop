"""打招呼：打开简历详情 → 点「立即沟通」→（可选）填入自定义招呼语 → 等你选职位并发送。

设计原则（SOP：AI 填弹药，人扣扳机）：
- 默认只做导航+输入，发送键永远由人按（对话框关闭即视为已发送）
- --send 全自动模式刻意不实现；打招呼频率天然受人点发送的速度限制
"""

import random
import time

from . import browser, config, risk
from .browser import human_pause


def _detail_url(cfg: dict, resume_id: str) -> str:
    return (f"{cfg['base_url']}/resume/showresumedetail/"
            f"?res_id_encode={resume_id}&index=1&position=1&cur_page=0&pageSize=30")


def _modal_visible(page) -> bool:
    try:
        return page.locator(".ant-modal:visible").count() > 0
    except Exception:  # noqa: BLE001
        return False


def run_greet(resume_id: str, message: str | None, wait_s: int = 300) -> dict:
    cfg = config.load_config()

    # 打招呼节流：两次 greet 至少间隔 30s（远低于人肉节奏上限，纯保险）
    last = (config.read_state_json("last_greet.json", {}) or {}).get("ts", 0)
    if last and time.time() - last < 30:
        time.sleep(30 - (time.time() - last))

    with browser.open_browser("greet") as (page, _ctx):
        page.goto(_detail_url(cfg, resume_id), wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.5)
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：请先 `hlc login`"}

        try:
            page.locator("button.ant-btn-primary.chat-btn").first.click(timeout=8000)
        except Exception as e:  # noqa: BLE001
            risk.stop("greet", f"立即沟通按钮不可用：{e}")
            return {"ok": False, "error": f"找不到/无法点击「立即沟通」：{e}"}

        # 等「请选择职位开聊」对话框
        deadline = time.time() + 10
        while time.time() < deadline and not _modal_visible(page):
            time.sleep(0.5)
        if not _modal_visible(page):
            return {"ok": False, "error": "对话框未弹出（可能已在聊天中或有其他弹层）", "url": page.url}

        # 填自定义招呼语（找到可见 textarea / contenteditable 就填）
        filled = False
        if message:
            human_pause(cfg)
            try:
                ta = page.locator(".ant-modal textarea:visible, .ant-modal [contenteditable='true']:visible").first
                if ta.count():
                    ta.click(timeout=3000)
                    time.sleep(0.4)
                    for ch in message:
                        page.keyboard.type(ch, delay=random.randint(40, 120))
                    filled = True
            except Exception:  # noqa: BLE001, S110
                pass

        config.write_state_json("last_greet.json", {"ts": time.time(), "resume_id": resume_id})
        print(f"对话框已打开{('，招呼语已填入' if filled else '')}。请在浏览器中选择职位并点击发送（等待 {wait_s}s，关闭对话框即视为已发送）…", flush=True)

        sent = False
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(2)
            if not _modal_visible(page):
                sent = True
                break
        return {
            "ok": True,
            "filled": filled,
            "sent": sent,
            "message": "已发送 ✓" if sent else "等待超时/未发送（浏览器将关闭，重新执行 hlc greet 再试）",
        }
