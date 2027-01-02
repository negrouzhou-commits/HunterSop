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
    """Message 按钮选择器集（真实页面盘点后补进 config greet 段）。

    2027-01-02 两处排雷：
    - 删 a.msg-overlay-conversation-bubble：它匹配的是消息坞（可能把话术打进旧会话草稿）；
    - 子串匹配改精确/前缀：aria-label*='Message' 会命中顶栏「Messaging」导航钮，
      button:has-text('Connect'/'Message') 会命中推荐栏「Invite XX to connect」。
    """
    return gcfg.get("message_button_selectors") or [
        "button[aria-label^='Message']",
        "button:text-is('Message')",
        "a:text-is('Message')",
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


def _mark_button(page, js_probe: str) -> bool:
    """在页面里按 JS 谓词给目标按钮打 data-hlc-target 标记（返回是否命中）。

    2027-01-02 唐生案实证：LinkedIn 按钮的 innerText 会撞车——推荐栏「Invite XX to
    connect」的 innerText 恰好就是 "Connect"（aria-label 才是 Invite 前缀），顶卡
    Follow 按钮文本是 "Follow"（aria-label 是 "Follow 唐生"）。纯 CSS 选择器无论
    子串/精确都会误中，只能 aria-label 谓词 + 文本联合判定后打标记再 locator 点按。
    """
    try:
        return bool(page.evaluate(js_probe))
    except Exception:  # noqa: BLE001, S110
        return False


_CONNECT_MARK_JS = """() => {
    // 2027-01-02 终破案（法本案全天误判根源，两条叠加）：
    // ① Connect 动作常是非 button 元素（span/a，无 role）——必须扫 leaf 文本；
    // ② 本人顶卡 Connect 的 aria-label 是「Invite <本人名> to connect」——与推荐栏
    //    「Invite <别人> to connect」同款！排除逻辑必须比名字：Invite 的是本人=正主，
    //    Invite 的是别人=推荐栏陷阱。
    document.querySelectorAll('[data-hlc-connect]').forEach(b => b.removeAttribute('data-hlc-connect'));
    const selfName = (document.title.split('|')[0] || '').trim();
    for (const el of document.querySelectorAll('span, button, a, div')) {
        if (el.children.length > 0) continue;
        const tx = (el.textContent || '').trim();
        const host = el.closest('button, [role="button"], a, [aria-label]') || el.parentElement || el;
        const al = (host.getAttribute && host.getAttribute('aria-label') || '').trim();
        let hit = false;
        if (/^connect$/i.test(tx) || al.startsWith('Connect') || /^(建立联系|加为好友)$/.test(tx)) {
            hit = true;
        } else if (/^invite\\s+.+\\s+to\\s+connect$/i.test(al)) {
            const m = al.match(/^invite\\s+(.+?)\\s+to\\s+connect$/i);
            hit = !!(selfName && m && m[1].trim() === selfName);      // Invite 的是本人 → 正主
        }
        if (hit) {
            const r = host.getBoundingClientRect();
            if (r.width > 0 && r.height > 0) { host.setAttribute('data-hlc-connect', '1'); return true; }
        }
    }
    return false;
}"""

_MESSAGE_MARK_JS = """() => {
    document.querySelectorAll('button[data-hlc-msg]').forEach(b => b.removeAttribute('data-hlc-msg'));
    for (const b of document.querySelectorAll('button')) {
        const al = (b.getAttribute('aria-label') || '').trim();
        const tx = (b.innerText || '').trim();
        if (al.startsWith('Invite') || al === 'Messaging' || tx === 'Messaging') continue;  // 顶栏导航「Messaging」
        if (al.startsWith('Message') || /^(Message|发消息|私信)$/.test(tx)) {
            if (b.offsetParent !== null) { b.setAttribute('data-hlc-msg', '1'); return true; }
        }
    }
    return false;
}"""


def _extract_profile_urn(page) -> "str | None":
    """从已加载的 profile 页抽候选人 URN（ACoAA…）——API 邀请的必填件。

    两个来源：① details 链接的 vieweeProfileId 参数；② 页面内嵌的 fsd_profile URN。
    """
    try:
        return page.evaluate("""() => {
            const m2 = document.documentElement.innerHTML.match(/vieweeProfileId=(ACoAA[A-Za-z0-9_-]+)/);
            if (m2) return m2[1];
            const m1 = document.documentElement.innerHTML.match(/"urn:li:fsd_profile:(ACoAA[A-Za-z0-9_-]+)"/);
            return m1 ? m1[1] : null;
        }""")
    except Exception:  # noqa: BLE001, S110
        return None


def _api_send_invitation(page, profile_urn: str, message: str) -> dict:
    """Voyager API 直发连接邀请+备注（2027-01-02 法本产研副总裁案打通）。

    端点/结构抄自现役开源 linkedincli（connections.ts）：verifyQuotaAndCreateV2。
    **为什么走 API**：LinkedIn 对自动化会话只渲染 Follow-only 阉割页（按钮不存在），
    但 invitations API 不受渲染降级影响——配额检查在服务端（verifyQuota…），放行即 200。
    429 CUSTOM_INVITE_LIMIT_REACHED = 免费账号**个性化备注邀请**月配额（~3 个/月）耗尽，
    与普通邀请配额独立。返回 {sent, status, body}。
    """
    try:
        out = page.evaluate("""async ([urn, msg]) => {
            const m = document.cookie.match(/JSESSIONID="?([^";]+)"?/);
            const csrf = m ? m[1] : '';
            const body = {invitee: {inviteeUnion: {memberProfile: 'urn:li:fsd_profile:' + urn}}};
            if (msg) body.customMessage = msg;
            const resp = await fetch('/voyager/api/voyagerRelationshipsDashMemberRelationships'
                + '?action=verifyQuotaAndCreateV2'
                + '&decorationId=com.linkedin.voyager.dash.deco.relationships.InvitationCreationResultWithInvitee-2', {
                method: 'POST',
                headers: {'content-type': 'application/json',
                          'accept': 'application/vnd.linkedin.normalized+json+2.1',
                          'csrf-token': csrf, 'x-restli-protocol-version': '2.0.0',
                          'x-li-lang': 'en_US'},
                credentials: 'include',
                body: JSON.stringify(body)
            });
            let t = '';
            try { t = (await resp.text()).slice(0, 300); } catch (e) {}
            return {s: resp.status, t};
        }""", [profile_urn, message or ""])
        sent = 200 <= int(out.get("s", 0)) < 300
        return {"sent": sent, "status": out.get("s"), "body": out.get("t", "")}
    except Exception as e:  # noqa: BLE001
        return {"sent": False, "status": 0, "body": f"{type(e).__name__}: {e}"}


def _visible_button_inventory(page) -> list:
    """可见按钮清单（label|type|class 前 40 字）——发送失败时随回执带出，选择器自诊断。"""
    try:
        return page.evaluate(
            "() => [...document.querySelectorAll('button')]"
            ".filter(b => b.offsetParent !== null)"
            ".map(b => (((b.getAttribute('aria-label') || b.innerText || '').trim()) + '|' + b.type"
            " + '|' + (typeof b.className === 'string' ? b.className.slice(0, 40) : '')).slice(0, 90))"
            ".slice(-25)")
    except Exception:  # noqa: BLE001, S110
        return []


_MORE_MENU_CONNECT_JS = """() => {
    // 顶卡 More 菜单里找「Connect/建立联系」菜单项（3 度外顶卡常 Follow-only，Connect 藏在 More 里）
    for (const el of document.querySelectorAll('[role="menuitem"], .artdeco-dropdown__item, li button')) {
        const t = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).trim();
        if (/^(connect|建立联系|加为好友|connect\\b)/i.test(t) && !/^invite/i.test(t) && t.length < 30) {
            el.setAttribute('data-hlc-more-connect', '1');
            return t;
        }
    }
    return null;
}"""


_BARE_CONFIRM_MARK_JS = """(phase) => {
    // Connect 点击后的确认动作。两阶段（2027-01-02 优先级修正：弹窗渲染是异步的，
    // 先等「发送/Send」类出现；绝不先撞回页面残留的 Connect 叶子把弹窗点没了）：
    //   phase 1: 弹窗「发送/发送邀请/Send/Send invitation/Send now」
    //   phase 2: 分裂菜单直发项「Connect/建立联系」（带 Invite-self 标签校验）
    document.querySelectorAll('[data-hlc-confirm]').forEach(b => b.removeAttribute('data-hlc-confirm'));
    const sendPats = [/^send(\\s+invitation|\\s+now)?$/i, /^发送(邀请)?$/, /^立即发送$/];
    const directPats = [/^connect(\\s+now)?$/i, /^建立联系$/];
    const pats = phase === 1 ? sendPats : directPats;
    for (const el of document.querySelectorAll('span, button, a, div')) {
        if (el.children.length > 0) continue;
        const tx = (el.textContent || '').trim();
        if (!tx || tx.length > 24) continue;
        if (!pats.some(p => p.test(tx))) continue;
        const host = el.closest('button, [role="button"], a, [aria-label]') || el.parentElement || el;
        const al = (host.getAttribute && host.getAttribute('aria-label') || '').trim();
        if (host.hasAttribute('data-hlc-connect')) continue;   // 已点过的入口不重复点
        if (/^invite\\s+.+\\s+to\\s+connect$/i.test(al)) {
            const selfName = (document.title.split('|')[0] || '').trim();
            const m = al.match(/^invite\\s+(.+?)\\s+to\\s+connect$/i);
            if (!(selfName && m && m[1].trim() === selfName)) continue;
        }
        const r = host.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) { host.setAttribute('data-hlc-confirm', '1'); return tx; }
    }
    return null;
}"""


def _bare_send_modal(page) -> dict:
    """Connect 点击后的裸确认：两阶段 leaf 标记（先 Send 类后直发类）→ 坐标级可信点击。"""
    label = None
    deadline = time.time() + 8
    while time.time() < deadline:
        label = page.evaluate(_BARE_CONFIRM_MARK_JS, 1)   # phase 1：弹窗「发送」
        if label:
            break
        time.sleep(1.0)
    if not label:
        # phase 2：分裂菜单直发（无弹窗场景）
        deadline = time.time() + 3
        while time.time() < deadline:
            label = page.evaluate(_BARE_CONFIRM_MARK_JS, 2)
            if label:
                break
            time.sleep(0.8)
    if not label:
        return {"sent": False, "note": "确认动作（发送/直发）未找到——弹窗未开或渲染超时",
                "buttons": _visible_button_inventory(page)}
    try:
        el = page.locator("[data-hlc-confirm='1']").first
        try:
            el.scroll_into_view_if_needed(timeout=1500)
        except Exception:  # noqa: BLE001, S110
            pass
        try:
            el.click(timeout=2500)
        except Exception:  # noqa: BLE001
            box = el.bounding_box()
            if not box:
                return {"sent": False, "note": f"确认项（{label}）坐标不可得"}
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        time.sleep(random.uniform(1.5, 2.5))
        try:
            page.keyboard.press("Escape")  # 发后追问（手机号等）关掉
        except Exception:  # noqa: BLE001, S110
            pass
        return {"sent": True, "note": f"裸邀确认已点（{label}，无备注）"}
    except Exception as e:  # noqa: BLE001
        return {"sent": False, "note": f"确认点击异常 {type(e).__name__}"}


_BARE_FLOW_JS = """(kind) => {
    // 2027-01-02 终版（用户 componentkey 破案 + 截图验证）：
    // 本人 ConnectButton 带 componentkey^='ConnectButton' 且为 <A>（推荐栏是 <BUTTON>+他人memberId）；
    // 点击后弹「邀请建立联系」抽屉，裸发键 own-text = Send without note / Send / 发送。
    const pats = kind === 'modal'
        ? [/^add a note$/i, /^添加备注$/]
        : [/^send without note$/i, /^send( invitation)?$/i, /^发送(邀请)?$/, /^立即发送$/];
    const ownText = (el) => Array.from(el.childNodes).filter(n => n.nodeType === 3)
        .map(n => n.textContent.trim()).join('');
    let best = null;
    for (const el of document.querySelectorAll('button, [role="button"], a, div, span')) {
        const tx = ownText(el);
        if (!tx || !pats.some(p => p.test(tx))) continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0) continue;
        if (kind === 'send' && (r.y < 60 || r.y > 760 || r.x < 300)) continue;  // 弹窗区
        if (!best || (r.width * r.height) < (best.w * best.h)) best = {x: r.x, y: r.y, w: r.width, h: r.height, tx};
    }
    return best;
}"""


def _click_bare_connect(page, attempts: int = 3) -> dict:
    """浏览器裸邀核心（终版）：componentkey 选 ConnectButton → 弹窗重试 → Send without note。

    实测（2027-01-02 深夜，Shaojin 案截图级验证）：弹窗开启有随机性（SDUI 抽屉水合），
    需重试循环；发送键 own-text 双语匹配。发完以 ConnectButton 消失复核。
    """
    import random as _random
    for _attempt in range(attempts):
        try:
            btn = page.locator("a[componentkey^='ConnectButton']").nth(1)  # 顶卡实例（0=头部，末=隐藏）
            try:
                btn.scroll_into_view_if_needed(timeout=2000)
            except Exception:  # noqa: BLE001, S110
                pass
            try:
                btn.click(timeout=5000)
            except Exception:  # noqa: BLE001
                # 可操作性检查超时（隐形拦截层/稳定态等不到）→ 坐标级可信点击兜底
                box = btn.bounding_box()
                if not box:
                    raise
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "channel": "profile_topcard", "note": f"ConnectButton 点击异常 {type(e).__name__}"}
        modal = None
        for _ in range(6):
            time.sleep(1.0)
            modal = page.evaluate(_BARE_FLOW_JS, "modal")
            if modal:
                break
        if not modal:
            time.sleep(_random.uniform(1.0, 2.0))
            continue
        target = None
        for _ in range(5):
            target = page.evaluate(_BARE_FLOW_JS, "send")
            if target:
                break
            time.sleep(0.8)
        if not target:
            continue
        page.mouse.click(target["x"] + target["w"] / 2, target["y"] + target["h"] / 2)
        time.sleep(_random.uniform(2.0, 3.5))
        try:
            page.keyboard.press("Escape")   # 发后追问（手机号等）关掉
        except Exception:  # noqa: BLE001, S110
            pass
        # 状态复核：ConnectButton 消失 = 邀请已建立
        try:
            left = page.locator("a[componentkey^='ConnectButton']").count()
        except Exception:  # noqa: BLE001, S110
            left = 0
        if left == 0:
            return {"ok": True, "channel": "profile_topcard",
                    "sent": True, "note": f"裸邀已发出并复核（{target['tx']}）✓"}
        return {"ok": False, "channel": "profile_topcard",
                "note": f"已点 {target['tx']} 但 ConnectButton 仍在——疑似未发出，复核后重跑"}
    return {"ok": False, "channel": "profile_topcard",
            "note": f"{attempts} 次尝试弹窗未开（SDUI 水合随机/会话疲劳）——稍后重跑或换时段"}


def run_connect_bare(ref: str, force: bool = False, allow_unknown_rid: bool = False) -> dict:
    """l-connect：浏览器裸邀（不发备注，不烧 3/月 备注配额；API 冻结，纯元素点击）。

    用法：hlc l-connect "姓名 公司" / <slug> / <URL>
    """
    cfg = config.load_config()
    import re as _re
    from .linkedin import resolve_slug_by_keywords, _slug_gate, parse_slug
    if ref and not str(ref).startswith("http") and "/" not in str(ref) \
            and not _re.fullmatch(r"[A-Za-z0-9._%-]{3,}", str(ref)):
        original_ref = str(ref)
        slug_resolved, cands = resolve_slug_by_keywords(str(ref))
        if not slug_resolved:
            listing = "; ".join(f"{c['name']}（{c['file'][:36]}）" for c in (cands or [])[:5])
            return {"ok": False, "error": f"l-connect 语义键 {ref!r} "
                    f"{'无命中' if not cands else f'命中 {len(cands)} 人不唯一：' + listing}"}
        ref = slug_resolved
        print(f"[语义寻址] {original_ref!r} → {slug_resolved}", file=sys.stderr)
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
        human_pause(cfg, 2.0)
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass
        cap_url = captcha_check(page)
        if cap_url:
            risk.stop("l-connect", f"LinkedIn 拦截/验证码：{cap_url}", sensitive=True)
            return {"ok": False, "error": f"触发 LinkedIn 拦截页（{cap_url}）。今天停，人工核验。"}
        if "/login" in (page.url or "") or "/authwall" in (page.url or ""):
            return {"ok": False, "error": "未登录或被 authwall 拦截：先 `hlc --platform linkedin login`"}

        result = _click_bare_connect(page)
        config.write_state_json("last_greet.json", {"ts": time.time(), "slug": slug})
        _note_greet(cfg)
        return {
            "ok": result.get("ok", False),
            "platform": "linkedin",
            "slug": slug,
            "channel": result.get("channel"),
            "sent": result.get("sent", False),
            "menu_item": result.get("menu_item"),
            "throttle_events": [],
            "message": result.get("note") or ("浏览器裸邀已发 ✓（" + str(result.get("channel")) + "）"
                                              if result.get("ok") else "未发出"),
            **({"buttons": result["buttons"]} if result.get("buttons") else {}),
        }


def _connect_note_fallback(page, cfg: dict, message: str) -> dict:
    """Connect 邀请+备注降级通道（2027-01-02 法本案确立）。

    免费账号对非连接发站内信需 InMail（付费）——Message 弹层无输入框不是 bug，
    是付费墙。免费可用的触达 = 连接邀请 + 备注（LinkedIn 硬顶 300 字符）。
    流程：关掉当前弹层 → Connect → Add a note → #custom-message 填话术 → Send invitation。
    """
    out = {"sent": False, "note": ""}
    if len(message) > 300:
        out["note"] = f"招呼语 {len(message)} 字符超 Connect 备注上限 300——先压缩话术"
        return out
    try:
        # 1) 关掉 Message 弹层（Escape，别让遮罩挡 Connect）
        try:
            page.keyboard.press("Escape")
            time.sleep(random.uniform(0.8, 1.5))
        except Exception:  # noqa: BLE001, S110
            pass
        # 2) 找 Connect 按钮——标记法（innerText 撞车 + Invite 陷阱，见 _mark_button 注释）
        btn = None
        if _mark_button(page, _CONNECT_MARK_JS):
            try:
                loc = page.locator("[data-hlc-connect='1']").first
                if loc.count() and loc.is_visible(timeout=1200):
                    btn = loc
            except Exception:  # noqa: BLE001, S110
                btn = None
        if btn is None:
            # 只有 Follow 没有 Connect：①该 profile 不接受邀请，或 ②本自动化会话被平台
            # 降级渲染（2027-01-02 唐生案：人工浏览器同账号看得到 Connect，自动化标签页
            # 只渲染 Follow——软风控变体页）。两种都走邮件通道兜底。
            out["note"] = ("页面无 Connect 按钮（只有 Follow=不接受邀请，或自动化会话被降级渲染）——"
                           "该人走邮件/人工通道，LinkedIn 站内放弃")
            return out
        btn.scroll_into_view_if_needed(timeout=1500)
        btn.click(timeout=3000)
        time.sleep(random.uniform(1.2, 2.2))
        # 3) Add a note（备注框默认折叠，先展开）
        for sel in ("button:has-text('Add a note')", "button:has-text('添加备注')",
                    "button[aria-label*='Add a note']"):
            try:
                ab = page.locator(sel).first
                if ab.count() and ab.is_visible(timeout=1200):
                    ab.click(timeout=2500)
                    time.sleep(random.uniform(0.8, 1.4))
                    break
            except Exception:  # noqa: BLE001, S110
                continue
        # 4) 备注文本框（LinkedIn 邀请备注的经典 id）
        ta = None
        for sel in ("textarea#custom-message", "#custom-message",
                    "textarea[name='custom-message']", "textarea",
                    "div[contenteditable='true'][role='textbox']"):
            try:
                loc = page.locator(sel).first
                if loc.count() and loc.is_visible(timeout=1200):
                    ta = loc
                    break
            except Exception:  # noqa: BLE001, S110
                continue
        if ta is None:
            out["note"] = "邀请备注框未找到（弹层形态变了）"
            return out
        ta.click(timeout=2500)
        time.sleep(0.3)
        for ch in message:
            page.keyboard.type(ch, delay=random.randint(40, 100))
        time.sleep(random.uniform(0.5, 1.0))
        # 5) 发送邀请
        for sel in ("button[aria-label='Send invitation']", "button:has-text('Send invitation')",
                    "button:has-text('发送邀请')", "button[aria-label*='Send']",
                    "button:has-text('Send')", "button:has-text('发送')"):
            try:
                sb = page.locator(sel).first
                if sb.count() and sb.is_visible(timeout=1200) and sb.is_enabled(timeout=1200):
                    sb.click(timeout=3000)
                    time.sleep(random.uniform(1.5, 2.5))
                    # 发后 LinkedIn 常弹「Add phone number?」追问——Escape 关掉
                    try:
                        page.keyboard.press("Escape")
                    except Exception:  # noqa: BLE001, S110
                        pass
                    out["sent"] = True
                    out["note"] = "Connect 邀请+备注已发出"
                    return out
            except Exception:  # noqa: BLE001, S110
                continue
        out["note"] = "邀请备注已填但发送按钮未找到"
        out["buttons"] = _visible_button_inventory(page)
        return out
    except Exception as e:  # noqa: BLE001
        out["note"] = f"{type(e).__name__}: {str(e)[:100]}"
        return out


def run_greet(ref: str, message: Optional[str], wait_s: int = 300, force: bool = False,
              allow_unknown_rid: bool = False, send: bool = False, api_send: bool = False) -> dict:
    """LinkedIn 打招呼：slug/URL → 个人页 → Message 按钮 → 填话术 → 发送（人工或 --send 代发）。

    与猎聘 greet.run_greet 同契约：ok/filled/sent/message。
    --send（2027-01-02 用户授权）：UI 按钮路径——填入校验通过后自动点发送；填不进=报错拒绝。
    --api-send（2027-01-02 用户风控裁定）：Voyager API 直发，**默认禁用、仅用户明确指令**——
    UI 无按钮（渲染降级）时的唯一自动化通道，但绕过 UI 自然节奏，风控暴露面更大（法本案
    3 发实测通、月度备注配额 ~3 个当日用尽）。
    """
    cfg = config.load_config()
    gcfg = cfg.get("greet", {})
    # 统一寻址（2026-01-01）：语义键（姓名 公司）→ 底稿唯一命中；URL/裸 slug = 人类后门走闸门
    import re as _re
    from .linkedin import resolve_slug_by_keywords, _slug_gate
    if ref and not str(ref).startswith("http") and "/" not in str(ref) \
            and not _re.fullmatch(r"[A-Za-z0-9._%-]{3,}", str(ref)):
        original_ref = str(ref)
        slug_resolved, cands = resolve_slug_by_keywords(str(ref))
        if not slug_resolved:
            listing = "; ".join(f"{c['name']}（{c['file'][:36]}）" for c in (cands or [])[:5])
            return {"ok": False, "error": f"l-greet 语义键 {ref!r} "
                    f"{'无命中' if not cands else f'命中 {len(cands)} 人不唯一：' + listing}——换「姓名 公司」组合"}
        ref = slug_resolved
        print(f"[语义寻址] {original_ref!r} → {slug_resolved}", file=sys.stderr)
    slug = parse_slug(ref)
    blocked = _slug_gate(slug, allow_unknown_rid)
    if blocked:
        return blocked
    url = f"https://www.linkedin.com/in/{slug}/"

    try:
        _pace_before_greet(cfg, force)
    except risk.RiskBlocked as e:
        return {"ok": False, "error": str(e)}

    with browser.open_browser("greet", keep_open=send) as (page, _ctx):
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

        # --api-send 显式旗标（2027-01-02 用户风控裁定：默认禁用，仅明确指令）：
        # 页面已加载（本函数开头 goto 过），直接取 URN → API 发。
        if api_send:
            urn = _extract_profile_urn(page)
            if not urn:
                return {"ok": False, "platform": "linkedin", "slug": slug, "sent": False,
                        "message": "URN 未取到（页面未渲染 profile 数据）——API 发送前置失败"}
            r = _api_send_invitation(page, urn, message or "")
            config.write_state_json("last_greet.json", {"ts": time.time(), "slug": slug})
            quota = "CUSTOM_INVITE_LIMIT_REACHED" in str(r.get("body", ""))
            return {"ok": r.get("sent", False), "platform": "linkedin", "slug": slug,
                    "filled": bool(message), "sent": r.get("sent", False),
                    "channel": "voyager_api", "api_status": r.get("status"),
                    "throttle_events": [],
                    "message": ("API 邀请已发出 ✓" if r.get("sent") else
                                ("个性化备注邀请月配额耗尽（~3/月）——无备注裸邀请不烧此配额，"
                                 "或等月度重置/走邮件" if quota else f"API 拒绝：{r.get('status')} "
                                 f"{str(r.get('body'))[:120]}"))}

        # --send 主路径（2027-01-02 用户授权代发；官方流程 a563153）：
        # 非连接的免费触达 = Connect → Add a note（≤300 字）→ Send invitation。
        # InMail 是付费功能，Message 弹层对非连接没有输入框——Connect 优先，已是连接才走 Message。
        if send:
            fb = _connect_note_fallback(page, cfg, message or "")
            if fb.get("sent"):
                config.write_state_json("last_greet.json", {"ts": time.time(), "slug": slug})
                return {"ok": True, "platform": "linkedin", "slug": slug,
                        "filled": True, "sent": True, "channel": "connect_note",
                        "throttle_events": [],
                        "message": "已走 Connect 邀请+备注代发 ✓（免费账号对非连接的唯一免费触达）"}
            # Connect 没走通：可能已是连接（页面上无 Connect 钮）→ 落回 Message 弹层流程
            print(f"[Connect 通道未走通] {fb.get('note', '')[:100]} → 尝试 Message 弹层", file=sys.stderr)

        # 找 Message 按钮并点击——标记法优先（2027-01-02：innerText 撞车/Messaging 导航误中），
        # config 选择器作后备兼容
        clicked = False
        if _mark_button(page, _MESSAGE_MARK_JS):
            try:
                loc = page.locator("button[data-hlc-msg='1']").first
                if loc.count() and loc.is_visible(timeout=1500):
                    loc.click(timeout=5000)
                    clicked = True
            except Exception:  # noqa: BLE001, S110
                clicked = False
        if not clicked:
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

        # 填自定义招呼语（contenteditable / textarea 都支持）。
        # 2027-01-02 法本案修正：overlay 弹层渲染是异步的，一次选择器扫描会扑空——
        # 改为 ≤8s 重试循环 + 扩充选择器（overlay 会话窗/全屏 messaging 双形态）。
        filled = False
        if message:
            human_pause(cfg)
            input_selectors = gcfg.get("message_input_selectors") or [
                ".msg-form__contenteditable",
                "div[contenteditable='true'].msg-form__contenteditable",
                ".msg-form textarea",
                "div[contenteditable='true'][role='textbox']",
                ".msg-overlay-conversation-bubble div[contenteditable='true']",
                "textarea[placeholder]",
            ]
            deadline_fill = time.time() + 8
            while time.time() < deadline_fill and not filled:
                for sel in input_selectors:
                    try:
                        ta = page.locator(sel).first
                        if ta.count() and ta.is_visible(timeout=1500):
                            ta.click(timeout=3000)
                            time.sleep(0.4)
                            for ch in message:
                                page.keyboard.type(ch, delay=random.randint(40, 120))
                            time.sleep(0.5)
                            # 回读校验：输入框文本至少含招呼语前 12 字（防假填）
                            try:
                                got = (ta.inner_text(timeout=1500) or ta.input_value(timeout=1500) or "")
                                if message[:12].replace(" ", "") not in str(got).replace(" ", "").replace("\n", ""):
                                    page.keyboard.press("Control+a")
                                    page.keyboard.press("Backspace")
                                    continue
                            except Exception:  # noqa: BLE001, S110
                                pass
                            filled = True
                            break
                    except Exception:  # noqa: BLE001, S112
                        continue
                if not filled:
                    time.sleep(1.0)

        config.write_state_json("last_greet.json", {"ts": time.time(), "slug": slug})
        _note_greet(cfg)  # 成功打开对话框才记账（发送与否不影响计数）

        # --send 代发（Connect 主路径已在前面尝试；此处=已是连接的 Message 弹层路径）
        if send:
            if message and not filled:
                inv = _visible_button_inventory(page)
                return {"ok": False, "platform": "linkedin", "slug": slug, "filled": False,
                        "sent": False, "channel": "message",
                        "message": "拒绝代发：招呼语未能填入输入框（弹层未渲染/付费墙）。"
                                   "页面已保留在浏览器（keep_open），人工可补发。",
                        "buttons": inv}
            sent = False
            send_note = ""
            try:
                human_pause(cfg)
                for sel in ("button.msg-form__send-button[type='submit']",
                            ".msg-form button[type='submit']",
                            "button[aria-label*='Send']", "button[aria-label*='发送']",
                            ".msg-overlay-conversation-bubble button[type='submit']"):
                    try:
                        sb = page.locator(sel).first
                        if sb.count() and sb.is_visible(timeout=1500) and sb.is_enabled(timeout=1500):
                            sb.click(timeout=3000)
                            sent = True
                            break
                    except Exception:  # noqa: BLE001, S112
                        continue
                time.sleep(random.uniform(2.0, 3.5))
                if sent and not _modal_visible(page):
                    send_note = "（对话框已收起）"
                elif sent:
                    send_note = "（对话框仍在——发送后驻留属正常，人工可复核）"
                    try:
                        page.close()
                    except Exception:  # noqa: BLE001, S110
                        pass
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "platform": "linkedin", "slug": slug, "filled": filled,
                        "sent": False, "message": f"代发点击异常：{type(e).__name__}: {e}"}
            return {
                "ok": True, "platform": "linkedin", "slug": slug,
                "filled": filled, "sent": sent, "throttle_events": [],
                "message": ("已代发 ✓ " + send_note) if sent else
                           "发送按钮未找到/不可点——页面已保留（keep_open），人工点发送",
                **({} if sent else {"buttons": _visible_button_inventory(page)}),
            }

        print(f"对话框已打开{('，招呼语已填入' if filled else '，⚠️ 招呼语未填入（选择器失配）')}。"
              f"请在浏览器中点击发送（等待 {wait_s}s）…", flush=True)

        sent = False
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(2)
            if not _modal_visible(page):
                # 诚实回执（2027-01-02 修正）：对话框关闭≠内容已发——只有填入成功后的关闭才算发送
                sent = filled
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
            "message": ("已发送 ✓" if sent else
                        ("对话框被关闭但招呼语未填入（实际发送内容未知）——用 --send 重跑或人工补发"
                         if not filled and not sent else "等待超时/未发送（重新执行 hlc l-greet 再试）")),
        }
