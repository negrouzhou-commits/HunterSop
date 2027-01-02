#!/usr/bin/env python3
"""linkedin_touch_pool.py — LinkedIn 候选池自动触达（2027-01-02 法本案定稿工作流的代码化）。

约定（CLAUDE.md「LinkedIn 渠道工作流」）：合池后，**录用/初试档全部自动双触达**：
  ① Connect 裸邀（hlc l-connect，浏览器元素点击，不带备注、不烧 3/月 配额、不走 API）
  ② 定制邮件（scripts/candidate_email.py，自有 SMTP 无平台配额）——仅对池条目里已有邮箱者

用法：
  python3 scripts/linkedin_touch_pool.py --pool candidates/_lists/_LI_候选池.md [--dry-run] [--skip-email]
  # 从候选池 md 解析条目（### Cxx — 姓名 | 建议档 | 邮箱），过滤「录用|初试」，逐人执行。
  # --dry-run 只打印触达计划不执行；红线不过/待核实(无初试录用字样)自动跳过。

节奏：l-connect 自带 greet 节流；脚本在人间再插随机 30-60s。触达结果逐人打印 + 追加
`candidates/_lists/linkedin触达台账.jsonl`（与 email触达台账.jsonl 同款留痕纪律）。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HLC = [str(REPO / "hunter-cli" / ".venv" / "bin" / "python"), "-m", "hlc"]
LEDGER = REPO / "candidates" / "_lists" / "linkedin触达台账.jsonl"

ENTRY_RE = re.compile(r"^###\s+(C\d+)[｜|]\s*([^｜|\n]+)", re.M)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def parse_pool(path: Path) -> list[dict]:
    """解析候选池条目：编号、姓名、建议档、触达档、邮箱（条目正文内出现即收）。"""
    text = path.read_text(encoding="utf-8")
    entries = []
    for m in ENTRY_RE.finditer(text):
        cid, rest = m.group(1), m.group(2)
        name = rest.split("｜")[0].split("|")[0].strip()
        body = text[m.end(): m.end() + 2500]
        next_m = ENTRY_RE.search(text, m.end())
        if next_m:
            body = text[m.end(): next_m.start()]
        rec = {"cid": cid, "name": name, "raw": body[:1200]}
        sug = re.search(r"建议[:：]\s*(录用|初试|淘汰)", body)
        rec["建议"] = sug.group(1) if sug else ""
        em = EMAIL_RE.search(body)
        rec["email"] = em.group(0) if em else ""
        entries.append(rec)
    return entries


def run_hlc_connect(name: str, ref: str) -> dict:
    """hlc l-connect 语义地址裸邀（浏览器操作）。"""
    cmd = HLC + ["l-connect", ref, "--json"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(REPO / "hunter-cli"))
        raw = out.stdout
        i = raw.find("{")
        return json.loads(raw[i:]) if i >= 0 else {"ok": False, "message": out.stderr[-200:]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def send_email(name: str, email: str, subject: str, body: str, case: str, dry: bool) -> dict:
    body_file = Path(f"/tmp/greet_{name.replace(' ', '_')}.txt")
    body_file.write_text(body, encoding="utf-8")
    cmd = [sys.executable, str(REPO / "scripts" / "candidate_email.py"), "send",
           "--to", email, "--subject", subject, "--body-file", str(body_file),
           "--case", case] + (["--dry-run"] if dry else [])
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        ok = "✓" in out.stdout
        return {"ok": ok, "out": (out.stdout + out.stderr).strip()[:200]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "out": f"{type(e).__name__}: {e}"}


def append_ledger(record: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="候选池录用/初试档自动双触达（裸邀+邮件）")
    ap.add_argument("--pool", required=True, help="候选池 md 路径")
    ap.add_argument("--ref", help="可选：只触达指定姓名（调试用）")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划不执行")
    ap.add_argument("--skip-email", action="store_true", help="只裸邀不发邮件")
    ap.add_argument("--case", default="", help="案件档案路径（邮件台账留痕用）")
    ap.add_argument("--greet-file", help="逐人招呼语来源：含 ### <姓名> 段落的 md（如案件档案；"
                                         "未提供时邮件步骤跳过——裸邀不需要话术")
    args = ap.parse_args(argv)

    entries = parse_pool(Path(args.pool))
    targets = [e for e in entries if e["建议"] in ("录用", "初试")]
    if args.ref:
        targets = [e for e in targets if args.ref in e["name"]]
    skipped = [e for e in entries if e["建议"] not in ("录用", "初试")]

    print(f"池 {len(entries)} 人 → 触达目标 {len(targets)}（录用/初试），跳过 {len(skipped)}（淘汰/待核实/无建议）")
    greets = {}
    if args.greet_file and Path(args.greet_file).exists():
        gtext = Path(args.greet_file).read_text(encoding="utf-8")
        for e in targets:
            gm = re.search(rf"####?\s*.{re.escape(e['name'])}.{{0,40}}\n(.+?)(?=\n####?|\Z)", gtext, re.S)
            if gm:
                body = gm.group(1)
                vm = re.search(r"「(.+?)」", body, re.S)
                if vm:
                    greets[e["name"]] = vm.group(1).strip()

    for i, e in enumerate(targets):
        ts = datetime.now().isoformat(timespec="seconds")
        print(f"[{i+1}/{len(targets)}] {e['cid']} {e['name']}（{e['建议']}，邮箱={e['email'] or '无'}）")
        if not args.dry_run:
            cr = run_hlc_connect(e["name"], e["name"])
            print(f"   l-connect: {'✓ ' + str(cr.get('message', ''))[:60] if cr.get('ok') else '✗ ' + str(cr.get('message', ''))[:80]}")
            append_ledger({"ts": ts, "cid": e["cid"], "name": e["name"], "action": "connect",
                           "ok": bool(cr.get("ok")), "detail": str(cr.get("message", ""))[:120]})
            if e["email"] and not args.skip_email and e["name"] in greets:
                er = send_email(e["name"], e["email"],
                                f"产研体系副总裁（法本信息·深圳·年薪400万内）——{e['name']}的机会沟通",
                                greets[e["name"]], args.case, False)
                print(f"   邮件: {'✓' if er['ok'] else '✗ ' + er['out'][:60]}")
                append_ledger({"ts": ts, "cid": e["cid"], "name": e["name"], "action": "email",
                               "ok": bool(er["ok"]), "to": e["email"]})
            elif not e["email"]:
                print("   邮件: 挂猎聘交叉补票（无邮箱）")
            if i < len(targets) - 1:
                pause = random.uniform(30, 60)
                print(f"   —— 节流 {pause:.0f}s ——")
                time.sleep(pause)
    print("完成。台账:", LEDGER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
