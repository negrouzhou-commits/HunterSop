from typing import Optional

"""LinkedIn 打招呼：个人页 → 点「Message」→（可选）填招呼语 → 等你选发送。

与猎聘 greet.py 同构（AI 填弹药，人扣扳机）：
- 默认只做导航+输入，发送键永远由人按（对话框关闭即视为已发送）；
- --send 全自动模式刻意不实现（同猎聘纪律，2026-12-31 用户裁定：代聊禁令已删，
  但「发送键留给人」是影响候选人推进的人工决策点的延伸，不随禁令删除）；
- 句柄：slug（/in/<slug>）——LinkedIn 的 res_id_encode 对应物。

选择器全部外置 config/hlinkedin.json 的 greet 段（真实页面盘点后更新——
LinkedIn Message 按钮在 .pv-top-card / .msg-overlay-conversation-bubble 位置因
登录态/三度关系不同位置不同，先给通用选择器集）。
"""

import random
import sys
import time
from datetime import datetime

from . import activity, browser, config, risk
from .browser import captcha_check, human_pause, linkedin_throttle_check
from .linkedin import _note_throttle_backoff, _pace_state, parse_slug

PACE_FILE = "greet_pace.json"


def _note_greet(cfg: dict) -> None:
    """greet_pace.json 记账 + 账号维度总量 +1（与猎聘 greet._note_greet 同构）。"""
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
    activity.bump("greet")


def _note_greet_captcha(cfg: dict) -> None:
    """验证码/challenge 后：进冷却，连续触发翻倍（复用 linkedin._note_throttle_backoff 同一套）。"""
    _note_throttle_backoff(cfg, None)


def _pace_before_greet(cfg: dict, force: bool) -> None:
    """打招呼前节奏：账号总量 → 冷却 → 每日上限 → 最小间隔（猎聘 greet 同构）。"""
    pace = cfg.get("pace", {})
    today = datetime.now().strftime("%Y-%m-%d")
    st = _pace_state(today)
    now = time.time()

    # 0a) 当档预算闸门（爬坡档 20/30/40）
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

    cap = int(cfg.get("limits", {}).get("max_greets_per_day", 30))
    if int(st.get("today_count", 0)) >= cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日已打招呼 {st['today_count']} 次（上限 {cap}），已硬性停止。"
                "LinkedIn 对 Message 动作敏感；明日恢复，或加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过打招呼上限：今日已 {st['today_count']}/{cap} 次，继续风险自负", file=sys.stderr)

    last_ts = float(st.get("last_ts", 0) or 0)
    min_iv = float(pace.get("greet_min_interval_s", 120))
    if last_ts and now - last_ts < min_iv:
        wait = (min_iv - (now - last_ts)) * random.uniform(0.9, 1.5) + random.uniform(5, 15)
        print(f"打招呼节流：距上次打招呼太近，等待 {wait:.0f}s…", file=sys.stderr)
        time.sleep(wait)


def _message_button_selectors(gcfg: dict) -> list[str]:
    """Message 按钮选择器集（真实页面盘点后补进 config greet 段）。"""
    return gcfg.get("message_button_selectors") or [
        "a.msg-overlay-conversation-bubble",
        "button[aria-label*='Message']",
        "button:has-text('Message')",
        "a:has-text('Message')",
    ]


def _modal_visible(page) -> bool:
    """对话框可见判定（LinkedIn Message overlay / modal）。"""
    for sel in (".msg-overlay-conversation-bubble--is-active",
                ".msg-form",
                "div.msg-overlay-list-bubble",
                ".artdeco-modal"):
        try:
            if page.locator(sel).count() > 0:
                return True
        except Exception:  # noqa: BLE001, S112
            continue
    return False


def run_greet(ref: str, message: Optional[str], wait_s: int = 300, force: bool = False,
              allow_unknown_rid: bool = False) -> dict:
    """LinkedIn 打招呼：slug/URL → 个人页 → Message 按钮 → 可选填话术 → 等发送。

    与猎聘 greet.run_greet 同契约：ok/filled/sent/message。
    """
    cfg = config.load_config()
    gcfg = cfg.get("greet", {})
    # 统一寻址（2027-01-01）：语义键（姓名 公司）→ 底稿唯一命中；URL/裸 slug = 人类后门走闸门
    import re as _re
    from .linkedin import resolve_slug_by_keywords, _slug_gate
    if ref and not str(ref).startswith("http") and "/" not in str(ref) \
            and not _re.fullmatch(r"[A-Za-z0-9._%-]{3,}", str(ref)):
        slug_resolved, cands = resolve_slug_by_keywords(str(ref))
        if not slug_resolved:
            listing = "; ".join(f"{c['name']}（{c['file'][:36]}）" for c in (cands or [])[:5])
            return {"ok": False, "error": f"l-greet 语义键 {ref!r} "
                    f"{'无命中' if not cands else f'命中 {len(cands)} 人不唯一：' + listing}——换「姓名 公司」组合"}
        ref = slug_resolved
        print(f"[语义寻址] {ref!r} → {slug_resolved}", file=sys.stderr)
    slug = parse_slug(ref)
    blocked = _slug_gate(slug, allow_unknown_rid)
    if blocked:
        return blocked
    url = f"https://www.linkedin.com/in/{slug}/"

    try:
        _pace_before_greet(cfg, force)
    except risk.RiskBlocked as e:
        return {"ok": False, "error": str(e)}

    with browser.open_browser("greet") as (page, _ctx):
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.5)
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass
        cap_url = captcha_check(page)
        if cap_url:
            restricted = "/login-restriction" in (cap_url or "")
            if restricted:
                risk.stop_account_restricted("l-greet", f"账号受限路由：{cap_url}")
                return {"ok": False,
                        "error": f"LinkedIn 账号受限（identity verification）：{cap_url}。任何登录都解不了，"
                                 "人工在本机浏览器处理验证后 `hlc risk --clear --confirm-agent-flag`。"}
            _note_greet_captcha(cfg)
            risk.stop("l-greet", f"LinkedIn 拦截/验证码：{cap_url}", sensitive=True)
            print("\n" + "=" * 62, file=sys.stderr)
            print("⛔ 已触发 LinkedIn 拦截页：本地熔断已生效，全部自动化已停。", file=sys.stderr)
            print("⛔ 请人工在浏览器里处理验证并确认账号正常。", file=sys.stderr)
            print("⛔ 处理完成后才可用 `hlc risk --clear` 解除（不会自动恢复）。", file=sys.stderr)
            print("=" * 62 + "\n", file=sys.stderr)
            return {"ok": False, "error": f"触发 LinkedIn 拦截页（{cap_url}）。今天停，人工核验后 `hlc risk --clear`。"}
        if "/login" in (page.url or "") or "/authwall" in (page.url or ""):
            return {"ok": False, "error": "未登录或被 authwall 拦截（登录态失效/受限）：先 `hlc --platform linkedin login` 人工登录"}
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass

        # 找 Message 按钮并点击
        clicked = False
        for sel in _message_button_selectors(gcfg):
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible(timeout=2000):
                    loc.first.click(timeout=5000)
                    clicked = True
                    break
            except Exception:  # noqa: BLE001, S112
                continue
        if not clicked:
            return {"ok": False,
                    "error": "找不到/无法点击 Message 按钮（可能该人不接受站内私信、已是连接、或按钮位置因页面版本不同——"
                             "把实际按钮选择器补进 config/hlinkedin.json greet.message_button_selectors）",
                    "url": page.url}

        # 等对话框
        deadline = time.time() + 10
        while time.time() < deadline and not _modal_visible(page):
            time.sleep(0.5)
        if not _modal_visible(page):
            return {"ok": False, "error": "对话框未弹出（可能已在聊天中或有其他弹层）", "url": page.url}

        # 填自定义招呼语（contenteditable / textarea 都支持）
        filled = False
        if message:
            human_pause(cfg)
            try:
                for sel in gcfg.get("message_input_selectors") or [
                    ".msg-form__contenteditable",
                    "div[contenteditable='true'].msg-form__contenteditable",
                    ".msg-form textarea",
                ]:
                    try:
                        ta = page.locator(sel).first
                        if ta.count() and ta.is_visible(timeout=2000):
                            ta.click(timeout=3000)
                            time.sleep(0.4)
                            for ch in message:
                                page.keyboard.type(ch, delay=random.randint(40, 120))
                            filled = True
                            break
                    except Exception:  # noqa: BLE001, S112
                        continue
            except Exception:  # noqa: BLE001, S110
                pass

        config.write_state_json("last_greet.json", {"ts": time.time(), "slug": slug})
        _note_greet(cfg)  # 成功打开对话框才记账（发送与否不影响计数）
        print(f"对话框已打开{('，招呼语已填入' if filled else '')}。请在浏览器中点击发送"
              f"（等待 {wait_s}s，关闭对话框即视为已发送）…", flush=True)

        sent = False
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(2)
            if not _modal_visible(page):
                sent = True
                break

        throttle = linkedin_throttle_check(page)
        throttle_events = []
        if throttle.get("count"):
            throttle_events.append({"count": throttle["count"], "statuses": throttle["statuses"],
                                    "retry_after": throttle.get("retry_after")})
            _note_throttle_backoff(cfg, throttle.get("retry_after"))

        return {
            "ok": True,
            "platform": "linkedin",
            "slug": slug,
            "filled": filled,
            "sent": sent,
            "throttle_events": throttle_events,
            "message": "已发送 ✓" if sent else "等待超时/未发送（浏览器将关闭，重新执行 hlc l-greet 再试）",
        }
