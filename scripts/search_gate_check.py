#!/usr/bin/env python3
"""hlc search 搜索回执闸门校验（2026-12-24 华金证券案后新增）。

用法:
  python3 scripts/search_gate_check.py candidates/_lists/2026-12-24_*.json
  python3 scripts/search_gate_check.py candidates/_lists/2026-12-24_*.json --require-company

规则（见 recruiting-orchestrator SKILL「搜索回执闸门」）:
  - pages_fetched <2 且 count_dom >=30 或 hint_pages 说「还有」→ FAIL（必须 --pages 2~3 重搜）
  - --require-company 时 company 必须非 null（本轮是公司定向轮，需多公司一次请求）

退出码: 0=全部 PASS, 1=有 FAIL, 2=用法错误。
"""
import glob
import json
import sys


def expand(argv):
    out = []
    for a in argv:
        hits = glob.glob(a)
        out.extend(hits if hits else [a])
    return out


def main():
    args = [a for a in sys.argv[1:] if a != "--require-company"]
    require_company = "--require-company" in sys.argv[1:]
    if not args:
        print(__doc__)
        return 2

    files = expand(args)
    fails_total = 0
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] {path} 读不了: {e}")
            fails_total += 1
            continue

        pages = int(d.get("pages_fetched") or 0)
        count = int(d.get("count_dom") or 0)
        hint_pages = str(d.get("hint_pages") or "")
        company = d.get("company")
        keyword = d.get("keyword")
        fails = []

        if pages < 2 and (count >= 30 or "只抓了第 1 页" in hint_pages or "还有" in hint_pages):
            fails.append(
                f"pages_fetched={pages}, count_dom={count} -> 未翻页；必须 --pages 2~3 重搜"
            )
        if pages == 0:
            fails.append("pages_fetched=0 -> 无有效抓取")
        if require_company and not company:
            fails.append("company=null -> 本轮要求公司定向但没带 --company 多公司")
        final_url = str(d.get("url") or "")
        page_title = str(d.get("page_title") or "")
        if ("safe.liepin.com" in final_url or "captcha" in final_url.lower()
                or "安全中心" in page_title or "验证码" in page_title):
            fails.append(
                f"page_title={page_title!r} / url={final_url[:80]!r} -> 最后停在安全中心验证码页"
                "（该底稿非完整搜索结果，必须判 FAIL）"
            )
        if d.get("ok") is False:
            fails.append("ok=false -> 本轮搜索未成功")

        tag = "PASS" if not fails else "FAIL"
        if fails:
            fails_total += 1
        print(
            f"[{tag}] {path}\n"
            f"       keyword={keyword!r} company={company!r} "
            f"pages_fetched={pages} count_dom={count} "
            f"filters={d.get('applied_filters')}"
        )
        for x in fails:
            print(f"       - {x}")

    print(f"\n{len(files)} files: {'ALL PASS' if fails_total == 0 else str(fails_total) + ' FAIL'}")
    return 0 if fails_total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
