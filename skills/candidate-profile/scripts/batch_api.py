#!/usr/bin/env python3
"""candidate-profile 批量脚本：把简历文件结构化成候选人档案 Markdown。

用法：
    python3 batch_api.py <文件或目录> [--out 输出目录] [--model 模型]

依赖：pip install -r requirements.txt（anthropic, pydantic, pypdf）
DOCX 使用 macOS 自带 textutil，无需额外包。
凭据：ANTHROPIC_API_KEY，或 ANTHROPIC_BASE_URL + ANTHROPIC_AUTH_TOKEN（兼容中转）。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from typing import Union, get_args, get_origin

import anthropic
from pydantic import BaseModel, ConfigDict, Field, model_validator

MODEL = os.environ.get("CANDIDATE_PROFILE_MODEL", "claude-opus-5-5")
SUPPORTED = {".pdf", ".docx", ".md", ".txt"}


# --------------------------------------------------------------------------
# 字段定义（与 Hunter/server/server.py 保持一致）
# --------------------------------------------------------------------------

def _is_str_field(ann) -> bool:
    if ann is str:
        return True
    # 2026-12-31 三环案 A75 终因：py3.10+ 的 `str | None` 是 types.UnionType，
    # get_origin 返回它而非 typing.Union——旧判定从没对可选 str 字段生效过，
    # school_tag:['统招','985','211'] 这类列表变形一直靠模型重试碰运气绕过
    import types as _types
    if get_origin(ann) in (Union, _types.UnionType):
        return str in get_args(ann) and type(None) in get_args(ann)
    return False


class _Model(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data):
        if isinstance(data, dict):
            for name, field in cls.model_fields.items():
                v = data.get(name)
                if _is_str_field(field.annotation) and isinstance(v, list):
                    vals = [str(x) for x in v if x not in (None, "")]
                    data[name] = "、".join(vals) if vals else None
                # 2026-12-31 三环案 A50/A75 修：模型偶发的「单对象↔列表」互换变形。
                # 先判定字段自身是不是 list 类型（含 Optional 包裹）：
                import typing
                def _expects_list(ann):
                    args = [ann] + list(typing.get_args(ann))
                    return any(typing.get_origin(a) is list for a in args if a is not None)
                if _is_str_field(field.annotation) or not _expects_list(field.annotation):
                    pass  # str 字段已在上面处理；单对象字段走下面的解包
                elif isinstance(v, dict):
                    data[name] = [v]  # list 字段收到单个 dict（education: {...}）→ 包裹
                if (not _is_str_field(field.annotation)
                        and not _expects_list(field.annotation)
                        and isinstance(data.get(name), list)
                        and len(data[name]) >= 1
                        and all(isinstance(x, dict) for x in data[name])):
                    # 单对象字段（job_intention）被包成列表 → 取第一个
                    data[name] = data[name][0]
        return data


class Experience(_Model):
    company: str | None = None
    title: str | None = None
    department: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    team_size: str | None = None
    salary: str | None = None
    highlights: list[str] = Field(default_factory=list)


class Project(_Model):
    name: str | None = None
    role: str | None = None
    description: str | None = None
    highlights: list[str] = Field(default_factory=list)


class Education(_Model):
    school: str | None = None
    degree: str | None = None
    major: str | None = None
    years: str | None = None
    school_tag: str | None = None


class JobIntention(_Model):
    desired_title: str | None = None
    desired_city: str | None = None
    salary: str | None = None
    availability: str | None = None


class Contact(_Model):
    email: str | None = None
    phone: str | None = None
    wechat: str | None = None
    other: str | None = None


class CandidateProfile(_Model):
    page_type: str = "other"
    name: str = ""
    current_title: str | None = None
    current_company: str | None = None
    location: str | None = None
    gender: str | None = None
    age: str | None = None
    degree: str | None = None
    work_years: str | None = None
    current_salary: str | None = None
    job_status: str | None = None
    summary: str | None = None
    self_evaluation: str | None = None
    job_intention: JobIntention | None = None
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    contact: Contact | None = None


SYSTEM_PROMPT = (
    "你是一名资深猎头助理。用户会给你一段从网页或简历文件得到的 Markdown 文本，"
    "来源可能是候选人的 LinkedIn 主页、中文简历、职位描述或公司页面。\n\n"
    "请把内容整理成结构化档案。规则：\n"
    "1. 只提取原文中真实出现的信息，严禁编造或猜测；缺失的字段留空（空字符串或空数组），不要用「未知」占位。\n"
    "2. 判断 page_type：candidate（个人信息/简历/LinkedIn 主页）、job（职位描述/招聘）、company（公司主页）、other（其他）。\n"
    "3. name 保留原文写法（英文名或中文名），不要音译、不要加敬称。\n"
    "4. current_title / current_company：候选人当前的职位与公司。优先取页面最顶部标题正下方的职位和公司，其次是时间上最新的一段工作经历（如「至今」的那段）。\n"
    "5. 个人概况（通常在简历顶部的概况栏，务必逐项提取）：location 现居地/常驻城市（区别于 job_intention 的期望城市）、gender 性别、age 年龄、degree 最高学历、work_years 工作年限、current_salary 当前薪资、job_status 求职状态。注意概况栏常是连写无空格的，如「男33岁马尔代夫本科工作11年60k·24薪」要拆解出 gender=男、age=33岁、location=马尔代夫、degree=本科、work_years=11年、current_salary=60k·24薪，一项都不能漏。\n"
    "6. summary：用一两句话概括这个人的核心情况，只陈述原文事实（这是你生成的摘要，区别于 self_evaluation）。\n"
    "7. self_evaluation：简历里的「自我评价/个人简介/关于我」部分，尽量保留候选人原文，不要大幅改写或缩写。\n"
    "8. job_intention：求职意向，含 desired_title（期望职位）/desired_city（期望城市）/salary（期望薪资）/availability（到岗时间）。\n"
    "9. experience：按时间倒序（如原文可判断），每条含 company/title/department（所在部门）/start_date/end_date/team_size（下属人数或团队规模）/salary（薪资，如原文出现）/highlights（职责与业绩，用简洁要点转述，不要过度扩写）。\n"
    "10. projects：项目经历，每条含 name（项目名）/role（担任角色）/description（一句话说明）/highlights（要点）。\n"
    "11. education：每条含 school（学校）/degree（学位）/major（专业）/years（年份）/school_tag（学校标签：统招、211、985、双一流、一本等，必须来自原文）。\n"
    "12. contact：对象，含 email/phone/wechat/other 四个字段，只填原文真实出现的联系方式。\n"
    "13. skills 填技能列表；languages 填语言能力（如「英语 CET-6」「日语 N1」）；certifications 填证书；tags 填行业、职能方向、职级等检索关键词，控制在 10 个以内。\n"
    "14. 非 candidate 页面：把职位/公司的关键信息填入相应字段（如 job 的 title/company），并在 summary 中概括。"
)


# --------------------------------------------------------------------------
# 读文件 / 结构化 / 渲染
# --------------------------------------------------------------------------

def read_source(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        r = subprocess.run(["textutil", "-convert", "txt", "-stdout", path],
                           capture_output=True, text=True, check=False)
        if r.returncode != 0:
            raise RuntimeError(f"textutil 转换失败: {r.stderr.strip()}")
        return r.stdout
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(path)
        return "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def parse_json_lenient(text: str):
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*\n?", "", t)
        t = re.sub(r"\n?```\s*$", "", t).strip()
    try:
        # strict=False 允许字符串内出现裸换行等控制字符（兼容中转接口的宽松输出）
        return json.loads(t, strict=False)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.DOTALL)
        if m:
            return json.loads(m.group(0), strict=False)
        raise


def structure(client, text: str, max_retries: int = 3) -> CandidateProfile:
    """调用模型结构化；中转接口输出偶发不稳定，解析失败时自动重试。"""
    last_err = None
    for attempt in range(max_retries):
        resp = client.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": text}],
            output_config={"format": {"type": "json_schema",
                                      "schema": CandidateProfile.model_json_schema()}},
        )
        if getattr(resp, "stop_reason", None) == "refusal":
            raise RuntimeError("模型拒绝处理该内容")
        out = next((b.text for b in resp.content if b.type == "text"), "")
        if not out.strip():
            last_err = RuntimeError(f"模型未返回内容（第 {attempt + 1} 次）")
            time.sleep(1.5)
            continue
        try:
            return CandidateProfile.model_validate(parse_json_lenient(out))
        except ValueError as e:  # JSON 解析或校验失败
            last_err = e
            time.sleep(1.5)
            continue
    raise RuntimeError(f"结构化失败（已重试 {max_retries} 次）: {last_err}")


def _sanitize(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "-", s or "")
    return re.sub(r"\s+", " ", s).strip(" .-")[:60] or "未命名"


def render(p: CandidateProfile, source: str, ts: str) -> str:
    label = {"candidate": "候选人", "job": "职位", "company": "公司", "other": "其他"}.get(
        p.page_type, p.page_type)
    L = ["---", f"类型: {label}"]
    for k, v in [("姓名", p.name), ("当前职位", p.current_title), ("当前公司", p.current_company),
                 ("地点", p.location), ("性别", p.gender), ("年龄", p.age), ("学历", p.degree),
                 ("工作年限", p.work_years), ("当前薪资", p.current_salary), ("求职状态", p.job_status)]:
        if v:
            L.append(f"{k}: {v}")
    L += [f"来源: {source}", f"抓取时间: {ts}"]
    if p.tags:
        L.append(f"标签: {', '.join(p.tags)}")
    L += ["---", ""]
    title = p.name or label
    if p.name and p.current_title:
        title = f"{p.name} — {p.current_title}"
    L.append(f"# {title}")
    if p.current_company:
        L += ["", f"> 当前公司：{p.current_company}" + (f"　|　{p.location}" if p.location else "")]
    L.append("")
    if p.summary:
        L += ["## 摘要", "", p.summary, ""]
    if p.job_intention:
        ji = p.job_intention
        parts = [f"{a}：{b}" for a, b in [("期望职位", ji.desired_title), ("期望城市", ji.desired_city),
                                          ("期望薪资", ji.salary), ("到岗时间", ji.availability)] if b]
        if parts:
            L += ["## 求职意向", ""] + [f"- {x}" for x in parts] + [""]
    if p.self_evaluation:
        L += ["## 自我评价", "", p.self_evaluation, ""]
    if p.experience:
        L += ["## 工作经历", ""]
        for e in p.experience:
            dates = " — ".join(x for x in [e.start_date, e.end_date] if x)
            head = " / ".join(x for x in [e.title, e.company] if x) or "未标注"
            if dates:
                head += f" ({dates})"
            L.append(f"### {head}")
            meta = [f"{a}：{b}" for a, b in [("部门", e.department), ("下属", e.team_size), ("薪资", e.salary)] if b]
            if meta:
                L.append("> " + "　|　".join(meta))
            L += [f"- {h}" for h in e.highlights] + [""]
    if p.projects:
        L += ["## 项目经历", ""]
        for pr in p.projects:
            head = pr.name or "未命名项目"
            if pr.role:
                head += f"（{pr.role}）"
            L.append(f"### {head}")
            if pr.description:
                L.append(pr.description)
            L += [f"- {h}" for h in pr.highlights] + [""]
    if p.education:
        L += ["## 教育背景", ""]
        for ed in p.education:
            base = "　".join(x for x in [ed.school, ed.degree, ed.major, ed.years] if x)
            if ed.school_tag:
                base += f"（{ed.school_tag}）"
            L.append(f"- {base}")
        L.append("")
    if p.skills:
        L += ["## 技能", "", ", ".join(p.skills), ""]
    if p.contact and any([p.contact.email, p.contact.phone, p.contact.wechat, p.contact.other]):
        L += ["## 联系方式", ""]
        L += [f"- {a}：{b}" for a, b in [("邮箱", p.contact.email), ("电话", p.contact.phone),
                                         ("微信", p.contact.wechat), ("其他", p.contact.other)] if b]
        L.append("")
    if p.languages or p.certifications:
        L += ["## 语言与证书", ""]
        if p.languages:
            L.append("- 语言：" + ", ".join(p.languages))
        if p.certifications:
            L.append("- 证书：" + ", ".join(p.certifications))
        L.append("")
    return "\n".join(L).strip() + "\n"


def build_filename(p: CandidateProfile, ts_compact: str) -> str:
    if p.name:
        base = f"{ts_compact}-{_sanitize(p.name)}"
        if p.current_company:
            base += f"-{_sanitize(p.current_company)}"
    else:
        base = f"{ts_compact}-{p.page_type or 'other'}"
    return base + ".md"


def save(out_dir: str, content: str, filename: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)
    base, ext = os.path.splitext(filename)
    i = 2
    while os.path.exists(path):
        path = os.path.join(out_dir, f"{base}-{i}{ext}")
        i += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def iter_files(target: str):
    if os.path.isfile(target):
        yield target
        return
    for root, _, files in os.walk(target):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in SUPPORTED:
                yield os.path.join(root, fn)


def main():
    global MODEL
    ap = argparse.ArgumentParser(description="批量把简历文件结构化成候选人档案 Markdown")
    ap.add_argument("target", help="文件或目录")
    ap.add_argument("--out", default="candidates", help="输出目录（默认 candidates/）")
    ap.add_argument("--model", default=MODEL, help=f"模型（默认 {MODEL}）")
    ap.add_argument("--rid", default=None, help="猎聘 res_id_encode，写入 frontmatter（供断点续跑判定）")
    ap.add_argument("--timeout", type=int, default=120,
                    help="单请求客户端超时秒（默认 120；思考型模型/长简历建议 400+。"
                         "2026-12-30 三环案 A11 修：profile_runner 的 --timeout 此前未透传到这里，"
                         "写死 120 导致长简历必死「Request timed out after 120s」）")
    args = ap.parse_args()

    MODEL = args.model

    client = anthropic.Anthropic(timeout=args.timeout, max_retries=1)  # 2026-12-25: 默认 600s×3 重试会挂死 30 分钟（车泰斗私域案实测）
    files = list(iter_files(args.target))
    if not files:
        print("没有找到可处理的文件（支持 .pdf/.docx/.md/.txt）", file=sys.stderr)
        sys.exit(1)

    print(f"共 {len(files)} 个文件，输出到 {args.out}/")
    ok = fail = 0
    for path in files:
        try:
            text = read_source(path)
            if not text.strip():
                print(f"  跳过（空内容）: {path}")
                continue
            profile = structure(client, text)
            ts = datetime.now()
            content = render(profile, os.path.abspath(path), ts.strftime("%Y-%m-%d %H:%M:%S"))
            # 2026-12-27：frontmatter 注入 res_id_encode（若 --rid 提供），
            # 让 pd151_postprocess.py 的断点续跑判定能识别已结构化文件，避免重复处理
            if args.rid and "res_id_encode:" not in content:
                content = content.replace("来源:", f"res_id_encode: {args.rid}\n来源:", 1)
            out = save(args.out, content, build_filename(profile, ts.strftime("%Y-%m-%d_%H%M%S")))
            print(f"  ✓ {os.path.basename(path)} -> {os.path.basename(out)}  ({profile.page_type})")
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {os.path.basename(path)}: {e}")
            fail += 1
    print(f"完成：成功 {ok}，失败 {fail}")


if __name__ == "__main__":
    main()
