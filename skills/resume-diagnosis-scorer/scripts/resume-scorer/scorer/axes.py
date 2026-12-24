"""4 轴聚合与总分评定（口径 v3.0）。

三层 25 项判定引擎是度量单位，4 轴是唯一对外聚合口径（取代十维兼容层）：

    机器可读 28 ｜ 结构完整 15 ｜ 成果表达 30 ｜ 岗位匹配 21  →  能力分 94
    标签（不计分）：C3 职级对齐（4 分）——客观不可改，只影响「要不要投」
    诊断提示（不计分）：B8 技能分组（2 分）——v3.7.14 起，测量效度不足（P3），只给改写建议

来源：scorer-mapping/从25项聚类_该是几维.md 附录 A.3。
对原附录的两处算术修正（附录 A.3 的 8 分标签自相矛盾）：
  - A9 日期可解析与倒序是纯 ATS 信号 → 归机器可读（26→28）
  - B9 信息密度是结构信号 → 归结构完整（15→17）
总分评定：
  - 能力分 = 4 轴直加，带 JD 上限 94、无 JD 上限 73
  - 对外呈现归一化 0–100（round(x/上限*100)），报告同时给轴分明细
  - 门槛：机器可读得分率 <60% 时，归一化总分封顶 60（版式差先于一切）
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .layer_a import LayerAResult
from .layer_b import LayerBResult
from .layer_c import LayerCResult

# ---------- 轴定义（唯一口径，勿在别处复制项集合） ----------
# 轴构成、轴上限、不计分项全部由 scorer/registry.py 推导（唯一声明处）
#   机器可读 28 = A1-A7 + A9 + A10 ｜ 结构完整 15 = A8 + B7 + B9-B11
#   成果表达 30 = B1-B6 ｜ 岗位匹配 21 = C1 C2 C4 C5
# 不计分项（TAG_ITEMS 值 = 呈现分组）：岗位硬约束 C3（履历事实，影响「要不要投」）；
#   诊断提示 B8（测量效度不足，只给改写建议）
from .registry import AX_MAX, AXES, AXES_ORDER, BY_CODE, TAG_ITEMS

GRAND_MAX = sum(AX_MAX.values())                   # 94
NO_JD_MAX = GRAND_MAX - AX_MAX["岗位匹配"]          # 73

GATE_AXIS = "机器可读"
GATE_RATIO = 0.60                 # 得分率 <60% → 封顶 60
GATE_CAP = 60

# ---------- import 期契约：改 AXES 或改各层分值，这里直接崩 ----------

_all_codes = set()
for _codes in AXES.values():
    assert not (_all_codes & _codes), f"轴项重叠：{_all_codes & _codes}"
    _all_codes |= _codes
_all_codes |= set(TAG_ITEMS)
_EXPECTED_ALL = ({f"A{i}" for i in range(1, 11)} | {f"B{i}" for i in range(1, 12)} - {"B2"}
                 | {f"C{i}" for i in range(1, 6)})
assert _all_codes == _EXPECTED_ALL, (
    f"4 轴 + 标签未覆盖全部 25 项：缺失 {_EXPECTED_ALL - _all_codes}，多余 {_all_codes - _EXPECTED_ALL}"
)
assert sum(AX_MAX.values()) == GRAND_MAX, (
    f"轴分上限之和 {sum(AX_MAX.values())} ≠ {GRAND_MAX}；改单项分值时必须同步 AX_MAX"
)
assert GRAND_MAX - AX_MAX["岗位匹配"] == NO_JD_MAX, "无 JD 基数应等于 94 − 岗位匹配 21 = 73"


# ---------- 聚合 ----------

@dataclass
class AxisScore:
    name: str
    score: int
    max_score: int
    untested: bool = False          # 无 JD 时岗位匹配整体未测
    items: list = field(default_factory=list)   # 引用原判定项，供报告逐条呈现

    @property
    def ratio(self) -> float:
        return self.score / max(self.max_score, 1)


@dataclass
class AxesVerdict:
    axes: list[AxisScore]
    tag_items: list = field(default_factory=list)      # C3 / B8 不计分项的判定结果
    raw: int = 0                                       # 轴分直加
    raw_max: int = GRAND_MAX                           # 94 或 73
    normalized: int = 0                                # 归一化 0–100
    gate_applied: bool = False                         # 门槛是否触发
    grade: str = ""
    advice: str = ""
    judge_mode: str = ""                               # "llm" / "offline"，透传给报告
    jd_skills_note: str = ""                           # C 层技能命中/缺口清单（报告用）
    overload_warning: bool = False                     # 命中率 >85% 收手提示
    project_hint: str = ""                             # 「项目经验」栏不计分提示（2026-11-18）

    def tags_of(self, kind: str) -> list:
        """按呈现分组取不计分项（kind 见 TAG_ITEMS 的值）。"""
        return [it for it in self.tag_items if TAG_ITEMS.get(it.code) == kind]

    @property
    def axis(self) -> dict:
        return {a.name: a for a in self.axes}


def compute_axes(a: LayerAResult, b: LayerBResult, c: LayerCResult | None) -> AxesVerdict:
    """从 L1 三层结果聚合 4 轴并评定总分。本函数是唯一聚合出口，报告/CLI 只读这里。"""
    lookup: dict[str, object] = {}
    for it in a.items:
        lookup[it.code] = it
    for it in b.items:
        lookup[it.code] = it
    if c is not None:
        for it in c.items:
            lookup[it.code] = it

    axes: list[AxisScore] = []
    for code, it in lookup.items():   # 名称由各层实跑断言；聚合只核满分（契约夹具用占位名）
        assert it.max_score == BY_CODE[code].max, (
            f"{code} 实跑满分 {it.max_score} 与注册表 {BY_CODE[code].max} 不一致"
        )

    for name in AXES_ORDER:
        codes = AXES[name]
        if name == "岗位匹配" and c is None:
            axes.append(AxisScore(name, 0, AX_MAX[name], untested=True))
            continue
        items = [lookup[k] for k in sorted(codes)]
        score = sum(it.score for it in items)
        axes.append(AxisScore(name, score, AX_MAX[name], items=items))

    tags = [lookup[k] for k in TAG_ITEMS if k in lookup]

    v = AxesVerdict(axes=axes, tag_items=tags)
    v.judge_mode = getattr(b, "judge_mode", "offline")
    v.project_hint = getattr(b, "project_hint", "")
    if c is not None:
        hit = "、".join(c.hit_skills) or "（无）"
        miss = "、".join(c.missing_skills) or "（无）"
        v.jd_skills_note = (
            f"**硬技能命中清单**：{hit}\n\n**缺口技能**：{miss}"
        )
        v.overload_warning = c.overload_warning
    measured = [ax for ax in axes if not ax.untested]
    v.raw = sum(ax.score for ax in measured)
    v.raw_max = sum(ax.max_score for ax in measured)

    # 归一化 + 门槛
    gate = next(ax for ax in axes if ax.name == GATE_AXIS)
    v.normalized = round(v.raw / max(v.raw_max, 1) * 100)
    if not gate.untested and gate.ratio < GATE_RATIO and v.normalized > GATE_CAP:
        v.normalized = GATE_CAP
        v.gate_applied = True

    if v.normalized >= 85:
        v.grade, v.advice = "优秀", "四轴基本盘都在线，按下方微调清单逐条优化即可"
    elif v.normalized >= 70:
        v.grade, v.advice = "需整改", "优先提升机器可读轴——改动成本最低、收益最大"
    else:
        v.grade, v.advice = "建议重写", "多轴同时失分，建议系统性重写（可联系顾问 1v1）"
    return v
