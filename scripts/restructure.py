#!/usr/bin/env python3
"""把已抓取的结构化档案，用最新的字段定义重新结构化一遍。
旧文件自动备份到 candidates/_old/，不覆盖。
用法：python3 scripts/restructure.py [文件1 文件2 ...]
"""
import os
import re
import sys
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "server"))
import server

TARGETS = sys.argv[1:] or [
    "candidates/2026-12-09_125421-贺先生-华为技术有限公司.md",
    "candidates/2026-12-09_130720-陈先生-华为.md",
]


def split_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if m:
        return m.group(1), m.group(2)
    return "", text


def main():
    old_dir = os.path.join(BASE, "candidates", "_old")
    os.makedirs(old_dir, exist_ok=True)
    for rel in TARGETS:
        path = os.path.join(BASE, rel)
        if not os.path.exists(path):
            print("跳过（不存在）:", rel)
            continue
        with open(path, encoding="utf-8") as _fh:
            raw = _fh.read()
        fm, body = split_frontmatter(raw)
        m = re.search(r"^来源:\s*(.+)$", fm, re.MULTILINE)
        url = m.group(1).strip() if m else ""
        print("重新结构化:", os.path.basename(path))
        try:
            profile = server.structure(body)
        except Exception as e:  # noqa: BLE001
            print("  失败:", e)
            continue
        content = server.render_markdown(
            profile, url, datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
        os.rename(path, os.path.join(old_dir, os.path.basename(path)))
        newpath = server.save_file(content, server.build_filename(profile))
        print("  ->", os.path.basename(newpath))


if __name__ == "__main__":
    main()
