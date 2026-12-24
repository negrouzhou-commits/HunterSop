"""呈现层模板环境（Jinja2）。四个渲染器只负责算视图数据，HTML / Markdown 由 scorer/templates/ 下的模板生成。

环境设置（依据 Jinja2 官方 API 文档）：
  - HTML 模板（*.html.j2）开自动转义；Markdown 模板（*.md.j2）不转义（md 不是 HTML）
  - StrictUndefined：变量名写错直接报错，不静默输出空串
  - keep_trailing_newline=True：不吃掉模板末尾换行（默认会吃，导致字节差异）
  - HTML 模板不开 trim_blocks / lstrip_blocks：空白一律在模板里用 {%- -%} 显式控制
  - Markdown 模板按行组织，开 trim_blocks + lstrip_blocks：独占一行的块标签不产生任何输出
  - CSS 以原文读入、标记为安全后插入，不经模板解析（CSS 里的 {# 会被 Jinja 当注释）

转义写法差异（2026-11-17 用户拍板方案 A）：markupsafe 把 " 写成 &#34;、' 写成 &#39;，
旧实现 html.escape 写成 &quot; / &#x27;。浏览器显示相同；check_golden.py --entities-ok 按此对照。
"""
from __future__ import annotations

from functools import cache, lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

TEMPLATES = Path(__file__).resolve().parent / "templates"


def _autoescape(name: str | None) -> bool:
    return bool(name) and name.endswith(".html.j2")


@lru_cache(maxsize=1)
def env() -> Environment:
    e = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=_autoescape,  # nosemgrep: python.jinja2.security.audit.autoescape-disabled-false.incorrect-autoescape-disabled — _autoescape(name) 对 .html.j2 返回 True
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    e.globals["static"] = static
    return e


@cache
def static(name: str) -> Markup:
    """原样读入 templates/ 下的静态文件（CSS），不经模板解析。"""
    return Markup((TEMPLATES / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def md_env() -> Environment:
    e = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=False,  # nosemgrep: python.jinja2.security.audit.autoescape-disabled-false.incorrect-autoescape-disabled — md_env 只渲染 Markdown，不是 HTML
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return e


def render(name: str, **ctx) -> str:
    e = md_env() if name.endswith(".md.j2") else env()
    return e.get_template(name).render(**ctx)
