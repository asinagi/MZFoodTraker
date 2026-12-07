"""VM-DEPLOY-1: acceptance of the public site, from any PC. GET requests, plus admin POSTs that must be refused, plus one
on-demand NAVER request only when automatic collection is on (it is a user feature with its own daily limit).

    python deploy/vm/check_public.py --site https://34-64-236-178.sslip.io --env data/deploy-gcp/app.env

The expected answers follow the server's collection state, read from the admin execution status:
  collection on   -> the detail screen's NAVER interest answers 200 with points
  collection off  -> it is refused (503, not configured)
Prints PASS/FAIL lines and a total; exit 0 only when every check passes. No secret is printed.
"""
import argparse
import base64
import http.client
import json
import re
import socket
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--site', default='https://34-64-236-178.sslip.io')
    parser.add_argument('--env', required=True, help='the app env file holding MZ_ADMIN_USER / MZ_ADMIN_PASSWORD')
    parser.add_argument('--ports', default='1521,8000,8020,8080,3389', help='ports that must be closed from the internet')
    args = parser.parse_args(argv)
    site = args.site.rstrip('/')
    host = urlsplit(site).hostname
    env = dict(l.split('=', 1) for l in Path(args.env).read_text(encoding='utf-8').splitlines() if '=' in l and not l.startswith('#'))
    cred = '%s:%s' % (env['MZ_ADMIN_USER'].strip("'"), env['MZ_ADMIN_PASSWORD'].strip("'"))
    results = []

    def call(path, method='GET', auth=False, headers=None, body=None):
        h = dict(headers or {})
        if auth:
            h['Authorization'] = 'Basic ' + base64.b64encode(cred.encode()).decode()
        try:
            with urlopen(Request(site + path, data=body, headers=h, method=method), timeout=90) as r:
                return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
        except HTTPError as e:
            return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}

    def check(name, ok, detail=''):
        results.append(bool(ok))
        print(('PASS ' if ok else 'FAIL ') + name + (' | ' + detail if detail else ''), flush=True)

    s, b, h = call('/healthz')
    check('healthz over HTTPS', s == 200, b.decode())
    check('HSTS header', 'max-age' in h.get('strict-transport-security', ''))
    s, b, _ = call('/')
    check('home page', s == 200 and b'<html' in b.lower(), '%d bytes' % len(b))
    health = json.loads(call('/api/v1/health')[1])['data']
    check('app health', health['status'] == 'ok', 'data_mode=%s' % health.get('data_mode'))
    foods = json.loads(call('/api/v1/foods?limit=100')[1])['data']['items']
    check('food list (database)', foods, '%d foods' % len(foods))
    check('no mock food shown', not any(re.search(r'mock|synthetic|TEST_', json.dumps(f, ensure_ascii=False), re.I) for f in foods))
    fid = foods[0]['food_id']
    name = foods[0]['canonical_name']
    found = json.loads(call('/api/v1/foods?q=' + quote(name[:2]))[1])['data']['items']
    check('search', any(f['food_id'] == fid for f in found), name[:2])
    for path in ('/api/v1/foods/%s' % fid, '/api/v1/foods/%s/timeline?period=30d&granularity=day' % fid, '/api/v1/foods/%s/metrics?period=30d' % fid,
                 '/api/v1/sources/status', '/api/v1/trends/rankings?source=instagram_graph&period=7d&limit=10', '/api/v1/foods/%s/public-supply' % fid,
                 '/api/v1/foods/%s/videos' % fid, '/api/v1/foods/%s/instagram-insights' % fid, '/api/v1/foods/%s/trends-explore' % fid,
                 '/api/v1/foods/%s/search-trends' % fid):
        check('GET ' + path.split('?')[0].replace(fid, '{id}'), call(path)[0] == 200)
    # FS-ORACLE-1: 식품안전나라 rows in Oracle. Before the operator's one-time migration the routes answer 503 public_data_not_ready.
    s, b, _ = call('/api/v1/public-data/status')
    body = json.loads(b or b'{}')
    reason = ((body.get('error') or {}).get('details') or [{}])[0].get('reason')
    if s == 503 and reason == 'public_data_not_ready':
        check('GET /api/v1/public-data/status', True, 'fs_* tables not migrated yet (deploy/vm/public_data.sh --migrate)')
    else:
        counts = (body.get('data') or {}).get('counts') or {}
        check('GET /api/v1/public-data/status', s == 200 and body['data']['provider']['storage'] == 'oracle',
              'products=%s links=%s' % (counts.get('products'), counts.get('food_product_links')))
        listed = json.loads(call('/api/v1/public-data/products?limit=1')[1])
        check('public-data products match status', s == 200 and listed['page']['total_items'] == counts.get('products'))
        for path in ('/api/v1/public-data/foods/%s/analysis' % fid, '/api/v1/public-data/food-types', '/api/v1/public-data/makers?limit=5',
                     '/api/v1/public-data/ingredients?limit=5'):
            check('GET ' + path.split('?')[0].replace(fid, '{id}'), call(path)[0] == 200)
        first = listed['data']['items'][:1]
        if first:
            check('GET /api/v1/public-data/products/{report_no}', call('/api/v1/public-data/products/' + first[0]['report_no'])[0] == 200)
    for kind in ('DISH', 'PRODUCT', 'INGREDIENT', 'FOOD_CONCEPT'):
        items = json.loads(call('/api/v1/foods?kind=%s&limit=100' % kind)[1])['data']['items']
        check('category filter %s' % kind, all(f['entity_kind'] == kind for f in items), '%d foods' % len(items))
    check('developer page hidden', call('/developer.html')[0] == 404)
    check('public POST refused', call('/', method='POST', body=b'{}')[0] == 405)
    check('cross-site API read refused', call('/api/v1/health', headers={'Origin': 'https://evil.example'})[0] == 403)
    s, _, h = call('/admin/')
    check('admin needs login', s == 401 and 'Basic' in h.get('www-authenticate', ''))
    s, page, h = call('/admin/', auth=True)
    check('admin login (HTTPS)', s == 200 and re.search(rb'name="mz-admin-token" content="[^"]{32,}"', page), 'frame=%s' % h.get('x-frame-options'))
    status = json.loads(call('/admin/api/execution/status', auth=True)[1])
    auto = status.get('automatic') or {}
    collecting = bool(auto.get('running')) and not auto.get('paused')
    check('admin execution status', 'automatic' in status, 'collection %s (paused=%s, last tick %s)' % (
        'ON' if collecting else 'OFF', auto.get('paused'), auto.get('last_tick_at')))
    s, b, _ = call('/api/v1/foods/%s/search-interest?period=30d' % fid)
    if collecting:
        points = json.loads(b)['data'].get('points', []) if s == 200 else []
        check('on-demand NAVER answers while collection is on', s == 200 and points, 'status %d, %d points' % (s, len(points)))
    else:
        check('on-demand NAVER refused while collection is off', s != 200, 'status %d' % s)
    same = {'Origin': site, 'Content-Type': 'application/json'}
    check('admin POST without write token -> 401', call('/admin/api/foods/resolve', 'POST', True, same, b'{}')[0] == 401)
    check('admin POST cross-origin -> 403', call('/admin/api/foods/resolve', 'POST', True, dict(same, Origin='https://evil.example'), b'{}')[0] == 403)
    check('admin POST without login -> 401', call('/admin/api/foods/resolve', 'POST', False, same, b'{}')[0] == 401)
    c = http.client.HTTPConnection(host, 80, timeout=20)
    c.request('GET', '/admin/')
    r = c.getresponse()
    check('HTTP admin redirects to HTTPS before any login', r.status in (301, 302, 307, 308) and r.getheader('Location', '').startswith('https://'),
          '%d' % r.status)
    for port in (int(p) for p in args.ports.split(',') if p):
        sock = socket.socket()
        sock.settimeout(4)
        try:
            closed = sock.connect_ex((host, port)) != 0
        finally:
            sock.close()
        check('port %d closed from the internet' % port, closed)
    print('TOTAL %d/%d' % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
