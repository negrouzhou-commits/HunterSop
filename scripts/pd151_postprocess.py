#!/usr/bin/env python3
"""batch_api.py 输出后处理（通用版，2026-12-29 从车泰斗私域一次性脚本泛化）。
1) 从 md frontmatter「来源: <txt路径>」反查 txt 文件名（含 Aseq-姓名）
2) 重命名 md → <前缀>_<HHMMSS>-A<seq>-<姓名>-<公司>.md
   —— 前缀默认取 txt 文件名的前缀段（A01 之前的部分），根治 build_match_manifest
   的 prefix 过滤与文件名脱节问题（audit A-2）
3) frontmatter 插入 res_id_encode + 来源改为猎聘 URL（txt 元数据头里有）
4) 生成 manifest JSON（seq/rid/name/company/title/raw/out）
用法: python3 scripts/pd151_postprocess.py <profile_dir> <txt_dir> <manifest_out> [--date YYYY-MM-DD] [--raw-prefix <raw文件名前缀>]
  --date        重命名用的时间戳日期段（默认今天）
  --raw-prefix  manifest 的 raw 路径文件名前缀（默认 candidates/_raw/<date>_hlc细抓_ 通用形态）
"""
import glob, json, os, re, sys
from datetime import date as _date

_args = sys.argv[1:]
profile_dir, txt_dirs, manifest_out = _args[0], _args[1].split(','), _args[2]
RENAME_DATE = _date.today().isoformat()
RAW_PREFIX = None
CASE_PREFIX = None
i = 3
while i < len(_args):
    if _args[i] == '--date' and i + 1 < len(_args):
        RENAME_DATE = _args[i + 1]; i += 2
    elif _args[i] == '--raw-prefix' and i + 1 < len(_args):
        RAW_PREFIX = _args[i + 1]; i += 2
    elif _args[i] == '--prefix' and i + 1 < len(_args):
        CASE_PREFIX = _args[i + 1]; i += 2
    else:
        i += 1

# txt 元数据: basename → (seq, name, rid, url)；按 basename 匹配（txt 可能在 _txt/_txt_done 间挪动）
# 2026-12-29 事故守卫：曾把 candidates/_txt_done（含全部历史案 txt）整目录传入 → 300 个历史 md 被误
# 重命名（车泰斗私域/长河硅基/粤传媒）。规则：① 传 --prefix 只处理该前缀的 txt；
# ② 没传 --prefix 且检测到 >1 个案件前缀 → 直接中止（要求显式 --prefix）。
def _txt_prefix(base):
    mm = re.match(r'(.+?)A\d+-', base)
    return mm.group(1) if mm else ''

_all_txt = []
for td in txt_dirs:
    _all_txt.extend(glob.glob(os.path.join(td, '*.txt')))
if CASE_PREFIX:
    _all_txt = [t for t in _all_txt if os.path.basename(t).startswith(CASE_PREFIX)]
else:
    _pref = {_txt_prefix(os.path.basename(t)) for t in _all_txt}
    _pref = {x for x in _pref if x}
    if len(_pref) > 1:
        sys.exit(f'✗ 检测到 {len(_pref)} 个案件前缀（{sorted(_pref)[:5]}…）——请显式传 --prefix <案件前缀> 只处理本案')
txt_meta = {}
for tf in _all_txt:
    head = open(tf, encoding='utf-8').read(400)
    rid = (re.search(r'res_id_encode: (\S+)', head) or [None, ''])[1]
    url = (re.search(r'来源: (\S+)', head) or [None, ''])[1]
    m = re.search(r'A(\d+)-(.+)\.txt$', os.path.basename(tf))  # 兼容 <前缀>_A01 与 <前缀>A01 两种（2026-12-29）
    if m:
        txt_meta[os.path.basename(tf)] = dict(seq=m.group(1), name=m.group(2), rid=rid, url=url, txt_base=os.path.basename(tf))

by_rid = {v['rid']: v for v in txt_meta.values() if v.get('rid')}
manifest, missing = [], []
for md in sorted(glob.glob(os.path.join(profile_dir, '*.md'))):
    s = open(md, encoding='utf-8').read()
    src = re.search(r'^来源: (.+)$', s, re.M)
    meta = txt_meta.get(os.path.basename(src.group(1).strip())) if src else None
    if not meta:  # 幂等：已处理文件的来源已是猎聘 URL → 按 res_id_encode 二次匹配
        ridm = re.search(r'^res_id_encode: (\S+)$', s, re.M) or re.search(r'res_id_encode=([0-9A-Za-z]{20,})', src.group(1) if src else '')
        if ridm: meta = by_rid.get(ridm.group(1))
    if not meta:
        continue  # 非本案文件（历史档案），静默跳过
    comp = (re.search(r'^当前公司: (.+)$', s, re.M) or [None, '']) [1]
    title = (re.search(r'^当前职位: (.+)$', s, re.M) or [None, ''])[1]
    # frontmatter 注入 res_id_encode + 换来源为猎聘 URL + 姓名纠正（列表卡姓名为准，
    # batch_api 偶把页眉猎头账号名「周华海」当候选人姓名）
    changed = False
    if meta['rid'] and 'res_id_encode:' not in s:
        s = s.replace(f"来源: {src.group(1)}", f"res_id_encode: {meta['rid']}\n来源: {meta['url']}", 1)
        changed = True
    nm = re.search(r'^姓名: (.+)$', s, re.M)
    if nm and meta['name'] and nm.group(1).strip() not in (meta['name'], meta['name']+'**'):
        s = s.replace(f"姓名: {nm.group(1)}", f"姓名: {meta['name']}", 1)
        changed = True
    # H1 姓名串档修正（batch_api 偶把页眉猎头账号名「周华海」当姓名，2026-12-25 实测 25/65 份）
    nm2 = re.search(r'^姓名: (.+)$', s, re.M)
    h1 = re.search(r'^# (.+?) — ', s, re.M)
    if nm2 and h1:
        want, got = nm2.group(1).strip(), h1.group(1).strip()
        if got != want and got.rstrip('*') != want.rstrip('*'):
            s = s.replace(f'# {got} — ', f'# {want} — ', 1)
            changed = True
    if changed:
        open(md, 'w', encoding='utf-8').write(s)
    base = os.path.basename(md)
    m2 = re.match(r'(\d{4}-\d{2}-\d{2}_\d{6})', base)
    if m2:
        ts = m2.group(1)
    else:  # 曾被错误 rename 丢了时间戳 → 从 frontmatter 抓取时间重建
        gm = re.search(r'^抓取时间: (\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}):(\d{2})', s, re.M)
        ts = f"{gm.group(1)}_{gm.group(2)}{gm.group(3)}{gm.group(4)}" if gm else base.split('_')[0]
    safe = lambda x: re.sub(r'[/\\:*?"<>|\s]', '', x or '')[:40]
    # 案件前缀：从 txt 文件名取（<前缀>A<seq>-<姓名>.txt 的前缀段），保证
    # build_match_manifest --prefix 过滤能按文件名命中（audit A-2 根治）
    tf_base = meta.get('txt_base') or ''
    pm = re.match(r'(.+?)A\d+-', tf_base)
    case_prefix = pm.group(1) if pm else ''
    newname = f"{case_prefix}{RENAME_DATE}_{ts.split('_', 1)[-1] if '_' in ts else ts}-A{meta['seq']}-{safe(meta['name'])}-{safe(comp)}.md"
    newpath = os.path.join(profile_dir, newname)
    if os.path.abspath(newpath) != os.path.abspath(md):
        os.rename(md, newpath)
    manifest.append(dict(seq=f"A{meta['seq']}", rid=meta['rid'], name=meta['name'],
                         company=comp, title=title,
                         raw=(f"candidates/_raw/{RAW_PREFIX}_A{meta['seq']}.json" if RAW_PREFIX
                              else f"candidates/_raw/{RENAME_DATE}_hlc细抓_A{meta['seq']}.json"),
                         out=newpath))
manifest.sort(key=lambda x: x['seq'])
json.dump(manifest, open(manifest_out, 'w'), ensure_ascii=False, indent=1)
print(f'manifest {len(manifest)} -> {manifest_out}; txt未匹配md数(含历史档案,正常): 跳过')
