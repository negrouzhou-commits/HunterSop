#!/usr/bin/env python3
"""
Hunter Capture — 本地抓取服务

接收浏览器插件发来的页面 Markdown，调用 OpenAI 兼容的 LLM（DeepSeek / 豆包方舟 /
千问百炼 / 自定义）做结构化抽取，保存为候选人档案 Markdown 文件。

未配置 API Key 时（模式 B）：不调用 LLM，改为保存原文 + 生成「待结构化提示包」，
供用户拿到自己的豆包/千问/WorkBuddy 里手动结构化。

用法：
    python3 server.py
配置：
    浏览器打开 http://127.0.0.1:8765/ 即可选择提供商并填写 Key。
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

# 提供商预设（OpenAI 兼容端点）。用户只需选一个 + 填 Key。
PROVIDERS = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
    },
    "doubao": {
        "label": "豆包（火山方舟）",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-pro-32k",
    },
    "qianwen": {
        "label": "千问（阿里百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    "custom": {
        "label": "自定义（OpenAI 兼容）",
        "base_url": "",
        "model": "",
    },
}

RAW_OUTPUT_DIR = "../candidates"


def load_config() -> dict:
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "provider": "deepseek",
        "base_url": "",   # 为空时用 provider 预设
        "model": "",      # 为空时用 provider 预设
        "output_dir": "../candidates",
        "max_input_chars": 150000,
        "save_raw": True,
        "current_case": "",   # 当前案件（案件档案名，含 .md；空=不打标）
    }
    path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    global RAW_OUTPUT_DIR
    RAW_OUTPUT_DIR = cfg.get("output_dir", "../candidates")
    out = cfg["output_dir"]
    if not os.path.isabs(out):
        out = os.path.normpath(os.path.join(BASE_DIR, out))
    cfg["output_dir"] = out
    os.makedirs(out, exist_ok=True)
    return cfg


def load_env_file() -> None:
    """加载 server/.env，显式配置优先，覆盖环境变量。"""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ[key] = val


load_env_file()
CONFIG = load_config()


def get_llm_settings() -> tuple:
    """返回 (base_url, model, api_key)。Key 缺失或 base_url 缺失 → 模式 B（不调 LLM）。"""
    provider = CONFIG.get("provider") or "deepseek"
    preset = PROVIDERS.get(provider, {})
    base_url = (CONFIG.get("base_url") or "").strip() or preset.get("base_url", "")
    model = (CONFIG.get("model") or "").strip() or preset.get("model", "")
    api_key = (
        os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")   # 兼容旧 .env
        or os.environ.get("ANTHROPIC_API_KEY")
        or ""
    ).strip()
    return base_url, model, api_key


def save_config(cfg: dict) -> None:
    """把配置写回 config.json（output_dir 保留相对值，不写本机绝对路径）。"""
    keys = ("host", "port", "provider", "base_url", "model", "max_input_chars", "save_raw")
    out = {k: cfg.get(k) for k in keys}
    out["output_dir"] = RAW_OUTPUT_DIR
    path = os.path.join(BASE_DIR, "config.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


def set_env_key(api_key: str) -> None:
    """把 Key 写入 server/.env（只增改 OPENAI_API_KEY 行，不动其它变量）。"""
    path = os.path.join(BASE_DIR, ".env")
    lines = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    lines = [ln for ln in lines if not ln.strip().startswith("OPENAI_API_KEY=")]
    lines.append(f"OPENAI_API_KEY={api_key}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.environ["OPENAI_API_KEY"] = api_key


# ---------------------------------------------------------------------------
# 结构化输出 Schema
# ---------------------------------------------------------------------------

def _is_str_field(ann) -> bool:
    if ann is str:
        return True
    if get_origin(ann) is Union:
        args = get_args(ann)
        return str in args and type(None) in args
    return False


class _Model(BaseModel):
    # 数字自动转字符串：模型偶尔把「下属人数」等返回成 int，这里兜底成 "8"
    model_config = ConfigDict(coerce_numbers_to_str=True)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data):
        # 模型有时把本该是字符串的字段返回成列表：空的转 None，非空的拼成字符串
        if isinstance(data, dict):
            for name, field in cls.model_fields.items():
                if _is_str_field(field.annotation) and isinstance(data.get(name), list):
                    vals = [str(x) for x in data[name] if x not in (None, "")]
                    data[name] = "、".join(vals) if vals else None
        return data


class Experience(_Model):
    company: str | None = None
    title: str | None = None
    department: str | None = None     # 所在部门
    start_date: str | None = None
    end_date: str | None = None
    team_size: str | None = None      # 下属人数/团队规模
    salary: str | None = None         # 薪资
    highlights: list[str] = Field(default_factory=list)  # 职责与业绩


class Education(_Model):
    school: str | None = None
    degree: str | None = None
    major: str | None = None
    years: str | None = None
    school_tag: str | None = None    # 学校标签：统招/211/985/双一流等


class Project(_Model):
    name: str | None = None
    role: str | None = None
    description: str | None = None
    highlights: list[str] = Field(default_factory=list)


class JobIntention(_Model):
    desired_title: str | None = None   # 期望职位
    desired_city: str | None = None    # 期望城市
    salary: str | None = None          # 期望薪资
    availability: str | None = None    # 到岗时间


class Contact(_Model):
    email: str | None = None
    phone: str | None = None
    wechat: str | None = None
    other: str | None = None


class CandidateProfile(_Model):
    page_type: str = "other"            # candidate | job | company | other
    name: str = ""
    current_title: str | None = None
    current_company: str | None = None
    location: str | None = None
    gender: str | None = None           # 性别
    age: str | None = None              # 年龄
    degree: str | None = None           # 最高学历
    work_years: str | None = None       # 工作年限
    current_salary: str | None = None   # 当前薪资
    job_status: str | None = None       # 求职状态
    summary: str | None = None
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    self_evaluation: str | None = None
    projects: list[Project] = Field(default_factory=list)
    job_intention: JobIntention | None = None
    contact: Contact | None = None
    languages: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class ListEntry(_Model):
    """搜索结果列表页里一个候选人卡片的摘要。"""
    name: str = ""
    title: str | None = None            # 当前职位
    company: str | None = None          # 当前公司
    location: str | None = None         # 城市
    work_years: str | None = None       # 工作年限
    degree: str | None = None           # 学历
    salary: str | None = None           # 薪资（当前或期望，按原文）
    status: str | None = None           # 求职状态/活跃度
    keywords: list[str] = Field(default_factory=list)  # 卡片上的技术/行业关键词
    note: str | None = None             # 一句话亮点或缺口（只基于原文）


class ScreenList(_Model):
    items: list[ListEntry] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "你是一名资深猎头助理。用户会给你一段从网页抓取的 Markdown 正文，"
    "来源可能是候选人的 LinkedIn 主页、简历、职位描述或公司页面。\n\n"
    "请把内容整理成结构化档案。规则：\n"
    "1. 只提取原文中真实出现的信息，严禁编造或猜测；缺失的字段留空（空字符串或空数组），不要用「未知」占位。\n"
    "2. 判断 page_type：candidate（个人信息/简历/LinkedIn 主页）、job（职位描述/招聘）、company（公司主页）、other（其他）。\n"
    "3. name 保留原文写法（英文名或中文名），不要音译、不要加敬称。\n"
    "4. current_title / current_company：候选人当前的职位与公司。优先取页面最顶部标题正下方的职位和公司，其次是时间上最新的一段工作经历（如「至今」的那段）。\n"
    "5. 个人概况（通常出现在简历顶部的概况栏，务必逐项提取）：location 现居地/常驻城市（区别于 job_intention 的期望城市）、gender 性别、age 年龄、degree 最高学历、work_years 工作年限、current_salary 当前薪资、job_status 求职状态。注意概况栏常是连写无空格的，如「男33岁马尔代夫本科工作11年60k·24薪」要拆解出 gender=男、age=33岁、location=马尔代夫、degree=本科、work_years=11年、current_salary=60k·24薪，一项都不能漏。\n"
    "6. summary：用一两句话概括这个人的核心情况，只陈述原文事实（这是你生成的摘要，区别于 self_evaluation）。\n"
    "7. self_evaluation：简历里的「自我评价/个人简介/关于我」部分，尽量保留候选人原文，不要大幅改写或缩写。\n"
    "8. job_intention：求职意向，含 desired_title（期望职位）/desired_city（期望城市）/salary（期望薪资）/availability（到岗时间）。\n"
    "9. experience：按时间倒序（如原文可判断），每条含 company/title/department（所在部门）/start_date/end_date/team_size（下属人数或团队规模）/salary（薪资，如原文出现）/highlights（职责与业绩，用简洁要点转述，不要过度扩写）。\n"
    "10. projects：项目经历（技术岗常见），每条含 name（项目名）/role（担任角色）/description（一句话说明）/highlights（要点）。\n"
    "11. education：每条含 school（学校）/degree（学位）/major（专业）/years（年份）/school_tag（学校标签：统招、211、985、双一流、一本等）。\n"
    "12. contact：对象，含 email/phone/wechat/other 四个字段，只填原文真实出现的联系方式。\n"
    "13. skills 填技能列表；languages 填语言能力（如「英语 CET-6」「日语 N1」）；certifications 填证书（如 PMP、注册会计师）；tags 填行业、职能方向、职级等检索关键词（如 AI、算法、P8），控制在 10 个以内。\n"
    "14. 非 candidate 页面：把职位/公司的关键信息填入相应字段（如 job 的 title/company），并在 summary 中概括。"
)

# 输出约束：要求模型只回 JSON 对象，并给出字段结构（json_object 模式需要提示词里出现 json）
_SCHEMA_JSON = json.dumps(CandidateProfile.model_json_schema(), ensure_ascii=False)
JSON_OUTPUT_INSTRUCTION = (
    "\n\n输出要求：只输出一个 JSON 对象，不要用 markdown 代码块包裹，不要输出任何解释或额外文字。"
    "字段结构如下（缺失字段用空字符串或空数组，严禁编造）：\n" + _SCHEMA_JSON
)

# ---- 搜索结果列表页（粗筛清单）----

LIST_SYSTEM_PROMPT = (
    "你是一名资深猎头助理。用户给你一段从招聘网站「人才搜索结果列表页」抓取的 Markdown，"
    "里面是一批候选人卡片（猎聘 / BOSS 直聘等人才搜索结果）。\n\n"
    "请把每个候选人卡片提取成一条记录。规则：\n"
    "1. 只提取原文真实出现的信息，严禁编造或猜测；缺失字段留空。\n"
    "2. 页面上的筛选器、排序、分页、广告、运营位、功能按钮、平台提示都不是候选人，全部忽略。\n"
    "3. 每条记录的字段：name 姓名（保留原文写法，如「李先生」「张女士」）；title 当前职位；company 当前公司；"
    "location 城市；work_years 工作年限；degree 学历；salary 薪资（当前或期望，按原文标注）；"
    "status 求职状态或活跃度（如有）；keywords 该卡片上出现的技术/行业关键词（最多 6 个）；"
    "note 一句话概括该候选人的亮点或明显缺口（只基于原文，没有可写的就留空）。\n"
    "4. 同一人只保留一条；无法确认是候选人卡片的内容直接跳过。\n"
    "5. 按列表页原有顺序输出，不要排序、不要筛选、不要评价推荐。"
)

_LIST_SCHEMA_JSON = json.dumps(ScreenList.model_json_schema(), ensure_ascii=False)
LIST_JSON_INSTRUCTION = (
    "\n\n输出要求：只输出一个 JSON 对象，不要用 markdown 代码块包裹，不要输出任何解释或额外文字。"
    '结构为 {"items": [...]}，每项字段如下（缺失字段用空字符串或空数组，严禁编造）：\n' + _LIST_SCHEMA_JSON
)


# ---------------------------------------------------------------------------
# 调用 LLM 结构化
# ---------------------------------------------------------------------------

class LLMError(RuntimeError):
    """带类型的 LLM 调用错误，kind ∈ auth|rate|connection|error。"""
    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


def strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*\n?", "", t)
        t = re.sub(r"\n?```\s*$", "", t)
    return t.strip()


def parse_json_lenient(text: str):
    t = strip_fences(text)
    try:
        return json.loads(t, strict=False)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.DOTALL)
        if m:
            return json.loads(m.group(0), strict=False)
        raise


_NOISE_KEYWORDS = ("金领券", "开抢", "已售出", "现在开始聊聊吧", "TA当前在线",
                   "回复快", "查看大图", "举报该简历", "下载简历", "手机查看")
_NOISE_EXACT = {"在线", "未读", "全部", "_2_", "2", "查看大图", "已读"}


def clean_markdown(md: str) -> str:
    """去除招聘网站常见的页面噪音：IM 侧栏、广告、页面目录锚点、无意义 token。"""
    lines = md.split("\n")
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        # 「我的沟通」聊天侧栏及其后内容整段丢弃（出现在正文之后）
        if s == "我的沟通" and i > 15:
            break
        # 纯页面目录锚点行：[语言能力](#resume-detail-...)
        if re.fullmatch(r"\[[^\]]+\]\(#[^)]*\)", s):
            continue
        # 广告 / IM 提示关键词
        if any(k in s for k in _NOISE_KEYWORDS):
            continue
        if s in _NOISE_EXACT:
            continue
        # 无空格的长混合串（token / 乱码），但保留正常短文本
        if re.fullmatch(r"[A-Za-z0-9_\-]{30,}", s):
            continue
        out.append(line)
    return "\n".join(out).strip()


def _chat_completion(messages: list, max_tokens: int = 16000) -> str:
    """调用 OpenAI 兼容 /chat/completions，返回 assistant 文本；失败抛 LLMError。"""
    base_url, model, api_key = get_llm_settings()
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }, ensure_ascii=False).encode("utf-8")

    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise LLMError(f"LLM API 地址只支持 http/https：{url!r}")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {api_key}")

    try:
        with urllib.request.urlopen(req, timeout=180) as resp:  # nosemgrep: dynamic-urllib-use-detected — 上方已强制 http/https scheme
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001, S110
            pass
        if e.code == 401:
            raise LLMError("API Key 无效或未授权（401）。请到 http://127.0.0.1:8765/ 重新配置。", "auth")
        if e.code == 429:
            raise LLMError("LLM 请求被限流（429），请稍后重试。", "rate")
        raise LLMError(f"LLM API 错误 {e.code}：{detail}", "error")
    except urllib.error.URLError as e:
        raise LLMError(f"无法连接 LLM 服务：{getattr(e, 'reason', e)}", "connection")
    except TimeoutError:
        raise LLMError("LLM 请求超时", "connection")

    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise LLMError("LLM 返回格式异常", "error")
    return (text or "").strip()


def structure(markdown: str, max_retries: int = 3) -> CandidateProfile:
    """调用 LLM 结构化；中转接口输出偶发不稳定，解析失败时自动重试。"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT + JSON_OUTPUT_INSTRUCTION},
        {"role": "user", "content": markdown},
    ]
    last_err = None
    for attempt in range(max_retries):
        try:
            text = _chat_completion(messages)
        except LLMError as e:
            if e.kind in ("auth", "rate"):  # 不可重试的错误，直接抛
                raise
            last_err = e
            time.sleep(1.5)
            continue
        if not text:
            last_err = LLMError("LLM 未返回内容", "error")
            time.sleep(1.5)
            continue
        try:
            return CandidateProfile.model_validate(parse_json_lenient(text))
        except ValueError as e:  # JSON 解析或字段校验失败
            last_err = e
            time.sleep(1.5)
            continue
    raise LLMError(f"结构化失败（已重试 {max_retries} 次）：{last_err}", "error")


def structure_list(markdown: str, max_retries: int = 3) -> ScreenList:
    """调用 LLM 把搜索结果列表页解析为粗筛清单；解析失败自动重试。"""
    messages = [
        {"role": "system", "content": LIST_SYSTEM_PROMPT + LIST_JSON_INSTRUCTION},
        {"role": "user", "content": markdown},
    ]
    last_err = None
    for attempt in range(max_retries):
        try:
            text = _chat_completion(messages)
        except LLMError as e:
            if e.kind in ("auth", "rate"):
                raise
            last_err = e
            time.sleep(1.5)
            continue
        if not text:
            last_err = LLMError("LLM 未返回内容", "error")
            time.sleep(1.5)
            continue
        try:
            return ScreenList.model_validate(parse_json_lenient(text))
        except ValueError as e:
            last_err = e
            time.sleep(1.5)
            continue
    raise LLMError(f"列表解析失败（已重试 {max_retries} 次）：{last_err}", "error")


# ---------------------------------------------------------------------------
# 渲染 Markdown 档案 + 文件保存
# ---------------------------------------------------------------------------

def sanitize_filename(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "-", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .-")
    return s[:60] or "未命名"


def render_markdown(p: CandidateProfile, url: str, captured_at: str) -> str:
    label = {"candidate": "候选人", "job": "职位", "company": "公司", "other": "其他"}.get(
        p.page_type, p.page_type
    )
    lines: list[str] = ["---", f"类型: {label}"]
    if p.name:
        lines.append(f"姓名: {p.name}")
    if p.current_title:
        lines.append(f"当前职位: {p.current_title}")
    if p.current_company:
        lines.append(f"当前公司: {p.current_company}")
    if p.location:
        lines.append(f"地点: {p.location}")
    if p.gender:
        lines.append(f"性别: {p.gender}")
    if p.age:
        lines.append(f"年龄: {p.age}")
    if p.degree:
        lines.append(f"学历: {p.degree}")
    if p.work_years:
        lines.append(f"工作年限: {p.work_years}")
    if p.current_salary:
        lines.append(f"当前薪资: {p.current_salary}")
    if p.job_status:
        lines.append(f"求职状态: {p.job_status}")
    lines.append(f"来源: {url}")
    lines.append(f"抓取时间: {captured_at}")
    if p.tags:
        lines.append(f"标签: {', '.join(p.tags)}")
    lines += ["---", ""]

    if p.name and p.current_title:
        lines.append(f"# {p.name} — {p.current_title}")
    elif p.name:
        lines.append(f"# {p.name}")
    else:
        lines.append(f"# {label}档案")
    if p.current_company:
        lines.append("")
        lines.append(f"> 当前公司：{p.current_company}" + (f"　|　{p.location}" if p.location else ""))
    lines.append("")

    if p.summary:
        lines += ["## 摘要", "", p.summary, ""]
    if p.job_intention:
        ji = p.job_intention
        parts = [f"{label}：{val}" for label, val in
                 [("期望职位", ji.desired_title), ("期望城市", ji.desired_city),
                  ("期望薪资", ji.salary), ("到岗时间", ji.availability)] if val]
        if parts:
            lines += ["## 求职意向", ""]
            lines += [f"- {x}" for x in parts]
            lines.append("")
    if p.self_evaluation:
        lines += ["## 自我评价", "", p.self_evaluation, ""]
    if p.experience:
        lines += ["## 工作经历", ""]
        for e in p.experience:
            dates = " — ".join(x for x in [e.start_date, e.end_date] if x)
            head = " / ".join(x for x in [e.title, e.company] if x) or "未标注"
            if dates:
                head += f" ({dates})"
            lines.append(f"### {head}")
            meta = [f"部门：{e.department}" if e.department else "",
                    f"下属：{e.team_size}" if e.team_size else "",
                    f"薪资：{e.salary}" if e.salary else ""]
            meta = [m for m in meta if m]
            if meta:
                lines.append("> " + "　|　".join(meta))
            for h in e.highlights:
                lines.append(f"- {h}")
            lines.append("")
    if p.projects:
        lines += ["## 项目经历", ""]
        for pr in p.projects:
            head = pr.name or "未命名项目"
            if pr.role:
                head += f"（{pr.role}）"
            lines.append(f"### {head}")
            if pr.description:
                lines.append(pr.description)
            for h in pr.highlights:
                lines.append(f"- {h}")
            lines.append("")
    if p.education:
        lines += ["## 教育背景", ""]
        for ed in p.education:
            base = "　".join(x for x in [ed.school, ed.degree, ed.major, ed.years] if x)
            if ed.school_tag:
                base += f"（{ed.school_tag}）"
            lines.append("- " + base)
        lines.append("")
    if p.skills:
        lines += ["## 技能", "", ", ".join(p.skills), ""]
    if p.contact and any([p.contact.email, p.contact.phone, p.contact.wechat, p.contact.other]):
        lines += ["## 联系方式", ""]
        for label, val in [("邮箱", p.contact.email), ("电话", p.contact.phone),
                           ("微信", p.contact.wechat), ("其他", p.contact.other)]:
            if val:
                lines.append(f"- {label}：{val}")
        lines.append("")
    if p.languages or p.certifications:
        lines += ["## 语言与证书", ""]
        if p.languages:
            lines.append("- 语言：" + ", ".join(p.languages))
        if p.certifications:
            lines.append("- 证书：" + ", ".join(p.certifications))
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def build_filename(p: CandidateProfile) -> str:
    ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if p.name:
        base = f"{ts}-{sanitize_filename(p.name)}"
        if p.current_company:
            base += f"-{sanitize_filename(p.current_company)}"
    else:
        base = f"{ts}-{p.page_type or 'other'}"
    return base + ".md"


def _cell(s) -> str:
    """markdown 表格单元格：压平换行、转义竖线。"""
    return str(s or "").replace("\n", " ").replace("|", "｜").strip()


def render_list_markdown(items: list[ListEntry], url: str, captured_at: str) -> str:
    lines = [
        "---",
        "类型: 搜索列表粗筛",
        f"来源: {url}",
        f"抓取时间: {captured_at}",
        f"人数: {len(items)}",
        "---",
        "",
        "# 搜索结果粗筛清单",
        "",
        "| # | 姓名 | 现职位 | 公司 | 城市 | 年限 | 学历 | 薪资 | 关键词 | 备注 |",
        "|--:|:--|:--|:--|:--|:--|:--|:--|:--|:--|",
    ]
    for i, it in enumerate(items, 1):
        lines.append(
            "| " + " | ".join(_cell(x) for x in [
                i, it.name or "?", it.title, it.company, it.location,
                it.work_years, it.degree, it.salary,
                "、".join(it.keywords)[:80], it.note,
            ]) + " |"
        )
    lines += [
        "",
        ("> 用法：把本文件发给 Claude（如「按 XX 案件粗筛这份清单，挑出值得细抓的」），"
        "或人工挑 3–5 人回平台打开详情页细抓。"),
        "",
    ]
    return "\n".join(lines).strip() + "\n"


def build_list_filename(payload: dict) -> str:
    ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    title = sanitize_filename(payload.get("title") or "")[:40]
    base = f"{ts}-列表粗筛" + (f"-{title}" if title else "")
    return base + ".md"


def save_list_file(content: str, filename: str) -> str:
    out = os.path.join(CONFIG["output_dir"], "_lists")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, filename)
    base, ext = os.path.splitext(filename)
    i = 2
    while os.path.exists(path):
        path = os.path.join(out, f"{base}-{i}{ext}")
        i += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def save_file(content: str, filename: str) -> str:
    out = CONFIG["output_dir"]
    path = os.path.join(out, filename)
    base, ext = os.path.splitext(filename)
    i = 2
    while os.path.exists(path):
        path = os.path.join(out, f"{base}-{i}{ext}")
        i += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------

CONFIG_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hunter Capture · 配置</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; max-width: 520px; margin: 40px auto; padding: 0 20px; line-height: 1.6; }
  h1 { font-size: 20px; }
  p.desc { color: #888; font-size: 13px; }
  label { display: block; margin: 14px 0 4px; font-weight: 600; }
  select, input { width: 100%; padding: 9px 10px; font-size: 14px; border: 1px solid #999; border-radius: 6px; box-sizing: border-box; background: transparent; }
  button { margin-top: 18px; padding: 10px 20px; font-size: 15px; border: none; border-radius: 6px; background: #1a7f37; color: #fff; cursor: pointer; }
  #msg { margin-top: 12px; font-weight: 600; }
  .hint { color: #888; font-size: 12px; margin-top: 2px; }
  .ok { color: #1a7f37; } .err { color: #cf222e; }
</style>
</head>
<body>
<h1>Hunter Capture · 模型配置</h1>
<p class="desc">配好 Key 后，抓取会自动结构化；不配也能用，会保存「原文 + 待结构化提示包」。</p>

<label>模型提供商</label>
<select id="provider">
  <option value="deepseek">DeepSeek</option>
  <option value="doubao">豆包（火山方舟）</option>
  <option value="qianwen">千问（阿里百炼）</option>
  <option value="custom">自定义（OpenAI 兼容）</option>
</select>

<div id="customBox" style="display:none">
  <label>Base URL</label>
  <input id="base_url" placeholder="https://api.example.com/v1">
  <label>模型名</label>
  <input id="model" placeholder="如 deepseek-chat / gpt-4o-mini">
</div>

<label>API Key</label>
<input id="api_key" type="password" placeholder="sk-..." autocomplete="off">
<div class="hint">留空表示不修改已保存的 Key</div>

<button id="save">保存</button>
<div id="msg"></div>

<script>
const provider = document.getElementById('provider');
const customBox = document.getElementById('customBox');
const baseUrl = document.getElementById('base_url');
const model = document.getElementById('model');
const apiKey = document.getElementById('api_key');
const msg = document.getElementById('msg');

function toggleCustom() {
  customBox.style.display = provider.value === 'custom' ? 'block' : 'none';
}
provider.addEventListener('change', toggleCustom);

async function load() {
  try {
    const r = await fetch('/api/config');
    const c = await r.json();
    provider.value = c.provider || 'deepseek';
    baseUrl.value = c.base_url || '';
    model.value = c.model || '';
    apiKey.placeholder = c.has_key ? '已配置（留空则不修改）' : 'sk-...';
    toggleCustom();
  } catch (e) { msg.textContent = '读取配置失败：' + e.message; msg.className = 'err'; }
}

document.getElementById('save').addEventListener('click', async () => {
  msg.textContent = '保存中…'; msg.className = '';
  try {
    const r = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        provider: provider.value,
        base_url: baseUrl.value.trim(),
        model: model.value.trim(),
        api_key: apiKey.value.trim(),
      }),
    });
    const c = await r.json();
    if (c.ok) { msg.textContent = '已保存 ✓'; msg.className = 'ok'; apiKey.value = ''; load(); }
    else { msg.textContent = c.error || '保存失败'; msg.className = 'err'; }
  } catch (e) { msg.textContent = '保存失败：' + e.message; msg.className = 'err'; }
});

load();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "HunterCapture/2.0"

    def _send_json(self, obj: dict, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 客户端提前断开（文件已保存），忽略

    def _send_html(self, html: str):
        body = html.encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.end_headers()

    def _config_view(self) -> dict:
        _, model, api_key = get_llm_settings()
        return {
            "provider": CONFIG.get("provider", "deepseek"),
            "base_url": CONFIG.get("base_url", ""),
            "model": CONFIG.get("model", ""),
            "effective_model": model,
            "has_key": bool(api_key),
        }

    def do_GET(self):
        if self.path == "/health":
            _, model, api_key = get_llm_settings()
            return self._send_json({
                "ok": True,
                "provider": CONFIG.get("provider"),
                "model": model,
                "has_key": bool(api_key),
                "output_dir": CONFIG["output_dir"],
            })
        if self.path == "/api/config":
            return self._send_json(self._config_view())
        if self.path in ("/", "/config"):
            return self._send_html(CONFIG_HTML)
        return self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path == "/api/config":
            return self._handle_config_save()
        if self.path != "/capture":
            return self._send_json({"error": "not found"}, 404)

        payload: dict = {}
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return self._send_json({"error": "无法解析请求 JSON"}, 400)

        markdown = (payload.get("markdown") or "").strip()
        url = payload.get("url") or ""
        if not markdown:
            return self._send_json({"error": "页面内容为空，可能该页未加载完成或不可抓取"}, 400)

        max_chars = int(CONFIG["max_input_chars"])
        truncated = len(markdown) > max_chars
        raw_markdown = markdown[:max_chars]
        cleaned = clean_markdown(raw_markdown)

        # 列表粗筛模式：搜索结果列表页 → 一张粗筛表，存 candidates/_lists/
        if (payload.get("mode") or "").strip() == "list":
            return self._handle_capture_list(payload, raw_markdown, cleaned, url, truncated)

        base_url, _model, api_key = get_llm_settings()
        if not api_key or not base_url:
            # 模式 B：未配置 Key → 存原文 + 待结构化提示包，不调 LLM
            raw_path = self._save_raw(payload, raw_markdown)
            prompt_path = self._save_prompt_package(payload, cleaned, raw_path)
            print(f"[Hunter] 未配置 Key，仅存原文 {os.path.basename(raw_path)}")
            return self._send_json({
                "ok": True,
                "mode": "raw",
                "message": "未配置 API Key，已保存原文与「待结构化提示包」",
                "raw_path": raw_path,
                "prompt_path": prompt_path,
                "filename": os.path.basename(prompt_path),
                "truncated": truncated,
            })

        try:
            profile = structure(cleaned)
        except LLMError as e:
            raw_path = self._save_raw(payload, raw_markdown)
            status = {"auth": 401, "rate": 429, "connection": 502}.get(e.kind, 500)
            return self._send_json({"error": str(e), "raw_path": raw_path}, status)
        except Exception as e:  # noqa: BLE001
            return self._send_json({"error": f"结构化失败: {e}"}, 500)

        captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        content = render_markdown(profile, url, captured_at)
        filename = build_filename(profile)
        path = save_file(content, filename)
        if CONFIG.get("save_raw"):
            self._save_raw(payload, raw_markdown)
        print(f"[Hunter] 已保存 {filename}  ({profile.page_type})")
        return self._send_json({
            "ok": True,
            "mode": "structured",
            "filename": filename,
            "path": path,
            "name": profile.name,
            "page_type": profile.page_type,
            "truncated": truncated,
        })

    def _handle_capture_list(self, payload: dict, raw_markdown: str, cleaned: str, url: str, truncated: bool):
        """搜索结果列表页 → LLM 解析为粗筛清单 → 存 candidates/_lists/。"""
        base_url, _model, api_key = get_llm_settings()
        if not api_key or not base_url:
            raw_path = self._save_raw(payload, raw_markdown)
            print(f"[Hunter] 未配置 Key，列表模式仅存原文 {os.path.basename(raw_path)}")
            return self._send_json({
                "ok": True,
                "mode": "raw",
                "message": "未配置 API Key，已保存列表页原文；把该文件发给 Claude 即可粗筛",
                "raw_path": raw_path,
                "truncated": truncated,
            })
        try:
            screen = structure_list(cleaned)
        except LLMError as e:
            raw_path = self._save_raw(payload, raw_markdown)
            status = {"auth": 401, "rate": 429, "connection": 502}.get(e.kind, 500)
            return self._send_json({"error": str(e), "raw_path": raw_path}, status)
        except Exception as e:  # noqa: BLE001
            return self._send_json({"error": f"列表解析失败: {e}"}, 500)

        captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        content = render_list_markdown(screen.items, url, captured_at)
        filename = build_list_filename(payload)
        path = save_list_file(content, filename)
        if CONFIG.get("save_raw"):
            self._save_raw(payload, raw_markdown)
        print(f"[Hunter] 已保存粗筛清单 {filename}  ({len(screen.items)} 人)")
        return self._send_json({
            "ok": True,
            "mode": "list",
            "filename": filename,
            "path": path,
            "count": len(screen.items),
            "truncated": truncated,
        })

    def _handle_config_save(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return self._send_json({"error": "无法解析请求 JSON"}, 400)

        provider = (data.get("provider") or "").strip() or "deepseek"
        if provider not in PROVIDERS:
            provider = "custom"
        base_url = (data.get("base_url") or "").strip()
        model = (data.get("model") or "").strip()
        api_key = (data.get("api_key") or "").strip()

        CONFIG["provider"] = provider
        CONFIG["base_url"] = base_url
        CONFIG["model"] = model
        save_config(CONFIG)
        if api_key:
            set_env_key(api_key)

        print(f"[Hunter] 配置已更新 provider={provider} model={model or '(预设)'} key={'已设置' if api_key else '未改'}")
        return self._send_json({"ok": True, **self._config_view()})

    def _save_raw(self, payload: dict, markdown: str) -> str:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        title = sanitize_filename(payload.get("title") or "page")[:40]
        raw_dir = os.path.join(CONFIG["output_dir"], "_raw")
        os.makedirs(raw_dir, exist_ok=True)
        filename = f"{ts}_{title}.md"
        path = os.path.join(raw_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"<!-- 原始抓取 -->\n\nURL: {payload.get('url', '')}\n\n{markdown}\n")
        return path

    def _save_prompt_package(self, payload: dict, cleaned: str, raw_path: str) -> str:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        title = sanitize_filename(payload.get("title") or "page")[:40]
        raw_dir = os.path.join(CONFIG["output_dir"], "_raw")
        os.makedirs(raw_dir, exist_ok=True)
        filename = f"{ts}_{title}_待结构化.md"
        path = os.path.join(raw_dir, filename)
        out_name = os.path.splitext(os.path.basename(raw_path))[0] + "-结构化.md"
        out_path = os.path.join(CONFIG["output_dir"], out_name)
        chat_instruction = (
            "请把「--- 原文 ---」之后的内容，整理成一份候选人结构化档案，用 Markdown 输出，格式如下：\n\n"
            "# 姓名 — 当前职位\n"
            "## 摘要\n"
            "## 求职意向（如有）\n"
            "## 自我评价（如有）\n"
            "## 工作经历（公司/职位/起止时间 + 业绩要点，按时间倒序）\n"
            "## 项目经历（如有）\n"
            "## 教育背景\n"
            "## 技能\n"
            "## 语言与证书（如有）\n"
            "## 联系方式（如有）\n\n"
            "规则：只提取原文真实信息，缺失留空，绝不编造；姓名保留原文写法。"
        )
        wb_instruction = (
            f"读取文件 {raw_path}，把它整理成候选人结构化档案（Markdown），"
            f"保存为 {out_path}。只提取原文真实信息，缺失留空，不要编造。"
        )
        content = (
            "# 待结构化：候选人原文\n\n"
            "本次未配置 LLM Key，只保存了原文。两种方式把它变成档案：\n\n"
            "## 方式一：粘贴到任意 AI 聊天窗（豆包 / 千问 / WorkBuddy 都行）\n\n"
            "复制下面「--- 原文 ---」整段，粘贴发送即可（指令已含输出格式）。\n\n"
            + chat_instruction
            + "\n\n--- 原文 ---\n\n"
            + cleaned
            + "\n\n"
            "## 方式二：让 WorkBuddy 直接读文件（省去复制粘贴）\n\n"
            "把下面这句话发给 WorkBuddy：\n\n"
            + wb_instruction
            + "\n"
        )
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def log_message(self, fmt, *args):  # 记录请求，便于排查
        print(f"[Hunter] {self.command} {self.path}  <- {self.client_address[0]}")


def main():
    if sys.platform == "win32":
        # Windows 下用 pythonw 无控制台启动时，把输出写入日志文件
        try:
            logf = open(os.path.join(BASE_DIR, "service.log"), "a", encoding="utf-8", buffering=1)  # noqa: SIM115  # 存活到进程结束的 stdout 重定向
            sys.stdout = sys.stderr = logf
        except Exception:  # noqa: BLE001, S110
            pass
    try:
        sys.stdout.reconfigure(line_buffering=True)  # 重定向到文件时也即时输出日志
    except Exception:  # noqa: BLE001, S110
        pass
    host = CONFIG["host"]
    port = int(CONFIG["port"])
    httpd = ThreadingHTTPServer((host, port), Handler)
    _base_url, model, api_key = get_llm_settings()
    key_status = "已配置" if api_key else "未配置（仅存原文）"
    print(f"[Hunter] 服务已启动  http://{host}:{port}")
    print(f"[Hunter] 模型: {model}   Key: {key_status}   输出目录: {CONFIG['output_dir']}")
    print(f"[Hunter] 配置页面: http://{host}:{port}/")
    print("[Hunter] 等待浏览器插件抓取… (Ctrl+C 退出)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[Hunter] 已停止")


if __name__ == "__main__":
    main()
