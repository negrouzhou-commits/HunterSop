#!/usr/bin/env python3
"""candidate_email.py — 候选人邮件触达（2027-01-02 法本产研体系副总裁案，用户指令实现）。

链路：l-profile 抓 Contact info 邮箱 → 本脚本把「个性化招呼语」作为正文发出，
邮件标题由 Agent 按岗位+候选人现场拟（本脚本不自动生成标题——那是判断，不是管道）。

配置（server/.env 追加，或环境变量）：
  SMTP_HOST=smtp.qq.com        # 发件服务器
  SMTP_PORT=465                # SSL 端口（465）或 STARTTLS（587，自动识别）
  SMTP_USER=you@example.com    # 发件账号
  SMTP_PASS=xxxxxxxx           # 授权码（不是登录密码）
  SENDER_NAME=凯文人才-X        # 显示名（可中文）

用法：
  python3 scripts/candidate_email.py send \
      --to 13590235258@139.com \
      --subject "产研体系副总裁（法本信息·深圳）——华为产品线背景的机会沟通" \
      --body-file /tmp/greet_ts.txt \
      --case 案件/案件档案_法本_产研体系副总裁_2026-01-02.md
  加 --dry-run 只预览不发送；--ledger 可指定台账路径（默认 candidates/_lists/email触达台账.jsonl）

台账纪律：每封发送（含 dry-run）追加一行 JSONL（时间/收件/主题/案件/发件账号/结果），
触达动作留痕，后续漏斗回填以台账为准。
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENV_PATH = REPO / "server" / ".env"


def load_env() -> dict:
    """server/.env（若存在）+ 进程环境变量 → SMTP 配置。进程变量优先。"""
    env: dict = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    keys = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "SENDER_NAME", "SIGNATURE")
    return {k: (os.environ.get(k) or env.get(k) or "") for k in keys}


def save_to_sent(cfg: dict, msg) -> bool:
    """IMAP APPEND 到「已发送」（2027-01-02：SMTP 直发在 QQ 邮箱网页端看不到记录，用户核实无门）。

    smtp.qq.com → imap.qq.com 同授权码；QQ 已发送文件夹名 "Sent Messages"。
    失败不影响发送结果（只影响网页端可见性），失败信息进台账。
    """
    import imaplib
    import time as _time
    host = cfg.get("IMAP_HOST") or str(cfg.get("SMTP_HOST") or "").replace("smtp.", "imap.")
    user, pwd = cfg.get("SMTP_USER"), cfg.get("SMTP_PASS")
    folder = cfg.get("IMAP_SENT_FOLDER") or "Sent Messages"
    if not (host and user and pwd):
        return False
    try:
        with imaplib.IMAP4_SSL(host, 993) as m:
            m.login(user, pwd)
            m.append(folder, "\\Seen", imaplib.Time2Internaldate(_time.time()), msg.as_bytes())
        return True
    except Exception:
        return False


def send_mail(cfg: dict, to: str, subject: str, body: str) -> dict:
    host = cfg.get("SMTP_HOST")
    user = cfg.get("SMTP_USER")
    pwd = cfg.get("SMTP_PASS")
    if not (host and user and pwd):
        return {"ok": False, "error": "SMTP 未配置：请在 server/.env 补 SMTP_HOST/SMTP_PORT/"
                                       "SMTP_USER/SMTP_PASS（授权码），或 export 同名环境变量"}
    port = int(cfg.get("SMTP_PORT") or 465)
    sender_name = cfg.get("SENDER_NAME") or user

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header(sender_name, "utf-8")), user))
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)

    with smtplib.SMTP_SSL(host, port, timeout=30) if port == 465 else \
            smtplib.SMTP(host, port, timeout=30) as s:
        if port != 465:
            s.starttls()
        s.login(user, pwd)
        s.sendmail(user, [to], msg.as_string())
    saved = save_to_sent(cfg, msg)
    return {"ok": True, "from": user, "to": to, "saved_to_sent": saved}


def append_ledger(ledger: Path, record: dict) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="候选人邮件触达（招呼语正文，Agent 拟标题）")
    ap.add_argument("cmd", choices=["send", "check"])
    ap.add_argument("--to", help="收件人邮箱")
    ap.add_argument("--subject", help="邮件标题（Agent 按岗位+候选人现场拟）")
    ap.add_argument("--body-file", help="正文文件路径（UTF-8 纯文本，个性化招呼语）")
    ap.add_argument("--body", help="正文直接传字符串（与 --body-file 二选一）")
    ap.add_argument("--case", default="", help="案件档案路径（仅入台账留痕）")
    ap.add_argument("--dry-run", action="store_true", help="只预览不发送（也记台账）")
    ap.add_argument("--no-signature", action="store_true",
                    help="不追加 SIGNATURE 署名（正文自带署名时用）")
    ap.add_argument("--ledger", default=str(REPO / "candidates" / "_lists" / "email触达台账.jsonl"))
    args = ap.parse_args(argv)

    cfg = load_env()
    if args.cmd == "check":
        have = {k: bool(v) for k, v in cfg.items()}
        print(json.dumps({"smtp_configured": have["SMTP_HOST"] and have["SMTP_USER"] and have["SMTP_PASS"],
                          "detail": have}, ensure_ascii=False, indent=1))
        return 0

    if not args.to or "@" not in args.to:
        print("✗ --to 需为合法邮箱", file=sys.stderr)
        return 2
    if not args.subject:
        print("✗ --subject 必填（标题按岗位+候选人现场拟，不自动生成）", file=sys.stderr)
        return 2
    if bool(args.body_file) == bool(args.body):
        print("✗ --body-file 与 --body 二选一", file=sys.stderr)
        return 2
    body = Path(args.body_file).read_text(encoding="utf-8").strip() if args.body_file \
        else (args.body or "").strip()
    if len(body) < 20:
        print("✗ 正文过短（<20 字），疑似传错文件", file=sys.stderr)
        return 2

    # 标准署名（2027-01-02 用户定稿：凯文人才 · 猎头顾问 周生，微信号）——
    # server/.env 的 SIGNATURE；正文已含署名则不重复追加
    sig = load_env().get("SIGNATURE") or ""
    if sig and not args.no_signature and sig.split("，")[0] not in body:
        body = f"{body}\n\n{sig}"

    from datetime import datetime
    record = {"ts": datetime.now().isoformat(timespec="seconds"), "to": args.to,
              "subject": args.subject, "case": args.case, "body_chars": len(body),
              "dry_run": args.dry_run}
    if args.dry_run:
        record["result"] = "dry-run 未发送"
        append_ledger(Path(args.ledger), record)
        print(f"[dry-run] 收件 {args.to}\n标题：{args.subject}\n正文 {len(body)} 字预览：\n{body[:120]}…")
        return 0
    try:
        r = send_mail(cfg, args.to, args.subject, body)
    except Exception as e:  # noqa: BLE001
        r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    record["result"] = "sent" if r.get("ok") else f"FAILED {r.get('error', '')[:200]}"
    if r.get("ok"):
        record["saved_to_sent"] = r.get("saved_to_sent", False)
    append_ledger(Path(args.ledger), record)
    if r.get("ok"):
        print(f"✓ 已发送 → {args.to}｜{args.subject}")
        return 0
    print(f"✗ 发送失败：{r.get('error')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
