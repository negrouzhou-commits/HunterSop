"""评分项注册表：25 项的唯一声明处。

每项一行：代码、名称、满分、所属轴（不计分项为 None）、不计分分组、修复耗时、是否可改。
各层的分值契约（A_ITEM_MAX / B_SPEC / C_ITEM_MAX）、4 轴构成（AXES / AX_MAX / TAG_ITEMS）、
报告的修复耗时与不可改项，全部从这张表推导，不再在别处手写。

改分值、改轴归属、改不计分：只改这里，再同步规格 md（check_spec_doc.py 比对）。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ItemDef:
    code: str
    name: str
    max: int
    axis: str | None          # 计分轴；None = 不计分
    tag: str | None = None    # 不计分项的呈现分组：岗位硬约束 / 诊断提示
    cost_min: int | None = None   # 修复耗时（分钟）；None = 不进先修队列
    fixable: bool = True      # False = 履历事实，改简历改不了（不给「可补分」）
    shown_under: str | None = None  # 不计分项在交付版明细里挂在哪个轴下（None = 不挂）


AXES_ORDER = ["机器可读", "结构完整", "成果表达", "岗位匹配"]

# 修复耗时来源：聚类文档 §三「25 项逐项档案」修复成本列
ITEMS: tuple[ItemDef, ...] = (
    ItemDef("A1", "联系方式与个人信息", 3, "机器可读", cost_min=1),
    ItemDef("A2", "章节标题", 4, "机器可读", cost_min=5),
    ItemDef("A3", "日期格式", 4, "机器可读", cost_min=10),
    ItemDef("A4", "表格/文本框", 5, "机器可读", cost_min=30),
    ItemDef("A5", "图片", 2, "机器可读", cost_min=2),
    ItemDef("A6", "字体字号", 3, "机器可读", cost_min=10),
    ItemDef("A7", "文件格式与命名", 3, "机器可读", cost_min=2),
    ItemDef("A8", "页数", 4, "结构完整", cost_min=40),
    ItemDef("A9", "日期可解析与倒序", 2, "机器可读", cost_min=10),
    ItemDef("A10", "标点规范", 2, "机器可读", cost_min=5),
    ItemDef("B1", "量化成果比例", 10, "成果表达", cost_min=180),
    ItemDef("B3", "套话填充", 5, "成果表达", cost_min=20),
    ItemDef("B4", "职责vs成果导向", 10, "成果表达", cost_min=120),
    ItemDef("B5", "bullet长度", 3, "成果表达", cost_min=30),
    ItemDef("B6", "主语与人称", 2, "成果表达", cost_min=5),
    ItemDef("B7", "摘要质量", 4, "结构完整", cost_min=30),
    # v3.7.14：B8 转不计分诊断提示（P3 测量效度不足），判定照常执行
    ItemDef("B8", "技能分组", 2, None, tag="诊断提示", cost_min=10, shown_under="结构完整"),
    ItemDef("B9", "信息密度", 2, "结构完整", cost_min=10),
    ItemDef("B10", "教育与证书呈现", 2, "结构完整", cost_min=15),
    ItemDef("B11", "履历信号", 3, "结构完整", fixable=False),
    ItemDef("C1", "硬技能覆盖", 6, "岗位匹配", cost_min=40),
    ItemDef("C2", "职位名匹配", 5, "岗位匹配", cost_min=5),
    # v3.0：C3 客观不可改，转不计分标签
    ItemDef("C3", "职级对齐", 4, None, tag="岗位硬约束"),
    ItemDef("C4", "经验对齐", 7, "岗位匹配", cost_min=60),
    ItemDef("C5", "软技能词", 3, "岗位匹配", cost_min=15),
)

BY_CODE: dict[str, ItemDef] = {d.code: d for d in ITEMS}


def layer(prefix: str) -> list[ItemDef]:
    return [d for d in ITEMS if d.code.startswith(prefix)]


# ---------- 推导量（只读，勿在别处复制） ----------
LAYER_MAX = {p: sum(d.max for d in layer(p)) for p in "ABC"}
AXES: dict[str, set[str]] = {ax: {d.code for d in ITEMS if d.axis == ax} for ax in AXES_ORDER}
AX_MAX: dict[str, int] = {ax: sum(d.max for d in ITEMS if d.axis == ax) for ax in AXES_ORDER}
TAG_ORDER = ["岗位硬约束", "诊断提示"]     # 不计分项的呈现顺序（报告与 CLI 按此排）
TAG_ITEMS: dict[str, str] = {d.code: d.tag for t in TAG_ORDER for d in ITEMS if d.tag == t}
COST_MIN: dict[str, int] = {d.code: d.cost_min for d in ITEMS if d.cost_min is not None}
UNFIXABLE: set[str] = {d.code for d in ITEMS if not d.fixable}

# ---------- 声明自洽 ----------
assert len(BY_CODE) == len(ITEMS) == 25, "评分项代码重复或数量不是 25"
assert all((d.axis is None) == (d.tag is not None) for d in ITEMS), "计分项不能带 tag，不计分项必须带 tag"
assert all(d.axis in AXES_ORDER for d in ITEMS if d.axis), "轴名不在 AXES_ORDER 里"
assert all(d.tag in TAG_ORDER for d in ITEMS if d.tag), "不计分分组不在 TAG_ORDER 里"
