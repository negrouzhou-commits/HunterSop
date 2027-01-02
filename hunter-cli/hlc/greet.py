from typing import Optional

"""打招呼：打开简历详情 → 点「立即沟通」→（可选）填入自定义招呼语 → 等你选职位并发送。

设计原则（SOP：AI 填弹药，人扣扳机）：
- 默认只做导航+输入，发送键永远由人按（对话框关闭即视为已发送）
- --send 全自动模式刻意不实现；打招呼频率天然受人点发送的速度限制

2026-12-26 起：加节奏控制（greet_pace.json）——和 resume 同理，
猎聘把"打开简历+点沟通"看作高频候选人访问，必须限速。
"""

import random
import sys
import time
from datetime import datetime

from . import activity, browser, config, risk
from .browser import human_pause

PACE_FILE = "greet_pace.json"


def _pace_state(today: str) -> dict:
    st = config.read_state_json(PACE_FILE, {}) or {}
    if st.get("date") != today:
        st["date"] = today
        st["today_count"] = 0
        st["last_ts"] = 0
    st.setdefault("today_count", 0)
    st.setdefault("last_ts", 0)
    st.setdefault("cooldown_until", 0)
    return st


def _note_greet(cfg: dict) -> None:
    """2026-12-29：update_state_json 锁内读改写（audit B-12）。"""
    today = datetime.now().strftime("%Y-%m-%d")

    def _up(st: dict) -> dict:
        if st.get("date") != today:
            st["date"] = today
            st["today_count"] = 0
            st["last_ts"] = 0
        st.setdefault("today_count", 0)
        st.setdefault("last_ts", 0)
        st.setdefault("cooldown_until", 0)
        st["today_count"] = int(st.get("today_count", 0)) + 1
        st["last_ts"] = time.time()
        return st

    config.update_state_json(PACE_FILE, _up, default={})
    activity.bump("greet")  # 账号维度总量 +1


def _note_greet_captcha(cfg: dict) -> None:
    """2026-12-29：update_state_json 锁内读改写（audit B-12）。"""
    today = datetime.now().strftime("%Y-%m-%d")
    pace = cfg.get("pace", {})
    lo = float(pace.get("captcha_backoff_min_s", 1800))
    hi = float(pace.get("captcha_backoff_max_s", 3600))

    def _up(st: dict) -> dict:
        if st.get("date") != today:
            st["date"] = today
            st["today_count"] = 0
            st["last_ts"] = 0
        st.setdefault("today_count", 0)
        st.setdefault("last_ts", 0)
        st.setdefault("cooldown_until", 0)
        level = int(st.get("backoff_level", 0)) + 1
        scale = 2 ** min(level - 1, 2)
        wait = random.uniform(lo * scale, hi * scale)
        st["backoff_level"] = level
        st["cooldown_until"] = time.time() + wait
        return st

    st = config.update_state_json(PACE_FILE, _up, default={})
    level = int(st.get("backoff_level", 0))
    wait = max(0.0, float(st.get("cooldown_until", 0)) - time.time())
    print(f"风控退避（greet）：{wait / 60:.0f} 分钟后才允许再次打招呼（第 {level} 次）",
          file=sys.stderr)


def _pace_before_greet(cfg: dict, force: bool) -> None:
    """打招呼前节奏：账号总量 → 冷却 → 每日上限 → 最小间隔（和 resume/search 同构）。"""
    pace = cfg.get("pace", {})
    today = datetime.now().strftime("%Y-%m-%d")
    st = _pace_state(today)
    now = time.time()

    # 0a) 当档预算闸门（2026-12-30 v2，D-20261230-01：爬坡档 20/30/40 进机器层）
    budget_cap, cap_basis = activity.effective_cap()
    act_total = activity.total()
    if act_total >= budget_cap:
        hint = (f"今日账号总量已达 {act_total} 次（当档上限 {budget_cap}，{cap_basis}），hlc 停止。"
                f"溢出量走人工浏览+Hunter Capture 插件通道（用 `hlc activity --manual N` 记账）。")
        if not force:
            raise risk.RiskBlocked(hint)
        print(f"⚠️ --force 越过当档预算：{hint} 风险自负", file=sys.stderr)

    # 0) 账号总量闸门
    activity_cap = int(cfg.get("limits", {}).get("max_daily_activity", 150))
    act_total = activity.total()
    if act_total >= activity_cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日账号候选人相关操作已达 {act_total} 次（上限 {activity_cap}），已硬性停止。"
                "明日恢复，或加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过账号总量上限：今日已 {act_total}/{activity_cap} 次，继续风险自负", file=sys.stderr)

    cooldown_until = float(st.get("cooldown_until", 0) or 0)
    if cooldown_until > now:
        remain = cooldown_until - now
        if not force:
            raise risk.RiskBlocked(
                f"打招呼风控退避冷却中：还需 {remain / 60:.0f} 分钟。"
                "请等冷却结束；确认风险自负可加 --force。"
            )
        print(f"⚠️ --force 跳过打招呼退避（还剩 {remain / 60:.0f} 分钟），风险自负", file=sys.stderr)

    cap = int(cfg.get("limits", {}).get("max_greets_per_day", 50))
    if int(st.get("today_count", 0)) >= cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日已打招呼 {st['today_count']} 次（上限 {cap}），已硬性停止。"
                "猎聘对「立即沟通」动作敏感；明日恢复，或加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过打招呼上限：今日已 {st['today_count']}/{cap} 次，继续风险自负", file=sys.stderr)

    last_ts = float(st.get("last_ts", 0) or 0)
    min_iv = float(pace.get("greet_min_interval_s", 120))
    if last_ts and now - last_ts < min_iv:
        import random as _r
        wait = (min_iv - (now - last_ts)) * _r.uniform(0.9, 1.5) + _r.uniform(5, 15)
        print(f"打招呼节流：距上次打招呼太近，等待 {wait:.0f}s…", file=sys.stderr)
        time.sleep(wait)


def _detail_url(cfg: dict, resume_id: str) -> str:
    return (f"{cfg['base_url']}/resume/showresumedetail/"
            f"?res_id_encode={resume_id}&index=1&position=1&cur_page=0&pageSize=30")


def _modal_visible(page) -> bool:
    try:
        return page.locator(".ant-modal:visible").count() > 0
    except Exception:  # noqa: BLE001
        return False


def run_greet(resume_id: str, message: Optional[str], wait_s: int = 300, force: bool = False,
              allow_unknown_rid: bool = False) -> dict:
    cfg = config.load_config()

    # 统一寻址（2027-01-01 终版）：语义键（姓名 公司）→ 底稿唯一命中解析；
    # 裸 20+ 位编号 = 人类后门，走闸门（手抄/编造在烧配额前拒掉）。
    import re as _re
    from .resume import _rid_gate, resolve_rid_by_keywords
    target = str(resume_id or "").strip()
    if target and not _re.fullmatch(r"[0-9A-Za-z]{20,}", target):
        rid_resolved, cands = resolve_rid_by_keywords(target)
        if not rid_resolved:
            listing = "; ".join(f"{c['name']}（{c['file'][:36]}）" for c in (cands or [])[:5])
            return {"ok": False, "error": f"greet 语义键 {target!r} "
                    f"{'无命中' if not cands else f'命中 {len(cands)} 人不唯一：' + listing}——换「姓名 公司」组合"}
        resume_id = rid_resolved
        print(f"[语义寻址] {target!r} → {rid_resolved}", file=sys.stderr)
    blocked = _rid_gate(str(resume_id or ""), allow_unknown_rid)
    if blocked:
        return blocked

    # 节奏检查（在打开浏览器之前）
    try:
        _pace_before_greet(cfg, force)
    except risk.RiskBlocked as e:
        return {"ok": False, "error": str(e)}

    with browser.open_browser("greet") as (page, _ctx):
        page.goto(_detail_url(cfg, resume_id), wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.5)
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：请先 `hlc login`"}
        # 2026-12-26：打招呼也要过 captcha_check（打开简历页可能被弹验证码）
        from .browser import captcha_check
        cap_url = captcha_check(page)
        if cap_url:
            risk.stop("greet", f"安全拦截/验证码：{cap_url}", sensitive=True)
            _note_greet_captcha(cfg)
            print("\n" + "=" * 62, file=sys.stderr)
            print("⛔ 已触发猎聘验证码/安全拦截：本地熔断已生效，全部自动化已停。", file=sys.stderr)
            print("⛔ 请人工在浏览器里处理验证码并确认账号正常。", file=sys.stderr)
            print("⛔ 处理完成后才可用 `hlc risk --clear` 解除（不会自动恢复）。", file=sys.stderr)
            print("=" * 62 + "\n", file=sys.stderr)
            return {"ok": False, "error": f"触发猎聘验证码页（{cap_url}）。今天停，人工核验后 `hlc risk --clear`。"}

        try:
            page.locator("button.ant-btn-primary.chat-btn").first.click(timeout=8000)
        except Exception as e:  # noqa: BLE001
            risk.stop("greet", f"立即沟通按钮不可用：{e}")
            return {"ok": False, "error": f"找不到/无法点击「立即沟通」：{e}"}

        # 等「请选择职位开聊」对话框
        deadline = time.time() + 10
        while time.time() < deadline and not _modal_visible(page):
            time.sleep(0.5)
        if not _modal_visible(page):
            return {"ok": False, "error": "对话框未弹出（可能已在聊天中或有其他弹层）", "url": page.url}

        # 填自定义招呼语（找到可见 textarea / contenteditable 就填）
        filled = False
        if message:
            human_pause(cfg)
            try:
                ta = page.locator(".ant-modal textarea:visible, .ant-modal [contenteditable='true']:visible").first
                if ta.count():
                    ta.click(timeout=3000)
                    time.sleep(0.4)
                    for ch in message:
                        page.keyboard.type(ch, delay=random.randint(40, 120))
                    filled = True
            except Exception:  # noqa: BLE001, S110
                pass

        config.write_state_json("last_greet.json", {"ts": time.time(), "resume_id": resume_id})
        _note_greet(cfg)  # 成功打开对话框才记账（发送与否不影响计数）
        print(f"对话框已打开{('，招呼语已填入' if filled else '')}。请在浏览器中选择职位并点击发送（等待 {wait_s}s，关闭对话框即视为已发送）…", flush=True)

        sent = False
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(2)
            if not _modal_visible(page):
                sent = True
                break
        return {
            "ok": True,
            "filled": filled,
            "sent": sent,
            "message": "已发送 ✓" if sent else "等待超时/未发送（浏览器将关闭，重新执行 hlc greet 再试）",
        }
