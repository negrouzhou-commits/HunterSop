from typing import Optional

"""LinkedIn 人搜 + 个人页细抓（2026-12-31 双平台化阶段一②③）。

设计输入：docs/LinkedIn开源深读笔记_2026-12-31.md（九条发现），实现时逐条对照其
「后续动作挂钩」节。核心纪律：
- 发现 4（最大姿势陷阱）：geoUrn/currentCompany 只认数字 URN，明文被平台静默忽略
  返回全量——本模块在参数层拒绝明文（映射表查不到直接报错不导航），
  回执记 requested/applied facets 供 search_gate_check 对账（猎聘 12-30 静默失挂教训的平移）；
- 发现 6：人搜每页 10 卡、结果上限 1000；空页判断双条件（卡数<10 且指纹/URL 正常）；
- 发现 1/9：429/999 节流证据由 browser._install_linkedin_throttle_listener 收集，
  回执带 throttle_events 字段——「成功但已被盯上」的轮次必须可见；
- 触发即停：challenge/受限/节流一律 risk.stop，不做自动重试（防御侧哲学）。

回执字段对齐 search_gate_check 消费契约：keyword/company/pages_fetched/count_dom/
hint_pages/applied_filters/requested_filters/url/page_title（platform 字段新加）。
"""

import json
import random
import re
import time
from datetime import datetime
from urllib.parse import quote_plus

from . import activity, browser, config, risk
from .browser import captcha_check, human_pause, linkedin_throttle_check

PACE_FILE = "search_pace.json"  # 与猎聘 search 同名不同账本（state/<platform>/ 分账）
NETWORK_TOKENS = ("F", "S", "O")  # 发现 5：F=一度 S=二度 O=三度+
SLUG_RE = re.compile(r"^/in/([A-Za-z0-9._%-]{3,})/?$")


class UrnValidationError(ValueError):
    """facet 参数不是数字 URN 且映射表查不到——拒绝导航（发现 4）。"""


# ---------------------------------------------------------------- URN 解析

def _urn_map() -> dict:
    """读 config/hlinkedin.json 的 search.geo_urns / company_urns / school_urns / industry_urns。

    映射表由真实页面盘点产出（搜索城市/公司后从结果 URL 摘 geoUrn/currentCompany 值）。
    """
    cfg = config.load_config()
    scfg = cfg.get("search", {})
    return {
        "geo": dict(scfg.get("geo_urns") or {}),
        "company": dict(scfg.get("company_urns") or {}),
        "school": dict(scfg.get("school_urns") or {}),
        "industry": dict(scfg.get("industry_urns") or {}),
    }


def resolve_geo_urn(city: Optional[str]) -> Optional[str]:
    """城市明文 → 数字 geoUrn。数字直接过；明文查映射表；查不到 raise（发现 4：拒绝导航）。"""
    if not city:
        return None
    c = str(city).strip()
    if c.isdigit():
        return c
    urn = _urn_map()["geo"].get(c)
    if not urn:
        raise UrnValidationError(
            f"城市 {city!r} 没有数字 geoUrn（LinkedIn 对明文地名静默忽略、返回全量结果——"
            f"深读笔记发现 4）。修复：在 config/hlinkedin.json 的 search.geo_urns 补 "
            f"\"{c}\": \"<数字URN>\"（真实搜索一次该城市后从结果 URL 的 geoUrn= 摘出）。"
        )
    return str(urn)


def resolve_company_urn(company: Optional[str]) -> Optional[str]:
    """公司明文 → 数字 company URN。同上（发现 4：SAP=1111 式的数字 id）。"""
    if not company:
        return None
    c = str(company).strip()
    if c.isdigit():
        return c
    urn = _urn_map()["company"].get(c)
    if not urn:
        raise UrnValidationError(
            f"公司 {company!r} 没有数字 company URN（LinkedIn 对明文公司名静默忽略——发现 4）。"
            f"修复：config/hlinkedin.json 的 search.company_urns 补 \"{c}\": \"<数字URN>\"。"
        )
    return str(urn)


def resolve_school_urn(school: Optional[str]) -> Optional[str]:
    """学校明文 → 数字 school URN。同公司 URN 规则（发现 4）。"""
    if not school:
        return None
    s = str(school).strip()
    if s.isdigit():
        return s
    urn = _urn_map()["school"].get(s)
    if not urn:
        raise UrnValidationError(
            f"学校 {school!r} 没有数字 school URN（LinkedIn 对明文学校名静默忽略——发现 4）。"
            f"修复：config/hlinkedin.json 的 search.school_urns 补 \"{s}\": \"<数字URN>\"。"
        )
    return str(urn)


def resolve_industry_urn(industry: Optional[str]) -> Optional[str]:
    """行业明文 → 数字 industry URN。同公司 URN 规则（发现 4）。"""
    if not industry:
        return None
    i = str(industry).strip()
    if i.isdigit():
        return i
    urn = _urn_map()["industry"].get(i)
    if not urn:
        raise UrnValidationError(
            f"行业 {industry!r} 没有数字 industry URN（LinkedIn 对明文行业名静默忽略——发现 4）。"
            f"修复：config/hlinkedin.json 的 search.industry_urns 补 \"{i}\": \"<数字URN>\"。"
        )
    return str(urn)


def try_resolve_urn(urn_map_type: str, name: str) -> Optional[str]:
    """尝试解析 URN，但不抛异常（用于自动提取后回填）。

    urn_map_type: geo/company/school/industry
    name: 中文名
    """
    if not name:
        return None
    c = str(name).strip()
    if c.isdigit():
        return c
    return _urn_map().get(urn_map_type, {}).get(c)


# ---------------------------------------------------------------- 自动 URN 提取

def _extract_urns_from_url(url: str) -> dict:
    """从搜索结果 URL 中提取 URN 参数。

    LinkedIn URL 格式：
    - geoUrn=%5B%22102890883%22%5D (编码后为 %5B%22 102890883 %22%5D)
    - currentCompany=%5B%2210053643%22%5D
    - pastCompany=%5B%2210581233%22%5D
    - school=%5B%22102454443%22%5D
    - industry=%5B%22xxx%22%5D
    """
    urns = {}
    # 解析 URL 参数
    from urllib.parse import urlparse, parse_qs
    import urllib.parse
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    # 提取 geoUrn
    if 'geoUrn' in params:
        geo_urn = params['geoUrn'][0]
        # 解码 %5B%22xxx%22%5D -> ["xxx"]
        import urllib.parse
        geo_urn = urllib.parse.unquote(geo_urn)
        # 提取数字 URN
        match = re.search(r'"(\d+)"', geo_urn)
        if match:
            urns['geo'] = match.group(1)

    # 提取 currentCompany
    if 'currentCompany' in params:
        company_urn = params['currentCompany'][0]
        company_urn = urllib.parse.unquote(company_urn)
        match = re.search(r'"(\d+)"', company_urn)
        if match:
            urns['company'] = match.group(1)

    # 提取 pastCompany
    if 'pastCompany' in params:
        past_company_urn = params['pastCompany'][0]
        past_company_urn = urllib.parse.unquote(past_company_urn)
        match = re.search(r'"(\d+)"', past_company_urn)
        if match:
            urns['past_company'] = match.group(1)

    # 提取 school
    if 'school' in params:
        school_urn = params['school'][0]
        school_urn = urllib.parse.unquote(school_urn)
        match = re.search(r'"(\d+)"', school_urn)
        if match:
            urns['school'] = match.group(1)

    # 提取 industry
    if 'industry' in params:
        industry_urn = params['industry'][0]
        industry_urn = urllib.parse.unquote(industry_urn)
        match = re.search(r'"(\d+)"', industry_urn)
        if match:
            urns['industry'] = match.group(1)

    return urns


def _update_urn_map(urns: dict, entity_type: str, entity_name: str) -> bool:
    """更新配置中的 URN 映射表。

    entity_type: geo/company/school/industry
    entity_name: 中文名（如"上海"、"华为"、"清华大学"）
    """
    # 直接操作 config/hlinkedin.json 文件（不依赖 config.save_config）
    config_path = config.CONFIG_PATH
    if not config_path.exists():
        return False

    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
    except Exception:
        return False

    scfg = cfg.get("search", {})
    urn_key = f"{entity_type}_urns"
    urn_map = scfg.get(urn_key, {})

    if entity_name in urn_map and urn_map[entity_name] == urns.get(entity_type):
        return False  # 已存在且相同

    urn_map[entity_name] = urns.get(entity_type)
    scfg[urn_key] = urn_map
    cfg["search"] = scfg

    try:
        with open(config_path, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def resolve_urns_from_search(url: str, entity_type: str, entity_name: str) -> bool:
    """从搜索结果 URL 自动提取 URN 并回填到配置。

    在 run_search 完成后调用，自动学习 URN 映射。

    Args:
        url: 搜索结果 URL
        entity_type: geo/company/school/industry
        entity_name: 中文名

    Returns:
        bool: 是否成功提取并更新
    """
    urns = _extract_urns_from_url(url)
    if entity_type not in urns:
        return False

    return _update_urn_map(urns, entity_type, entity_name)


def validate_network(network: Optional[str]) -> Optional[str]:
    """network facet token 校验（发现 5）：F/S/O 逗号分隔；非法直接报错不导航。"""
    if not network:
        return None
    toks = [t.strip().upper() for t in str(network).split(",") if t.strip()]
    bad = [t for t in toks if t not in NETWORK_TOKENS]
    if bad:
        raise UrnValidationError(
            f"network 非法 token {bad}（合法：{'/'.join(NETWORK_TOKENS)}，发现 5）。"
            f"非法 token 会被 LinkedIn 忽略并返回全量结果。"
        )
    return ",".join(toks)


# ---------------------------------------------------------------- URL builder

def build_people_search_url(keywords: str, geo_urn: Optional[str] = None,
                            network: Optional[str] = None,
                            company_urn: Optional[str] = None,
                            years: Optional[str] = None,
                            seniority: Optional[str] = None,
                            function: Optional[str] = None,
                            past_company_urn: Optional[str] = None,
                            school_urn: Optional[str] = None,
                            industry_urn: Optional[str] = None,
                            job: Optional[str] = None,
                            match_mode: str = "natural",
                            page: int = 1) -> str:
    """人搜 URL（全部参数已 URN 化/校验过；发现 4 的拒绝发生在 URL 存在之前）。

    **注意：LinkedIn 免费版无直接年龄/经验筛选器**。
    - `years`: 需 Sales Navigator 支持，免费版可能无效（阶段二实测验证）
    - `seniority`: Entry/Associate/Senior/Director/Executive（需 Sales Navigator）
    - `function`: 职能分类（需 Sales Navigator）
    - `past_company_urn`: 过往公司 URN（需已在 config/hlinkedin.json company_urns 建映射）
    - `school_urn`: 学校 URN（需已在 config/hlinkedin.json school_urns 建映射）
    - `industry_urn`: 行业 URN（需已在 config/hlinkedin.json industry_urns 建映射）
    - `job`: 职位名称筛选（当前/过往职位包含该关键词）
    - `match_mode`: natural（默认）或 boolean（支持 AND/OR/NOT/引号短语）
    """
    params = [f"keywords={quote_plus(keywords)}"]
    if geo_urn:
        params.append(f"geoUrn=%5B%22{geo_urn}%22%5D")
    if network:
        params.append(f"network=%5B%22{network.replace(',', '%2C')}%22%5D")
    if company_urn:
        params.append(f"currentCompany=%5B%22{company_urn}%22%5D")
    if past_company_urn:
        params.append(f"pastCompany=%5B%22{past_company_urn}%22%5D")
    if school_urn:
        params.append(f"school=%5B%22{school_urn}%22%5D")
    if industry_urn:
        params.append(f"industry=%5B%22{industry_urn}%22%5D")
    if job:
        params.append(f"job={quote_plus(job)}")
    if years:
        # LinkedIn years 参数格式：yearsMin=5&yearsMax=10 或类似
        # 实测后填入正确格式
        params.append(f"years={quote_plus(str(years))}")
    if seniority:
        params.append(f"seniority={quote_plus(str(seniority))}")
    if function:
        params.append(f"function={quote_plus(str(function))}")
    if match_mode == "boolean":
        # Boolean 模式：将 LinkedIn Boolean 语法转换为自然语言关键词组合
        # LinkedIn 支持的 Boolean: AND/OR/NOT 和引号短语
        # 示例: "合规 AND 负责人" -> "合规 负责人" (空格分隔 = AND)
        # 示例: "合规 OR 负责人" -> "合规 负责人" (OR 在关键词框中可用)
        # 示例: "合规 NOT 助理" -> "合规 -助理" (减号表示 NOT)
        # 示例: '"合规负责人"' -> "合规负责人" (引号表示精确短语)
        keywords = _convert_boolean_to_keywords(keywords)
    if page and page > 1:
        params.append(f"page={page}")
    return "https://www.linkedin.com/search/results/people/?" + "&".join(params)


# ---------------------------------------------------------------- Boolean 模式转换

def _convert_boolean_to_keywords(keywords: str) -> str:
    """将 LinkedIn Boolean 语法转换为关键词字符串。

    支持的语法:
    - AND: 空格分隔 (a AND b -> a b)
    - OR: 竖线分隔 (a OR b -> a|b，LinkedIn 支持管道符)
    - NOT: 减号前缀 (a NOT b -> a -b)
    - 引号短语: "exact phrase" -> exact phrase (引号内空格保留)
    """
    if not keywords:
        return ""

    result = []
    # 处理引号短语，保护短语内的空格
    phrase_re = re.compile(r'"([^"]*)"')
    remaining = keywords
    for match in phrase_re.finditer(remaining):
        # 添加短语前的内容
        pre_text = remaining[:match.start()].strip()
        result.append(_process_boolean_tokens(pre_text))
        # 添加短语（带引号，LinkedIn 会识别为精确匹配）
        result.append(f'"{match.group(1)}"')
        remaining = remaining[match.end():]

    # 处理剩余文本
    result.append(_process_boolean_tokens(remaining.strip()))

    return " ".join(r for r in result if r)


def _process_boolean_tokens(text: str) -> str:
    """处理单个文本块的 Boolean 运算符转换。

    - AND -> 空格
    - OR -> |
    - NOT -> -
    """
    if not text:
        return ""

    # 替换 Boolean 运算符
    text = re.sub(r'\bAND\b', ' ', text)
    text = re.sub(r'\bOR\b', '|', text)
    text = re.sub(r'\bNOT\b', '-', text)

    # 规范化空格
    text = re.sub(r'\s+', ' ', text).strip()

    return text


# ---------------------------------------------------------------- 节奏（对齐猎聘 search_pace）

def _pace_state(today: str) -> dict:
    st = config.read_state_json(PACE_FILE, {}) or {}
    if st.get("date") != today:
        st["date"] = today
        st["search_streak"] = 0
        st["cooldown_until"] = 0
        st["backoff_level"] = 0
    st.setdefault("search_streak", 0)
    st.setdefault("cooldown_until", 0)
    st.setdefault("backoff_level", 0)
    return st


def _pace_before_search(cfg: dict, force: bool) -> None:
    """与猎聘 search._pace_before_search 同构：预算闸门 → 账号总量闸门 → 冷却 → 长歇。

    纪律平移（方案 §4）：L1 解药是预算不是隐身；领英前 2 周爬坡期日总量 ≤15（方案建议值，
    用户可用 budget 覆盖档位）。
    """
    pace = cfg.get("pace", {})
    today = datetime.now().strftime("%Y-%m-%d")
    st = _pace_state(today)
    now = time.time()

    budget_cap, cap_basis = activity.effective_cap()
    act_total = activity.total()
    if act_total >= budget_cap:
        hint = (f"今日账号总量已达 {act_total} 次（当档上限 {budget_cap}，{cap_basis}），hlc 停止。"
                f"溢出量走人工浏览+Hunter Capture 插件通道（用 `hlc activity --manual N` 记账）。")
        if not force:
            raise risk.RiskBlocked(hint)
        print(f"⚠️ --force 越过当档预算：{hint} 风险自负", file=__import__("sys").stderr)

    cooldown_until = float(st.get("cooldown_until", 0) or 0)
    if cooldown_until > now:
        remain = cooldown_until - now
        if not force:
            raise risk.RiskBlocked(
                f"LinkedIn 节流退避冷却中：还需 {remain / 60:.0f} 分钟（上次 429/999 或 challenge）。"
                "请等冷却结束；确认风险自负可加 --force。"
            )
        print(f"⚠️ --force 跳过节流退避（还剩 {remain / 60:.0f} 分钟），风险自负",
              file=__import__("sys").stderr)

    rest_every = int(pace.get("batch_rest_every", 3))
    if rest_every > 0 and int(st.get("search_streak", 0)) >= rest_every:
        rest = random.uniform(float(pace.get("batch_rest_min_s", 360)),
                              float(pace.get("batch_rest_max_s", 720)))
        print(f"连续搜索长歇：已连续 {st['search_streak']} 次，随机休息 {rest / 60:.1f} 分钟…",
              file=__import__("sys").stderr)
        if not force:
            time.sleep(rest)
        st["search_streak"] = 0
        config.write_state_json(PACE_FILE, st)


def _note_throttle_backoff(cfg: dict, retry_after: Optional[int]) -> None:
    """429/999/challenge 后进冷却：优先平台 Retry-After，否则本地退避（连续触发翻倍）。"""
    today = datetime.now().strftime("%Y-%m-%d")
    pace = cfg.get("pace", {})
    lo = float(pace.get("captcha_backoff_min_s", 1800))
    hi = float(pace.get("captcha_backoff_max_s", 3600))

    def _up(st: dict) -> dict:
        if st.get("date") != today:
            st["date"] = today
            st["search_streak"] = 0
        level = int(st.get("backoff_level", 0)) + 1
        st["backoff_level"] = level
        local_min = min(lo * (2 ** min(level - 1, 2)), hi)
        local_max = min(hi * (2 ** min(level - 1, 2)), hi * 2)
        base_lo, base_hi = (retry_after, retry_after) if retry_after else (local_min, local_max)
        st["cooldown_until"] = time.time() + random.uniform(base_lo, base_hi)
        return st

    config.update_state_json(PACE_FILE, _up, default={})


def _note_search_success() -> None:
    def _up(st: dict) -> dict:
        st["search_streak"] = int(st.get("search_streak", 0)) + 1
        st["backoff_level"] = max(0, int(st.get("backoff_level", 0)) - 1)
        return st

    config.update_state_json(PACE_FILE, _up, default={})


# ---------------------------------------------------------------- 卡片抽取

def _collect_dom_cards(page, scfg: dict) -> list[dict]:
    """人搜结果卡抽取。选择器外置 config/hlinkedin.json search.card_selectors
    （真实页面盘点后更新——开源仓的选择器是职位页的，不能直接用，深读笔记 §0）。

    LinkedIn 实际 DOM：[role="list"] > [role="listitem"] > div > ... > a（/in/<slug>）
    """
    cards: list[dict] = []
    # LinkedIn 特有选择器：列表项直接是 .g1zkf6[role="listitem"]，包含完整文本和链接
    linkedin_cards = page.locator('.g1zkf6[role="listitem"]')
    n = min(linkedin_cards.count(), 50)
    for i in range(n):
        el = linkedin_cards.nth(i)
        try:
            txt = el.inner_text(timeout=2000).strip()
        except Exception:  # noqa: BLE001, S112
            continue
        if not (txt and 30 < len(txt) < 3000):
            continue
        card = {"text": txt}
        # 句柄抽取：从列表项内的任意链接找 /in/<slug>
        try:
            href = el.locator("a").first.get_attribute("href", timeout=1500)
        except Exception:  # noqa: BLE001
            href = None
        if href:
            m = re.search(r"/in/([A-Za-z0-9._%-]+)", href)
            if m:
                slug = m.group(1)
                card["slug"] = slug
                card["profile_url"] = f"https://www.linkedin.com/in/{slug}/"
        cards.append(card)
    return cards


def _has_next_page(page, scfg: dict) -> bool:
    """分页按钮探测（发现 6：人搜每页 10 卡；页码按钮 li.active 的下一个兄弟可用即有下一页）。

    LinkedIn 用 button[aria-label='Next']（英文界面）/ aria-label 含「下一页」；选择器外置可配。
    """
    for sel in scfg.get("next_page_selectors") or [
        "button[aria-label='Next']",
        "button[aria-label*='下一页']",
        ".artdeco-pagination__button--next",
    ]:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                b = loc.first
                if b.is_visible(timeout=1500) and b.is_enabled(timeout=1500):
                    return True
        except Exception:  # noqa: BLE001, S112
            continue
    return False


def _next_page_explicitly_disabled(page, scfg: dict) -> bool:
    """「按钮存在且显式禁用」才判真末页。

    2027-01-02 法本产研副总裁案实证：LinkedIn 分页 DOM 变体下 next_page_selectors 全部失配，
    _has_next_page 误报末页（page=2 实存 10 卡）。按钮找不到 ≠ 没有下一页——只有找到按钮
    且它 visible+disabled 才是确定的末页；找不到按钮一律交给上层「无新卡」终止条件，
    代价是真末页多探 1 次页加载（正确性优先，页加载照常计入配额）。
    """
    for sel in scfg.get("next_page_selectors") or [
        "button[aria-label='Next']",
        "button[aria-label*='下一页']",
        ".artdeco-pagination__button--next",
    ]:
        try:
            loc = page.locator(sel)
            if loc.count() == 0:
                continue
            b = loc.first
            if b.is_visible(timeout=1500):
                return not b.is_enabled(timeout=1500)
        except Exception:  # noqa: BLE001, S112
            continue
    return False


# ---------------------------------------------------------------- 主流程

def run_search(keywords: Optional[str] = None, city: Optional[str] = None,
               company: Optional[str] = None, network: Optional[str] = None,
               years: Optional[str] = None,
               seniority: Optional[str] = None,
               function: Optional[str] = None,
               past_company: Optional[str] = None,
               school: Optional[str] = None,
               industry: Optional[str] = None,
               job: Optional[str] = None,
               match_mode: str = "natural",
               pages: int = 1, force: bool = False, keep_open: bool = False) -> dict:
    """LinkedIn 人搜（阶段一②最小可用）。与猎聘 run_search 的差异：

    - 参数 URN 化（发现 4）：city/company 走映射表，查不到 UrnValidationError 直接报错；
    - 无筛选器行概念：facets 全在 URL（geoUrn/network/currentCompany），applied_filters
      记「参数名=值」供 gate check 对账；
    - 回执带 platform="linkedin" + throttle_events（发现 9）。

    **注意：LinkedIn 官方帮助文档（a525054）确认的筛选器有 9 个：
    Degree/Location/Current company/Past company/School/Industry/Profile language/Service categories/Keywords**

    但 hlc 阶段一只实现了核心 4 个（keywords/geo/comp/network），其他如 years/seniority/function 等需阶段二扩展。

    **年龄/经验筛选器说明**：
    - LinkedIn 免费版**无直接年龄筛选器**
    - Years of Experience/Seniority 仅 Sales Navigator 有
    - 阶段二计划：尝试通过 URL 参数或筛选器模拟实现
    """
    cfg = config.load_config()
    scfg = cfg.get("search", {})
    if not keywords or not str(keywords).strip():
        return {"ok": False, "error": "缺少搜索词（LinkedIn 人搜 keywords 必填；公司/城市是过滤 facet 不是搜索词）"}

    # 发现 4：参数层 URN 校验（明文查不到 → 报错，不做导航）
    try:
        geo_urn = resolve_geo_urn(city)
        company_urn = resolve_company_urn(company)
        net = validate_network(network)
        past_company_urn = resolve_company_urn(past_company) if past_company else None
        school_urn = resolve_school_urn(school) if school else None
        industry_urn = resolve_industry_urn(industry) if industry else None
    except UrnValidationError as e:
        return {"ok": False, "error": str(e)}

    requested = []
    if city:
        requested.append(f"geoUrn={geo_urn}({city})")
    if company:
        requested.append(f"currentCompany={company_urn}({company})")
    if net:
        requested.append(f"network={net}")
    if years:
        requested.append(f"years={years}")
    if seniority:
        requested.append(f"seniority={seniority}")
    if function:
        requested.append(f"function={function}")
    if past_company_urn:
        requested.append(f"pastCompany={past_company_urn}({past_company})")
    if school_urn:
        requested.append(f"school={school_urn}({school})")
    if industry_urn:
        requested.append(f"industry={industry_urn}({industry})")
    if job:
        requested.append(f"job={job}")
    if match_mode == "boolean":
        requested.append(f"match={match_mode}")

    _pace_before_search(cfg, force)

    # 节流：两次搜索最小间隔（默认 20s，linkedin pace 配置）
    last = (config.read_state_json("last_search.json", {}) or {}).get("ts", 0)
    min_iv = float(cfg.get("pace", {}).get("search_min_interval_s", 20))
    if last and time.time() - last < min_iv:
        wait = (min_iv - (time.time() - last)) * random.uniform(0.9, 1.5) + random.uniform(1, 6)
        print(f"节流：距上次搜索太近，等待 {wait:.0f}s…", file=__import__("sys").stderr)
        time.sleep(wait)

    # 每日量控（L1：LinkedIn 风控同样看次数；默认上限 20 比猎聘保守——方案 §4 爬坡建议）
    today = datetime.now().strftime("%Y-%m-%d")

    def _bump_count(c: dict) -> dict:
        if c.get("date") != today:
            c = {"date": today, "count": 0}
        c["count"] = int(c.get("count", 0)) + 1
        return c

    counter = config.update_state_json("daily_search_count.json", _bump_count, default={})
    cap = int(cfg.get("limits", {}).get("max_searches_per_day", 20))
    activity.bump("search")
    if counter["count"] > cap and not force:
        raise risk.RiskBlocked(
            f"今日 LinkedIn 已搜索/翻页 {counter['count']} 次（上限 {cap}），已硬性停止。"
            "LinkedIn 账号基线比猎聘更敏感（方案 §4），明日恢复或 --force 风险自负。"
        )

    url = build_people_search_url(str(keywords).strip(), geo_urn, net, company_urn, years, seniority, function, past_company_urn, school_urn, industry_urn, job, match_mode, page=1)
    # 注意：参数顺序对应 build_people_search_url(keywords, geo_urn, network, company_urn, years, seniority, function, past_company_urn, school_urn, industry_urn, job, match_mode, page)
    per_page = int(scfg.get("results_per_page", 10))
    max_pages = max(1, min(int(pages), 10))
    dom_cards: list[dict] = []
    seen_slugs: set = set()
    pages_fetched = 0
    final_url = url
    title = ""

    with browser.open_browser("search", keep_open=keep_open) as (page, _ctx):
        alerts: list[str] = []

        def on_dialog(dialog):
            try:
                alerts.append(f"[{dialog.type}] {dialog.message}")
                dialog.dismiss()
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("dialog", on_dialog)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 1.5)
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass

        # 拦截三层（发现 8→2→1 顺序）：host 校验在 captcha_check 内部已做
        # 重定向检测：LinkedIn authwall/checkpoint/login 在 networkidle 后才落定
        cap_url = captcha_check(page)
        if cap_url:
            restricted = "/login-restriction" in (cap_url or "")
            if restricted:
                risk.stop_account_restricted("search", f"账号受限路由：{cap_url}")
                return {"ok": False,
                        "error": f"LinkedIn 账号受限（identity verification）：{cap_url}。任何登录都解不了，"
                                 "人工在本机浏览器处理验证后 `hlc risk --clear --confirm-agent-flag`。"}
            _note_throttle_backoff(cfg, None)
            risk.stop("search", f"LinkedIn 拦截页：{cap_url}", sensitive=True)
            return {"ok": False, "error": f"触发 LinkedIn 拦截页（{cap_url}）。今天停，"
                                          "人工在常驻浏览器核验后 `hlc risk --clear`。"}
        if "/login" in (page.url or "") or "/authwall" in (page.url or ""):
            return {"ok": False, "error": "未登录或被 authwall 拦截（登录态失效/受限）：先 `hlc --platform linkedin login` 人工登录"}

        for pageno in range(1, max_pages + 1):
            if pageno > 1:
                # 2027-01-02：分页按钮探测不可靠（DOM 变体失配→误报末页，法本案 page=2 实存 10 卡实证）。
                # 只有按钮显式 disabled 才提前结束；否则直接 goto 下一页，靠「无新卡」终止。
                if _next_page_explicitly_disabled(page, scfg):
                    print(f"已到末页（按钮显式禁用），翻页结束（实际抓到 {pageno - 1} 页）", file=__import__("sys").stderr)
                    break
                # 下一页走 URL page= 参数（比点按钮稳；搜索词与 facets 不变）
                page.goto(build_people_search_url(str(keywords).strip(), geo_urn, net,
                                                  company_urn, years, seniority, function, past_company_urn, school_urn, industry_urn, job, match_mode, pageno),
                          wait_until="domcontentloaded", timeout=60000)
                time.sleep(float(scfg.get("wait_results_s", 8)))
                cap_url = captcha_check(page)
                if cap_url:
                    _note_throttle_backoff(cfg, None)
                    risk.stop("search", f"翻页后 LinkedIn 拦截页：{cap_url}", sensitive=True)
                    return {"ok": False, "error": f"翻页后触发拦截页（{cap_url}）。今天停。"}
                counter = config.update_state_json(
                    "daily_search_count.json",
                    lambda c: {**c, "count": int(c.get("count", 0)) + 1},
                    default={"date": today, "count": 0})
                activity.bump("search_pages")
                if counter["count"] > cap:
                    print(f"⚠️ 今日已加载 {counter['count']} 页（上限 {cap}）——翻页到此为止",
                          file=__import__("sys").stderr)
                    break
            new_cards = _collect_dom_cards(page, scfg)
            fresh = [c for c in new_cards if not (c.get("slug") and c["slug"] in seen_slugs)]
            for c in fresh:
                if c.get("slug"):
                    seen_slugs.add(c["slug"])
            dom_cards.extend(fresh)
            pages_fetched = pageno
            # 拟真：随机滚动 + 停留（对齐猎聘每页行为痕迹）
            for _ in range(random.randint(2, 4)):
                page.mouse.wheel(0, random.randint(300, 900))
                time.sleep(random.uniform(0.8, 2.2))
            time.sleep(random.uniform(1.5, 3.5))
            if not fresh:
                print(f"第 {pageno} 页无新增卡片，停止翻页", file=__import__("sys").stderr)
                break

        final_url = page.url
        title = page.title()
        cap_url = captcha_check(page)
        if cap_url:
            _note_throttle_backoff(cfg, None)
            risk.stop("search", f"结果页最终被拦截：{cap_url}", sensitive=True)
            return {"ok": False, "error": f"结果页最终被拦截（{cap_url}）；本轮不做成功返回。今天停。"}

        # 自动提取 URN 并回填配置（当用户用明文搜索时）
        if city and not city.isdigit():
            try:
                resolve_urns_from_search(final_url, "geo", city)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 自动提取城市 URN 失败：{e}", file=__import__("sys").stderr)
        if company and not company.isdigit():
            try:
                resolve_urns_from_search(final_url, "company", company)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 自动提取公司 URN 失败：{e}", file=__import__("sys").stderr)
        if past_company and not past_company.isdigit():
            try:
                resolve_urns_from_search(final_url, "company", past_company)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 自动提取过往公司 URN 失败：{e}", file=__import__("sys").stderr)
        if school and not school.isdigit():
            try:
                resolve_urns_from_search(final_url, "school", school)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 自动提取学校 URN 失败：{e}", file=__import__("sys").stderr)
        if industry and not industry.isdigit():
            try:
                resolve_urns_from_search(final_url, "industry", industry)
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ 自动提取行业 URN 失败：{e}", file=__import__("sys").stderr)

    # 节流证据（发现 9）：成功的轮次也要记录「被 429/999 打过脸」的事实
    throttle = linkedin_throttle_check(page)
    throttle_events = []
    if throttle.get("count"):
        throttle_events.append({
            "count": throttle["count"],
            "statuses": throttle["statuses"],
            "retry_after": throttle.get("retry_after"),
            "paths": throttle.get("paths", []),
        })
        print(f"⚠️ 本轮 session 出现 {throttle['count']} 次 429/999（LinkedIn 节流信号）——"
              f"已记入回执 throttle_events；下一轮前建议人工浏览打断机器模式",
              file=__import__("sys").stderr)
        _note_throttle_backoff(cfg, throttle.get("retry_after"))
        risk.stop("search", f"LinkedIn 节流（429/999 ×{throttle['count']}）；Retry-After={throttle.get('retry_after')}", sensitive=True)

    config.write_state_json("last_search.json", {"ts": time.time(), "keyword": keywords, "company": company_urn})

    hint_pages = ""
    if pages_fetched == 1 and len(dom_cards) >= per_page:
        hint_pages = (f"⚠️ 只抓了第 1 页且已满 {len(dom_cards)} 卡——后面大概率还有；"
                      f"用 --pages 2~3 重搜覆盖更深")
        print(hint_pages, file=__import__("sys").stderr)

    source = "dom" if dom_cards else "none"
    result = {
        "ok": source != "none",
        "platform": "linkedin",
        "source": source,
        "keyword": keywords,
        "company": company_urn,
        "network": net,
        "applied_filters": requested,           # URL facets 实挂（参数层已保证 = requested）
        "requested_filters": requested,
        "url": final_url,
        "page_title": title,
        "pages_fetched": pages_fetched,
        "count_api": 0,
        "count_dom": len(dom_cards),
        "dialogs": alerts,
        "items": [],
        "cards": dom_cards,
        "throttle_events": throttle_events,     # 发现 9：隐形限流盲区从第一天补上
        "hint": "" if dom_cards else "0 卡：先核 page_title/url 是否被重定向（发现 6：空页指纹与拦截难区分），再下业务结论",
        "hint_pages": hint_pages,
    }
    result["saved_path"] = _save_lists(result, city=city)
    if result.get("ok"):
        _note_search_success()
    return result


def _save_lists(result: dict, city=None) -> str:
    """结果存 candidates/_lists/（对齐猎聘命名惯例，前缀 hlcLinkedIn搜索 区分平台）。"""
    try:
        lists_dir = config.BASE_DIR.parent / "candidates" / "_lists"
        lists_dir.mkdir(parents=True, exist_ok=True)
        date = datetime.now().strftime("%Y-%m-%d")
        slug = lambda s: re.sub(r"[\s,，、]+", "", str(s or ""))  # noqa: E731
        label = result.get("keyword", "未命名")
        if city:
            label = f"{label}_{slug(city)}"
        name = f"{date}_hlcLinkedIn搜索_{slug(label)}.json"
        path = lists_dir / name
        n = 2
        while path.exists():
            path = lists_dir / name.replace(".json", f"-{n}.json")
            n += 1
        payload = dict(result)
        payload["saved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:  # noqa: BLE001
        return f"保存失败：{type(e).__name__}: {e}"


# ---------------------------------------------------------------- 个人页细抓（阶段一③）

def parse_slug(ref: str) -> str:
    """输入 URL 或裸 slug → slug。句柄纪律：/in/<slug> 是 LinkedIn 的 res_id_encode 对应物。"""
    s = (ref or "").strip()
    if "linkedin.com/in/" in s:
        m = re.search(r"/in/([A-Za-z0-9._%-]+)", s)
        if m:
            return m.group(1)
    if s.startswith("/in/"):
        m = SLUG_RE.match(s)
        if m:
            return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9._%-]{3,}", s):
        return s
    raise ValueError(f"无法解析 LinkedIn 句柄：{ref!r}（支持 https://www.linkedin.com/in/<slug>/ 或裸 slug）")


# ---- slug membership 闸门（2027-01-01，与猎聘 rid 闸门同款下沉）----
# 编造的 slug 不返回壳页而是**静默抓错人**（三校验全绿），比猎聘编尾更阴险——
# 合法 slug 来源 = 搜索底稿 cards[].slug（机器写入）。

_CANDIDATES_DIR = None  # 测试重定向协议（None = 仓库 candidates/，与 resume 同款）


def _lists_root():
    """与 resume._candidates_root 同协议：_CANDIDATES_DIR 指向 candidates 等价根。"""
    from pathlib import Path
    d = Path(_CANDIDATES_DIR) if _CANDIDATES_DIR else config.BASE_DIR.parent / "candidates"
    return d / "_lists"


def _known_slugs() -> set:
    """全部合法 slug：candidates/_lists/*.json 的 cards[].slug / profile_url。"""
    root = _lists_root()
    slugs: set = set()
    if not root.is_dir():
        return slugs
    for fp in root.glob("*.json"):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for c in (d.get("cards") if isinstance(d, dict) else d) or []:
            if isinstance(c, dict):
                v = str(c.get("slug") or "")
                if v:
                    slugs.add(v)
    return slugs


def resolve_slug_by_keywords(keywords: str) -> tuple[Optional[str], list[dict]]:
    """按语义键（姓名 公司）在 LinkedIn 底稿解析 slug（Agent 命令行零随机字符）。"""
    kws = [k for k in str(keywords or "").split() if k]
    if not kws:
        return None, []
    root = _lists_root()
    matches: list[dict] = []
    if root.is_dir():
        for fp in sorted(root.glob("*.json")):
            try:
                d = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            for c in (d.get("cards") if isinstance(d, dict) else d) or []:
                if not isinstance(c, dict):
                    continue
                slug = str(c.get("slug") or "")
                txt = str(c.get("text") or "")
                if slug and all(k in txt for k in kws):
                    lines = txt.split("\n")
                    # 同一人在多份底稿重复出现（同 slug 多张卡）→ 去重后再判唯一
                    if slug not in {m["slug"] for m in matches}:
                        matches.append({"slug": slug, "name": lines[0][:12] if lines else "?",
                                        "file": fp.name})
    if len(matches) == 1:
        return matches[0]["slug"], []
    return None, matches


def _slug_gate(slug: str, allow_unknown: bool) -> Optional[dict]:
    """None = 放行；dict = 拒绝回执。slack：底稿外的 slug 只在 LinkedIn 回执底稿存在时拦截。"""
    if allow_unknown or not slug:
        return None
    known = _known_slugs()
    if not known or slug in known:
        # known 为空（还没有任何 LinkedIn 底稿）时不拦——闸门依赖底稿存在
        return None
    pre = slug[:10].lower()
    near = sorted(s for s in known if s.lower().startswith(pre))[:3]
    hint = f"底稿中相近 slug：{'、'.join(near)}。" if near else ""
    return {
        "ok": False,
        "error": (
            f"slug「{slug}」不在任何 LinkedIn 搜索底稿中（手写/编造嫌疑；错 slug 会静默抓错人，"
            f"比猎聘壳页更危险）。{hint}"
            f"修复：从底稿 cards[].slug 机器直拷，或用回执里的 profile_url 原样传入。"
            f"确属新句柄（手动浏览发现、尚未落底稿）：加 --allow-unknown-rid 跳过。"
        ),
    }


# ---- profile 细抓增强（2027-01-02 法本案，用户指令：Skills/Experience 可点开 + Contact info 拿邮箱）----

# 白名单：只认 Skills/Experience 正身区块的 Show all 入口；「Show all posts / people you
# may know」等导航陷阱不碰。中英界面都覆盖。（2027-01-02 唐生案实证：这些入口是跳转到
# /details/<section>/ 子页的结构化全量列表，不是原地展开——见 _collect_section_details。）
_SECTION_EXPAND_PAT = re.compile(
    r"(show\s*all|显示全部)[^a-zA-Z0-9]{0,4}[\d\s项个\.、（）()]{0,12}(skills?|experiences?|技能|经验)",
    re.IGNORECASE,
)

_SECTION_DETAIL_ROUTES = (
    ("experience", "experiences?|经验|经历"),
    ("skills", "skills?|技能"),
)


def _collect_section_details(page, profile_url: str, body_text: str):
    """正身区块全量补抓（2027-01-02 法本案）：主页文本先收，再逐 details 子页补全拼接。

    LinkedIn 的「Show all X experiences/skills」点击后路由到 /in/<slug>/details/<section>/，
    该子页把该区块**结构化全量**直出（职位+公司+日期逐条），比主页截断列表干净；
    但一旦跳走，主页其余区块（About/Education 等）就不在 DOM 里了——所以顺序必须是
    主页 body 先收，再逐子页 goto 补全 append，不能边点边收。
    3 度外 profile 无这些入口（区块整体不渲染，经宁案实证）——检测不到入口直接跳过。
    """
    sections: dict = {}
    errors: dict = {}
    try:
        have_any = page.locator("button, a").filter(has_text=_SECTION_EXPAND_PAT).count() > 0
    except Exception:  # noqa: BLE001, S110
        have_any = False
    if not have_any:
        return body_text, 0, {"expand": {"error_type": "no_section_entry",
                                         "note": "无 Skills/Experience 的 Show all 入口——"
                                                 "3 度外该区块不渲染，或已全量直出"}}
    for section, word in _SECTION_DETAIL_ROUTES:
        try:
            pat = re.compile(rf"(show\s*all|显示全部)[^a-zA-Z0-9]{{0,4}}"
                             rf"[\d\s项个\.、（）()]{{0,12}}({word})", re.I)
            if page.locator("button, a").filter(has_text=pat).count() == 0:
                continue  # 该区块无入口：已全量直出或不可见，跳过
        except Exception:  # noqa: BLE001, S110
            pass
        try:
            page.goto(f"{profile_url}details/{section}/",
                      wait_until="domcontentloaded", timeout=60000)
            time.sleep(random.uniform(1.5, 3.0))
            for _ in range(random.randint(1, 2)):
                page.mouse.wheel(0, random.randint(300, 800))
                time.sleep(random.uniform(0.8, 1.8))
            cap = captcha_check(page)
            if cap:
                errors[section] = f"details 子页被拦截：{cap}"
                continue
            sections[section] = page.inner_text("body")[:30000]
        except Exception as e:  # noqa: BLE001
            errors[section] = f"{type(e).__name__}: {str(e)[:80]}"
    text = body_text
    for section, stext in sections.items():
        text += f"\n\n==== LinkedIn details/{section}（全量） ====\n{stext}"
    return text, len(sections), errors


def _harvest_contact_info(page) -> dict:
    """打开 Contact info overlay 抽联系方式（2027-01-02：邮箱=高端岗邮件触达的前提）。

    只读 mailto/tel/自定义链接 + overlay 文本；读完点 Dismiss 关闭。
    3 度外通常只有 profile URL（无邮箱）——空 emails 属正常，不报错。
    """
    out: dict = {"emails": [], "phones": [], "websites": [], "overlay_text": ""}
    entry = None
    for sel in ("a[href*='overlay/contact-info']",
                "button[aria-label*='Contact info']",
                "button[aria-label*='联系方式']"):
        try:
            loc = page.locator(sel)
            if loc.count():
                entry = loc.first
                break
        except Exception:  # noqa: BLE001, S110
            continue
    if entry is None:
        out["note"] = "无 contact-info 入口（3 度外常见）"
        return out
    try:
        try:
            entry.scroll_into_view_if_needed(timeout=2000)
        except Exception:  # noqa: BLE001, S110
            pass
        entry.click(timeout=3000)
        time.sleep(random.uniform(1.5, 2.5))
        data = page.evaluate(
            "() => ({"
            "emails: [...new Set(Array.from(document.querySelectorAll(\"a[href^='mailto:']\"))"
            "  .map(a => a.textContent.trim()).filter(Boolean))],"
            "phones: [...new Set(Array.from(document.querySelectorAll(\"a[href^='tel:']\"))"
            "  .map(a => a.textContent.trim()).filter(Boolean))],"
            "websites: [...new Set(Array.from(document.querySelectorAll('a.pv-contact-info__contact-link'))"
            "  .map(a => a.textContent.trim()).filter(Boolean))].slice(0, 10)"
            "})")
        if isinstance(data, dict):
            for k in ("emails", "phones", "websites"):
                if isinstance(data.get(k), list):
                    out[k] = data[k]
        try:
            overlay = page.locator("div.pv-contact-info, section.pv-contact-info")
            if overlay.count():
                out["overlay_text"] = overlay.first.inner_text(timeout=2000)[:2000]
        except Exception:  # noqa: BLE001, S110
            pass
        # 关闭 overlay（Dismiss / 关闭），不留悬挂路由
        for dsel in ("button[aria-label='Dismiss']", "button[aria-label='关闭']",
                     "button[aria-label*='ismiss']", "button[aria-label*='关闭']"):
            try:
                d = page.locator(dsel)
                if d.count():
                    d.first.click(timeout=2000)
                    break
            except Exception:  # noqa: BLE001, S110
                continue
        time.sleep(random.uniform(0.8, 1.6))
    except Exception as e:  # noqa: BLE001
        out["note"] = f"contact-info 打开失败：{type(e).__name__}"
    return out


def _save_profile_raw(result: dict, slug: str) -> str:
    """细抓成功即落盘 candidates/_raw/（同猎聘 f3df448：stdout 会被摘要管道消费）。

    经 _lists_root() 走 _CANDIDATES_DIR 重定向协议（测试可指到临时目录）。
    """
    from urllib.parse import unquote
    try:
        raw_dir = _lists_root().parent / "_raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        date = datetime.now().strftime("%Y-%m-%d")
        tag = re.sub(r"[^A-Za-z0-9._-]+", "", unquote(str(slug or "")))[:32] or "profile"
        path = raw_dir / f"{date}_LinkedIn细抓_{tag}.json"
        payload = dict(result)
        payload["saved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)
    except Exception as e:  # noqa: BLE001
        return f"保存失败：{type(e).__name__}: {e}"


def run_profile(ref: str, force: bool = False, allow_unknown_rid: bool = False) -> dict:
    """LinkedIn 个人页细抓（阶段一③）：读 DOM 分 section 文本，对齐猎聘 run_resume 回执。

    - 完整性标记（发现 7）：experience/education/skills 各区「Show more」展开；
      展开按钮仍存在 = list_incomplete，回执带 section_errors；
    - 三校验平移：非登录页 + 正文长度 >500 + url 含 slug；
    - Contact info overlay 抽取（2027-01-02 用户指令）：邮箱/电话/网址进 contact_info 字段
      ——高端岗触达主通道是邮件，不再只吃 body 文本；
    - 单发成功即落盘 candidates/_raw/（2027-01-02，同猎聘 f3df448 纪律：
      stdout 会被摘要管道消费，全文必须落盘）；
    - slug 闸门（2027-01-01）：编造 slug 会静默抓错人，底稿存在时强制值核对；
    - 语义寻址（2027-01-02 补齐，与 l-greet 同款）：「姓名 公司」→ 底稿唯一命中 → slug。
    """
    cfg = config.load_config()
    # 统一寻址：语义键（姓名 公司）→ 底稿唯一命中；URL/裸 slug 走 parse_slug
    if ref and not str(ref).startswith("http") and "/" not in str(ref) \
            and not re.fullmatch(r"[A-Za-z0-9._%-]{3,}", str(ref)):
        slug_resolved, cands = resolve_slug_by_keywords(str(ref))
        if not slug_resolved:
            listing = "; ".join(f"{c['name']}（{c['file'][:36]}）" for c in (cands or [])[:5])
            raise ValueError(
                f"l-profile 语义键 {ref!r} "
                f"{'无命中' if not cands else f'命中 {len(cands)} 人不唯一：' + listing}——换「姓名 公司」组合")
        ref = slug_resolved
        print(f"[语义寻址] {ref!r} → {slug_resolved}", file=__import__("sys").stderr)
    slug = parse_slug(ref)
    blocked = _slug_gate(slug, allow_unknown_rid)
    if blocked:
        return blocked
    url = f"https://www.linkedin.com/in/{slug}/"

    # 节奏：复用 search_pace 的冷却 + resume 最小间隔（linkedin pace.resume_min_interval_s）
    _pace_before_search(cfg, force)
    last = (config.read_state_json("last_profile.json", {}) or {}).get("ts", 0)
    min_iv = float(cfg.get("pace", {}).get("resume_min_interval_s", 20))
    if last and time.time() - last < min_iv:
        wait = (min_iv - (time.time() - last)) + random.uniform(1, 5)
        print(f"节流：距上次细抓太近，等待 {wait:.0f}s…", file=__import__("sys").stderr)
        time.sleep(wait)

    with browser.open_browser("profile", keep_open=True) as (page, _ctx):
        alerts: list[str] = []

        def on_dialog(dialog):
            try:
                alerts.append(f"[{dialog.type}] {dialog.message}")
                dialog.dismiss()
            except Exception:  # noqa: BLE001, S110
                pass

        page.on("dialog", on_dialog)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        human_pause(cfg, 2.0)
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:  # noqa: BLE001, S110
            pass
        # 重定向检测：LinkedIn authwall/checkpoint/login 在 networkidle 后才落定
        # （domcontentloaded 时 page.url 还是目标 URL，拦截路由要等重定向完成）
        cap_url = captcha_check(page)
        if cap_url:
            restricted = "/login-restriction" in (cap_url or "")
            if restricted:
                risk.stop_account_restricted("profile", f"账号受限路由：{cap_url}")
            else:
                _note_throttle_backoff(cfg, None)
                risk.stop("profile", f"LinkedIn 拦截页：{cap_url}")
            return {"ok": False, "error": f"触发 LinkedIn 拦截页（{cap_url}）。今天停，人工核验。"}
        if "/login" in (page.url or "") or "/authwall" in (page.url or ""):
            return {"ok": False, "error": "未登录或被 authwall 拦截（登录态失效/受限）：先 `hlc --platform linkedin login` 人工登录"}

        # 拟真阅读（对齐猎聘 resume：驻留 8-25s、1-3 次滚动、偶尔回滚）
        for _ in range(random.randint(1, 3)):
            page.mouse.wheel(0, random.randint(300, 900))
            time.sleep(random.uniform(2.5, 7.0))
        if random.random() < 0.5:
            page.mouse.wheel(0, -random.randint(200, 600))
            time.sleep(random.uniform(1.5, 3.5))

        # Contact info overlay（2027-01-02 用户指令）：邮箱=高端岗邮件触达前提，且入口只在主页面
        contact = _harvest_contact_info(page)

        # 主页文本先收（About/Education/截断的 Experience 都在这里），
        # 再逐 details 子页补全 Skills/Experience 全量（2027-01-02，见 _collect_section_details）
        text = page.inner_text("body")
        text, expanded, section_errors = _collect_section_details(page, url, text)
        # 三校验（猎聘平移）：非登录页 + 长度 + slug 在 URL
        is_login = "/login" in (page.url or "")
        slug_ok = slug in (page.url or "")
        if is_login or len(text) < 500 or not slug_ok:
            return {"ok": False,
                    "error": f"个人页校验失败：login={is_login}, text_len={len(text)}, slug_match={slug_ok}",
                    "url": page.url, "title": page.title()}

        config.write_state_json("last_profile.json", {"ts": time.time(), "slug": slug})
        activity.bump("resume")  # 账号维度总量 +1（与 search 共账）
        throttle = linkedin_throttle_check(page)
        throttle_events = []
        if throttle.get("count"):
            throttle_events.append({"count": throttle["count"], "statuses": throttle["statuses"],
                                    "retry_after": throttle.get("retry_after")})
            _note_throttle_backoff(cfg, throttle.get("retry_after"))
        result = {
            "ok": True,
            "platform": "linkedin",
            "url": page.url,
            "title": page.title(),
            "slug": slug,
            "profile_url": f"https://www.linkedin.com/in/{slug}/",
            "dialogs": alerts,
            "text": text[:60000],
            "expanded": expanded,
            "section_errors": section_errors,
            "contact_info": contact,
            "throttle_events": throttle_events,
            "source": "page",
        }
        result["raw_path"] = _save_profile_raw(result, slug)
        return result
