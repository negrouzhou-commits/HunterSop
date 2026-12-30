#!/usr/bin/env python3
"""off-limits（客户关联禁挖）校验门禁（2026-12-30 新增，verify.sh 门禁 6）。

起因：2026-12-30 广州健康产投案，搜索策略把「集团同源」列为公司定向第一顺位，
把客户自己的集团兄弟机构（广州金控基金）4 人抓进候选池、还标了 A 级触达，
被用户纠正（招呼语未发，零实际损失）。根因不是「不懂 off-limits」，而是
**客户股权/隶属关系从未成为机器可查的数据**——搜索设计→粗筛→评分→触达
分级全链路无一处校验点，「敏感度评估」只是写在备注里的软提示。

固化规则（机器可判定，不靠模型记忆）：
  G1  搜索定向公司名（--companies，hlc search --company 的实参）不得命中
      案件档案「## 客户关联与禁挖名单」；
  G2  候选池条目「现职」公司不得命中禁挖名单。
      匹配 = 双向子串（去空白后互含），如「广州金控基金管理有限公司」↔
      「广州金控」互含即命中——平台简历公司名与名单写法常有全称/简称差。

数据源：案件档案的 `## 客户关联与禁挖名单` 节（模板已加，见
references/case-memory-template.md）。`- ` 列表行提取 `**加粗**` 公司名，
无加粗则按 （/(/——/—/：/: 截断取首段。**名单缺失的档案默认 WARN**
（提示补节）；`--strict` 时升 FAIL（逼建档）。

用法：
  python3 scripts/offlimits_check.py --case 案件/案件档案_x.md --companies 甲公司 乙公司
      # hlc search 跑之前：定向词逐个过名单
  python3 scripts/offlimits_check.py --case 案件/案件档案_x.md [--pool 候选池.md]
      # 评分合并后 / 触达前：候选池批量过名单（--pool 缺省时自动配对
      # candidates/_lists/ 下文件名含客户关键词的 *候选池*.md）
  python3 scripts/offlimits_check.py --selftest
退出码：0 = 通过（或仅 WARN）；1 = 命中禁挖 / strict 下名单缺失；2 = 用法错误。
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SECTION_TITLE = "客户关联与禁挖名单"
CUT_RE = re.compile(r"[（(———：:]")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
LIST_RE = re.compile(r"^\s*-\s+(.*)$")
JOB_RE = re.compile(r"^\s*-\s*现职[：:]\s*(.+)$", re.M)


def norm(s: str) -> str:
    """去全部空白，供宽松子串匹配。"""
    return re.sub(r"\s+", "", s or "")


def extract_blocklist(case_path: Path) -> list[str] | None:
    """从案件档案提取禁挖名单。返回 None = 档案没有该节。"""
    text = case_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    names: list[str] = []
    sec_level: int | None = None  # 名单节所在标题级别；None = 不在节内
    for ln in lines:
        m = re.match(r"^(#{2,6})\s+(.+)$", ln)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            if SECTION_TITLE in title:
                sec_level = level  # 命名节（## 或 ### 均可）开节
            elif sec_level is not None and level <= sec_level:
                sec_level = None  # 同级或更高级标题关节
            continue
        if sec_level is None:
            continue
        m = LIST_RE.match(ln)
        if not m:
            continue
        body = m.group(1).strip()
        b = re.match(r"^\*\*(.+?)\*\*", body)  # 只认行首加粗，行内说明加粗不算
        name = b.group(1).strip() if b else CUT_RE.split(body)[0].strip()
        if len(norm(name)) >= 2:
            names.append(name)
    return names or None


def company_of_jobline(seg: str) -> str:
    """「公司 · 职位」取公司段；无 · 时整段截到中文括号。"""
    seg = seg.strip()
    if "·" in seg:
        seg = seg.split("·")[0].strip()
    return CUT_RE.split(seg)[0].strip()


def hit(company: str, blocklist: list[str]) -> str | None:
    c = norm(company)
    if len(c) < 2:
        return None
    for b in blocklist:
        nb = norm(b)
        if len(nb) >= 2 and (nb in c or c in nb):
            return b
    return None


def find_pools(case_path: Path, lists_dir: Path) -> list[Path]:
    """按客户关键词自动配对候选池：档案名第 2 段（客户简称）出现在池文件名。"""
    stem = case_path.stem  # 案件档案_广州健康产投_合规风控经理_2026-12-29
    parts = stem.split("_")
    key = parts[1] if len(parts) >= 2 else stem
    if not lists_dir.is_dir():
        return []
    return sorted(
        p for p in lists_dir.glob("*候选池*.md") if key in p.name
    )


def check_companies(companies: list[str], blocklist: list[str]) -> list[str]:
    errs = []
    for c in companies:
        b = hit(c, blocklist)
        if b:
            errs.append(f"[FAIL][G1] 搜索定向「{c}」命中禁打名单「{b}」——这是客户关联机构，禁止 --company 定向挖角（可用作转介绍源，不可进池）")
    return errs


def check_pool(pool_path: Path, blocklist: list[str]) -> list[str]:
    errs = []
    lines = pool_path.read_text(encoding="utf-8").splitlines()
    n_hit = 0
    for idx, ln in enumerate(lines):
        m = re.match(r"^\s*-\s*现职[：:]\s*(.+)$", ln)
        if not m:
            continue
        company = company_of_jobline(m.group(1))
        b = hit(company, blocklist)
        if not b:
            continue
        n_hit += 1
        # 已处置识别：命中行后 3 行内带「禁挖摘牌」标注 → 记 DONE 不算 FAIL
        context = "".join(lines[idx + 1 : idx + 4])
        if "禁挖摘牌" in context:
            errs.append(f"[DONE] {pool_path.name} 现职「{company}」命中「{b}」——已摘牌留痕，跳过")
        else:
            errs.append(f"[FAIL][G2] {pool_path.name} 现职「{company}」命中禁打名单「{b}」")
    if n_hit == 0:
        errs.append(f"[PASS] {pool_path.name} 现职公司无禁挖命中")
    return errs


def main(argv: list[str]) -> int:
    args = {"--case": None, "--pool": None, "--companies": [], "--strict": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--selftest":
            return selftest()
        if a in ("--case", "--pool"):
            if i + 1 >= len(argv):
                return usage(f"{a} 需要参数")
            args[a] = argv[i + 1]
            i += 2
            continue
        if a == "--companies":
            vals = []
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                vals.append(argv[i])
                i += 1
            args[a] = vals
            continue
        if a == "--strict":
            args[a] = True
            i += 1
            continue
        return usage(f"未知参数 {a}")
    case = args["--case"]
    if not case:
        return usage("必须 --case 指定案件档案（禁挖名单来源）")
    case_path = Path(case)
    if not case_path.is_absolute():
        case_path = REPO / case_path
    if not case_path.exists():
        return usage(f"案件档案不存在：{case_path}")

    blocklist = extract_blocklist(case_path)
    strict = args["--strict"]
    if blocklist is None:
        msg = f"{'[FAIL]' if strict else '[WARN]'} {case_path.name} 缺「## {SECTION_TITLE}」节——{'' if strict else '本轮放行，'}请按模板补节（客户本体/母集团/兄弟机构，拿不准的先入名单：禁挖宁可误拦不可漏放）"
        print(msg)
        return 1 if strict else 0
    print(f"[OK] 名单 {len(blocklist)} 条：{'、'.join(blocklist)}")

    errs: list[str] = []
    if args["--companies"]:
        errs += check_companies(args["--companies"], blocklist)
    pools = [Path(args["--pool"])] if args["--pool"] else find_pools(
        case_path, REPO / "candidates" / "_lists"
    )
    for p in pools:
        if not p.is_absolute():
            p = REPO / p
        if p.exists():
            errs += check_pool(p, blocklist)
    if not args["--companies"] and not pools:
        print("[WARN] 未指定 --companies 且未配对到候选池（无池可查时此为正常，如档案刚建档）")
    fails = [e for e in errs if e.startswith("[FAIL]")]
    for e in errs:
        print(e)
    if fails:
        print(f"RESULT=FAIL（{len(fails)} 条命中）修复：命中条目从触达序列摘牌（档案 §4 + 候选池底稿双标注），客户若明示接受集团内部人选才可解冻")
        return 1
    print("RESULT=PASS")
    return 0


def usage(msg: str) -> int:
    print(msg)
    print(__doc__.split("用法：")[1].split("退出码")[0] if "用法：" in __doc__ else "")
    return 2


def selftest() -> int:
    """内嵌阴/阳性自测：三案例覆盖 G1 命中 / G2 命中 / 干净通过 / 名单缺失。"""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        case = tdp / "案件档案_测试客户_测试岗_2026-01-01.md"
        case.write_text(
            "# 案件档案\n\n## 客户关联与禁挖名单\n\n> 测试用\n\n"
            "- **广州金控基金管理有限公司** —— 客户母集团兄弟\n\n"
            "### 备注（子节不應关闭名单节）\n\n"
            "- 广州金融控股集团（客户背靠金控集团）\n"
            "- 广州健康产投\n\n## 2. 其他节\n\n- 无关\n",
            encoding="utf-8",
        )
        bl = extract_blocklist(case)
        assert bl == ["广州金控基金管理有限公司", "广州金融控股集团", "广州健康产投"], bl
        # G1：简称↔全称双向子串
        assert hit("广州金控基金", bl) is not None
        assert hit("越秀产业基金", bl) is None
        # G2：现职行解析
        pool = tdp / "_测试客户P1_候选池.md"
        pool.write_text(
            "# 候选池\n\n## C01 张**\n- 现职：广州金控基金管理有限公司 · 高级风控经理\n\n"
            "## C02 李**\n- 现职：越秀产业基金 · 合规经理\n",
            encoding="utf-8",
        )
        errs = check_pool(pool, bl)
        assert len(errs) == 1 and errs[0].startswith("[FAIL][G2]"), errs
        # 名单缺失 → None
        case2 = tdp / "案件档案_无名单_岗_2026-01-01.md"
        case2.write_text("# 案件档案\n\n## 1. 其他\n", encoding="utf-8")
        assert extract_blocklist(case2) is None
        # ### 子节开节 + ## 更高级关节（真实档案：名单挂在 §1 下的 ###）
        case3 = tdp / "案件档案_三级_岗_2026-01-01.md"
        case3.write_text(
            "# 案件档案\n\n## 1. 客户\n\n### 客户关联与禁挖名单\n\n- **甲公司** —— x\n\n"
            "### 另一个小节\n\n- 不该被收\n\n## 2. 岗位卡\n\n- 也不该被收\n",
            encoding="utf-8",
        )
        assert extract_blocklist(case3) == ["甲公司"]
        # 自动配对
        lists_dir = tdp / "_lists"
        lists_dir.mkdir()
        (lists_dir / "_测试客户P1_候选池.md").write_text("# x\n", encoding="utf-8")
        (lists_dir / "_别家P1_候选池.md").write_text("# x\n", encoding="utf-8")
        pools = find_pools(case, lists_dir)
        assert [p.name for p in pools] == ["_测试客户P1_候选池.md"], pools
    print("SELFTEST=PASS（名单解析/双向子串/现职行/缺失检测/池配对 5 组断言全过）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
