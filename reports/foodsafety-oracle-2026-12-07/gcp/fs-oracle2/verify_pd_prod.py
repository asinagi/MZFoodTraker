"""GET-only production check (public HTTPS, no login, no secret): what the screens show for each approved food
(/foods/{id}/public-supply, the record the product list reads) equals the Oracle fs_* tables (/public-data/*).
Usage: python verify_pd_prod.py https://34-64-236-178.sslip.io out.json"""
import json
import statistics
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

site, out = sys.argv[1].rstrip('/'), sys.argv[2]
times = []


def get(path):
    t = time.perf_counter()
    try:
        with urlopen(Request(site + path, headers={'User-Agent': 'mz-fs-check'}), timeout=90) as r:
            body, status = r.read(), r.status
    except HTTPError as e:
        body, status = e.read(), e.code
    times.append({'path': path.split('?')[0], 'ms': round((time.perf_counter() - t) * 1000), 'bytes': len(body), 'status': status})
    return status, json.loads(body or b'{}')


report, checks = {'foods': []}, []


def check(name, ok, detail=''):
    checks.append({'name': name, 'ok': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + name + (' | ' + str(detail) if detail != '' else ''), flush=True)


s, status = get('/api/v1/public-data/status')
check('status 200 from oracle', s == 200 and status['data']['provider']['storage'] == 'oracle', status.get('data', {}).get('counts'))
report['status'] = status.get('data')
by_food = {f['food_id']: f for f in status['data']['foods']}
s, foods = get('/api/v1/foods?limit=100')
for food in foods['data']['items']:
    fid, name = food['food_id'], food['canonical_name']
    s1, ps = get('/api/v1/foods/%s/public-supply' % fid)
    s2, an = get('/api/v1/public-data/foods/%s/analysis' % fid)
    totals = {}
    for match in (None, 'core', 'derived', 'other'):
        s3, lst = get('/api/v1/public-data/products?food_id=%s&limit=1%s' % (fid, '&match=' + match if match else ''))
        totals[match or 'all'] = lst['page']['total_items'] if s3 == 200 else ('HTTP %d' % s3)
    d = ps.get('data') or {}
    counts = d.get('counts') or {}
    st = by_food.get(fid) or {}
    entry = {'food_id': fid, 'name': name, 'supply_state': d.get('state'), 'fetched_at': d.get('fetched_at'), 'supply_counts': counts,
             'truncated': (d.get('market') or {}).get('truncated'), 'source_totals': (d.get('market') or {}).get('source_totals'),
             'oracle_totals': totals, 'status_linked': st.get('linked_products'), 'status_provider_total': st.get('provider_i1250_total_for_names'),
             'last_mode': st.get('last_mode'), 'last_success_at': st.get('last_success_at'), 'analysis_state': (an.get('data') or {}).get('state'),
             'monthly_core_supply': sum(m.get('core_products', 0) for m in d.get('monthly_permits') or []),
             'monthly_core_analysis': sum(m.get('products', 0) for m in (an.get('data') or {}).get('monthly') or [])}
    report['foods'].append(entry)
    check('%s: screen record from Oracle (AVAILABLE)' % name, s1 == 200 and d.get('state') == 'AVAILABLE', d.get('fetched_at'))
    check('%s: products on screen = Oracle links' % name, counts.get('products') == totals['all'] == st.get('linked_products'),
          '%s / %s / %s' % (counts.get('products'), totals['all'], st.get('linked_products')))
    check('%s: core = Oracle core' % name, counts.get('core_products') == totals['core'], '%s / %s' % (counts.get('core_products'), totals['core']))
    check('%s: derived = Oracle derived' % name, counts.get('derived_products') == totals['derived'],
          '%s / %s' % (counts.get('derived_products'), totals['derived']))
    check('%s: monthly core reports (screen) = analysis' % name, entry['monthly_core_supply'] == entry['monthly_core_analysis'],
          '%s / %s' % (entry['monthly_core_supply'], entry['monthly_core_analysis']))
    recent = (d.get('recent_products') or [])[:1]
    if recent:
        s4, detail = get('/api/v1/public-data/products/%s' % quote(recent[0]['report_no']))
        dd = detail.get('data') or {}
        entry['sample_product'] = {'report_no': recent[0]['report_no'], 'status': s4, 'ingredients': len(dd.get('ingredients') or []),
                                   'datasets': (dd.get('product') or {}).get('datasets') or dd.get('datasets'), 'name_equal': (dd.get('product') or {}).get('name') == recent[0]['name']}
        check('%s: newest product detail with C002 ingredients' % name, s4 == 200 and entry['sample_product']['ingredients'] > 0,
              entry['sample_product'])
for path in ('/api/v1/public-data/ingredients?limit=5', '/api/v1/public-data/makers?limit=5', '/api/v1/public-data/food-types',
             '/api/v1/public-data/products?q=%s&limit=5' % quote('약과'), '/api/v1/public-data/products?limit=50'):
    s, _ = get(path)
    check('GET ' + path, s == 200)
s, nf = get('/api/v1/public-data/products/1234')
check('unknown report number -> 404 PRODUCT_NOT_FOUND', s == 404 and nf['error']['code'] == 'PRODUCT_NOT_FOUND')
ms = [t['ms'] for t in times if t['status'] == 200]
report['timing'] = {'requests': len(times), 'median_ms': statistics.median(ms), 'p95_ms': sorted(ms)[int(len(ms) * 0.95) - 1], 'max_ms': max(ms),
                    'slowest': sorted(times, key=lambda t: -t['ms'])[:5]}
report['checks'] = checks
print('timing', json.dumps(report['timing'], ensure_ascii=False))
print('TOTAL %d/%d' % (sum(c['ok'] for c in checks), len(checks)))
with open(out, 'w', encoding='utf-8') as f:
    json.dump(report, f, ensure_ascii=False, indent=1)
