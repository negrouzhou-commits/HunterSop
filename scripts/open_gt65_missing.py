import json, random, time
from patchright.sync_api import sync_playwright

BASE='/Users/zachchou/proj/Hunter/'
man=json.load(open(BASE+'candidates/_lists/_车泰斗_gt65_补开清单.json'))
log=open('/tmp/open_gt65_missing.log','a')
def p(*a): print(time.strftime('%H:%M:%S'),*a,flush=True); print(time.strftime('%H:%M:%S'),*a,file=log,flush=True)
pw=sync_playwright().start(); conn=pw.chromium.connect_over_cdp('http://127.0.0.1:8799'); ctx=conn.contexts[0]
for i,m in enumerate(man,1):
    pg=ctx.new_page()
    try: pg.goto(m['url'], wait_until='domcontentloaded', timeout=60000)
    except Exception as e: p('err',m['seq'],str(e)[:80])
    time.sleep(2)
    if 'account/login' in (pg.url or ''): p('LOGIN LOST',m['seq']); break
    p(f'[{i}/{len(man)}] reopened {m["seq"]} {m["name"]} {m["score"]} pages={len(ctx.pages)}')
    time.sleep(random.uniform(15,45))
p('done')
