#!/usr/bin/env python3
"""Hunter 统一验收门禁（跨平台版，macOS / Linux / Windows）。

与 verify.sh 同一套六门禁，bash 不可用的环境（Windows 原生）用本脚本：
    python scripts/verify.py              # 跑全部门禁
    python scripts/verify.py --quick      # 只跑快的（跳过需要真实数据的门禁）
    python scripts/verify.py --only tests # 只跑某一门禁（tests|lint|search|wiring|ids|offlimits）

退出码: 0 = 全绿；1 = 有门禁失败；2 = 参数错误。

注意：wiring 门禁检查 Claude Code 侧 .claude/skills 接线——Windows 下软链
通常是真目录（mklink/junction 或直接拷贝），所以只检查「可发现」不检查
「必须是软链」；DSH 侧检查逻辑两平台一致。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PY = os.environ.get("PYTHON") or (sys.executable)

GREEN = "\033[32m" if sys.stdout.isatty() else ""
RED = "\033[31m" if sys.stdout.isatty() else ""
ENDC = "\033[0m" if sys.stdout.isatty() else ""

FAILURES = 0


def record(name: str, ok: bool, detail: str = "") -> None:
    global FAILURES
    tag = f"{GREEN}  PASS{ENDC}" if ok else f"{RED}  FAIL{ENDC}"
    print(f"{tag}  {name}")
    if detail:
        print(f"        {detail}")
    if not ok:
        FAILURES += 1


def find_hlc_python() -> Path | None:
    """hunter-cli venv 的 python：POSIX bin/python，Windows Scripts/python.exe。"""
    if os.name == "nt":
        p = REPO_ROOT / "hunter-cli" / ".venv" / "Scripts" / "python.exe"
    else:
        p = REPO_ROOT / "hunter-cli" / ".venv" / "bin" / "python"
    return p if p.exists() else None


def gate_tests() -> None:
    print("\n── [1/6] hunter-cli 单元测试 ─────────────────")
    hlc_py = find_hlc_python()
    if not hlc_py:
        record("hunter-cli unit tests", False,
               f"找不到 {hlc_py} —— 先跑 setup.sh / setup.ps1 或重建 venv")
        return
    r = subprocess.run(
        [str(hlc_py), "-m", "unittest", "discover", "-s",
         str(REPO_ROOT / "hunter-cli" / "tests")],
        capture_output=True, text=True, cwd=str(REPO_ROOT))
    out = (r.stdout or "") + (r.stderr or "")
    # unittest 的结果摘要走 stderr；OK/FAILED 都在最后一行附近
    if re.search(r"^OK\b", out, re.M):
        ran = next((ln for ln in out.splitlines() if ln.startswith("Ran ")), "")
        record("hunter-cli unit tests", True, ran)
    else:
        record("hunter-cli unit tests", False,
               " / ".join(ln.strip() for ln in out.splitlines()[-3:]))
        for ln in [l for l in out.splitlines() if ("FAIL" in l or "Error" in l)][:10]:
            print(f"          {ln}")


def gate_lint() -> None:
    print("\n── [2/6] skill 一致性 lint ───────────────────")
    r = subprocess.run([PY, str(REPO_ROOT / "scripts" / "skill_lint.py")],
                       capture_output=True, text=True, cwd=str(REPO_ROOT))
    out = (r.stdout or "") + (r.stderr or "")
    errs = next((ln for ln in out.splitlines() if ln.startswith("ERRORS=")), "")
    if r.returncode == 0:
        record("skill_lint", True, errs)
        for ln in [l for l in out.splitlines() if l.startswith("WARN")][:8]:
            print(f"        WARN: {ln}")
    else:
        record("skill_lint", False, errs)
        for ln in [l for l in out.splitlines() if l.startswith("ERROR")][:10]:
            print(f"          {ln}")


def gate_search(quick: bool) -> None:
    if quick:
        return
    print("\n── [3/6] 搜索回执闸门 ───────────────────────")
    vd = os.environ.get("VERIFY_DATE") or time.strftime("%Y-%m-%d")
    lists = REPO_ROOT / "candidates" / "_lists"
    receipts = sorted(lists.glob(f"{vd}_*hlc搜索*.json"))
    if not receipts:
        print(f"        （{vd} 无搜索回执，跳过 —— 本轮没跑过 hlc search）")
        return
    r = subprocess.run([PY, str(REPO_ROOT / "scripts" / "search_gate_check.py"),
                        *[str(p) for p in receipts]],
                       capture_output=True, text=True, cwd=str(REPO_ROOT))
    out = (r.stdout or "") + (r.stderr or "")
    record("搜索回执闸门", r.returncode == 0, out.splitlines()[-1] if out else "")
    if r.returncode != 0:
        for ln in [l for l in out.splitlines() if l.startswith("[FAIL]")][:12]:
            print(f"          {ln}")
        print("          修复：对应回执对应的搜索用 --pages 2~3 重搜")


def gate_wiring() -> None:
    print("\n── [4/6] 跨 harness skill 接线 ───────────────")
    problems: list[str] = []
    # a) Claude Code 侧 .claude/skills —— POSIX 要求软链；Windows 允许真目录/junction
    cs = REPO_ROOT / ".claude" / "skills"
    if sys.platform == "win32":
        if not (cs / "recruiting-orchestrator").exists():
            problems.append(".claude/skills 下发现不了 recruiting-orchestrator"
                            "（Windows 用 mklink /J 建目录联接，或直接拷贝 skills/）")
    else:
        if not cs.is_symlink():
            problems.append(".claude/skills 不是软链（Claude Code 读不到仓库 skills/）")
        elif os.readlink(cs) != "../skills":
            problems.append(f".claude/skills 指向错误: {os.readlink(cs)}")
    # b) DSH 侧 vendor skills
    home = Path.home()
    for d in ("matt-skills", "pstack-skills"):
        p = home / ".dsh" / "vendor-skills" / d
        if not p.is_dir():
            problems.append(f"缺少 {p} —— 跑 bash scripts/sync_vendor_skills.sh")
    # c) DSH profile 的 preset 覆盖里是否带上这两个目录
    profile_patch = home / ".dsh" / "profiles" / "web" / "cordis.patch.yml"
    if not profile_patch.is_file():
        problems.append(f"缺少 {profile_patch}")
    else:
        text = profile_patch.read_text(encoding="utf-8", errors="replace")
        for d in ("matt-skills", "pstack-skills"):
            if f"vendor-skills/{d}" not in text:
                problems.append(f"profile preset 覆盖里没有 {d} —— 跑 node scripts/sync_dsh_preset.mjs")
    # d) sop 分发仓健康（2026-12-30：sop 独立 clone 推送；Hunter 内 sop remote 仅 URL 来源）
    r = subprocess.run([PY, str(REPO_ROOT / "scripts" / "push_sop.py"), "--check"],
                       capture_output=True, text=True, cwd=str(REPO_ROOT))
    if r.returncode != 0:
        problems.append("sop 分发仓异常 —— 跑 python3 scripts/push_sop.py --check 看详情")
    if problems:
        record("跨 harness skill 接线", False, "接线断了")
        for p in problems:
            print(f"          {p}")
    else:
        record("跨 harness skill 接线", True, "Claude Code 软链 ✓ / DSH vendor+preset ✓")


def gate_ids() -> None:
    print("\n── [5/6] 细抓 id 契约 ────────────────────────")
    r = subprocess.run([PY, str(REPO_ROOT / "scripts" / "check_resume_ids_contract.py")],
                       capture_output=True, text=True, cwd=str(REPO_ROOT))
    out = (r.stdout or "") + (r.stderr or "")
    record("细抓 id 契约", r.returncode == 0, out.splitlines()[-1] if out else "")
    if r.returncode != 0:
        for ln in out.splitlines()[:10]:
            print(f"          {ln}")
    # wrapper 冒烟：--version 秒回（>10s 视为自旋/挂起）；Windows 无 /opt/homebrew 双入口
    bins = [REPO_ROOT / "hunter-cli" / "bin" / "hlc"]
    if sys.platform != "win32":
        bins.append(Path("/opt/homebrew/bin/hlc"))
    for b in bins:
        if not b.exists():
            record("细抓 id 契约", False, f"{b} 不存在")
            continue
        try:
            subprocess.run([str(b), "--version"], capture_output=True, timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            record("细抓 id 契约", False, f"{b} --version 超时/失败（wrapper 自旋/挂起？）")


def gate_offlimits() -> None:
    print("\n── [6/6] off-limits 客户关联禁挖 ────────────")
    r = subprocess.run([PY, str(REPO_ROOT / "scripts" / "offlimits_check.py"), "--selftest"],
                       capture_output=True, text=True, cwd=str(REPO_ROOT))
    if r.returncode != 0:
        record("off-limits 禁挖", False, "自测失败（见上）")
        return
    any_fail = False
    n_done = 0
    for case_file in sorted((REPO_ROOT / "案件").glob("案件档案_*.md")):
        text = case_file.read_text(encoding="utf-8", errors="replace")
        if "客户关联与禁挖名单" not in text:
            continue
        r2 = subprocess.run([PY, str(REPO_ROOT / "scripts" / "offlimits_check.py"),
                             "--case", str(case_file)],
                            capture_output=True, text=True, cwd=str(REPO_ROOT))
        out2 = (r2.stdout or "") + (r2.stderr or "")
        n_done += sum(1 for ln in out2.splitlines() if ln.startswith("[DONE]"))
        if r2.returncode != 0:
            any_fail = True
            for ln in [l for l in out2.splitlines() if l.startswith("[FAIL]")][:8]:
                print(f"          {ln}")
    if any_fail:
        record("off-limits 禁挖", False, "候选池有客户关联机构在职者未摘牌")
        print("          修复：命中条目摘出触达序列，档案 §4 + 候选池底稿加「禁挖摘牌」标注")
    else:
        record("off-limits 禁挖", True, f"{n_done} 条已摘牌留痕 / 0 未处置")


def main() -> int:
    ap = argparse.ArgumentParser(description="Hunter 统一验收门禁（跨平台）")
    ap.add_argument("--quick", action="store_true", help="只跑快的（跳过需真实数据的门禁）")
    ap.add_argument("--only", choices=["tests", "lint", "search", "wiring", "ids", "offlimits"],
                    help="只跑某一门禁")
    a = ap.parse_args()

    print("==============================================")
    print(f" Hunter 验收门禁   {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("==============================================")

    def should(name: str) -> bool:
        return a.only is None or a.only == name

    if should("tests"):
        gate_tests()
    if should("lint"):
        gate_lint()
    if should("search"):
        gate_search(a.quick)
    if should("wiring"):
        gate_wiring()
    if should("ids"):
        gate_ids()
    if should("offlimits"):
        gate_offlimits()

    print("\n==============================================")
    if FAILURES == 0:
        print(f"{GREEN} 全部门禁通过 ✓{ENDC}")
        print("==============================================")
        return 0
    print(f"{RED} {FAILURES} 条门禁失败 ✗{ENDC}")
    print("==============================================")
    return 1


if __name__ == "__main__":
    sys.exit(main())
