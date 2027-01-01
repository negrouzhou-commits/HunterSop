"""人才搜索：导航到搜索页 → 真人式输入关键词 → 双通道取数。

通道 A（优先）：截获页面发出的 JSON 接口响应（接口 URL/结构记录进 state/discovery.json，
              平台改版后先看这个文件）。
通道 B（兜底）：DOM 卡片提取（选择器配置驱动 + raw 文本原样带出，交给上层 LLM 结构化）。
"""

import json
from typing import List, Optional

import random
import re
import sys
import time
from datetime import datetime

from . import activity, browser, config, risk
from .browser import captcha_check, human_pause, type_like_human

PACE_STATE_FILE = "search_pace.json"


def _pace_state(today: str) -> dict:
    """跨命令的搜索节奏状态（持久化）。跨日清 streak，但退避等级/冷却不丢。"""
    st = config.read_state_json(PACE_STATE_FILE, {}) or {}
    if st.get("date") != today:
        st["date"] = today
        st["search_streak"] = 0
    st.setdefault("search_streak", 0)
    st.setdefault("backoff_level", 0)
    st.setdefault("cooldown_until", 0)
    return st


def _note_search_success() -> None:
    """2026-12-29：update_state_json 锁内读改写（audit B-12）。"""
    today = datetime.now().strftime("%Y-%m-%d")

    def _up(st: dict) -> dict:
        if st.get("date") != today:
            st["date"] = today
            st["search_streak"] = 0
        st.setdefault("search_streak", 0)
        st.setdefault("backoff_level", 0)
        st.setdefault("cooldown_until", 0)
        st["search_streak"] = int(st.get("search_streak", 0)) + 1
        st["backoff_level"] = max(0, int(st.get("backoff_level", 0)) - 1)
        st["cooldown_until"] = 0
        return st

    config.update_state_json(PACE_STATE_FILE, _up, default={})


def _note_captcha_backoff(cfg: dict) -> None:
    """验证码/账号异常后：下次搜索前强制退避，连续触发则退避区间翻倍（封顶 4 倍）。
    2026-12-29：update_state_json 锁内读改写（audit B-12）。"""
    today = datetime.now().strftime("%Y-%m-%d")
    pace = cfg.get("pace", {})
    lo = float(pace.get("captcha_backoff_min_s", 1800))
    hi = float(pace.get("captcha_backoff_max_s", 3600))

    def _up(st: dict) -> dict:
        if st.get("date") != today:
            st["date"] = today
            st["search_streak"] = 0
        st.setdefault("search_streak", 0)
        st.setdefault("backoff_level", 0)
        st.setdefault("cooldown_until", 0)
        level = int(st.get("backoff_level", 0)) + 1
        scale = 2 ** min(level - 1, 2)
        wait = random.uniform(lo * scale, hi * scale)
        st["backoff_level"] = level
        st["cooldown_until"] = time.time() + wait
        return st

    st = config.update_state_json(PACE_STATE_FILE, _up, default={})
    level = int(st.get("backoff_level", 0))
    wait = max(0.0, float(st.get("cooldown_until", 0)) - time.time())
    print(f"风控退避：{wait / 60:.0f} 分钟后才允许再次搜索（第 {level} 次，--force 可跳过）",
          file=sys.stderr)


def _stop_search_risk(message: str, cfg: dict) -> None:
    risk.stop("search", message)
    _note_captcha_backoff(cfg)
    _prompt_user_riskstop()


def _prompt_user_riskstop() -> None:
    """熔断后立刻向用户亮明提示（不只是静默写状态文件）。"""
    print("\n" + "=" * 62, file=sys.stderr)
    print("⛔ 已触发猎聘验证码/安全拦截：本地熔断已生效，全部自动化已停。", file=sys.stderr)
    print("⛔ 请人工在浏览器里处理验证码并确认账号正常。", file=sys.stderr)
    print("⛔ 处理完成后才可用 `hlc risk --clear` 解除（不会自动恢复）。", file=sys.stderr)
    print("=" * 62 + "\n", file=sys.stderr)


_NAME_KEYS = {"name", "userName", "username", "realName", "cname"}
_HINT_KEYS = {"title", "jobTitle", "position", "company", "curCompany", "eduLevel", "degree", "workYear", "salary", "city"}


def _walk_candidates(obj, out: list, depth: int = 0):
    """递归找「像候选人列表」的数组：元素是 dict 且含姓名键 + 至少 2 个档案键。"""
    if depth > 6:
        return
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if len(dicts) >= max(2, len(obj) // 2) and dicts:
            hits = 0
            for d in dicts[:5]:
                keys = set(d.keys())
                if keys & _NAME_KEYS and len(keys & _HINT_KEYS) >= 2:
                    hits += 1
            if hits >= max(1, len(dicts[:5]) // 2):
                out.extend(dicts)
                return
        for x in obj:
            _walk_candidates(x, out, depth + 1)
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_candidates(v, out, depth + 1)


def _compact(item: dict) -> dict:
    """接口字段太杂，只保留有值的短字段 + 常见档案键。"""
    keep = {}
    for k, v in item.items():
        if isinstance(v, (str, int, float, bool)) and v not in ("", None):
            s = str(v)
            if len(s) <= 120:
                keep[k] = v
    return keep


def _split_multi(value) -> list[str]:
    """多值筛选：'成都,重庆,绵阳' / '成都，重庆' / '成都、重庆' → ['成都','重庆','绵阳']。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        vals = []
        for v in value:
            vals.extend(_split_multi(v))
        return vals
    return [p.strip() for p in re.split(r"[,，、]", str(value)) if p.strip()]


# ── 输入框型筛选器（2026-12-30 实现）──────────────────────────────────────
# 坑 1：猎聘两字标签用 U+2003 EM SPACE + U+00A0 撑开对齐（DOM 文本是「年　　龄：」），
#       has_text="年龄" 永远匹配不上 → 标签定位必须容忍字符间空白（_label_regex）。
# 坑 2：年龄/期望年薪/目前年薪不是可点击 tag，是行内 shadow-box 的双数字输入框
#       （稳定 id：ageLow/ageHigh 等，无 disabled，直接填）+「确 定」按钮。
# 毕业院校/专业名称是 AntD auto-complete（需选联想项），暂不支持，走粗筛人工核。
INPUT_FILTER_BOXES = {
    "年龄": ("#ageLow", "#ageHigh"),
    "期望年薪": ("#wantSalaryLow", "#wantSalaryHigh"),
    "目前年薪": ("#nowSalaryLow", "#nowSalaryHigh"),
}


PROVINCES = ("北京", "上海", "天津", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
             "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
             "广东", "广西", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海",
             "西藏", "宁夏", "新疆", "内蒙古", "港澳台")


def city_is_province(name: str) -> bool:
    """城市值是否走省份路径（'四川'/'全四川' 都认）。"""
    n = str(name or "").strip()
    if n.startswith("全"):
        n = n[1:]
    return n in PROVINCES


def _city_via_modal(page, cfg, city: str) -> bool:
    """城市弹窗路径（2027-01-01）：点「其他」→ 省份页签 →「全<省>」，或搜索框直选城市。

    实证 DOM：行内 span.btn-choose=其他 → .antd-fd-city-modal（左省页签 + 右
    「全四川」+城市列表 + 头部搜索框 + footer 确定）。
    """
    modal = page.locator(".antd-fd-city-modal")
    try:
        if not modal.first.is_visible(timeout=800):
            page.locator(".sfilter-city .btn-choose").first.click(timeout=3000)
            page.wait_for_timeout(900)
    except Exception:  # noqa: BLE001
        page.locator(".sfilter-city .btn-choose").first.click(timeout=3000)
        page.wait_for_timeout(900)
    m = page.locator(".antd-fd-city-modal").first
    if city_is_province(city):
        prov = city.strip().lstrip("全")
        m.get_by_text(prov, exact=True).first.click(timeout=3000)
        page.wait_for_timeout(700)
        m.get_by_text(f"全{prov}", exact=True).first.click(timeout=3000)
    else:
        inp = m.locator(".ant-input-affix-wrapper input").first
        inp.click(timeout=2000)
        inp.fill("")
        inp.type(city, delay=90)
        page.wait_for_timeout(900)
        m.get_by_text(city, exact=True).first.click(timeout=3000)
    human_pause(cfg, 0.5)
    m.locator("button", has_text=re.compile("确[认定]")).first.click(timeout=2500)
    page.wait_for_timeout(900)
    return True


def _apply_city_filter(page, cfg, value) -> list:
    """目前城市专用应用：①行内快捷 tag ②filter-box 回退 ③城市弹窗（省份/搜索）。

    返回点击成功的值列表（空=全部失败，调用方大声报错——不再静默跳过，
    2027-01-01 地级市/西安静默失联产出 5 份误导回执的教训）。
    """
    clicked = []
    for v in _split_multi(value):
        row_title = page.locator(".search-item-title").filter(has_text=_label_regex("目前城市")).first
        try:
            row = row_title.locator(
                "xpath=ancestor::*[self::div or self::li][contains(@class, 'item') "
                "or contains(@class, 'filter')][1]")
        except Exception:  # noqa: BLE001
            row = None
        done = False
        # ① 快捷 tag（成都/北京等常显 8 城）
        if row is not None:
            for cand in (row.get_by_text(v, exact=True),
                         page.locator(".filter-box").get_by_text(v, exact=True)):
                try:
                    if cand.first.is_visible(timeout=1200):
                        cand.first.click(timeout=2500)
                        human_pause(cfg, 0.6)
                        done = True
                        break
                except Exception:  # noqa: BLE001, S112
                    continue
        # ③ 城市弹窗
        if not done:
            try:
                _city_via_modal(page, cfg, v)
                done = True
            except Exception as e:  # noqa: BLE001
                print(f"城市 {v} 弹窗选择失败：{type(e).__name__}: {e}", file=sys.stderr)
        if done:
            clicked.append(v)
    return clicked


def _label_regex(label: str):
    """标签匹配模式：字符间容忍空白/EM SPACE/NBSP（猎聘两字标签撑开对齐）。"""
    parts = [re.escape(ch) for ch in str(label)]
    return re.compile(r"[\s\u2003\u00a0]*".join(parts))


def _parse_input_value(value):
    """输入框型值解析：'23-33'→('range',23,33)；'35'→('min',35)；其余→('text',原文)。"""
    s = str(value).strip()
    m = re.fullmatch(r"(\d+)\s*[-~－—至]\s*(\d+)", s)
    if m:
        return ("range", int(m.group(1)), int(m.group(2)))
    if s.isdigit():
        return ("min", int(s))
    return ("text", s)


def _fill_plan(parsed) -> list:
    """填充计划 [(框序号, 值), ...]：0=低值框，1=高值框。"""
    kind = parsed[0]
    if kind == "range":
        return [(0, str(parsed[1])), (1, str(parsed[2]))]
    if kind == "min":
        return [(0, str(parsed[1]))]
    return [(0, parsed[1])]


def _apply_input_filter(row, label: str, value) -> bool:
    """输入框型筛选（年龄/期望年薪/目前年薪）：填低/高值框 → 点行内「确 定」。

    row 是该筛选行的 locator（含 shadow-box 与提交按钮）。成功返回 True。
    """
    boxes = INPUT_FILTER_BOXES.get(str(label))
    if not boxes:
        return False
    parsed = _parse_input_value(value)
    if parsed[0] == "text":
        print(f"筛选器 {label} 需要数字区间（如 23-33），收到 {value!r}，跳过", file=sys.stderr)
        return False
    for idx, val in _fill_plan(parsed):
        box = row.locator(boxes[idx])
        box.click(timeout=3000)
        box.fill(str(val))
        time.sleep(0.3)
    submit = row.locator(".shadow-box-submit-btn").first
    submit.click(timeout=3000)
    return True


def apply_filters(page, cfg: dict, filters: dict) -> list:
    """点击筛选器（搜索结果页 .filter-box 内的行式选项）。返回成功应用的筛选。

    值支持多选（逗号/顿号分隔，或列表）：同一行内依次点多个选项，
    平台多选筛选器（如 目前城市）会累积——一次搜索覆盖多城，量控只记 1 次。
    输入框型（年龄/期望年薪/目前年薪）走 _apply_input_filter：填双框+确定。
    """
    applied = []
    # 面板就绪等待（2026-12-30 补）：页面慢时整个 filter-box 未渲染，
    # 逐行 3s 超时全挂（keep-open 复跑时教育经历也失败的根因）。
    try:
        page.wait_for_selector(".search-item-title", timeout=8000)
    except Exception:  # noqa: BLE001, S110
        pass  # 面板始终没出现时，逐行超时并打印，与旧行为一致
    for label, value in filters.items():
        values = _split_multi(value)
        if not values:
            continue
        if str(label) == "目前城市":
            # 城市专用路径（2027-01-01）：快捷 tag → 行内回退 → 弹窗（省份「全X」/搜索）
            got = _apply_city_filter(page, cfg, value)
            if got:
                applied.append(f"{label}={'+'.join(got)}")
            else:
                print(f"⚠️ 城市筛选器未能选中任何值：{value}（大声失败，不静默跳过）", file=sys.stderr)
            continue
        try:
            # 2026-12-30 修复：两字标签被 U+2003/U+00A0 撑开（「年　　龄」），
            # 原 has_text=label 子串匹配永 miss → 改正则容忍字符间空白。
            title = page.locator(".search-item-title").filter(has_text=_label_regex(label)).first
            title.scroll_into_view_if_needed(timeout=3000)
            # 选项在标题所在行内
            row = title.locator("xpath=ancestor::*[self::div or self::li][contains(@class, 'item') or contains(@class, 'filter')][1]")
            # 输入框型分支：年龄/期望年薪/目前年薪（填双框→确定），不走 tag 点击
            if str(label) in INPUT_FILTER_BOXES:
                title.hover(timeout=2000)
                if _apply_input_filter(row, label, value):
                    human_pause(cfg, 0.8)
                    applied.append(f"{label}={value}")
                    continue
            clicked = []
            for value in values:
                # 两类控件：AntD 下拉（如 统招/非统招）点开再选项；文本行直接点
                if row.locator(".ant-select").count():
                    row.locator(".ant-select").first.click(timeout=3000)
                    time.sleep(0.8)
                    dd = page.locator(".ant-select-dropdown:visible .ant-select-item-option", has_text=value).first
                    dd.click(timeout=3000)
                else:
                    opt = None
                    # 2026-12-25 修复：回退到全页 text 匹配会点到结果卡里的同名词（如「本科」出现 31 次）
                    # → 点开简历详情页/丢结果页（R3 翻 3 页后 TargetClosedError）。回退只在筛选器容器内找。
                    fbox = page.locator(".filter-box")
                    for candidate in (row.get_by_text(value, exact=True),
                                      fbox.get_by_text(value, exact=True)):
                        try:
                            if candidate.first.is_visible(timeout=1500):
                                opt = candidate.first
                                break
                        except Exception:  # noqa: BLE001, S112
                            continue
                    if not opt:
                        continue
                    opt.click(timeout=3000)
                human_pause(cfg, 0.8)
                clicked.append(value)
            if clicked:
                applied.append(f"{label}={'+'.join(clicked)}")
        except Exception as e:  # noqa: BLE001
            print(f"筛选器 {label}={value} 应用失败：{type(e).__name__}", file=sys.stderr)
    return applied


def _collect_dom_cards(page, cfg: dict, scfg: dict) -> list[dict]:
    """通道 B：提取当前页 DOM 卡片（h.liepin.com：TABLE.new-resume-card 每行一个候选人）。
    行的 class 形如 r-<res_id_encode>，可直接构造简历详情 URL，无需点击。"""
    cards: list[dict] = []
    for sel in scfg.get("card_selectors", []):
        try:
            loc = page.locator(sel)
            n = min(loc.count(), 40)
            for i in range(n):
                txt = loc.nth(i).inner_text(timeout=2000).strip()
                if not (txt and 60 < len(txt) < 2500 and ("岁" in txt or "求职期望" in txt or "年" in txt)):
                    continue
                cls = loc.nth(i).get_attribute("class") or ""
                m = re.search(r"r-([A-Za-z0-9]+)", cls)
                card = {"text": txt}
                if m:
                    rid = m.group(1)
                    card["resume_id"] = rid
                    card["detail_url"] = (
                        f"{cfg['base_url']}/resume/showresumedetail/"
                        f"?res_id_encode={rid}&index=1&position=1&cur_page=0&pageSize=30"
                    )
                cards.append(card)
            if cards:
                break
        except Exception:  # noqa: BLE001, S112
            continue
    return cards


def _goto_next_page(page, cfg: dict, scfg: dict) -> bool:
    """点「下一页」。选择器可配（config search.next_page_selectors）；
    AntD 分页在末页会给 .ant-pagination-next 挂 ant-pagination-disabled。
    返回 False = 没有可点的下一页（翻完了）。"""
    sels = scfg.get("next_page_selectors") or [
        ".ant-pagination-next",
        "li.ant-pagination-next",
        "[title='下一页']",
        "a.next",
        ".pagination-next",
    ]
    for sel in sels:
        try:
            btn = page.locator(sel).first
            if not btn.is_visible(timeout=1500):
                continue
            cls = btn.get_attribute("class") or ""
            aria = (btn.get_attribute("aria-disabled") or "").lower()
            if "disabled" in cls or aria == "true":
                return False
            btn.scroll_into_view_if_needed(timeout=2000)
            human_pause(cfg, 1.2)
            btn.click(timeout=3000)
            return True
        except Exception:  # noqa: BLE001, S112
            continue
    return False


def _type_into_select(page, ph_hint: str, text: str) -> bool:
    """找到 placeholder 含 ph_hint 的 .ant-select 搜索框，点开后逐字输入 text 并回车。
    猎聘找人页三个搜索框（职位名称 / 关键词 / 公司名称）都是 AntD Select。"""
    boxes = page.locator(".ant-select")
    for i in range(min(boxes.count(), 10)):
        box = boxes.nth(i)
        ph = box.locator(".ant-select-selection-placeholder").first
        try:
            txt = ph.inner_text(timeout=800)
        except Exception:  # noqa: BLE001, S112
            continue
        if ph_hint in txt:
            box.click(timeout=3000)
            time.sleep(0.6)
            for ch in text:
                page.keyboard.type(ch, delay=random.randint(60, 160))
            time.sleep(random.uniform(0.4, 0.9))
            page.keyboard.press("Enter")
            return True
    return False


def _find_select_box(page, ph_hint: str):
    """按 placeholder 找 .ant-select 搜索框。"""
    boxes = page.locator(".ant-select")
    for i in range(min(boxes.count(), 10)):
        b = boxes.nth(i)
        try:
            ph = b.locator(".ant-select-selection-placeholder").first
            txt = ph.inner_text(timeout=800)
        except Exception:  # noqa: BLE001, S112
            continue
        if ph_hint in txt:
            return b
    return None


def _type_into_keyword_box(page, text: str, kw_hint: str = "搜职位/公司/行业") -> bool:
    """在「关键词」框逐字输入 text，不回车（由调用方点「搜索」按钮提交，避免 Enter 选联想项/提前搜索）。

    2026-12-26 新增：配合 --job 实现「职位框 + 关键词框」三框组合搜索。
    """
    box = _find_select_box(page, kw_hint)
    if box is None:
        return False
    box.click(timeout=3000)
    time.sleep(0.5)
    for ch in text:
        page.keyboard.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.5, 1.0))
    return True


class MatchAnySwitchFailed(Exception):
    """--match any 的下拉切换失败（audit C：静默降级为 AND 会产生 0 结果/噪音暴增）。"""


def _set_keyword_match_any(page) -> bool:
    """把关键词框的匹配逻辑从「包含全部关键词」切到「包含任意关键词」(2026-12-25 新增 --match any)。

    UI：关键词框左侧的 .switch-keyword-type 下拉，当前值「包含全部关键词」，
    下拉两项「包含全部关键词 / 包含任意关键词」。只在有多个关键词（空格分隔）时才有意义。
    """
    try:
        sw = page.locator(".switch-keyword-type").first
        if not sw.is_visible(timeout=1500):
            return False
        try:
            cur = sw.locator(".ant-select-selection-item").first.inner_text(timeout=800)
        except Exception:  # noqa: BLE001, S110
            cur = ""
        if "包含任意" in cur:
            return True
        sw.click(timeout=3000)
        time.sleep(0.8)
        opt = page.locator(".ant-select-dropdown:visible .ant-select-item-option",
                           has_text="包含任意关键词").first
        if opt.is_visible(timeout=1500):
            opt.click(timeout=2000)
            time.sleep(0.8)
            return True
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ 关键词匹配方式切「包含任意」失败：{type(e).__name__}: {e}", file=sys.stderr)
    return False


def _ensure_keyword_match_any(page) -> bool:
    """切「包含任意关键词」并校验返回值：失败重试 1 次；仍失败就告警（不能静默按 AND 搜）。

    2026-12-25 R3c 0 卡复盘：_set_keyword_match_any 有两条静默返回 False 的路径
    （switch 未渲染 / 选项 is_visible 超时），run_search 没检查返回值 → 按「包含全部」搜 7 个词
    （AND）→ 0 结果 → 筛选器全 TimeoutError。这里重试 + 告警。
    """
    for _ in range(2):
        if _set_keyword_match_any(page):
            return True
        time.sleep(0.8)
    # 2026-12-29 audit C：切失败不再静默降级为 AND 搜（AND 语义下多词=0 结果、噪音暴增）——
    # 改抛 MatchAnySwitchFailed，由 run_search 顶层转成明确报错返回（--match any 语义不可靠时拒绝执行）。
    raise MatchAnySwitchFailed("未能切到「包含任意关键词」（下拉切换两次均失败，页面可能改版或未渲染）")


def _type_combo(page, companies: list[str], keyword: str, kw_hint: str, comp_hint: str) -> bool:
    """公司框（多家空格分隔）+ 关键词框 组合搜索（2026-12-23 新增，补「多公司+职位词」缺口）。

    实测流程：公司框点击→逐字输入（不回车，回车会立刻发起一次只带公司的搜索）；
    直接点关键词框（公司框已输入的值保留）→ 逐字输入关键词 → 点「搜 索」按钮提交，
    一次请求同时带「多公司 + 关键词」两个条件（省配额）。
    """
    comp_box = _find_select_box(page, comp_hint)
    kw_box = _find_select_box(page, kw_hint)
    if comp_box is None or kw_box is None:
        return False
    comp_box.click(timeout=3000)
    time.sleep(0.6)
    for ch in " ".join(companies):
        page.keyboard.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.6, 1.2))
    kw_box.click(timeout=3000)
    time.sleep(0.4)
    for ch in keyword:
        page.keyboard.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.5, 1.0))
    btn = page.locator("button.search-btn").first
    try:
        if btn.is_visible(timeout=1500):
            btn.click(timeout=3000)
            return True
    except Exception:  # noqa: BLE001, S110
        pass
    page.keyboard.press("Enter")
    return True


def _normalize_jobs(job) -> Optional[List[str]]:
    """职位词归一化：str / list[str] / 逗号顿号分隔 → 去空去重保序的 list（2026-12-25 多词支持）。"""
    if not job:
        return None
    raw = [job] if isinstance(job, str) else list(job)
    out: list[str] = []
    for j in raw:
        for p in re.split(r"[,，、]", str(j)):
            p = p.strip()
            if p and p not in out:
                out.append(p)
    return out or None


def _job_term(jobs: list[str]) -> str:
    """职位词 → 底稿 keyword 串（沿用单词「渠道总监@职位」格式，多词用 | 连接）。"""
    return "|".join(f"{j}@职位" for j in jobs)


def _type_into_jobbox(page, jobs, job_hint: str = "搜索职位", box=None) -> bool:
    """在「职位名称」框输入职位词（2026-12-25 新增：帮助页三框结构，职位框按 title 字段匹配）。

    单词：输入后点联想下拉第一项（平台标准 title，如 输入「渠道」出 渠道管理/渠道经理/渠道总监），
    比自由词命中稳定。
    多词：平台规则「职位名称搜索框关键词之间固定为 OR」——**空格隔开写在同一输入框**
    （帮助页示例：「产品经理 产品总监」）。⚠️ 该框是单选 AntD Select，不是多 tag：
    逐词点选会把词拼成一串（2026-12-25 实测点完 3 词变成「社群运营用户运营社媒运营」→ 废查询）。
    所以多词时整串输入、Esc 关下拉、不点联想项，由调用方点「搜索」按钮提交。
    """
    if isinstance(jobs, str):
        jobs = [jobs]
    if box is None:
        box = _find_select_box(page, job_hint)
    if box is None:
        return False
    box.click(timeout=3000)
    time.sleep(0.6)
    if len(jobs) > 1:
        for ch in " ".join(jobs):
            page.keyboard.type(ch, delay=random.randint(60, 160))
        time.sleep(random.uniform(1.0, 1.8))
        # ⚠️ 不能 Esc（会清空输入框）、不能 Enter（会选中第一个联想项，把词改成别的 title）——
        # 保持下拉开着，直接由调用方点「搜索」按钮提交当前输入串（2026-12-25 实测）
        return True
    for ch in jobs[0]:
        page.keyboard.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(1.0, 1.8))
    # 优先点联想下拉第一项（平台标准 title，比自由词命中稳定）
    try:
        opt = page.locator(".ant-select-dropdown:visible .ant-select-item-option").first
        if opt.is_visible(timeout=1500):
            opt.click(timeout=2000)
            time.sleep(0.5)
            return True
    except Exception:  # noqa: BLE001, S110
        pass
    page.keyboard.press("Enter")
    return True


def _set_job_range(page, rng: str, job_box=None) -> bool:
    """设置职位名称框右侧的匹配范围下拉：全部 / 目前 / 过往（2026-12-25 新增）。

    帮助页原文：全部职位（任意一段经历匹配） / 目前职位（只匹配最近一段） / 过往职位（第 2 段及以后）。
    UI 实测：职位框右侧有个「全部」小下拉（公司框右侧也有一个同款，管公司范围，勿混）。
    """
    label = {"all": "全部", "present": "目前", "past": "过往"}.get(rng)
    if not label:
        return False
    boxes = page.locator(".ant-select")
    r = None
    # 优先用调用方传入的职位框 locator：输入关键词后 placeholder 消失，按 placeholder 已找不到
    if job_box is not None:
        try:
            r = job_box.bounding_box()
        except Exception:  # noqa: BLE001, S110
            r = None
    if r is None:
        for i in range(min(boxes.count(), 12)):
            b = boxes.nth(i)
            try:
                r = b.bounding_box()
                ph = b.locator(".ant-select-selection-placeholder").first
                ph_txt = ph.inner_text(timeout=500)
            except Exception:  # noqa: BLE001, S110
                continue
            if r and ph_txt and "搜索职位" in ph_txt:
                break
            r = None
    if not r:
        return False
    # 职位框右侧 60~200px 内的窄下拉（宽 ~70）= 范围选择器
    # 2026-12-25 实测：职位框 x=233.5 宽 290，范围框 x=522.5（差 289，按 x 差≤200 判不到）
    # → 改按「右边缘相邻」判：范围框左边缘 - 职位框右边缘 ∈ [-10, 60]
    job_right = r["x"] + r["width"]
    for j in range(boxes.count()):
        b2 = boxes.nth(j)
        try:
            r2 = b2.bounding_box()
        except Exception:  # noqa: BLE001, S110
            continue
        if (r2 and -10 <= r2["x"] - job_right <= 60 and abs(r2["y"] - r["y"]) < 30
                and r2["width"] < 120):
            b2.click(timeout=2000)
            time.sleep(0.8)
            try:
                page.locator(
                    ".ant-select-dropdown:visible .ant-select-item-option",
                    has_text=label,
                ).first.click(timeout=2000)
            except Exception:  # noqa: BLE001, S110
                pass
            return True
    return False


def _type_companies(page, companies: list[str]) -> bool:
    """在「搜索公司」框一次输入多家公司，公司名之间用空格分隔（同关键词框），
    回车触发搜索。用户确认：搜索公司框支持空格分隔多公司（2026-12-22）。"""
    boxes = page.locator(".ant-select")
    box = None
    for i in range(min(boxes.count(), 10)):
        b = boxes.nth(i)
        ph = b.locator(".ant-select-selection-placeholder").first
        try:
            txt = ph.inner_text(timeout=800)
        except Exception:  # noqa: BLE001, S112
            continue
        if "搜索公司" in txt:
            box = b
            break
    if box is None:
        return False
    box.click(timeout=3000)
    time.sleep(0.6)
    text = " ".join(companies)
    for ch in text:
        page.keyboard.type(ch, delay=random.randint(60, 160))
    time.sleep(random.uniform(0.6, 1.2))
    page.keyboard.press("Enter")
    return True



def _pace_before_search(cfg: dict, force: bool) -> None:
    """跨命令持久节奏：先看验证码退避，再看连续搜索长歇（2026-12-24 华金案后加）。

    2026-12-26 加：账号维度总量闸门——猎聘风控看的是"今天这个账号一共点了多少次
    候选人相关页面"，不是分开算。search/resume/greet 共享 activity.total()。
    """
    pace = cfg.get("pace", {})
    today = datetime.now().strftime("%Y-%m-%d")
    pace_state = _pace_state(today)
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

    # 0) 账号总量闸门（最优先：今天所有高频操作加起来超阈值就停）
    activity_cap = int(cfg.get("limits", {}).get("max_daily_activity", 150))
    act_total = activity.total()
    if act_total >= activity_cap:
        if not force:
            raise risk.RiskBlocked(
                f"今日账号候选人相关操作已达 {act_total} 次（上限 {activity_cap}），已硬性停止。"
                "猎聘风控看的是账号维度总量；明日恢复，或加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过账号总量上限：今日已 {act_total}/{activity_cap} 次，继续风险自负", file=sys.stderr)

    cooldown_until = float(pace_state.get("cooldown_until", 0) or 0)
    if cooldown_until > now:
        remain = cooldown_until - now
        if not force:
            raise risk.RiskBlocked(
                f"猎聘风控退避冷却中：还需 {remain / 60:.0f} 分钟（上次触发验证码）。"
                "请等冷却结束；确认风险自负可加 --force。"
            )
        print(f"⚠️ --force 跳过风控退避（还剩 {remain / 60:.0f} 分钟），风险自负", file=sys.stderr)
    rest_every = int(pace.get("batch_rest_every", 3))
    if rest_every > 0 and int(pace_state.get("search_streak", 0)) >= rest_every:
        rest = random.uniform(float(pace.get("batch_rest_min_s", 360)),
                              float(pace.get("batch_rest_max_s", 720)))
        print(f"连续搜索长歇：已连续 {pace_state['search_streak']} 次，随机休息 {rest / 60:.1f} 分钟…",
              file=sys.stderr)
        if force:
            print("⚠️ --force 跳过连续搜索长歇，风险自负", file=sys.stderr)
        else:
            time.sleep(rest)
        pace_state["search_streak"] = 0
        config.write_state_json(PACE_STATE_FILE, pace_state)


def run_search(keyword: Optional[str] = None, city: Optional[str] = None, years: Optional[str] = None,
               edu: Optional[str] = None, pages: int = 1, extra_filters: Optional[dict] = None,
               force: bool = False, keep_open: bool = False, company=None,
               job=None, job_range: Optional[str] = None, match: str = "all") -> dict:
    cfg = config.load_config()
    scfg = cfg["search"]

    if company:
        companies = [company] if isinstance(company, str) else list(company)
        companies = [str(c).strip() for c in companies if c and str(c).strip()]
    else:
        companies = None
    jobs = _normalize_jobs(job)  # str / list → list（2026-12-25 多词支持）
    # 四种模式：① 关键词 ② 公司（多公司一次搜） ③ 公司 + 关键词（组合，2026-12-23 新增）
    # ④ 职位名称框（--job，按 title 字段匹配）± 匹配范围（--range，2026-12-25 新增，帮助页三框结构）
    #    2026-12-25 起 --job 可多词（多 tag 一次请求，OR 命中）
    if jobs and keyword:
        # 三框组合：keyword 为关键词框实际内容，职位词另记 job/jobs 字段（2026-12-26）
        term = keyword
    elif jobs and companies:
        term = f"{_job_term(jobs)}|{','.join(companies)}@公司"
    elif jobs:
        term = _job_term(jobs)
    elif keyword and companies:
        term = keyword
    elif companies:
        term = ",".join(companies)
    else:
        term = keyword
    if not term:
        return {"ok": False, "error": "缺少搜索词（关键词或公司名）"}
    combo = bool(keyword and companies)
    job_mode = bool(jobs)
    box_hint = (scfg.get("company_placeholder_contains", "搜索公司")
                if company else scfg.get("keyword_placeholder_contains"))

    _pace_before_search(cfg, force)

    # 节流：两次搜索至少间隔 N 秒（像人）
    last = (config.read_state_json("last_search.json", {}) or {}).get("ts", 0)
    min_iv = float(cfg.get("pace", {}).get("search_min_interval_s", 15))
    if last and time.time() - last < min_iv:
        import random as _r
        wait = (min_iv - (time.time() - last)) * _r.uniform(0.9, 1.5) + _r.uniform(1, 6)
        print(f"节流：距上次搜索太近，等待 {wait:.0f}s…", file=sys.stderr)
        time.sleep(wait)

    # 每日量控（业务风控主因是量，不是技术指纹）
    import datetime as _dt
    today = _dt.date.today().isoformat()
    def _bump_count(c: dict) -> dict:
        if c.get("date") != today:
            c = {"date": today, "count": 0}
        c["count"] = int(c.get("count", 0)) + 1
        return c

    counter = config.update_state_json("daily_search_count.json", _bump_count, default={})
    cap = int(cfg.get("limits", {}).get("max_searches_per_day", 40))
    activity.bump("search")  # 账号维度总量 +1
    if counter["count"] > cap:
        if not force:
            # 硬熔断：2026-12-19 实测当日 51 次触发验证码页——超限即停，不再只是提醒
            raise risk.RiskBlocked(
                f"今日已搜索/翻页 {counter['count']} 次（上限 {cap}），已硬性停止。"
                "业务风控看的是量：明日恢复，或确认要在同一天强行继续时加 --force（风险自负）。"
            )
        print(f"⚠️ --force 越过每日上限：今日已 {counter['count']}/{cap} 次，继续搜索风险自负", file=sys.stderr)

    captured: list = []      # (url, status, json) 接口截获
    api_urls: list = []

    # keep_open：True 时结果页抓完不关（人工复看列表/勾筛选器的工作台；同 resume 细抓逻辑）
    with browser.open_browser("search", keep_open=keep_open) as (page, _ctx):
        def on_response(resp):
            try:
                url = resp.url
                if resp.request.resource_type not in ("xhr", "fetch"):
                    return
                # IM/消息类接口硬排除：其响应是聊天联系人（含消息体），会被 _walk_candidates
                # 误判成候选人列表（2026-12-20 海康搜索实测：30 条 IM 联系人顶掉了 30 张真卡）
                if "api-im.liepin.com" in url or "com.liepin.im." in url:
                    return
                ct = (resp.headers or {}).get("content-type", "")
                if "json" not in ct:
                    return
                api_urls.append({"url": url, "status": resp.status,
                                 "method": resp.request.method})
                pats = scfg.get("api_patterns", [])
                if pats and not any(p.lower() in url.lower() for p in pats):
                    return
                body = resp.json()
                captured.append({"url": url, "status": resp.status, "body": body})
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("response", on_response)

        # 平台风控弹窗（如「账号异常」alert）：原文捕获 + 命中关键词即熔断
        alerts: list[str] = []

        def on_dialog(dialog):
            try:
                alerts.append(f"[{dialog.type}] {dialog.message}")
                dialog.dismiss()
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("dialog", on_dialog)

        page.goto(scfg.get("page", cfg["base_url"]), wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 1.5)
        if "/account/login" in (page.url or ""):
            return {"ok": False, "error": "未登录：请先 `hlc login`"}
        cap_url = captcha_check(page)
        if cap_url:
            _stop_search_risk(f"触发猎聘验证码/安全拦截页：{cap_url}", cfg)
            return {"ok": False, "error": f"触发猎聘验证码页（{cap_url}）。当日量已到平台风控阈值：今天停搜，"
                                          "明日恢复；若已在浏览器人工通过验证，`hlc risk --clear` 后再试。"}

        # 输入搜索词（逐字、随机延迟）。h.liepin.com 找人页三个搜索框（职位名称/关键词/公司名称）
        # 都是 AntD Select：先点目标框外壳（按 placeholder 识别），再对聚焦的内层 input 打字。
        # 公司定向 = 搜索公司框多标签输入，一次塞多家（比逐家串行省配额且无批量长歇）。
        typed = False
        if job_mode:
            # ④ 职位名称框模式：可选先填公司框（多公司），再填职位框，可选切范围，
            #    可选再填关键词框（--job + keyword 三框组合，2026-12-26），点搜索
            try:
                if match == "any" and keyword:
                    _ensure_keyword_match_any(page)
                if companies:
                    comp_box = _find_select_box(page, scfg.get("company_placeholder_contains", "搜索公司"))
                    if comp_box is not None:
                        comp_box.click(timeout=3000)
                        time.sleep(0.6)
                        for ch in " ".join(companies):
                            page.keyboard.type(ch, delay=random.randint(60, 160))
                        time.sleep(random.uniform(0.6, 1.2))
                job_box = _find_select_box(page, scfg.get("job_placeholder_contains", "搜索职位"))
                typed = _type_into_jobbox(page, jobs, scfg.get("job_placeholder_contains", "搜索职位"),
                                          box=job_box)
                if typed and job_range:
                    ok_rng = _set_job_range(page, job_range, job_box=job_box)
                    if not ok_rng:
                        print(f"⚠️ 未能设置职位匹配范围 {job_range}（继续用默认「全部」）", file=sys.stderr)
                if typed and keyword:
                    if not _type_into_keyword_box(
                            page, keyword,
                            scfg.get("keyword_placeholder_contains", "搜职位/公司/行业")):
                        print("⚠️ 未能输入关键词框：本次只按职位框搜索（建材等关键词未生效）",
                              file=sys.stderr)
                if typed:
                    btn = page.locator("button.search-btn").first
                    try:
                        if btn.is_visible(timeout=1500):
                            btn.click(timeout=3000)
                        else:
                            page.keyboard.press("Enter")
                    except Exception:  # noqa: BLE001, S110
                        page.keyboard.press("Enter")
            except MatchAnySwitchFailed:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"职位名称框输入失败：{type(e).__name__}: {e}", file=sys.stderr)
        elif combo:
            try:
                if match == "any":
                    _ensure_keyword_match_any(page)
                typed = _type_combo(page, companies, keyword,
                                    scfg.get("keyword_placeholder_contains", "搜职位/公司/行业"),
                                    scfg.get("company_placeholder_contains", "搜索公司"))
            except MatchAnySwitchFailed:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"组合搜索输入失败：{type(e).__name__}: {e}", file=sys.stderr)
        elif company:
            try:
                typed = _type_companies(page, companies)
            except Exception as e:  # noqa: BLE001
                print(f"搜索公司框输入失败：{type(e).__name__}: {e}", file=sys.stderr)
        elif box_hint:
            try:
                if match == "any":
                    _ensure_keyword_match_any(page)
                typed = _type_into_select(page, box_hint, term)
            except MatchAnySwitchFailed:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"AntD 搜索框输入失败：{type(e).__name__}: {e}", file=sys.stderr)
        if not typed and not company:
            for sel in scfg.get("input_selectors", []):
                try:
                    if page.locator(sel).first.is_visible(timeout=1500):
                        type_like_human(page, sel, term)
                        typed = True
                        break
                except Exception:  # noqa: BLE001, S112
                    continue
        if not typed:
            label = "公司名称+关键词" if combo else ("公司名称" if company else "关键词")
            return {"ok": False,
                    "error": f"找不到{label}搜索输入框：请把实际输入框的 placeholder/选择器补进 config/hliepin.json 的 search",
                    "current_url": page.url}

        # 等结果（接口或 DOM）
        time.sleep(float(scfg.get("wait_results_s", 8)))

        # 应用筛选器（结果页 .filter-box；点击后自动刷新结果）
        filters = dict(scfg.get("default_filters") or {})
        filters.update(extra_filters or {})
        if city:
            filters["目前城市"] = city
        if years:
            filters["工作年限"] = years
        if edu:
            filters["教育经历"] = edu
        applied = []
        if filters:
            applied = apply_filters(page, cfg, filters)
            time.sleep(float(scfg.get("wait_results_s", 8)))  # 等筛选后的新结果
            # 城市守门（2027-01-01）：请求了城市但筛选器没挂上 → 中止，不产出误导回执
            if city and not any(str(a).startswith("目前城市=") for a in applied):
                return {"ok": False,
                        "error": f"城市筛选器未能选中 {city!r}——已中止（防止产出无城市筛选的"
                                 f"全国池回执）。支持：快捷 8 城 / 省份名（如 四川 → 全四川）/ "
                                 f"弹窗搜索可查城市名"}

        # 通道 B：DOM 卡片逐页收集（pages=翻页数；底部 AntD 分页，选择器可配）
        cap_url = captcha_check(page)  # 输入词/筛选后也可能被弹验证码/账号异常
        if cap_url:
            _stop_search_risk(f"触发猎聘安全拦截页（账号异常/验证）：{cap_url}；弹窗：{alerts or '无'}", cfg)
            return {"ok": False, "error": f"账号被平台标记（跳到 {cap_url}；弹窗：{alerts or '无'}）。"
                                          "今天停搜：人工在常驻浏览器窗口处理告警，核验后 `hlc risk --clear`，明日再试。"}
        if any(k in "".join(alerts) for k in ("账号异常", "异常", "风险", "违规")):
            _stop_search_risk(f"平台风控弹窗：{alerts}", cfg)
            return {"ok": False, "error": f"平台风控告警：{alerts}。今天停搜，人工核验后 `hlc risk --clear`。"}
        max_pages = max(1, min(int(pages), int(cfg.get("limits", {}).get("max_pages_per_search", 10))))
        dom_cards: list[dict] = []
        seen_rids: set = set()
        pages_fetched = 0
        for pageno in range(1, max_pages + 1):
            if pageno > 1:
                if not _goto_next_page(page, cfg, scfg):
                    print(f"已到末页，翻页提前结束（实际抓到 {pageno - 1} 页）", file=sys.stderr)
                    break
                time.sleep(float(scfg.get("wait_results_s", 8)))  # 等新页结果
                cap_url = captcha_check(page)  # 翻页后也可能被弹验证码/账号异常（2026-12-24 华金案漏检）
                if cap_url:
                    _stop_search_risk(f"翻页后触发猎聘验证码/安全拦截页：{cap_url}", cfg)
                    return {"ok": False, "error": f"翻页后触发猎聘验证码页（{cap_url}）。今天停搜；人工核验后 `hlc risk --clear`，明日再试。"}
                # 翻一页≈一次结果加载，计入每日量控（业务风控看的是量）
                counter = config.update_state_json(
                    "daily_search_count.json",
                    lambda c: {**c, "count": int(c.get("count", 0)) + 1},
                    default={"date": today, "count": 0})
                activity.bump("search_pages")  # 翻页也算账号维度总量
                if counter["count"] > cap:
                    print(f"⚠️ 今日已加载 {counter['count']} 页（建议上限 {cap}）——翻页到此为止", file=sys.stderr)
                    break
            new_cards = _collect_dom_cards(page, cfg, scfg)
            fresh = [c for c in new_cards if not (c.get("resume_id") and c["resume_id"] in seen_rids)]
            for c in fresh:
                if c.get("resume_id"):
                    seen_rids.add(c["resume_id"])
            dom_cards.extend(fresh)
            pages_fetched = pageno
            # 模拟真人浏览：随机滚动 + 停留（每页都留行为痕迹）
            for _ in range(random.randint(2, 4)):
                page.mouse.wheel(0, random.randint(300, 900))
                time.sleep(random.uniform(0.8, 2.2))
            time.sleep(random.uniform(1.5, 3.5))
            if not fresh:
                # 新页没有新卡片：大概率已翻完或加载异常，不再继续
                print(f"第 {pageno} 页无新增卡片，停止翻页", file=sys.stderr)
                break

        final_url = page.url
        title = page.title()
        cap_url = captcha_check(page) or ("safe.liepin.com" if "safe.liepin.com" in final_url else "")
        if cap_url:
            _stop_search_risk(f"结果页最终被猎聘安全中心拦截：{cap_url}", cfg)
            return {"ok": False, "error": f"结果页最终被猎聘安全中心拦截（{cap_url}）；本轮不做成功返回。今天停搜。"}

    # 通道 A 解析
    api_items: list = []
    for cap in captured:
        _walk_candidates(cap["body"], api_items)
    api_items = [_compact(x) for x in api_items][:50]

    # 逆向线索存档（平台改版先看这里）
    discovery = config.read_state_json("discovery.json", {"sessions": []})
    discovery["sessions"].append({
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "keyword": term, "company": company, "final_url": final_url, "pages": pages_fetched,
        "api_urls": api_urls[:60],
        "api_items": len(api_items), "dom_cards": len(dom_cards),
    })
    discovery["sessions"] = discovery["sessions"][-20:]
    config.write_state_json("discovery.json", discovery)
    config.write_state_json("last_search.json", {"ts": time.time(), "keyword": term, "company": company})

    source = "api" if len(api_items) >= max(3, len(dom_cards)) else ("dom" if dom_cards else "none")
    hint_pages = ""
    if pages_fetched == 1 and len(dom_cards) >= 29:
        hint_pages = (f"⚠️ 只抓了第 1 页且已满 {len(dom_cards)} 卡——后面大概率还有；"
                      f"目标公司是大厂/命中多时用 --pages 2~3 重搜覆盖更深")
        print(hint_pages, file=sys.stderr)
    result = {
        "ok": source != "none",
        "source": source,
        "keyword": term,
        "company": company,
        "job": "|".join(jobs) if jobs else None,
        "jobs": jobs,
        "job_range": job_range,
        "match": match,
        "applied_filters": applied,
        # 2026-12-30 契约：回执记录「请求的」筛选器，search_gate_check 与 applied 做 diff——
        # 参数被接受但静默无效（如能力表写了、代码没实现）由机器当场抓住，不靠人眼。
        "requested_filters": [f"{k}={v}" for k, v in filters.items()],
        "url": final_url,
        "page_title": title,
        "pages_fetched": pages_fetched,
        "count_api": len(api_items),
        "count_dom": len(dom_cards),
        "dialogs": alerts,
        "items": api_items if source == "api" else [],
        "cards": dom_cards,
        "hint": "" if source == "api" else "DOM/接口均无结果时：打开 state/discovery.json 的 api_urls 人工核对，更新 config 的 api_patterns/card_selectors",
        "hint_pages": hint_pages,
    }
    result["saved_path"] = _save_lists(result, city=city, years=years, edu=edu)
    if result.get("ok"):
        _note_search_success()
    return result


def _save_lists(result: dict, city=None, years=None, edu=None) -> str:
    """搜索结果自动存 candidates/_lists/（沿用现有命名惯例），供粗筛与隔天续办。

    返回保存路径；目录不可写等异常不中断搜索，返回错误说明。
    """
    try:
        lists_dir = config.BASE_DIR.parent / "candidates" / "_lists"
        lists_dir.mkdir(parents=True, exist_ok=True)
        date = datetime.now().strftime("%Y-%m-%d")
        slug = lambda s: re.sub(r"[\s,，、]+", "", str(s or ""))
        # 组合搜索（公司+关键词）文件名带上公司清单，避免「渠道」这种通用词重名
        label = result.get("keyword", "未命名")
        comps = result.get("company")
        if isinstance(comps, str):
            comps = [comps]
        jobs = result.get("jobs")
        if isinstance(jobs, list) and jobs:  # --job（含多词）：文件名用「词1+词2@职位」更可读
            label = "+".join(jobs) + "@职位"
            kw = result.get("keyword")
            if kw and kw != _job_term(jobs):  # 三框组合时把关键词一并写进文件名，避免重名/误读
                label = f"{kw}_{label}"
            if comps:
                label = f"{label}_{','.join(comps)}"
        elif comps and result.get("keyword") and result.get("keyword") != ",".join(comps):
            label = f"{result.get('keyword')}_{','.join(comps)}"
        parts = [f"{date}_hlc搜索", slug(label)]
        for v in (city, edu, years):
            if v:
                parts.append(re.sub(r"[,，、]", "", slug(v)))
        name = "_".join(parts) + ".json"
        path = lists_dir / name
        n = 2
        while path.exists():  # 同名追加序号，不覆盖（留痕）
            path = lists_dir / name.replace(".json", f"-{n}.json")
            n += 1
        payload = dict(result)
        payload["saved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:  # noqa: BLE001
        return f"保存失败：{type(e).__name__}: {e}"
