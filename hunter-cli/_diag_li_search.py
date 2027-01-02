"""一次性诊断：LinkedIn 搜索页 HTTP 层失败——拿主框架导航的真实状态码。

复刻 browser.py 回退模式（patchright + launch_persistent_context + profile-linkedin）。
只读不写任何 hlc 状态（risk/activity/count 均不动）。

用法：./.venv/bin/python _diag_li_search.py [url]
"""
import sys
from pathlib import Path

from patchright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://www.linkedin.com/search/results/people/?keywords=VP%20Engineering"
PROFILE = Path("state/profile-linkedin").resolve()

statuses = []

with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE),
        headless=False,
        viewport=None,
        args=["--start-maximized"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()

    def on_response(resp):
        try:
            if "linkedin.com" in (resp.url or "") and int(resp.status) >= 400:
                statuses.append((int(resp.status), (resp.url or "")[:160]))
        except Exception:
            pass

    page.on("response", on_response)
    final_url, body_head = "", ""
    try:
        resp = page.goto(URL, wait_until="domcontentloaded", timeout=45000)
        print(f"goto_resp_status={resp.status if resp else None}")
        page.wait_for_timeout(4000)
        final_url = page.url
        body_head = page.evaluate("() => document.body ? document.body.innerText.slice(0, 500) : 'NO BODY'")
    except Exception as e:  # noqa: BLE001
        final_url = page.url
        body_head = f"NAV ERROR: {type(e).__name__}: {str(e)[:300]}"
    print(f"final_url={final_url}")
    try:
        print(f"title={page.title()!r}")
    except Exception:  # noqa: BLE001
        pass
    print(f"bad_statuses={statuses[:10]}")
    print("--- body head ---")
    print(body_head)
    ctx.close()
