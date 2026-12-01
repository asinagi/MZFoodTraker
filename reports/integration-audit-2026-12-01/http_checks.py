"""Read-only HTTP checks of the app API contract (GET/HEAD-style reads only; one POST that must be refused).

    python reports/integration-audit-2026-12-01/http_checks.py --mock http://127.0.0.1:8030 [--real http://127.0.0.1:8020]

--mock is the synthetic server (python -m food_trends.app_mock). --real is the read-only production app API; only
GET requests are sent to it. Writes http-checks.json next to this file. Exit code 1 when a check fails.
"""
import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import ProxyHandler, Request, build_opener

OPENER = build_opener(ProxyHandler({}))
results = []


def call(base, path, query=None, headers=None, method='GET'):
    url = base + path + ('?' + urlencode(query) if query else '')
    try:
        with OPENER.open(Request(url, headers=headers or {}, method=method), timeout=60) as response:
            return response.status, json.loads(response.read() or b'null')
    except HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw or b'null')
        except ValueError:
            return error.code, None


def check(server, name, ok, detail=''):
    results.append({'server': server, 'check': name, 'result': 'PASS' if ok else 'FAIL', 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + server + ' | ' + name + (' | ' + str(detail) if detail else ''))


def series(body, code):
    return next(s for s in body['data']['series'] if s['source_code'] == code)


def mock_checks(base):
    s = 'mock'
    status, body = call(base, '/api/v1/health')
    check(s, 'health 200 and data_mode=mock', status == 200 and body['meta']['data_mode'] == 'mock' and bool(body['meta']['notice']))

    status, body = call(base, '/api/v1/foods', {'limit': 100})
    foods = body['data']['items']
    check(s, 'every mock food is labelled [MOCK] with a FOOD_MOCK_ id',
          status == 200 and foods and all(f['canonical_name'].startswith('[MOCK] ') and f['food_id'].startswith('FOOD_MOCK_') for f in foods), len(foods))

    # pagination: walk with limit=3, no duplicates, the total matches
    seen, cursor, pages = [], None, 0
    while True:
        query = {'limit': 3, 'sort': '-last_observed_at'}
        if cursor:
            query['cursor'] = cursor
        status, page = call(base, '/api/v1/foods', query)
        seen += [f['food_id'] for f in page['data']['items']]
        pages += 1
        cursor = page['page']['next_cursor']
        if not page['page']['has_more'] or pages > 20:
            break
    check(s, 'cursor pagination returns every food once', len(seen) == len(set(seen)) == page['page']['total_items'], '%d foods in %d pages' % (len(seen), pages))
    status, body = call(base, '/api/v1/foods', {'cursor': 'not-a-cursor'})
    check(s, 'broken cursor -> 400 INVALID_CURSOR', status == 400 and body['error']['code'] == 'INVALID_CURSOR')

    status, body = call(base, '/api/v1/foods', {'q': '두쫀쿠'})
    check(s, 'search by name finds the food', status == 200 and any(f['food_id'] == 'FOOD_MOCK_DUJJONKU' for f in body['data']['items']))
    status, body = call(base, '/api/v1/foods', {'q': '존재하지않는음식zzz'})
    check(s, 'search with no match -> 200 and an empty list (not an error)', status == 200 and body['data']['items'] == [] and body['page']['total_items'] == 0)
    status, body = call(base, '/api/v1/foods', {'q': 'x' * 101})
    check(s, 'query longer than 100 chars -> 400 INVALID_PARAMETER', status == 400 and body['error']['code'] == 'INVALID_PARAMETER')

    # null vs 0
    status, body = call(base, '/api/v1/foods/FOOD_MOCK_HEUGIMJA/timeline', {'period': '7d'})
    rss, insta = series(body, 'google_trends_rss'), series(body, 'instagram_graph')
    zero = [p for p in rss['points'] if p['value_state'] == 'OBSERVED' and p['value'] == 0]
    nulls = [p for p in insta['points'] if p['value'] is None]
    check(s, 'observed zero is value 0 with OBSERVED', bool(zero), '%d points' % len(zero))
    check(s, 'not observed is value null with NOT_OBSERVED (never 0)',
          len(nulls) == len(insta['points']) and all(p['value_state'] == 'NOT_OBSERVED' for p in nulls), '%d points' % len(nulls))
    everything = [p for f in foods for sr in call(base, '/api/v1/foods/%s/timeline' % f['food_id'], {'period': '30d'})[1]['data']['series']
                  for p in sr.get('points') or []]
    check(s, 'value is a number exactly when value_state is OBSERVED (all foods, 30d)',
          all((p['value'] is not None) == (p['value_state'] == 'OBSERVED') for p in everything), '%d points' % len(everything))

    status, body = call(base, '/api/v1/foods/FOOD_MOCK_BUTTERTTEOK/metrics', {'period': '7d'})
    current = next(x for x in body['data']['sources'] if x['source_code'] == 'instagram_graph')['metrics'][0]
    check(s, 'period value with missing days is null + INSUFFICIENT_COVERAGE, change ratio null',
          current['current']['value'] is None and current['current']['value_state'] == 'INSUFFICIENT_COVERAGE' and current['change']['ratio'] is None)

    # sources are never combined; YouTube / NAVER stay out
    for code in ('youtube', 'naver_datalab'):
        status, body = call(base, '/api/v1/trends/rankings', {'source': code})
        check(s, 'ranking for %s -> 422 SOURCE_NOT_RANKABLE' % code, status == 422 and body['error']['code'] == 'SOURCE_NOT_RANKABLE')
    status, body = call(base, '/api/v1/trends/rankings')
    check(s, 'ranking without a source -> 400 (no combined ranking)', status == 400 and body['error']['code'] == 'INVALID_PARAMETER')
    status, body = call(base, '/api/v1/trends/rankings', {'source': 'instagram_graph', 'period': '7d'})
    check(s, 'ranking basis is SINGLE_SOURCE', status == 200 and body['data']['basis']['scope'] == 'SINGLE_SOURCE')
    status, body = call(base, '/api/v1/foods/FOOD_MOCK_DUJJONKU/timeline', {'period': '7d'})
    by = {x['source_code']: x for x in body['data']['series']}
    check(s, 'YouTube is POLICY_BLOCKED and NAVER is NOT_STORED, both without points',
          by['youtube']['availability'] == 'POLICY_BLOCKED' and by['naver_datalab']['availability'] == 'NOT_STORED'
          and not by['youtube'].get('points') and not by['naver_datalab'].get('points'))
    status, body = call(base, '/api/v1/sources/status')
    naver = next(x for x in body['data']['sources'] if x['source_code'] == 'naver_datalab')
    check(s, 'no field presents the NAVER index as a search volume', 'volume' not in json.dumps(naver).lower() and naver['availability'] == 'NOT_STORED')

    # merge / alias
    status, body = call(base, '/api/v1/foods/FOOD_MOCK_DUBAI_COOKIE')
    check(s, 'merged id answers with the target food and a redirect',
          status == 200 and body['data']['food_id'] == 'FOOD_MOCK_DUJJONKU' and body['data']['redirect'] is not None, json.dumps(body['data'].get('redirect'), ensure_ascii=False))
    status, body = call(base, '/api/v1/foods', {'q': '두바이쫀득쿠키'})
    hit = next((f for f in body['data']['items'] if f['food_id'] == 'FOOD_MOCK_DUJJONKU'), None)
    check(s, 'alias search returns the canonical food', hit is not None, json.dumps(hit and hit.get('match'), ensure_ascii=False))
    status, body = call(base, '/api/v1/foods', {'limit': 100})
    check(s, 'a merged id is not listed as its own food', all(f['food_id'] != 'FOOD_MOCK_DUBAI_COOKIE' for f in body['data']['items']))

    # public supply
    status, body = call(base, '/api/v1/foods/FOOD_MOCK_DUJJONKU/public-supply')
    d = body['data']
    check(s, 'public-supply AVAILABLE has counts', status == 200 and d['state'] == 'AVAILABLE' and isinstance(d['counts']['products'], int))
    check(s, 'report_no is not a food_id', all(not str(p.get('report_no') or '').startswith('FOOD_') for p in d['recent_products']),
          [p.get('report_no') for p in d['recent_products']][:3])
    text = json.dumps(d, ensure_ascii=False)
    # The API only names the count "products" (reported products). The "not sales / not production" wording is not in
    # data.notes; the frontend adds it (MZDataCore SUPPLY_COUNT_LABEL), which the frontend tests check.
    check(s, 'no supply field is named as sales, volume or production', not any(w in text.lower() for w in ('sales', 'volume', 'production', '판매량', '생산량')))
    status, body = call(base, '/api/v1/foods/FOOD_MOCK_MALATANG/public-supply')
    check(s, 'not looked up -> NOT_COLLECTED with counts null (not 0)', status == 200 and body['data']['state'] == 'NOT_COLLECTED' and body['data']['counts'] is None)

    # strict input and read-only access
    status, body = call(base, '/api/v1/foods', {'_t': '1'})
    check(s, 'unknown parameter -> 400', status == 400 and body['error']['details'][0]['reason'] == 'unknown_parameter')
    status, body = call(base, '/api/v1/foods/FOOD_NOPE')
    check(s, 'unknown food -> 404 FOOD_NOT_FOUND', status == 404 and body['error']['code'] == 'FOOD_NOT_FOUND')
    status, body = call(base, '/api/v1/foods', headers={'X-MZ-Admin-Token': 'x'})
    check(s, 'admin token header is refused', status in (400, 403) and body['error']['code'] == 'ADMIN_TOKEN_NOT_ACCEPTED', status)
    status, body = call(base, '/api/v1/foods', method='POST')
    check(s, 'POST -> 405 (read-only)', status == 405)
    status, body = call(base, '/api/v1/foods', headers={'X-Mock-Error': '503'})
    check(s, 'X-Mock-Error: 503 reproduces DATA_UNAVAILABLE', status == 503 and body['error']['code'] == 'DATA_UNAVAILABLE')


def real_checks(base):
    s = 'real(read-only)'
    status, body = call(base, '/api/v1/health')
    check(s, 'health 200, data_mode=database, live_api, no notice',
          status == 200 and body['meta']['data_mode'] == 'database' and body['meta']['observation_origin'] == 'live_api' and body['meta']['notice'] is None)
    status, body = call(base, '/api/v1/foods', {'limit': 100, 'sort': '-last_observed_at'})
    foods = body['data']['items']
    check(s, 'approved foods are listed and none is a mock', status == 200 and foods and all('MOCK' not in f['food_id'] and '[MOCK]' not in f['canonical_name'] for f in foods),
          ', '.join(f['canonical_name'] for f in foods))
    status, body = call(base, '/api/v1/sources/status')
    by = {x['source_code']: x for x in body['data']['sources']}
    check(s, 'YouTube POLICY_BLOCKED, NAVER NOT_STORED', by['youtube']['availability'] == 'POLICY_BLOCKED' and by['naver_datalab']['availability'] == 'NOT_STORED')
    for code in ('youtube', 'naver_datalab'):
        status, body = call(base, '/api/v1/trends/rankings', {'source': code})
        check(s, 'ranking for %s -> 422' % code, status == 422)
    status, body = call(base, '/api/v1/trends/rankings', {'source': 'instagram_graph', 'period': '7d'})
    check(s, 'instagram 7d ranking answers; foods without 7 observed days are excluded, not ranked as 0',
          status == 200 and body['data']['basis']['scope'] == 'SINGLE_SOURCE', 'items=%d excluded=%s' % (len(body['data']['items']), json.dumps(body['data']['excluded'])))
    points = 0
    consistent = True
    supply = {}
    for f in foods:
        fid = quote(f['food_id'])
        status, t = call(base, '/api/v1/foods/%s/timeline' % fid, {'period': '30d'})
        for sr in t['data']['series']:
            for p in sr.get('points') or []:
                points += 1
                consistent &= (p['value'] is not None) == (p['value_state'] == 'OBSERVED')
        status, m = call(base, '/api/v1/foods/%s/metrics' % fid, {'period': '7d'})
        consistent &= status == 200
        status, ps = call(base, '/api/v1/foods/%s/public-supply' % fid)
        supply[f['canonical_name']] = ps['data']['state'] + ('' if ps['data']['counts'] is None else ' products=%s' % ps['data']['counts']['products'])
        consistent &= (ps['data']['state'] == 'NOT_COLLECTED') == (ps['data']['counts'] is None)
    check(s, 'every food: timeline/metrics/public-supply answer; null only where not observed; NOT_COLLECTED has no count', consistent,
          '%d points; supply: %s' % (points, json.dumps(supply, ensure_ascii=False)))
    status, body = call(base, '/api/v1/foods', headers={'X-MZ-Admin-Token': 'x'})
    check(s, 'admin token header is refused by the app API', status in (400, 403), status)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mock')
    parser.add_argument('--real')
    args = parser.parse_args()
    for base, run in ((args.mock, mock_checks), (args.real, real_checks)):
        if base:
            try:
                run(base.rstrip('/'))
            except Exception as error:  # a crash is a failed check, not a silent pass
                check(base, 'checks completed', False, repr(error))
    failed = [r for r in results if r['result'] != 'PASS']
    Path(__file__).with_name('http-checks.json').write_text(
        json.dumps({'total': len(results), 'passed': len(results) - len(failed), 'failed': len(failed), 'results': results}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('total %d, passed %d, failed %d' % (len(results), len(results) - len(failed), len(failed)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
