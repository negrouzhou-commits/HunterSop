#!/usr/bin/env python3
"""细抓 id 契约校验（2026-12-29 新增，verify.sh 门禁 5）。

起因：广州健康产投案「简历编号异常」。
hlc_resume_ids.py gen 曾输出带引号行（"rid|seq|desc"），而旧 resume_batch_parallel.sh（已删，2026-12-29 统一用 .py 版）
曾用 `IFS='|' read -r rid` 不剥引号，引号被拼进 res_id_encode= URL，平台报「简历编号异常」。
两个组件由不同会话产出，各自自洽但契约断裂，且 check 只校验 id 值不校验格式——
校验绿了事故照发。本脚本把「格式必须可被消费方直接使用」固化成机器可判定规则。

规则：
  R1  所有 candidates/_lists/*细抓ids*.txt 每行必须是裸行：
      - 行首行尾无引号（" ' 均不允许）
      - rid 段匹配 ^[0-9A-Za-z]{20,}$（平台 res_id 实测 23-25 位，20 位下限留余量）
      - 整行 ≥3 个 | 分段（rid|seq|desc）
      - 行内无空格开头（防手抄缩进）
  R2  无重复 rid（批处理断点续跑按文件名去重，重复行会互相覆盖输出）
  R4  活跃案件档案（mtime ≤3 天）正文的 res_id_encode= 链接必须命中
      底稿集 ∪ _raw 文件名 ∪ candidates/*.md——B19/A8 类「档案里抄错一位」；
      行内含 已隐藏/失效/除名/留档不修 豁免词的跳过（历史除名记录）；
      mtime >3 天的历史档案不扫（存量底稿缺失不翻旧账）

用法：
  python3 scripts/check_resume_ids_contract.py            # 校验全部 ids 文件
  python3 scripts/check_resume_ids_contract.py <file>...  # 校验指定文件
退出码：0 = 全部通过；1 = 有违反（打印每条违反 + 修复指令）。
"""
import json
import re
import sys
from glob import glob
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RID_RE = re.compile(r"^[0-9A-Za-z]{20,}$")
# LinkedIn slug 句柄（2026-12-31 双平台，深读笔记：/in/<slug> 是 LinkedIn 的 res_id 对应物）；
# LinkedIn ids 行走「linkedin:」前缀标记，rid 段是 slug（3+ 位，含 . _ - %）
LINKEDIN_SLUG_RE = re.compile(r"^[A-Za-z0-9._%-]{3,}$")
LINKEDIN_PREFIX = "linkedin:"


def check_file(path: Path, draft_rids=None) -> list[str]:
    errors: list[str] = []
    seen_rids: dict[str, int] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not any(l.strip() for l in lines):
        errors.append(f"{path.name}: 空文件")
        return errors
    for n, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        line = raw
        if line != line.strip():
            errors.append(f"{path.name}:{n} 行首/行尾有空白（手抄缩进？）→ 去除空白重写该行")
        if line.startswith(('"', "'")) or line.endswith(('"', "'")):
            errors.append(
                f'{path.name}:{n} 行首/行尾带引号 → 这会被拼进 res_id_encode= URL，平台报「简历编号异常」。'
                f"用 python3 scripts/hlc_resume_ids.py gen <底稿.json> 重新生成（现输出裸行），或手工剥掉引号"
            )
            continue  # 引号行其他检查无意义
        parts = line.split("|")
        if len(parts) < 3:
            errors.append(f"{path.name}:{n} 分段少于 3（期望 rid|seq|desc）")
            continue
        rid = parts[0]
        # LinkedIn 行（2026-12-31 双平台）：linkedin:<slug>|seq|desc——slug 段单独校验
        if rid.startswith(LINKEDIN_PREFIX):
            slug = rid[len(LINKEDIN_PREFIX):]
            if not LINKEDIN_SLUG_RE.match(slug):
                errors.append(
                    f'{path.name}:{n} LinkedIn slug 段「{slug[:20]}…」不匹配 ^[A-Za-z0-9._%-]{{3,}}$'
                    f"（长度 {len(slug)}）→ 底稿核对（cards[].slug）"
                )
            if slug in seen_rids:
                errors.append(f"{path.name}:{n} slug 与第 {seen_rids[slug]} 行重复 → 删除重复行")
            seen_rids[slug] = n
            if draft_rids is not None and rid not in draft_rids:
                errors.append(
                    f'{path.name}:{n} slug「{slug[:20]}…」在全部 LinkedIn 搜索底稿中不存在 → '
                    f"句柄抄坏。修复：用 hlc_resume_ids.py gen 重出清单（需加 slug 支持），禁止手拼"
                )
            continue
        if not RID_RE.match(rid):
            errors.append(
                f'{path.name}:{n} rid 段「{rid[:8]}…」不匹配 ^[0-9A-Za-z]{{20,}}$'
                f"（长度 {len(rid)}）→ 底稿核对：python3 scripts/hlc_resume_ids.py check {path} <底稿.json...>"
            )
        if rid in seen_rids:
            errors.append(f"{path.name}:{n} rid 与第 {seen_rids[rid]} 行重复 → 删除重复行")
        seen_rids[rid] = n
        # R3（2026-12-30 A24 案）：rid 值必须存在于全部搜索底稿 JSON——
        # 22 位「格式合法」的抄坏 id 格式检查绿着穿过去，只有值核对能拦
        if draft_rids is not None and rid not in draft_rids:
            errors.append(
                f'{path.name}:{n} rid「{rid[:8]}…」（{len(rid)} 位）在全部搜索底稿中不存在 → '
                f"id 抄坏（A24 案同款：22 位 vs 底稿 23 位）。修复：用 "
                f"python3 scripts/hlc_resume_ids.py gen <底稿.json> 重出清单，禁止手拼该行"
            )
    return errors


def main() -> int:
    args = sys.argv[1:]
    if args:
        files = [Path(a) for a in args]
    else:
        files = [Path(p) for p in glob(str(REPO / "candidates/_lists/*细抓ids*.txt"))]
    if not files:
        print("NO_FILES: 未找到 *细抓ids*.txt（无细抓任务时属正常）")
        return 0
    all_errors: list[str] = []
    # R3 数据源：全部底稿 JSON 的 resume_id / encodeResId / slug
    draft_rids: set[str] = set()
    for fp in glob(str(REPO / "candidates/_lists/**/*.json"), recursive=True):
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except Exception:
            continue
        cards = d.get("cards", []) if isinstance(d, dict) else (d if isinstance(d, list) else [])
        for c in cards or []:
            if isinstance(c, dict):
                for k in ("resume_id", "encodeResId"):
                    v = str(c.get(k) or "")
                    if len(v) >= 20:
                        draft_rids.add(v)
                v = str(c.get("slug") or "")  # LinkedIn 底稿句柄（R3 同款值核对）
                if v:
                    draft_rids.add("linkedin:" + v)
    # R3b（2027-01-01 C38 案）：触达开页清单 json 的 rid 必须全部命中底稿集
    for jp in glob(str(REPO / "candidates/_lists/*开页清单*.json")):
        try:
            items = json.load(open(jp, encoding="utf-8"))
        except Exception:
            continue
        for item in items if isinstance(items, list) else []:
            rid = str(item.get("rid") or "")
            if len(rid) >= 20 and draft_rids and rid not in draft_rids:
                all_errors.append(
                    f"{Path(jp).name}: {item.get('seq','?')}（{item.get('name','')}）rid 不在底稿集"
                    f"——C38 案同款转写错误，用粗筛A组 ids 主清单值覆写")
    # R4（2027-01-01）：活跃案件档案正文 rid 值核对（B19/A8 类档案抄错）
    import time as _time
    _EXEMPT = ("已隐藏", "失效", "除名", "留档不修")
    aux_rids: set[str] = set(draft_rids)
    for fp in glob(str(REPO / "candidates/_raw/*")):
        for tok in re.findall(r"[0-9A-Za-z]{20,}", Path(fp).stem):
            aux_rids.add(tok)
    for fp in glob(str(REPO / "candidates/*.md")):
        try:
            t = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for m in re.finditer(r"res_id_encode[\"':=\s]+([0-9A-Za-z]{20,})", t):
            aux_rids.add(m.group(1))
    cutoff = _time.time() - 3 * 86400
    for mp in glob(str(REPO / "案件/案件档案*.md")):
        mp_path = Path(mp)
        if mp_path.stat().st_mtime < cutoff:
            continue  # 历史档案不翻旧账
        try:
            lines = open(mp, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for ln in lines:
            for m in re.finditer(r"res_id_encode=([0-9A-Za-z]{20,})", ln):
                rid = m.group(1)
                if rid in aux_rids:
                    continue
                if any(w in ln for w in _EXEMPT):
                    continue
                all_errors.append(
                    f"{mp_path.name}: res_id_encode={rid[:8]}…（{len(rid)} 位）在底稿/_raw/结构化档案中"
                    f"均不存在 → 档案抄坏（B19/A8 类：差一两位）。修复：底稿机器核对后订正档案")
    for f in files:
        if not f.exists():
            all_errors.append(f"{f}: 文件不存在")
            continue
        all_errors.extend(check_file(f, draft_rids))
    for e in all_errors:
        print(e)
    print(f"CHECKED={len(files)} ERRORS={len(all_errors)}")
    return 1 if all_errors else 0


if __name__ == "__main__":
    sys.exit(main())
