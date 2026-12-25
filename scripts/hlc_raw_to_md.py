#!/usr/bin/env python3
"""hlc 细抓 _raw/*.json → candidates/*.md（调 server.structure 结构化，复用既有管线）。

用法：
  python3 scripts/hlc_raw_to_md.py candidates/_raw/2026-12-23_hlc细抓_天杰经理_A*.json
  python3 scripts/hlc_raw_to_md.py --force ...   # 已结构化过的也重做

要点：
- 先剥离登录账号名（周华海）与页面头尾噪音（猎场福利站…安全退出 / 声明…版权）
- 输出 md 文件名：日期_时分秒-姓名-公司.md；frontmatter 里补 res_id_encode（机器取自 raw JSON）
- 幂等：candidates/*.md 里已有同 res_id_encode 的跳过
"""
import glob
import json
import os
import re
import sys
import time
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "server"))
import server


def clean_text(t: str) -> str:
    # 去页面头部导航（从「中文简历」开始才是正文）
    i = t.find("中文简历")
    if i > 0:
        t = t[i:]
    # 去账号名残留
    t = t.replace("周华海", "")
    # 去尾部声明与页脚
    for marker in ("声明：该人选信息仅供公司招聘使用", "津ICP备15007986号"):
        j = t.find(marker)
        if j > 0:
            t = t[:j]
    return t.strip()


def existing_rids() -> set:
    out = set()
    for f in glob.glob(os.path.join(BASE, "candidates", "*.md")):
        try:
            with open(f, encoding="utf-8") as _fh:
                head = _fh.read(1200)
        except Exception:  # noqa: BLE001, S112
            continue
        m = re.search(r"^res_id_encode:\s*(\S+)", head, re.MULTILINE)
        if m:
            out.add(m.group(1).strip())
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    files = []
    for a in args:
        files.extend(sorted(glob.glob(a)))
    if not files:
        print("没有输入文件", file=sys.stderr)
        sys.exit(1)
    done = set() if force else existing_rids()
    ok = skip = fail = 0
    for f in files:
        try:
            with open(f, encoding="utf-8") as _fh:
                d = json.load(_fh)
        except Exception as e:  # noqa: BLE001
            print(f"[skip] {os.path.basename(f)}: {e}", file=sys.stderr)
            fail += 1
            continue
        url = d.get("url") or ""
        rid = d.get("res_id_encode") or (re.search(r"res_id_encode=([0-9A-Za-z]+)", url) or [None, ""])[1]
        if not d.get("ok") or not d.get("text"):
            print(f"[skip] {os.path.basename(f)}: ok={d.get('ok')} 无正文", file=sys.stderr)
            fail += 1
            continue
        if rid in done:
            print(f"[skip] {rid} 已有结构化档案")
            skip += 1
            continue
        text = clean_text(d["text"])
        try:
            p = server.structure(text)
        except Exception as e:  # noqa: BLE001
            print(f"[fail] {os.path.basename(f)}: {type(e).__name__}: {e}", file=sys.stderr)
            fail += 1
            continue
        captured_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        md = server.render_markdown(p, url, captured_at)
        # 补 res_id_encode（紧跟在 来源 行后；注意来源 URL 里也含 res_id_encode= 字样，须按「字段行」判）
        if rid and f"res_id_encode: {rid}" not in md:
            md = md.replace(f"来源: {url}\n", f"来源: {url}\nres_id_encode: {rid}\n", 1)
        name = server.sanitize_filename(p.name) if p.name else "未命名"
        comp = server.sanitize_filename(p.current_company) if p.current_company else ""
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        fn = f"{ts}-{name}" + (f"-{comp}" if comp else "") + ".md"
        out = os.path.join(BASE, "candidates", fn)
        with open(out, "w", encoding="utf-8") as _fh:
            _fh.write(md)
        done.add(rid)
        ok += 1
        print(f"[ok] {rid} -> {fn}")
        time.sleep(0.5)
    print(f"完成：ok={ok} skip={skip} fail={fail}")


if __name__ == "__main__":
    main()
