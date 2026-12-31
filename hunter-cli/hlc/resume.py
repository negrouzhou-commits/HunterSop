from typing import Optional

"""简历详情页 → 纯文本（交给上层 candidate-profile / Claude 结构化，CLI 不做判断）。

2026-12-20 起：常驻模式下页面**保持打开**（keep_open）+ 取文本前随机驻留/滚动拟真
（真人看简历：驻留 8-25s、滚 1-3 次——短而均匀的驻留+零滚动是典型机器人特征）。

2026-12-26 起：
1. 加节奏控制（resume_pace.json）——猎聘风控看的是账号维度的
   候选人详情页访问频率，resume 是最高频动作，必须和 search 共用一套"量"的概念。
2. 新增 `--api` 模式：直接调 `api-h.liepin.com/api/com.liepin.rresume.userh.pc.resume-view`
   拿 JSON（不开页面、零渲染、零滚动），风控面最小。失败自动回退页面模式。
"""

import json
import random
import re
import sys
import time
import urllib.parse
import uuid
from datetime import datetime

from . import activity, browser, config, risk
from .browser import captcha_check, human_pause

PACE_FILE = "resume_pace.json"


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


def _note_resume(cfg: dict) -> None:
    """成功抓完一份简历后记账（成功才计数，失败不烧配额）。
    2026-12-29：update_state_json 锁内读改写——并发 worker 不再丢计数（audit B-12）。"""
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
    activity.bump("resume")  # 账号维度总量 +1


def _prompt_resume_riskstop() -> None:
    """验证码/安全拦截触发后立刻向用户打印醒目提示。"""
    print("\n" + "=" * 62, file=sys.stderr)
    print("⛔ 已触发猎聘验证码/安全拦截：本地熔断已生效，全部自动化已停。", file=sys.stderr)
    print("⛔ 请人工在浏览器里处理验证码并确认账号正常。", file=sys.stderr)
    print("⛔ 处理完成后才可用 `hlc risk --clear` 解除（不会自动恢复）。", file=sys.stderr)
    print("=" * 62 + "\n", file=sys.stderr)


def _note_resume_captcha(cfg: dict) -> None:
    """验证码/风控后：进冷却，连续触发翻倍（和 search 的 backoff 同一套逻辑）。
    2026-12-29：update_state_json 锁内读改写（backoff_level 并发不丢）。"""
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
    print(f"风控退避（resume）：{wait / 60:.0f} 分钟后才允许再次细抓（第 {level} 次）",
          file=sys.stderr)


def _pace_before_resume(cfg: dict, force: bool) -> None:
    """细抓前节奏检查：账号总量 → 冷却 → 每日上限 → 最小间隔。

    和 search 的 _pace_before_search 同构，但状态独立（resume_pace.json），
    因为猎聘对"搜索"和"看简历"是两类行为，分开计数更接近真实用户画像。
    """
    pace = cfg.get("pace", {})
    today = datetime.now().strftime("%Y-%m-%d")
    st = _pace_state(today)
    now = time.time()

    # 0a) 当档预算闸门（2026-12-30 v2，D-20261230-01：爬坡档 20/30/40 进机器层，
    #     不再只靠语气——新纪律平均存活 <1 天的历史基率见台账 #7/#8/#9）
    budget_cap, cap_basis = activity.effective_cap()
    act_total = activity.total()
    if act_total >= budget_cap:
        hint = (f"今日账号总量已达 {act_total} 次（当档上限 {budget_cap}，{cap_basis}），hlc 停止。"
                f"溢出量走人工浏览+Hunter Capture 插件通道（用 `hlc activity --manual N` 记账）。")
        if not force:
            raise risk.RiskBlocked(hint)
        print(f"⚠️ --force 越过当档预算：{hint} 风险自负", file=sys.stderr)

    # 0) 账号总量闸门（和 search 共享 activity.total()）
    activity_cap = int(cfg.get("limits", {}).get("max_daily_activity", 150))
    act_total = activity.total()
    if act_total >= activity_cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日账号候选人相关操作已达 {act_total} 次（上限 {activity_cap}），已硬性停止。"
                "明日恢复，或加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过账号总量上限：今日已 {act_total}/{activity_cap} 次，继续风险自负", file=sys.stderr)

    # 1) 冷却（上次触发验证码后强制等待）
    cooldown_until = float(st.get("cooldown_until", 0) or 0)
    if cooldown_until > now:
        remain = cooldown_until - now
        if not force:
            raise risk.RiskBlocked(
                f"细抓风控退避冷却中：还需 {remain / 60:.0f} 分钟（上次触发验证码）。"
                "请等冷却结束；确认风险自负可加 --force。"
            )
        print(f"⚠️ --force 跳过细抓退避（还剩 {remain / 60:.0f} 分钟），风险自负", file=sys.stderr)

    # 2) 每日上限（细抓是最高频动作，单独计数）
    cap = int(cfg.get("limits", {}).get("max_resumes_per_day", 150))
    if int(st.get("today_count", 0)) >= cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日已细抓 {st['today_count']} 份简历（上限 {cap}），已硬性停止。"
                "猎聘风控看的是账号维度的详情页访问量；明日恢复，或确认要强行继续时加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过细抓上限：今日已 {st['today_count']}/{cap} 份，继续风险自负", file=sys.stderr)

    # 3) 最小间隔（两次 resume 之间至少隔 N 秒，像人翻简历）
    last_ts = float(st.get("last_ts", 0) or 0)
    min_iv = float(pace.get("resume_min_interval_s", 30))
    if last_ts and now - last_ts < min_iv:
        import random as _r
        wait = (min_iv - (now - last_ts)) * _r.uniform(0.9, 1.5) + _r.uniform(2, 8)
        print(f"细抓节流：距上次细抓太近，等待 {wait:.0f}s…", file=sys.stderr)
        time.sleep(wait)


def _extract_rid(url: str) -> Optional[str]:
    """从详情页 URL 提取 res_id_encode。"""
    m = re.search(r"res_id_encode=([A-Za-z0-9]+)", url)
    return m.group(1) if m else None


def _resume_via_api(ctx, rid: str) -> Optional[str]:
    """调 resume-view 接口拿 JSON（不开页面）。

    需要：cookie 里的 XSRF-TOKEN + x-fscp-* 头（trace-id 每次随机）。
    返回解析后的 dict，失败返回 None。
    """
    param = {
        "res_id_encode": rid, "index": "1", "position": "1",
        "cur_page": "0", "pageSize": "30", "resIdEncode": rid,
    }
    param_form = urllib.parse.quote(json.dumps(param, separators=(",", ":")))
    url = "https://api-h.liepin.com/api/com.liepin.rresume.userh.pc.resume-view"
    body = f"paramForm={param_form}"

    # 从 cookie 拿 XSRF-TOKEN
    cookies = ctx.cookies("https://h.liepin.com")
    xsrf = None
    for c in cookies:
        if c["name"].upper() == "XSRF-TOKEN":
            xsrf = c["value"]
            break
    if not xsrf:
        return None

    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Requested-With": "XMLHttpRequest",
        "X-Client-Type": "web",
        "X-XSRF-TOKEN": xsrf,
        "X-Fscp-Version": "1.1",
        "X-Fscp-Std-Info": '{"client_id": "40231"}',
        "X-Fscp-Trace-Id": str(uuid.uuid4()),
        "X-Fscp-Bi-Stat": '{"location":"https://h.liepin.com/resume/showresumedetail/"}',
        "Referer": "https://h.liepin.com/",
    }

    try:
        resp = ctx.request.post(url, headers=headers, data=body, timeout=30000)
        if resp.status != 200:
            return None
        data = resp.json()
        if data.get("flag") != 1:
            return None
        return data
    except Exception:
        return None


def _api_json_to_text(data: dict) -> str:
    """把 resume-view 的 JSON 响应转成类似 inner_text 的纯文本。

    结构：data.resumeDetailVo.{eduExperiences, workExperiences, ...}
    简化：把所有字符串值递归拼出来，按字段名分节。
    """
    detail = (data.get("data") or {}).get("resumeDetailVo") or {}
    lines: list[str] = []

    def walk(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{prefix}.{k}" if prefix else k)
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                walk(item, f"{prefix}[{i}]")
        elif isinstance(obj, str) and obj.strip():
            lines.append(f"{prefix}: {obj.strip()}")

    # 按固定顺序输出主要字段
    sections = [
        ("basicInfo", "基本信息"),
        ("eduExperiences", "教育经历"),
        ("workExperiences", "工作经历"),
        ("projectExperiences", "项目经历"),
        ("languageAbility", "语言能力"),
        ("certificateList", "证书"),
        ("selfEvaluation", "自我评价"),
    ]
    for key, label in sections:
        if key in detail:
            lines.append(f"\n=== {label} ===")
            walk(detail[key])

    # 其他字段兜底
    for k, v in detail.items():
        if k not in dict(sections) and isinstance(v, (str, list, dict)):
            lines.append(f"\n=== {k} ===")
            walk(v)

    return "\n".join(lines) if lines else json.dumps(data, ensure_ascii=False)[:60000]


def run_resume(url: str, force: bool = False, use_api: bool = False) -> dict:
    cfg = config.load_config()
    if not url or not url.startswith("http"):
        return {"ok": False, "error": f"无效的简历 URL：{url!r}（应来自 search 结果里的 detail_url）"}

    # 节奏检查（在打开浏览器之前，省资源）
    try:
        _pace_before_resume(cfg, force)
    except risk.RiskBlocked as e:
        return {"ok": False, "error": str(e)}

    rid = _extract_rid(url)

    # API 模式：不开页面，直接调接口（零渲染、零滚动、零"看简历"行为）
    if use_api and rid:
        from . import daemon
        info = daemon.status()
        if info.get("running"):
            from patchright.sync_api import sync_playwright
            pw = sync_playwright().start()
            try:
                conn = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['port']}", timeout=15000)
                ctx = conn.contexts[0] if conn.contexts else conn.new_context()
                data = _resume_via_api(ctx, rid)
                conn.close()
                if data:
                    text = _api_json_to_text(data)
                    if len(text) > 200:  # 有效简历文本
                        _note_resume(cfg)
                        return {
                            "ok": True,
                            "url": url,
                            "title": f"API:{rid}",
                            "dialogs": [],
                            "text": text[:60000],
                            "source": "api",
                        }
                    else:
                        print(f"API 返回文本过短（{len(text)}），回退页面模式", file=sys.stderr)
                else:
                    print("API 返回空/失败，回退页面模式", file=sys.stderr)
            except Exception as e:
                print(f"API 模式失败（{type(e).__name__}: {e}），回退页面模式", file=sys.stderr)
            finally:
                pw.stop()
        else:
            print("API 模式需要常驻浏览器（hlc daemon start），回退页面模式", file=sys.stderr)

    # 页面模式（默认/回退）
    with browser.open_browser("resume", keep_open=True) as (page, _ctx):
        alerts: list[str] = []

        def on_dialog(dialog):
            try:
                alerts.append(f"[{dialog.type}] {dialog.message}")
                dialog.dismiss()
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("dialog", on_dialog)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.0)  # 等动态内容
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：请先 `hlc login`"}
        cap_url = captcha_check(page)
        if cap_url or any(k in "".join(alerts) for k in ("账号异常", "异常", "风险", "违规")):
            risk.stop("resume", f"安全拦截/风控弹窗：{cap_url or ''}；弹窗：{alerts}")
            _note_resume_captcha(cfg)  # 进冷却，别让下一个 resume 立刻撞墙
            _prompt_resume_riskstop()
            return {"ok": False, "error": f"账号被平台标记（{cap_url or '弹窗'}；弹窗：{alerts}）。今天停，"
                                          "人工在浏览器处理后再 `hlc risk --clear`。"}
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass
        # 2026-12-24 修复：登录失效时跳 /account/login 发生在 goto 之后、wait 期间，
        # 上面的 page.url 早检查抓不到 → 会把登录页正文当 ok:true 简历返回（A24–A26 假 ok）。
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：跳转到登录页（登录态失效），请先 `hlc login`"}
        # 拟真阅读：随机驻留 + 滚动（8-25s 总驻留，1-3 次滚动，偶尔回滚）
        for _ in range(random.randint(1, 3)):
            page.mouse.wheel(0, random.randint(300, 900))
            time.sleep(random.uniform(2.5, 7.0))
        if random.random() < 0.5:
            page.mouse.wheel(0, -random.randint(200, 600))
            time.sleep(random.uniform(1.5, 3.5))
        text = page.inner_text("body")
        # 三校验：url 含 res_id（防登录页假 ok）、text 长度合理、非登录页
        is_login = "/account/login" in (page.url or "")
        rid = _extract_rid(url)
        if is_login or len(text) < 500 or (rid and rid not in (page.url or "")):
            return {"ok": False, "error": f"简历页校验失败：login={is_login}, text_len={len(text)}, rid_match={rid in (page.url or '')}",
                    "url": page.url, "title": page.title()}
        _note_resume(cfg)  # 成功才记账
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "dialogs": alerts,
            "text": text[:60000],
            "source": "page",
        }
