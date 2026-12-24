"""A/B 回归脚本（v3.7.3，待办 10）：分档硬门槛 + 分数容差带，替代手写 worktree 对比循环。

三种用法：
  python3 check_regression.py --record            # 把当前代码对 12 份语料的输出录成快照
  python3 check_regression.py                     # 重放：与快照对比（LLM 模式走缓存，秒级）
  python3 check_regression.py --against <git-ref> # 新旧对比：worktree 检出 ref 跑一遍，与当前代码对比
  加 --offline 用离线模式跑（不碰网关与缓存；LLM 模式才需要 ~/.resume_llm.env）

判漂移口径（2026-11-16 拍板，参考 career-ops eval-golden 的「类别当门槛、分数给容差」）：
  硬门槛（变即 FAIL）：分档（优秀/需整改/建议重写）、门槛封顶状态、判定模式（llm/llm_partial/离线）、
                       岗位匹配是否已测、逐项分值漂移超过该项满分的 40%
  容差（超出才 FAIL）：总分 ±2
  逐项差异只在 FAIL 或 --verbose 时列出。
  md 逐字节一致（除时间戳）的，直接 PASS，不做任何容差解释。

快照存 ~/.cache/resume-scorer/regression/（含简历原文，不进仓库）。
语料 = 基线说明.md 的 12 份 = 12 人；文件不在本机时跳过并提示。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
SNAP_DIR = Path.home() / ".cache" / "resume-scorer" / "regression"

CORPUS = [
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/法务部经理简历.docx"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/餐厅经理简历.docx"),
    # 本人简历：文件名含真名，按「* · 产品总监简历.pdf」匹配，仓库里不写真名
    next(Path("/Users/mxsk/persona/resume_tool/resume").glob("* · 产品总监简历.pdf"),
         Path("/Users/mxsk/persona/resume_tool/resume/本人简历.pdf")),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/邵林 -简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/余婷-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/苏辉-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/邹旺泉-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/37岁-13年经验-财税专家-猎聘简历.docx"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/市场中心人员简历（531）/柯志霖-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/市场中心人员简历（531）/市场二部/黄勇-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/市场中心人员简历（531）/市场二部/戴谋海-简历.pdf"),
    Path("/Users/mxsk/persona/jobhunter/素材/简历数据集/市场中心人员简历（531）/市场三部/傅锐翔-简历.pdf"),
]

TOTAL_TOL = 2          # 总分容差
ITEM_FRAC = 0.40       # 单项漂移超过满分 40% 视为硬门槛（防单项塌穿但总分被容差盖住）


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, cwd=SCRIPT_DIR, check=False)


def _normalize(md_text: str) -> str:
    return "\n".join(l for l in md_text.splitlines() if "诊断时间" not in l)


def _extract(md_text: str) -> dict:
    """从报告 md 抽硬门槛与容差字段。"""
    out: dict = {}
    m = re.search(r"总分：(\d+) / 100　\*\*(.+?)\*\*", md_text)
    out["total"] = int(m.group(1)) if m else None
    out["grade"] = m.group(2) if m else None
    out["gate"] = "门槛封顶" in md_text
    jm = re.search(r"判定模式：([^｜\n（]+)", md_text)
    out["judge"] = jm.group(1).strip() if jm else None
    out["jd"] = "岗位匹配轴未测" not in md_text
    items = {}
    for code, name, sc, mx in re.findall(
            r"(?:### [✅❌] )?(B\d+|[AC]\d+) ([^　\n]+)　(\d+)/(\d+)", md_text):
        items.setdefault(code, (name.strip(), int(sc), int(mx)))
    # A 层在报告里是表格行（| ✅ | 项名 | 依据 | 得分/满分 | 可补 |），不带项码：按「A:项名」入表，
    # 否则 A 层单项塌穿永远漏检（v3.7.7 发现）
    for name, sc, mx in re.findall(r"^\|\s*[✅❌⚠◆]\s*\|\s*([^|]+?)\s*\|[^|\n]*\|\s*(\d+)/(\d+)\s*\|",
                                   md_text, re.MULTILINE):
        items.setdefault(f"A:{name}", (name, int(sc), int(mx)))
    out["items"] = {k: v[1] for k, v in items.items()}
    out["item_max"] = {k: v[2] for k, v in items.items()}
    return out


def _run_one(resume: Path, out_md: Path, offline: bool) -> str:
    cmd = [sys.executable, "run.py", "diagnose", str(resume),
           "--no-html", "--no-annotated", "--no-delivery", "--out", str(out_md)]
    if offline:
        cmd.append("--offline")
    env_extra = {"RESUME_LLM_MAX_CALLS": "60"}
    import os
    env = {**os.environ, **env_extra}
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=SCRIPT_DIR, env=env, check=False)
    if p.returncode != 0:
        raise RuntimeError(f"退出码 {p.returncode}：{(p.stderr or p.stdout).strip()[:160]}")
    return out_md.read_text(encoding="utf-8")


def _collect(offline: bool, workdir: Path | None = None) -> dict:
    """跑全部语料，返回 {名字: {md, 字段}}。workdir 用于 --against 的旧版 runner。"""
    import os
    data = {}
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td)
        for f in CORPUS:
            if not f.exists():
                print(f"  ⚠️ 跳过（本机无此文件）：{f.name}")
                continue
            # 离线产物文件名带「_调试版」（2026-11-18 方案 A），这里同步，否则读不到输出
            out_md = out_dir / (f.stem[:20] + ("_调试版" if offline else "") + ".md")
            if workdir is None:
                text = _run_one(f, out_md, offline)
            else:
                cmd = [sys.executable, "run.py", "diagnose", str(f),
                       "--no-html", "--no-annotated", "--no-delivery", "--out", str(out_md)]
                if offline:
                    cmd.append("--offline")
                env = {**os.environ, "RESUME_LLM_MAX_CALLS": "60"}
                p = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir, env=env, check=False)
                if p.returncode != 0:
                    raise RuntimeError(f"[{f.name}] 旧版退出码 {p.returncode}："
                                       f"{(p.stderr or p.stdout).strip()[:160]}")
                text = out_md.read_text(encoding="utf-8")
            name = f.name.replace(" -简历", "").replace("-简历", "") \
                       .replace("37岁-13年经验-", "").replace("-猎聘简历", "")
            name = re.sub(r"^.+? · ", "本人·", name)
            data[name] = {"md": _normalize(text), "fields": _extract(text)}
    if not data:
        raise SystemExit("❌ 语料一份都没跑成，检查路径与 LLM 配置")
    return data


def _compare(name: str, old: dict, new: dict, verbose: bool) -> tuple[bool, list[str]]:
    if old["md"] == new["md"]:
        return True, ["逐字节一致"]
    o, n = old["fields"], new["fields"]
    reasons: list[str] = []
    ok = True
    for key, label in (("grade", "分档"), ("gate", "门槛封顶"), ("judge", "判定模式"), ("jd", "岗位匹配已测")):
        if o.get(key) != n.get(key):
            reasons.append(f"硬门槛·{label}：{o.get(key)} → {n.get(key)}")
            ok = False
    dt = (n.get("total") or 0) - (o.get("total") or 0)
    if abs(dt) > TOTAL_TOL:
        reasons.append(f"容差·总分：{o.get('total')} → {n.get('total')}（{dt:+d}，容差 ±{TOTAL_TOL}）")
        ok = False
    for code, old_sc in sorted(o.get("items", {}).items()):
        new_sc = n.get("items", {}).get(code)
        if new_sc is None:
            continue
        mx = o.get("item_max", {}).get(code, new_sc) or 1
        if abs(new_sc - old_sc) > mx * ITEM_FRAC:
            reasons.append(f"硬门槛·单项塌穿：{code} {old_sc} → {new_sc}（满分 {mx}，漂移 > {int(ITEM_FRAC*100)}%）")
            ok = False
    if verbose and not reasons:
        import difflib
        diff = [l for l in difflib.unified_diff(old["md"].splitlines(), new["md"].splitlines(),
                                                 lineterm="", n=0)][2:12]
        reasons += ["文本差异（容差内）："] + diff
    if not reasons:
        reasons = [f"容差内通过（总分 {dt:+d}）"]
    return ok, reasons


def main() -> int:
    ap = argparse.ArgumentParser(description="A/B 回归：分档硬门槛 + 总分 ±2 容差")
    ap.add_argument("--record", action="store_true", help="录制当前输出为快照")
    ap.add_argument("--against", metavar="GIT_REF", help="与 git ref 的新旧对比（忽略快照）")
    ap.add_argument("--offline", action="store_true", help="用离线模式跑（不碰网关；默认 LLM 模式走缓存）")
    ap.add_argument("--verbose", action="store_true", help="容差内也列文本差异")
    args = ap.parse_args()

    mode = "offline" if args.offline else "llm"
    snap_file = SNAP_DIR / f"snapshot_{mode}.json"

    if args.against:
        repo = subprocess.run(["git", "-C", str(SCRIPT_DIR), "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True, check=False).stdout.strip()
        rel = str(SCRIPT_DIR.relative_to(repo))     # skills/resume-diagnosis-scorer/scripts/resume-scorer
        with tempfile.TemporaryDirectory() as wt:
            subprocess.run(["git", "-C", repo, "worktree", "add", "--detach", "-q", wt, args.against],
                           check=True, capture_output=True)
            try:
                old_dir = Path(wt) / rel
                print(f"== 旧版（{args.against}）跑 {len(CORPUS)} 份（{mode}）")
                old = _collect(args.offline, workdir=old_dir)
            finally:
                subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", wt],
                               capture_output=True, check=False)
        print(f"== 当前代码跑 {len(CORPUS)} 份（{mode}）")
        new = _collect(args.offline)
    else:
        if args.record:
            print(f"== 录制快照（{mode}）→ {snap_file}")
            data = _collect(args.offline)
            snap_file.parent.mkdir(parents=True, exist_ok=True)
            snap_file.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"✅ 已录制 {len(data)} 份：{', '.join(data)}")
            return 0
        if not snap_file.exists():
            print(f"❌ 无快照（{snap_file}）。先跑：python3 check_regression.py --record")
            return 2
        old = json.loads(snap_file.read_text(encoding="utf-8"))
        for name in old.values():
            pass
        print(f"== 重放对比快照（{mode}，快照 {len(old)} 份）")
        new = _collect(args.offline)

    fails = 0
    for name, newd in new.items():
        oldd = old.get(name)
        if oldd is None:
            print(f"  ⚠️ {name}：快照里没有（新语料？），先 --record 收录")
            continue
        ok, reasons = _compare(name, oldd, newd, args.verbose)
        mark = "✅" if ok else "❌"
        print(f"  {mark} {name}：{reasons[0]}")
        for r in reasons[1:]:
            print(f"        {r}")
        fails += not ok
    for name in old:
        if name not in new:
            print(f"  ⚠️ {name}：本次没跑到（文件缺失？）")
    print("=" * 60)
    if fails:
        print(f"❌ {fails} 份回归失败（硬门槛或容差）")
        return 1
    print(f"✅ 全部通过（{len(new)} 份）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
