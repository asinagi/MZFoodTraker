"""Food names in products newly reported to 식품안전나라 (I1250 품목제조보고), as a second, independent discovery signal.

A new product report is NOT a trend: it says a maker registered a product. So this module never creates a review
candidate by itself. It lists food names that several different makers reported in the last days (for the admin to
submit if they look worth tracking), and attaches "reported N times" evidence to candidates found elsewhere (Instagram
co-hashtags). Counts of reports and counts of posts are different units and are never added together.

One incremental query per day (CHNG_DT = changed since a date; about 2,500 rows a day, i.e. 3 requests of 1,000),
inside the existing 식품안전나라 daily budget and its ledger (date + request count only).
"""
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from . import foodsafety
from .discovery import FOOD_WORDS, GENERIC, NOISE_SUBSTR, PLACES, _flat

KST = timezone(timedelta(hours=9))
UNITS = re.compile(r'\d+(?:\.\d+)?\s*(?:kg|g|ml|l|mg|개입|입|개|구|팩|봉|박스|box|ea|p|매|인분|호)\b', re.I)
BRACKETS = re.compile(r'\([^)]*\)|\[[^\]]*\]|<[^>]*>|【[^】]*】')
PACKAGING = ('냉동', '냉장', '실온', '세트', '선물', '대용량', '소포장', '업소용', '가정용', '리뉴얼', '신제품', '한정판', '기획', '증정', '미니',
             '오리지널', '프리미엄', '수제', '국산', '수입')
MAKER_WORDS = ('주식회사', '(주)', '㈜', '농업회사법인', '영농조합법인', '유한회사', '협동조합', '식품', '푸드', '제과', '베이커리')
EXCLUDED_TYPES = {'혼합제제', '향료', '착색료', '식품첨가물', '천연향료', '합성향료', '기타 식품첨가물'}


def maker_core(maker):
    text = BRACKETS.sub('', str(maker or ''))
    for w in MAKER_WORDS:
        text = text.replace(w, '')
    return _flat(text)


def name_tokens(product, maker=None):
    """Candidate food names in one product name: units, brackets, packaging words and the maker's own name removed."""
    text = BRACKETS.sub(' ', str(product or ''))
    text = UNITS.sub(' ', text)
    core = maker_core(maker)
    out = []
    for raw in re.split(r'[\s,/·+&_\-]+', text):
        token = re.sub(r'[^가-힣A-Za-z]', '', raw)
        for w in PACKAGING:
            if token.startswith(w) and len(token) > len(w) + 1:
                token = token[len(w):]
        flat = _flat(token)
        if not 2 <= len(flat) <= 12 or not re.search(r'[가-힣]', flat):
            continue
        if core and (flat in core or core in flat):
            continue  # the maker's brand, not a dish
        if flat in GENERIC or flat in PLACES or any(n in flat for n in NOISE_SUBSTR) or flat in PACKAGING:
            continue
        if any(w in flat for w in FOOD_WORDS):
            out.append(flat)
    return sorted(set(out))


def fetch_changed(keys, since, fetch_json=None, max_rows=3000, timeout=20, counter=None):
    """I1250 rows changed since `since` (YYYYMMDD), paged by 1,000. counter(n) is told about every request sent."""
    fetch_json = fetch_json or foodsafety._http_get_json
    key = keys.get(foodsafety.SERVICE_PRODUCTS)
    if not key:
        raise foodsafety.FoodSafetyError('I1250 인증키가 없습니다')
    rows, start, total = [], 1, None
    while start <= min(total if total is not None else max_rows, max_rows):
        end = min(start + foodsafety.PAGE_SIZE - 1, max_rows, total if total is not None else max_rows)
        url = '%s/%s/I1250/json/%d/%d/CHNG_DT=%s' % (foodsafety.BASE_URL, quote(key, safe=''), start, end, since)
        if counter:
            counter(1)
        try:
            data = fetch_json(url, timeout)
        except HTTPError as e:
            raise foodsafety.FoodSafetyError('I1250 HTTP %s' % e.code) from None
        except (URLError, TimeoutError, OSError) as e:
            raise foodsafety.FoodSafetyError('I1250 연결 실패: %s' % type(e).__name__) from None
        body = data.get('I1250') if isinstance(data, dict) else None
        code = ((body or {}).get('RESULT') or {}).get('CODE')
        if code == foodsafety.CODE_NO_DATA:
            break
        if code != foodsafety.CODE_OK:
            raise foodsafety.FoodSafetyError('I1250 오류 %s' % code)
        total = int(body.get('total_count') or 0)
        page = body.get('row') or []
        rows.extend(page)
        if not page:
            break
        start = end + 1
    return rows, total or 0


def analyse(rows, known, candidates, now, days=7, min_makers=3, limit=15):
    """New reports (permit date within `days`) -> names reported by >= min_makers different makers, and per-candidate counts."""
    cutoff = (now.astimezone(KST) - timedelta(days=days)).strftime('%Y%m%d')
    seen, fresh = set(), []
    for r in rows:
        no = r.get('PRDLST_REPORT_NO')
        if not no or no in seen or str(r.get('PRMS_DT') or '') < cutoff or r.get('PRDLST_DCNM') in EXCLUDED_TYPES:
            continue
        seen.add(no)
        fresh.append(r)
    by_name = defaultdict(lambda: {'reports': 0, 'makers': set(), 'types': defaultdict(int), 'examples': []})
    for r in fresh:
        for token in name_tokens(r.get('PRDLST_NM'), r.get('BSSH_NM')):
            e = by_name[token]
            e['reports'] += 1
            e['makers'].add(maker_core(r.get('BSSH_NM')) or r.get('BSSH_NM'))
            e['types'][r.get('PRDLST_DCNM') or ''] += 1
            if len(e['examples']) < 3:
                e['examples'].append(r.get('PRDLST_NM'))
    names = []
    for token, e in by_name.items():
        if token in known or len(e['makers']) < min_makers:
            continue
        names.append({'name': token, 'reports': e['reports'], 'makers': len(e['makers']), 'already_candidate': token in candidates,
                      'food_types': sorted(e['types'], key=lambda t: -e['types'][t])[:3], 'examples': e['examples']})
    names.sort(key=lambda n: (-n['makers'], -n['reports'], n['name']))
    linked = {}
    for cand in candidates:
        count = sum(1 for r in fresh if cand and cand in _flat(r.get('PRDLST_NM')))
        if count:
            linked[cand] = count
    return {'at': now.replace(microsecond=0).isoformat(), 'since_days': days, 'changed_rows': len(rows), 'new_reports': len(fresh),
            'names': names[:limit], 'candidate_reports': linked,
            'note': '신규 품목제조보고 건수이며 판매량·유행 지표가 아닙니다. 게시물 수와 합산하지 않습니다.'}


def run(keys, known, candidates, ledger_path, now=None, daily_limit=50, fetch_json=None):
    """One daily pass within the shared 식품안전나라 ledger. Returns the report, or None when the key or budget is missing."""
    now = now or datetime.now(timezone.utc)
    if not keys.get(foodsafety.SERVICE_PRODUCTS) and fetch_json is None:
        return None
    ledger = Path(ledger_path)
    day = now.astimezone(KST).date().isoformat()
    try:
        state = json.loads(ledger.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    used = state.get('requests', 0) if state.get('day') == day else 0
    pages = max(0, min(3, daily_limit - used))
    if pages == 0:
        return {'at': now.isoformat(), 'skipped': 'daily_budget'}
    sent = []
    since = (now.astimezone(KST) - timedelta(days=1)).strftime('%Y%m%d')
    try:
        rows, _ = fetch_changed(keys, since, fetch_json=fetch_json, max_rows=pages * foodsafety.PAGE_SIZE, counter=sent.append)
    finally:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({'day': day, 'requests': used + len(sent)}), encoding='utf-8')
    report = analyse(rows, known, candidates, now)
    report['requests'] = len(sent)
    return report
