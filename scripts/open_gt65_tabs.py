import json, random, time, sys
from patchright.sync_api import sync_playwright

BASE = '/Users/zachchou/proj/Hunter/'
man = json.load(open(BASE + 'candidates/_lists/_车泰斗_gt65_打开清单.json'))
log = open('/tmp/open_gt65.log', 'a')

def p(*a):
    print(*a, flush=True)
    print(time.strftime('%H:%M:%S'), *a, file=log, flush=True)

pw = sync_playwright().start()
conn = pw.chromium.connect_over_cdp('http://127.0.0.1:8799')
ctx = conn.contexts[0]
p('connected, pages=', sum(1 for x in ctx.pages))
ok = 0
for i, m in enumerate(man, 1):
    pg = ctx.new_page()
    try:
        pg.goto(m['url'], wait_until='domcontentloaded', timeout=60000)
    except Exception as e:
        p('goto err', m['seq'], type(e).__name__, str(e)[:100])
    time.sleep(2)
    u = pg.url or ''
    if 'account/login' in u:
        p('LOGIN LOST at', m['seq'], u[:120]); break
    ok += 1
    p(f'[{i}/{len(man)}] opened {m["seq"]} {m["name"]} {m["score"]} | {u[:90]} | pages={len(ctx.pages)}')
    time.sleep(random.uniform(15, 45))
p('done, opened', ok)
