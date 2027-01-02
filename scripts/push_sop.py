#!/usr/bin/env python3
"""sop 分发仓推送工具（2026-12-30 新增，根治 sha1↔sha256 hash 不匹配）。

背景：GitHub HunterSop 建仓时为 sha256 对象格式，本地 Hunter 是 sha1，
跨算法连 fetch 都不通，`git push sop` 必报
`fatal: the receiving end does not support this repository's hash algorithm`。
2026-12-28 起多次用 /tmp 临时 clone 手工绕过（易丢易错），用户拍板改为
**常驻独立分发仓**方案：sop 不再是 Hunter 的推送远程，而是独立 clone，
本脚本负责「白名单同步 + 提交 + 推送」全流程。

用法：
  python3 scripts/push_sop.py -m "feat(xxx): 消息"   # 同步白名单→commit→push
  python3 scripts/push_sop.py --check                 # 只做健康检查（verify 用）
  python3 scripts/push_sop.py --dry-run -m "..."      # 打印将同步的文件，不提交
环境变量：
  HUNTER_SOP_DIR   独立 clone 路径（默认 ~/proj/HunterSop）
退出码：0 成功/无变更；1 失败；2 用法错误。

铁律：
  - 白名单硬编码于 SOP_PATHS——**案件数据（candidates/案件/TaskNotes/岗位 等）
    永不出现在名单里**，新增路径先过「是不是流程资产」这一问；
  - Hunter 与 HunterSop 两仓彻底解耦（2026-12-30）：Hunter 内**没有** sop
    remote，`git push sop` 无从谈起；sop 推送只走本脚本。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HUNTER = Path(__file__).resolve().parent.parent
SOP_DIR = Path(os.environ.get("HUNTER_SOP_DIR",
                              Path.home() / "proj" / "HunterSop"))

# ── 流程资产白名单（同步到 sop 分发仓的顶层条目）────────────────────────
SOP_PATHS = [
    "skills/",
    "scripts/",
    "hunter-cli/",                     # 自动排除 hunter-cli/state/
    "extension/",
    "server/",
    ".github/",
    "docs/agents/",
    "docs/WorkBuddy-使用手册.md",
    "docs/pipeline-滚动批次流水线.md",   # 2027-01-02 法务案实证固化的细抓→评分流水线手册
    "README.md",
    "README-Hunter-Capture.md",
    "INSTALL.md",
    "CLAUDE.md",
    "Hunter-工作流手册.md",
    "案件档案模板.md",
    "LICENSE",
    "ruff.toml",
    "setup.sh",
    "start.sh",
    "Hunter-Windows/",                 # Windows 分发包（排除 *.zip 打包产物）
]
EXCLUDE_PARTS = {"state",              # hunter-cli/state 风控与登录态数据
                 ".venv", "venv",      # Python 虚拟环境（机器相关，绝不分发）
                 "__pycache__", "node_modules", ".pytest_cache", ".DS_Store"}
EXCLUDE_SUFFIXES = {".zip", ".pyc"}


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> str:
    r = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"命令失败 {cmd[0]}: {(r.stderr or r.stdout).strip()[:300]}")
    return (r.stdout or "").strip()


SOP_GIT_URL = "git@github.com:negrouzhou-commits/HunterSop.git"


def sop_url() -> str:
    """URL 来源：独立 clone 自身的 origin（权威）；clone 不存在时用常量/环境变量
    兜底——Hunter 仓库已不持有 sop remote（2026-12-30 起两仓彻底解耦）。"""
    if (SOP_DIR / ".git").exists():
        try:
            url = run(["git", "remote", "get-url", "origin"], cwd=SOP_DIR, check=False)
            if "HunterSop" in url:
                return url
        except RuntimeError:
            pass
    return os.environ.get("HUNTER_SOP_GIT_URL", SOP_GIT_URL)


def ensure_clone() -> None:
    if (SOP_DIR / ".git").exists():
        return
    SOP_DIR.parent.mkdir(parents=True, exist_ok=True)
    print(f"[clone] {SOP_DIR} 不存在，fresh clone（sha256 仓必须独立 clone）")
    run(["git", "clone", sop_url(), str(SOP_DIR)])


def iter_src(rel: str):
    """展开白名单条目为文件级清单（含排除规则），返回 (src, dst) 对。"""
    src = HUNTER / rel
    if not src.exists():
        return
    if src.is_file():
        if src.suffix not in EXCLUDE_SUFFIXES:
            yield src, SOP_DIR / rel
        return
    for p in src.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix in EXCLUDE_SUFFIXES:
            continue
        if any(part in EXCLUDE_PARTS for part in p.relative_to(HUNTER).parts):
            continue
        yield p, SOP_DIR / p.relative_to(HUNTER)


def sync(dry: bool) -> list[str]:
    """mirror 语义同步：白名单条目整体替换；changed 只计内容真实差异。"""
    # 第一遍：删除/拷贝之前先判定差异（保住对比基准，防计数虚高）
    pairs = [(s, d) for rel in SOP_PATHS for s, d in iter_src(rel)]
    changed = [
        str(src.relative_to(HUNTER))
        for src, dst in pairs
        if not (dst.exists() and dst.read_bytes() == src.read_bytes())
    ]
    if dry:
        return changed
    # 第二遍：目录级替换（防残留）+ 全量拷回
    for rel in SOP_PATHS:
        dst = SOP_DIR / rel
        if dst.exists():
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
    for src, dst in pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return changed


def check() -> int:
    problems = []
    try:
        url = sop_url()
    except Exception as e:
        problems.append(str(e))
        url = "?"
    if not (SOP_DIR / ".git").exists():
        problems.append(f"独立 clone 缺失：{SOP_DIR} —— 首次跑 push_sop.py 会自动 clone")
    else:
        fmt = run(["git", "rev-parse", "--show-object-format"], cwd=SOP_DIR)
        if fmt != "sha256":
            problems.append(f"{SOP_DIR} 对象格式 {fmt}（预期 sha256，与 HunterSop 远程一致）")
        dirty = run(["git", "status", "--porcelain"], cwd=SOP_DIR)
        if dirty:
            problems.append(f"{SOP_DIR} 有未提交改动 {len(dirty.splitlines())} 项")
    if problems:
        for p in problems:
            print(f"[FAIL] {p}")
        return 1
    print(f"[OK] sop 分发仓健康：{SOP_DIR}（sha256 ✓ 干净 ✓ URL {url}）")
    return 0


def main(argv: list[str]) -> int:
    msg, dry = None, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--check":
            return check()
        if a == "--dry-run":
            dry = True
        elif a == "-m":
            if i + 1 >= len(argv):
                print("用法：push_sop.py -m \"消息\" [--dry-run] | --check")
                return 2
            msg = argv[i + 1]
            i += 1
        else:
            print(f"未知参数 {a}")
            return 2
        i += 1
    if not msg:
        print('必须 -m "提交消息"（或 --check）')
        return 2

    ensure_clone()
    changed = sync(dry)
    if dry:
        for c in changed:
            print(f"[dry] {c}")
        print(f"DRY-RUN：将同步 {len(changed)} 个文件（未提交未推送）")
        return 0
    if not changed:
        print("[OK] 白名单内容与分发仓一致，无变更可推")
        return 0

    head = run(["git", "rev-parse", "HEAD"], cwd=HUNTER)
    full = f"{msg}\n\nSource-Commit: {head}\nSynced-At: {time.strftime('%Y-%m-%d %H:%M:%S')}"
    run(["git", "add", "-A"], cwd=SOP_DIR)
    run(["git", "commit", "-m", full], cwd=SOP_DIR)
    run(["git", "push", "origin", "HEAD"], cwd=SOP_DIR)
    cmt = run(["git", "rev-parse", "--short", "HEAD"], cwd=SOP_DIR)
    print(f"[OK] 同步 {len(changed)} 文件 → 分发仓 commit {cmt} 已推送")
    for c in changed[:10]:
        print(f"      {c}")
    if len(changed) > 10:
        print(f"      … 共 {len(changed)} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
