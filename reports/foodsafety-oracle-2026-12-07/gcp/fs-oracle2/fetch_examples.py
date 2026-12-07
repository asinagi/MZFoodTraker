"""GET-only: save real production API responses as handover examples (lists trimmed, nothing else changed).
Usage: python fetch_examples.py https://34-64-236-178.sslip.io <outdir>"""
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

site, out = sys.argv[1].rstrip('/'), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
index = []


def get(path):
    try:
        with urlopen(Request(site + path, headers={'User-Agent': 'mz-fs-handover'}), timeout=90) as r:
            return r.status, json.loads(r.read() or b'{}')
    except HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def trim(value, keep, path=''):
    """Lists longer than keep are cut to keep items; the cut is recorded next to the list."""
    if isinstance(value, dict):
        res = {}
        for k, v in value.items():
            res[k] = trim(v, keep, path + '.' + k)
            if isinstance(v, list) and len(v) > keep:
                res[k + '__trimmed'] = '%d of %d items shown' % (keep, len(v))
        return res
    if isinstance(value, list):
        return [trim(v, keep, path) for v in value[:keep]]
    return value


def save(name, path, keep=3, note=''):
    status, body = get(path)
    (out / (name + '.json')).write_text(json.dumps({'request': 'GET ' + path, 'http_status': status,
                                                     'fetched_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                                     'response': trim(body, keep)}, ensure_ascii=False, indent=2) + '\n',
                                         encoding='utf-8')
    index.append({'file': name + '.json', 'request': 'GET ' + path, 'status': status, 'note': note})
    print(status, path, flush=True)
    return body


status = save('01_public-data_status', '/api/v1/public-data/status', keep=20)
foods = {f['canonical_name']: f['food_id'] for f in get('/api/v1/foods?limit=100')[1]['data']['items']}
yakgwa = foods.get('약과')
first = get('/api/v1/public-data/products?food_id=%s&match=core&limit=1' % yakgwa)[1]['data']['items'][0]
save('02_products_by_food', '/api/v1/public-data/products?food_id=%s&match=core&limit=2' % yakgwa, keep=2)
save('03_product_detail', '/api/v1/public-data/products/%s' % quote(first['report_no']), keep=40)
save('04_ingredients_by_food', '/api/v1/public-data/ingredients?food_id=%s&kind=INGREDIENT&limit=3' % yakgwa, keep=3)
save('05_makers_by_food', '/api/v1/public-data/makers?food_id=%s&limit=3' % yakgwa, keep=3)
save('06_food_types_by_food', '/api/v1/public-data/food-types?food_id=%s' % yakgwa, keep=5)
save('07_food_analysis_core', '/api/v1/public-data/foods/%s/analysis' % yakgwa, keep=6)
save('08_food_public_supply', '/api/v1/foods/%s/public-supply' % yakgwa, keep=4)
save('09_products_date_filter', '/api/v1/public-data/products?food_id=%s&reported_from=2025-01-01&reported_to=2025-12-31&limit=1' % yakgwa, keep=1)
save('10_error_match_without_food', '/api/v1/public-data/products?match=core', keep=3)
save('11_error_unknown_food', '/api/v1/public-data/foods/FOOD_doesnotexist/analysis', keep=3)
(out / 'INDEX.json').write_text(json.dumps({'site': site, 'foods': foods, 'examples': index}, ensure_ascii=False, indent=2) + '\n',
                                encoding='utf-8')
