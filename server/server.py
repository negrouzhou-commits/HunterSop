#!/usr/bin/env python3
"""
Hunter Capture — 本地抓取服务

接收浏览器插件发来的页面 Markdown，调用 Claude 做结构化抽取，
保存为候选人档案 Markdown 文件。

用法：
    python3 server.py
"""

import json
import os
import re
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List, Optional, Union, get_args, get_origin

import anthropic
from pydantic import BaseModel, ConfigDict, Field, model_validator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

def load_config() -> dict:
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "model": "claude-opus-5-5",
        "output_dir": "../candidates",
        "max_input_chars": 150000,
        "save_raw": True,
    }
    path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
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
# 零参构造：读取 ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / ANTHROPIC_BASE_URL
CLIENT = anthropic.Anthropic()


# ---------------------------------------------------------------------------
# 结构化输出 Schema（Claude 按此返回 JSON）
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
    company: Optional[str] = None
    title: Optional[str] = None
    department: Optional[str] = None     # 所在部门
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    team_size: Optional[str] = None      # 下属人数/团队规模
    salary: Optional[str] = None         # 薪资
    highlights: List[str] = Field(default_factory=list)  # 职责与业绩


class Education(_Model):
    school: Optional[str] = None
    degree: Optional[str] = None
    major: Optional[str] = None
    years: Optional[str] = None
    school_tag: Optional[str] = None    # 学校标签：统招/211/985/双一流等


class Project(_Model):
    name: Optional[str] = None
    role: Optional[str] = None
    description: Optional[str] = None
    highlights: List[str] = Field(default_factory=list)


class JobIntention(_Model):
    desired_title: Optional[str] = None   # 期望职位
    desired_city: Optional[str] = None    # 期望城市
    salary: Optional[str] = None          # 期望薪资
    availability: Optional[str] = None    # 到岗时间


class Contact(_Model):
    email: Optional[str] = None
    phone: Optional[str] = None
    wechat: Optional[str] = None
    other: Optional[str] = None


class CandidateProfile(_Model):
    page_type: str = "other"            # candidate | job | company | other
    name: str = ""
    current_title: Optional[str] = None
    current_company: Optional[str] = None
    location: Optional[str] = None
    gender: Optional[str] = None           # 性别
    age: Optional[str] = None              # 年龄
    degree: Optional[str] = None           # 最高学历
    work_years: Optional[str] = None       # 工作年限
    current_salary: Optional[str] = None   # 当前薪资
    job_status: Optional[str] = None       # 求职状态
    summary: Optional[str] = None
    experience: List[Experience] = Field(default_factory=list)
    education: List[Education] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    self_evaluation: Optional[str] = None
    projects: List[Project] = Field(default_factory=list)
    job_intention: Optional[JobIntention] = None
    contact: Optional[Contact] = None
    languages: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)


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


# ---------------------------------------------------------------------------
# 调用 Claude 结构化
# ---------------------------------------------------------------------------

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


def structure(markdown: str, max_retries: int = 3) -> CandidateProfile:
    """调用模型结构化；中转接口输出偶发不稳定，解析失败时自动重试。"""
    last_err = None
    for attempt in range(max_retries):
        resp = CLIENT.messages.create(
            model=CONFIG["model"],
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": markdown}],
            output_config={
                "format": {
                    "type": "json_schema",
                    "schema": CandidateProfile.model_json_schema(),
                }
            },
        )
        if getattr(resp, "stop_reason", None) == "refusal":
            raise RuntimeError("模型出于安全原因拒绝了该请求")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        if not text.strip():
            last_err = RuntimeError(f"模型未返回内容（第 {attempt + 1} 次）")
            time.sleep(1.5)
            continue
        try:
            return CandidateProfile.model_validate(parse_json_lenient(text))
        except ValueError as e:  # JSON 解析或字段校验失败
            last_err = e
            time.sleep(1.5)
            continue
    raise RuntimeError(f"结构化失败（已重试 {max_retries} 次）: {last_err}")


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
    lines: List[str] = ["---", f"类型: {label}"]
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

class Handler(BaseHTTPRequestHandler):
    server_version = "HunterCapture/1.0"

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

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            self._send_json({"ok": True, "model": CONFIG["model"], "output_dir": CONFIG["output_dir"]})
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/capture":
            return self._send_json({"error": "not found"}, 404)

        payload: dict = {}
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return self._send_json({"error": "无法解析请求 JSON"}, 400)

        markdown = (payload.get("markdown") or "").strip()
        url = payload.get("url") or ""
        if not markdown:
            return self._send_json({"error": "页面内容为空，可能该页未加载完成或不可抓取"}, 400)

        max_chars = int(CONFIG["max_input_chars"])
        truncated = len(markdown) > max_chars
        raw_markdown = markdown[:max_chars]
        cleaned = clean_markdown(raw_markdown)

        try:
            profile = structure(cleaned)
        except anthropic.AuthenticationError:
            raw_path = self._save_raw(payload, markdown)
            return self._send_json(
                {"error": f"Claude 认证失败：未找到 API 凭据。请设置 ANTHROPIC_API_KEY 后重试。原始内容已暂存：{raw_path}"},
                500,
            )
        except anthropic.RateLimitError:
            return self._send_json({"error": "Claude 请求被限流，请稍后重试"}, 429)
        except anthropic.APIStatusError as e:
            return self._send_json({"error": f"Claude API 错误 {e.status_code}: {e.message}"}, 502)
        except anthropic.APIConnectionError:
            return self._send_json({"error": "无法连接 Claude API，请检查网络"}, 502)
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
            "filename": filename,
            "path": path,
            "name": profile.name,
            "page_type": profile.page_type,
            "truncated": truncated,
        })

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

    def log_message(self, fmt, *args):  # 记录请求，便于排查
        print(f"[Hunter] {self.command} {self.path}  <- {self.client_address[0]}")


def main():
    if sys.platform == "win32":
        # Windows 下用 pythonw 无控制台启动时，把输出写入日志文件
        try:
            logf = open(os.path.join(BASE_DIR, "service.log"), "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = logf
        except Exception:
            pass
    try:
        sys.stdout.reconfigure(line_buffering=True)  # 重定向到文件时也即时输出日志
    except Exception:
        pass
    host = CONFIG["host"]
    port = int(CONFIG["port"])
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"[Hunter] 服务已启动  http://{host}:{port}")
    print(f"[Hunter] 模型: {CONFIG['model']}   输出目录: {CONFIG['output_dir']}")
    print("[Hunter] 等待浏览器插件抓取… (Ctrl+C 退出)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[Hunter] 已停止")


if __name__ == "__main__":
    main()
