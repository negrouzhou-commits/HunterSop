#!/usr/bin/env python3
"""LinkedIn 细抓 raw JSON → batch_api 可吃的 txt（对齐 convert_raw_to_txt.py 的元数据头格式）。

用法: python3 scripts/linkedin_raw_to_txt.py <raw_glob> <out_dir> <prefix>
命名: 输出 <prefix>L<序号>-<姓名>.txt（L=LinkedIn，与猎聘 A 序列区分）
句柄: res_id_encode 位填 profile slug（LinkedIn 的 res_id 对应物），来源填 profile_url。
噪声: LinkedIn 页面正文含全局导航/推荐人脉尾巴，正文锚定从姓名行起、剪掉尾部推荐区。
"""
import glob
import json
import os
import re
import sys

NAV_TAIL = re.compile(r"(People you may know|People also viewed|More profiles for you)")


def extract_name(d: dict) -> str:
    """姓名：title 形如 '(1) 唐生 | LinkedIn'；fallback 到正文首行。"""
    t = str(d.get("title") or "")
    m = re.search(r"(?:\(\d+\)\s*)?(.+?)\s*\|\s*LinkedIn", t)
    if m:
        return m.group(1).strip()[:24]
    first = (d.get("text") or "").strip().split("\n")[0]
    return first[:24] if first else "unknown"


def convert_one(f: str, out_dir: str, prefix: str, seq: int) -> bool:
    try:
        d = json.loads(open(f, encoding="utf-8").read())
    except Exception as e:  # noqa: BLE001
        print(f"skip unreadable: {f} ({e})")
        return False
    if not d.get("ok") or len(d.get("text") or "") < 500:
        print(f"skip invalid: {f}")
        return False
    slug = str(d.get("slug") or "")
    url = d.get("profile_url") or d.get("url") or ""
    name = extract_name(d)
    # 正文净化：定位姓名行起（剥页面顶部导航），尾部在推荐区标记处截断
    text = d["text"]
    if name != "unknown":
        i = text.find(name)
        if i > 0:
            text = text[i:]
    m = NAV_TAIL.search(text)
    if m and m.start() > 500:
        text = text[: m.start()]
    out = os.path.join(out_dir, f"{prefix}L{seq}-{name}.txt")
    with open(out, "w", encoding="utf-8") as w:
        w.write(f"res_id_encode: {slug}\n来源: {url}\n抓取时间: {d.get('saved_at', '')}\n"
                f"渠道: LinkedIn（{'2度内' if (d.get('contact_info') or {}).get('emails') else '3度外，仅headline+摘要'}）\n\n")
        w.write(text)
    return True


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    pattern, out_dir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    n = 0
    matched = 0
    for f in sorted(glob.glob(pattern)):
        matched += 1
        if convert_one(f, out_dir, prefix, n + 1):
            n += 1
    print(f"converted {n} files -> {out_dir}")
    if n == 0 and matched > 0:
        print("ERROR: glob 有匹配但全部被跳过——检查 raw JSON 结构（ok/text≥500）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
