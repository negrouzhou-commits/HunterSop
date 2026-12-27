#!/usr/bin/env python3
"""车泰斗私域 A组151：batch_api.py 输出后处理。
1) 从 md frontmatter「来源: <txt路径>」反查 txt 文件名（含 Aseq-姓名）
2) 重命名 md → 2026-12-25_<HHMMSS>-A<seq>-<姓名>-<公司>.md（对齐上一案命名）
3) frontmatter 插入 res_id_encode + 来源改为猎聘 URL（txt 元数据头里有）
4) 生成 manifest JSON（seq/rid/name/company/title/raw/out）
用法: python3 scripts/pd151_postprocess.py <profile_dir> <txt_dir> <manifest_out>
"""
import glob, json, os, re, sys

profile_dir, txt_dirs, manifest_out = sys.argv[1], sys.argv[2].split(','), sys.argv[3]

# txt 元数据: basename → (seq, name, rid, url)；按 basename 匹配（txt 可能在 _txt/_txt_done 间挪动）
txt_meta = {}
for td in txt_dirs:
  for tf in glob.glob(os.path.join(td, '*.txt')):
    head = open(tf, encoding='utf-8').read(400)
    rid = (re.search(r'res_id_encode: (\S+)', head) or [None, ''])[1]
    url = (re.search(r'来源: (\S+)', head) or [None, ''])[1]
    m = re.search(r'_A(\d+)-(.+)\.txt$', os.path.basename(tf))
    if m:
        txt_meta[os.path.basename(tf)] = dict(seq=m.group(1), name=m.group(2), rid=rid, url=url)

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
    newname = f"{ts}-A{meta['seq']}-{safe(meta['name'])}-{safe(comp)}.md"
    newpath = os.path.join(profile_dir, newname)
    if os.path.abspath(newpath) != os.path.abspath(md):
        os.rename(md, newpath)
    manifest.append(dict(seq=f"A{meta['seq']}", rid=meta['rid'], name=meta['name'],
                         company=comp, title=title,
                         raw=f"candidates/_raw/2026-12-25_hlc细抓_车泰斗私域_A{meta['seq']}.json",
                         out=newpath))
manifest.sort(key=lambda x: x['seq'])
json.dump(manifest, open(manifest_out, 'w'), ensure_ascii=False, indent=1)
print(f'manifest {len(manifest)} -> {manifest_out}; txt未匹配md数(含历史档案,正常): 跳过')
