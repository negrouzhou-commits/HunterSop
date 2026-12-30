"""全产物逐字节对比（重构 / 只改呈现时用）：check_regression 只比 md 与分数，这里比全部 5 种产物 + 交付版 PDF 页数。

  python3 check_golden.py --record      # 录基线（改代码前）
  python3 check_golden.py               # 对比（改代码后）；任何字节差异或页数变化 → 退出码 1，全部列出、不截断
  python3 check_golden.py --entities-ok # 模板迁移用：HTML 只允许引号实体写法不同（方案 A）

用例 = check_regression.CORPUS × {LLM, 离线} + 产品总监 × 测试 JD 一组。产物写 ~/.cache/resume-scorer/golden/（含简历原文，不进仓库）。
页数用 headless Chrome 打印两种交付版；本机无 Chrome 时跳过页数并明说。
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCR))
from check_regression import CORPUS

ROOT = Path.home() / ".cache" / "resume-scorer" / "golden"
JD = Path.home() / "persona/opc_startup/diagnosis-scorer/资料库验证/带JD真机_v3.6/测试JD.txt"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
_TS = [re.compile(p) for p in (r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?",
                               r"\d{4}年\d{1,2}月\d{1,2}日( \d{2}:\d{2})?", r"\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}")]


def _norm(t: str) -> str:
    for p in _TS:
        t = p.sub("<TS>", t)
    return t


def _pages(pdf: Path) -> int:
    import logging

    import pdfplumber
    logging.disable(logging.CRITICAL)
    with pdfplumber.open(pdf) as d:
        return len(d.pages)


def build(out: Path) -> None:
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    cases = [(p, m, None) for p in CORPUS if p.exists() for m in ("llm", "offline")]
    if JD.exists() and CORPUS[2].exists():
        cases.append((CORPUS[2], "llm", JD))
    if not cases:
        # 与 check_regression 同一口径：0 用例录出的「空基线」会在 compare 时全判缺失，
        # 假绿比失败更糟。拒绝录制并给出与回归脚本一致的可执行修复提示。
        from check_regression import CORPUS_ROOT
        print(f"❌ 语料 0/{len(CORPUS)} 可用（{CORPUS_ROOT}），拒绝录空基线。")
        print("   先设 RESUME_CORPUS_DIR 指向语料根目录（12 份简历所在处）。")
        sys.exit(2)
    for i, (p, mode, jd) in enumerate(cases):
        d = out / f"{i:02d}_{mode}{'_jd' if jd else ''}"
        d.mkdir()
        cmd = [sys.executable, str(SCR / "run.py"), "diagnose", str(p), "--out", str(d / "r.md")]
        cmd += ["--offline"] if mode == "offline" else []
        cmd += ["--jd", str(jd)] if jd else []
        res = subprocess.run(cmd, capture_output=True, text=True, cwd=SCR, check=False)
        (d / "stdout.txt").write_text(_norm(res.stdout.replace(str(d), "<D>")) + f"\nexit={res.returncode}\n")
        for f in d.glob("r*"):
            f.write_text(_norm(f.read_text(encoding="utf-8")), encoding="utf-8")
        if CHROME.exists():
            pages = []
            for h in sorted(f for f in d.glob("r_*.html") if "交付版" in f.name):   # 含离线「r_调试版_交付版*」
                pdf = h.with_suffix(".pdf")
                # 独立的空 profile + 超时：否则会和已开着的 Chrome 抢单例，卡住不退（2026-11-18 实测）
                with tempfile.TemporaryDirectory() as prof:
                    subprocess.run([str(CHROME), "--headless", "--disable-gpu", "--no-pdf-header-footer",
                                    f"--user-data-dir={prof}", f"--print-to-pdf={pdf}", h.as_uri()],
                                   capture_output=True, timeout=120, check=False)
                pages.append(f"{h.name} {_pages(pdf)}")
                pdf.unlink()
            (d / "pages.txt").write_text("\n".join(pages) + "\n")
    print(f"{len(cases)} 组用例 → {out}" + ("" if CHROME.exists() else "（无 Chrome：未测页数）"))


# 方案 A（2026-11-17 用户拍板）：模板自动转义用 markupsafe，引号写法与旧 html.escape 不同、显示相同。
# 只允许这两种写法互换；其余任何字节差异照常判失败。md 与 stdout 不经 HTML 转义，不放宽。
_ENTITY = (("&#34;", "&quot;"), ("&#39;", "&#x27;"))


def _same(a: Path, b: Path, entities_ok: bool) -> bool:
    x, y = a.read_bytes(), b.read_bytes()
    if x == y:
        return True
    if not (entities_ok and a.suffix == ".html"):
        return False
    tx, ty = x.decode("utf-8"), y.decode("utf-8")
    for new, old in _ENTITY:
        tx, ty = tx.replace(new, old), ty.replace(new, old)
    return tx == ty


def compare(base: Path, cur: Path, entities_ok: bool = False) -> int:
    fa = {x.relative_to(base) for x in base.rglob("*") if x.is_file()}
    fb = {x.relative_to(cur) for x in cur.rglob("*") if x.is_file()}
    bad = sorted(f"缺失 {x}" for x in fa - fb) + sorted(f"多出 {x}" for x in fb - fa)
    bad += [f"不同 {x}" for x in sorted(fa & fb) if not _same(base / x, cur / x, entities_ok)]
    for line in bad:                       # 全部列出，不截断（曾因 tail 截断漏看餐厅漂移）
        print("  ✗", line)
    print("✅ 全部产物逐字节一致" if not bad else f"❌ {len(bad)} 个文件不一致")
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--entities-ok", action="store_true", help="HTML 允许 &#34;/&quot;、&#39;/&#x27; 互换")
    a = ap.parse_args()
    if a.record:
        build(ROOT / "base")
        sys.exit(0)
    if not (ROOT / "base").exists():
        sys.exit("没有基线：先在改代码前跑 --record")
    build(ROOT / "current")
    sys.exit(compare(ROOT / "base", ROOT / "current", a.entities_ok))
