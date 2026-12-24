"""交付版视觉验收：在目标介质（Chrome 打印态，105mm / A4）上量缺陷，不靠眼看。

  python3 check_visual.py [产物目录]      # 默认 ~/.cache/resume-scorer/golden/current（先跑 check_golden.py）

四项，任一不过退出码 1，全部列出、不截断：
  1. 越界：文字越出页面右边（会被打印切掉）
  2. 截断：省略号截断 / 被裁掉。稿件卷原句 .ctext 的 2 行截断是有意的（原句买家手里有原件），不计
  3. 对比度：买家可见文字 < WCAG 2.2 1.4.3（正文 4.5:1，大字 3:1）
  4. 整页缩小：打印 PDF 里 32pt 大分数实际字号 / 32 < 0.99（内容比纸宽时 Chrome 会整页缩小，正文变小）

需要：本机 Chrome、playwright（Python 包，用系统 Chrome，不下载浏览器）、pdfplumber。
2026-11-17 起用；当时修掉的问题：改写方向越界 41 处、18/25 份手机版被缩到 0.69–0.98。
"""
from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ROOT = Path.home() / ".cache" / "resume-scorer" / "golden" / "current"

_JS = r"""() => {
  const lum = c => { const m = c.match(/[\d.]+/g).map(Number).slice(0,3).map(v => v/255)
      .map(x => x <= 0.04045 ? x/12.92 : ((x+0.055)/1.055)**2.4); return 0.2126*m[0]+0.7152*m[1]+0.0722*m[2]; };
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const b = getComputedStyle(e).backgroundColor;
      if (b && !b.startsWith('rgba(0, 0, 0, 0)') && b !== 'transparent') return b; } return 'rgb(255,255,255)'; };
  const out = [];
  for (const page of document.querySelectorAll('.page')) {
    const pr = page.getBoundingClientRect(), right = pr.right - parseFloat(getComputedStyle(page).paddingRight);
    for (const el of page.querySelectorAll('*')) {
      const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
      if (!own) continue;
      const s = getComputedStyle(el), r = el.getBoundingClientRect(), t = el.textContent.trim().slice(0, 24);
      if (r.right > right + 1) out.push(['越界', el.className, t]);
      if (s.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) out.push(['截断', el.className, t]);
      else if (s.overflow === 'hidden' && el.scrollWidth > el.clientWidth + 1) out.push(['截断', el.className, t]);
      const a = lum(s.color), b = lum(bgOf(el)), cr = (Math.max(a,b)+0.05)/(Math.min(a,b)+0.05);
      const pt = parseFloat(s.fontSize) * 0.75, large = pt >= 18 || (pt >= 14 && parseInt(s.fontWeight) >= 700);
      if (cr < (large ? 3 : 4.5)) out.push(['对比度', el.className, `${cr.toFixed(2)} ${t}`]);
    }
  }
  return out;
}"""


def main() -> int:
    import pdfplumber
    from playwright.sync_api import sync_playwright
    logging.disable(logging.CRITICAL)
    root = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else ROOT
    # 只验 LLM（交付口径）产物；`r_调试版_交付版*` 是链路调试版、不交付，不占视觉验收（2026-11-18 用户拍板）
    files = sorted(f for f in root.glob("*/r_*.html") if "交付版" in f.name and "调试版" not in f.name)
    if not files:
        sys.exit(f"{root} 下没有交付版产物：先跑 check_golden.py")
    bad: list[str] = []
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as td:
        br = pw.chromium.launch(executable_path=CHROME)
        for f in files:
            narrow = "手机版" in f.name
            tag = f"{f.parent.name}/{'手机版' if narrow else 'A4'}"
            pg = br.new_page(viewport={"width": 397 if narrow else 794, "height": 1200})
            pg.goto(f.as_uri())
            pg.emulate_media(media="print")
            bad += [f"{tag}　{k}　{c}　{t}" for k, c, t in pg.evaluate(_JS)]
            pg.close()
            pdf = Path(td) / "p.pdf"
            subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={pdf}", f.as_uri()], capture_output=True, check=False)
            with pdfplumber.open(pdf) as d:
                scale = max(ch["size"] for p in d.pages for ch in p.chars) / 32
            if scale < 0.99:
                bad.append(f"{tag}　整页缩小　{scale:.2f}")
        br.close()
    for line in bad:
        print("  ✗", line)
    print(f"✅ {len(files)} 份交付版：无越界、无截断、对比度达 AA、无整页缩小" if not bad
          else f"❌ {len(bad)} 处问题")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
