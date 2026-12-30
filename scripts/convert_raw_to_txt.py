#!/usr/bin/env python3
"""细抓 raw JSON → batch_api.py 可吃的 txt（带元数据头，供结构化填 res_id_encode）。
用法: python3 scripts/convert_raw_to_txt.py <raw_glob> <out_dir> <prefix>
"""
import glob, json, sys, os, re

pattern, out_dir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out_dir, exist_ok=True)
n = 0
for f in sorted(glob.glob(pattern)):
    m = re.search(r'_A(\d+)\.json$', f)
    if not m: continue
    seq = m.group(1)
    d = json.load(open(f))
    if not d.get('ok') or len(d.get('text') or '') < 500:
        print(f'skip invalid: {f}'); continue
    url = d.get('url') or ''
    rid = ''
    rm = re.search(r'res_id_encode=([0-9A-Za-z]+)', url)
    if rm: rid = rm.group(1)
    elif str(d.get('title') or '').startswith('API:'):
        # 2026-12-30 补：API 模式（hlc resume --api）的 url 不带 res_id，rid 在 title（"API:<rid>"）
        rid = str(d['title'])[4:].strip()
    name_m = re.search(r'([\u4e00-\u9fffA-Za-z])\*\*', d['text'])
    name = name_m.group(0) if name_m else 'unknown'
    # 2026-12-25 根治「周华海」串档：剥掉猎聘详情页页眉噪音（猎场福利站/账号名/导航菜单），
    # 正文从「中文简历」或「简历编号」起——不剥则 LLM 会把页眉猎头账号名当候选人姓名（H1+摘要双污染）
    text = d['text']
    for anchor in ('中文简历', '简历编号'):
        i = text.find(anchor)
        if i >= 0:
            text = text[i:]
            break
    out = os.path.join(out_dir, f'{prefix}A{seq}-{name}.txt')
    with open(out, 'w', encoding='utf-8') as w:
        w.write(f"res_id_encode: {rid}\n来源: {url}\n抓取时间: {d.get('saved_at','2026-12-25')}\n\n")
        w.write(text)
    n += 1
print(f'converted {n} files -> {out_dir}')
# 2026-12-30 防复发：有输入却 0 转换 = 格式/命名不匹配，必须炸出来而不是退出码 0 静默溜走
if n == 0:
    print('ERROR: glob 有匹配但全部被跳过——检查文件名约定（_A<纯数字>.json）与 raw JSON 结构（ok/text≥500）', file=sys.stderr)
    sys.exit(1)
