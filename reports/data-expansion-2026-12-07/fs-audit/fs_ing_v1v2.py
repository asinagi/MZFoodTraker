"""GET-only: market ingredient values now vs the v1 audit (fs_metrics.json, SQL on Oracle at 2026-12-07 09:27Z)."""
import json, sys, urllib.request
SITE = 'https://34-64-236-178.sslip.io'
v1 = json.load(open(sys.argv[1], encoding='utf-8'))['foods']
res = {}
for fid, f in v1.items():
    req = urllib.request.Request(SITE + '/api/v1/foods/' + fid + '/public-supply', headers={'Accept': 'application/json', 'User-Agent': 'mz-audit'})
    m = json.load(urllib.request.urlopen(req, timeout=30))['data']['market']
    now_pairs = {(x['a'], x['b']): x['products'] for x in m['ingredient_pairs']}
    old_pairs = {(a, b): n for a, b, n, _ in f['ingredients']['pairs']}
    now_main = {x['name']: x['products'] for x in m['main_ingredients']}
    old_main = {a: n for a, n, _ in f['ingredients']['main']}
    res[f['name']] = {
        'ingredient_products': [f['ingredients']['products_with_text'], m['ingredient_products']],
        'pairs_changed': {' · '.join(k): [old_pairs.get(k), now_pairs.get(k)] for k in sorted(set(old_pairs) | set(now_pairs)) if old_pairs.get(k) != now_pairs.get(k)},
        'main_changed': {k: [old_main.get(k), now_main.get(k)] for k in sorted(set(old_main) | set(now_main)) if old_main.get(k) != now_main.get(k)},
        'top_pair_now': max(now_pairs.items(), key=lambda kv: kv[1]) if now_pairs else None,
    }
open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(res, ensure_ascii=False, indent=1, default=list))
