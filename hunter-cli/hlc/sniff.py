from typing import Optional

"""逆向辅助：打开页面并监听所有 XHR/Fetch，你在浏览器里正常操作，它记录接口。

用法：hlc sniff [--url https://h.liepin.com/...] [--duration 60]
产出：state/sniff-<时间戳>.json（含全部接口 URL/方法/状态/JSON 摘要）
用途：平台改版 / 首次接入时，用它摸清接口，再回填 config/hliepin.json 的 api_patterns。
"""

import json
import sys
import time
from datetime import datetime

from . import browser, config


def run_sniff(url: Optional[str], duration: int) -> dict:
    cfg = config.load_config()
    target = url or cfg["base_url"]
    records: list = []

    with browser.open_browser("sniff") as (page, _ctx):
        def on_response(resp):
            try:
                if resp.request.resource_type not in ("xhr", "fetch"):
                    return
                rec = {"url": resp.url, "method": resp.request.method, "status": resp.status,
                       "content_type": (resp.headers or {}).get("content-type", "")}
                try:
                    if "json" in rec["content_type"]:
                        body = resp.json()
                        rec["body_preview"] = json.dumps(body, ensure_ascii=False)[:2000]
                        rec["top_keys"] = list(body.keys())[:20] if isinstance(body, dict) else f"list[{len(body)}]"
                except Exception:  # noqa: BLE001, S110
                    pass
                records.append(rec)
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("response", on_response)
        page.goto(target, wait_until="domcontentloaded", timeout=60000)
        print(f"监听中… 请在浏览器里正常操作（搜索、翻页、打开简历），持续 {duration}s", file=sys.stderr)
        deadline = time.time() + duration
        while time.time() < deadline:
            time.sleep(1)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = {"ts": stamp, "base": target, "count": len(records), "requests": records}
    config.state_path(f"sniff-{stamp}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    apis = [r for r in records if "json" in r.get("content_type", "")]
    return {"ok": True, "captured": len(records), "json_apis": len(apis),
            "output": f"state/sniff-{stamp}.json"}
