#!/usr/bin/env python3
"""hlc search 搜索回执闸门校验（2026-12-24 华金证券案后新增）。

用法:
  python3 scripts/search_gate_check.py candidates/_lists/2026-12-24_*.json
  python3 scripts/search_gate_check.py candidates/_lists/2026-12-24_*.json --require-company

规则（见 recruiting-orchestrator SKILL「搜索回执闸门」）:
  - pages_fetched <2 且 count_dom >=30 或 hint_pages 说「还有」→ FAIL（必须 --pages 2~3 重搜）
  - --require-company 时 company 必须非 null（本轮是公司定向轮，需多公司一次请求）
  - requested_filters 里请求了、applied_filters 里没挂上的键 → FAIL（参数被接受但静默无效，
    2026-12-30 年龄筛选器案确立；只比键不比值——值格式差异如「5-10年」vs「5-10」不算失挂）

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


def receipt_fails(d: dict, require_company: bool = False) -> list:
    """单份回执的 FAIL 清单（2026-12-30 抽出为纯函数，供单测）。"""
    pages = int(d.get("pages_fetched") or 0)
    count = int(d.get("count_dom") or 0)
    hint_pages = str(d.get("hint_pages") or "")
    company = d.get("company")
    fails = []

    if pages < 2 and (count >= 30 or "只抓了第 1 页" in hint_pages or "还有" in hint_pages):
        fails.append(
            f"pages_fetched={pages}, count_dom={count} -> 未翻页；必须 --pages 2~3 重搜"
        )
    if pages == 0:
        fails.append("pages_fetched=0 -> 无有效抓取")
    if require_company and not company:
        fails.append("company=null -> 本轮要求公司定向但没带 --company 多公司")
    # 2026-12-30 请求 vs 实挂 diff：只比键（applied 形如 "年龄=23-33"，键=等号前段）
    requested = d.get("requested_filters") or []
    applied_keys = {str(a).split("=", 1)[0].strip() for a in (d.get("applied_filters") or [])}
    for req in requested:
        key = str(req).split("=", 1)[0].strip()
        if key and key not in applied_keys:
            fails.append(
                f"requested filter 未挂上: {req!r}（applied={d.get('applied_filters')}）"
                "-> 参数被接受但静默无效，查该筛选器实现（文档 vs 代码漂移）"
            )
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
    return fails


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
        keyword = d.get("keyword")
        company = d.get("company")
        fails = receipt_fails(d, require_company)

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
