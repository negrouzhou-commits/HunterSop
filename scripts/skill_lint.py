#!/usr/bin/env python3
"""Hunter skill 一致性 lint（2026-12-24）。

检查:
  1. SKILL.md frontmatter: name 与目录名一致 / description 非空
  2. SKILL.md 引用的 references/ scripts/ assets/ 相对路径存在（跳过 <占位> 与通配符）
  3. 仓库 skill 是否在用户级 skills 根可发现（~/.dsh/skills 或 ~/.agents/skills）
  4. 用户级与仓库同名 SKILL.md 内容一致
  5. 关键跨文件引用: orchestrator 要求「触达弹药」→ 模板里必须有；「搜索回执」→ 模板里必须有
  6. 脚本里硬编码 /Users/<别人>/ 路径（2026-12-29 agnix 扫描发现：check_regression.py 的
     语料指向原作者机器，本机全部跳过，回归空转无人察觉）→ WARN 提醒核实

用法: python3 scripts/skill_lint.py
退出码: 0 = 无 error（可以有 warning）；1 = 有 error。
"""
import getpass
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "skills"
HOME_ROOTS = [Path.home() / ".dsh" / "skills", Path.home() / ".agents" / "skills"]


def parse_front(t):
    if not t.startswith("---"):
        return None
    try:
        return t.split("---", 2)[1]
    except IndexError:
        return None


def main():
    errors, warnings = [], []
    files = sorted(ROOT.rglob("SKILL.md"))

    for f in files:
        rel = f.parent.relative_to(ROOT)
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_front(t)
        if fm is None:
            errors.append(f"[frontmatter] {rel}: 缺少 YAML frontmatter")
            continue
        nm = re.search(r"^name:\s*(.+)$", fm, re.MULTILINE)
        ds = re.search(r"^description:\s*(.+)$", fm, re.MULTILINE)
        if not nm:
            errors.append(f"[frontmatter] {rel}: 缺 name")
        if not ds:
            errors.append(f"[frontmatter] {rel}: 缺 description")
        if nm and nm.group(1).strip() != f.parent.name:
            errors.append(f"[name!=dir] {rel}: name={nm.group(1).strip()}")

        for m in re.finditer(r"`([^`\n]+)`", t):
            mm = re.match(r"(?:\./)?(references|scripts|assets)/[^\s`]+", m.group(1))
            if not mm:
                continue
            pstr = mm.group(0).split()[0].rstrip(".,;，。")
            if any(x in pstr for x in ["<", ">", "*", "…"]):
                continue
            # `scripts/...` 是仓库根级共享目录（不是 skill 私有目录），
            # `references/` `assets/` 才是 skill 私有。2026-12-25 修正：
            # 原来一律按 skill 目录解析，导致 candidate-profile/recruiting-orchestrator
            # 引用仓库根 scripts/ 时误报 dead-ref。
            # 解析顺序：skill 私有目录优先，其次仓库根（scripts/ 是共享目录）。
            candidates = [f.parent / pstr]
            if pstr.startswith("scripts/"):
                candidates.append(REPO / pstr)
            if not any(c.exists() for c in candidates):
                errors.append(f"[dead-ref] {rel}: {pstr}")

    # user-level discovery roots
    for f in files:
        rel = f.parent.relative_to(ROOT)
        if str(rel).startswith("@"):
            warnings.append(f"[legacy-nested-skill] {rel}: @ 用户子目录，skill 目录不可发现")
            continue
        hits = [h / rel / "SKILL.md" for h in HOME_ROOTS if (h / rel / "SKILL.md").exists()]
        if not hits:
            errors.append(f"[not-discoverable] {rel}: 用户级 ~/.dsh/skills 或 ~/.agents/skills 无同名 skill")
        else:
            home_dir = hits[0].parent
            # 比较整棵 skill 目录（不只是 SKILL.md）——2026-12-24 发现 template 只剩在仓库
            for rf in sorted(f.parent.rglob("*")):
                if not rf.is_file() or "__pycache__" in rf.parts or rf.name == ".DS_Store":
                    continue
                relf = rf.relative_to(f.parent)
                hf = home_dir / relf
                if not hf.exists():
                    errors.append(f"[home-missing] {rel}/{relf}: 用户级缺这个文件")
                elif hf.read_bytes() != rf.read_bytes():
                    warnings.append(f"[home-diff] {rel}/{relf}: 用户级与仓库不一致")
            for hf in sorted(home_dir.rglob("*")):
                if not hf.is_file() or "__pycache__" in hf.parts or hf.name == ".DS_Store":
                    continue
                relf = hf.relative_to(home_dir)
                if not (f.parent / relf).exists():
                    warnings.append(f"[repo-missing] {rel}/{relf}: 只在用户级存在")

    orch = (ROOT / "recruiting-orchestrator/SKILL.md").read_text(encoding="utf-8")
    tmpl = (ROOT / "recruiting-orchestrator/references/case-memory-template.md").read_text(encoding="utf-8")
    for must in ["触达弹药"]:
        if must in orch and must not in tmpl:
            errors.append(f"[template-gap] orchestrator 要求「{must}」节，但 case-memory-template 没有")
    if "搜索回执" in orch and "搜索回执" not in tmpl:
        errors.append("[template-gap] orchestrator 要求「搜索回执」，但 case-memory-template 没有")

    # 检查 6：skills/ 下脚本硬编码 /Users/<别人>/ —— 跨机器必失效，且有「逐条跳过不报错」的
    # 静默空转风险（语料/基线全跳过 = 回归无保护，但退出码可能仍是 0）。
    user_re = re.compile(r"/Users/([A-Za-z0-9_.-]+?)/")
    cur_user = getpass.getuser()
    for sf in sorted(ROOT.rglob("*")):
        if sf.suffix not in (".py", ".sh") or not sf.is_file() or "__pycache__" in sf.parts:
            continue
        try:
            stext = sf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for um in sorted({m.group(1) for m in user_re.finditer(stext)}):
            if um != cur_user:
                relf = sf.relative_to(REPO)
                warnings.append(f"[foreign-path] {relf}: 硬编码 /Users/{um}/（非本机用户 {cur_user}），"
                                f"跨机器必失效——若是语料/基线路径，改成 RESUME_CORPUS_DIR 类环境变量")

    print(f"SKILL.md files: {len(files)}")
    for e in errors:
        print("ERROR", e)
    for w in warnings:
        print("WARN ", w)
    print(f"\nERRORS={len(errors)} WARNINGS={len(warnings)}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
