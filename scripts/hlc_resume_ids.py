#!/usr/bin/env python3
"""hlc 细抓 ID 防抄错工具：res_id 只走机器直拷，禁止手抄。

背景（2026-12-23 天杰总监案阿** 教训）：res_id_encode 是 24 位随机 base64、无语义锚点，
LLM/人手工转写易单字符抄错——阿** 的 `6ed7976…` 被抄成 `6ed79e6…`（第 6 位 7→e），
细抓误中错误简历编号报「简历编号异常」，连试 2 次才靠比对搜索底稿 JSON 定位根因。

底稿 `_lists/*.json` 里机器抓取的 res_id 才是可信源。两个子命令：
  gen   从底稿 JSON 抽取 resume_id + 姓名/公司，输出脚本-ready 行（机器直拷，无手抄）
  check 校验细抓 .sh 脚本里的 res_id 与底稿一致，报不一致 + 编辑距离≤2 的疑似正确值

用法：
  python3 scripts/hlc_resume_ids.py gen candidates/_lists/xxx.json [yyy.json ...]
  python3 scripts/hlc_resume_ids.py check scripts/细抓_xxx.sh candidates/_lists/*.json
"""
import argparse
import json
import re
import sys
from pathlib import Path


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def sanitize(s: str) -> str:
    """清洗成可安全放进 `"rid|seq|name|comp"` 脚本行的文本。"""
    return (s or "").replace("|", "/").replace('"', "").strip() or "?"


def guess_from_text(text: str) -> tuple[str, str]:
    """从 DOM 卡片 text 里 best-effort 抽 姓名 + 现职(公司·职位)。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    name = ""
    comp = ""
    for l in lines[:8]:
        if re.fullmatch(r"[\u4e00-\u9fa5A-Za-z]{1,2}\*\*", l) or (
            2 <= len(l) <= 4
            and not re.search(r"[0-9·/（）()]", l)
            and "求职" not in l
            and "活跃" not in l
        ):
            name = l
            break
    for l in lines:
        if "·" in l and re.search(r"\d{4}\.\d{1,2}|至今", l):
            comp = l
            break
    if not comp:
        for l in lines:
            if "·" in l:
                comp = l
                break
    return name, comp


def load_resumes(json_paths) -> dict:
    """从底稿 JSON 抽取全部简历，返回 {res_id: {'name','comp','src'}}（按 res_id 去重）。"""
    out: dict = {}
    for p in json_paths:
        p = Path(p)
        if not p.exists():
            print(f"[warn] 底稿不存在：{p}", file=sys.stderr)
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 底稿解析失败 {p}: {e}", file=sys.stderr)
            continue
        src = p.name
        # DOM 通道：cards[].resume_id + text（可信，含姓名/公司/职位）
        for c in d.get("cards", []) or []:
            rid = c.get("resume_id") or ""
            if rid and rid not in out:
                name, comp = guess_from_text(c.get("text", ""))
                out[rid] = {"name": name, "comp": comp, "src": src}
        # API 通道：items[].encodeResId + name/company/title（注意：曾遭 IM 联系人列表污染，见案档 12-20）
        for it in d.get("items", []) or []:
            rid = it.get("encodeResId") or ""
            if rid and rid not in out:
                name = it.get("name") or ""
                comp = " · ".join(x for x in [it.get("company", ""), it.get("title", "")] if x)
                out[rid] = {"name": name, "comp": comp, "src": src}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="hlc 细抓 ID 防抄错：res_id 机器直拷/校验")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="从底稿 JSON 生成细抓脚本 ID 行")
    g.add_argument("json", nargs="+")
    g.add_argument("--start", type=int, default=1,
                   help="起始序号（默认 1；跨底稿接续编号用 --start 12 即 A12 起）")
    c = sub.add_parser("check", help="校验细抓脚本里的 ID 与底稿一致")
    c.add_argument("script", help="细抓 .sh 脚本路径")
    c.add_argument("json", nargs="+")
    args = ap.parse_args()

    if args.cmd == "gen":
        res = load_resumes(args.json)
        print(f"# {len(res)} 个唯一 res_id（来自底稿机器直拷，无手抄）")
        # 2026-12-29 修复：输出裸行（rid|seq|name|comp）——旧 .sh 细抓脚本（已删）的
        # `read -r rid` 不剥引号，带引号会把 " 拼进 res_id_encode= URL，平台报「简历编号异常」。
        for i, (rid, info) in enumerate(sorted(res.items()), args.start):
            print(f'{rid}|{i:02d}|{sanitize(info["name"])}|{sanitize(info["comp"])}')
        return

    sp = Path(args.script)
    if not sp.exists():
        print(f"细抓脚本不存在：{sp}", file=sys.stderr)
        sys.exit(1)
    src = sp.read_text(encoding="utf-8")
    # 2026-12-29：gen 改输出裸行 → check 兼容裸行/带引号/URL 三种形态
    script_ids = sorted(set(
        re.findall(r'"([0-9A-Za-z]{20,})', src)
        + re.findall(r'(?<!["A-Za-z0-9])([0-9A-Za-z]{20,})\|', src)
        + re.findall(r"res_id_encode=([0-9A-Za-z]{20,})", src)
    ))
    base = load_resumes(args.json)
    base_ids = set(base)
    bad = 0
    for rid in script_ids:
        if rid in base_ids:
            continue
        bad += 1
        print(f"[不一致] 脚本里 {rid}")
        for bid in sorted(base_ids, key=lambda x: levenshtein(rid, x))[:3]:
            d = levenshtein(rid, bid)
            if d <= 2:
                print(f"         底稿里 {bid}  <- 疑似正确值（编辑距离 {d}）"
                      f" {sanitize(base[bid]['name'])} {sanitize(base[bid]['comp'])}")
    if bad == 0:
        print(f"OK：脚本里 {len(script_ids)} 个 res_id 全部命中底稿")
    else:
        print(f"NG：{bad} 个 res_id 在底稿中未命中，上面疑似值请直接替换（别手抄）")
        sys.exit(1)


if __name__ == "__main__":
    main()
