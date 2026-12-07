"""GT-PIPELINE-1: the common model of one Google Trends Explore acquisition ("batch"), whatever brought it in.

A batch is one Explore request of one kind (time series, regions, related queries, related topics) as Google answered it:
the manual CSV an operator downloaded, or (once an approved provider exists) an automated adapter's response. Every value
in a batch shares that request's own normalisation, so two batches are never joined, averaged or put on one axis; only
terms of the same batch (same normalisation_group) are compared. Long series built from several batches are estimates
made by gt_stitch and are stored apart from these raw values.

Value states (raw values are never replaced):
  OBSERVED   an integer 1..100 (relative_value)
  ZERO       Google showed 0
  BELOW_ONE  Google showed "<1" (more than 0, less than 1); relative_value stays NULL
  NO_DATA    an empty cell or hasData=false; relative_value stays NULL (never 0)

payload_hash covers the query identity and the values, not who fetched them or when, so the same content loaded twice
(or by the CSV and by an adapter) is one batch; gt_store records each load separately.
"""
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta

PROVIDER = 'google_trends'
KINDS = ('TIME_SERIES', 'GEO', 'RELATED_QUERIES', 'RELATED_TOPICS')
METHODS = ('MANUAL_CSV', 'OFFICIAL_API', 'TRENDSPYG_HTTP', 'DIRECT_HTTP', 'BROWSER')
# Two batches answering the same query with different content are both kept; readers prefer the higher precedence, then
# the newer collection. The same content is one batch (payload_hash), so this only decides between real differences.
PRECEDENCE = {'OFFICIAL_API': 3, 'MANUAL_CSV': 2, 'DIRECT_HTTP': 1, 'TRENDSPYG_HTTP': 1, 'BROWSER': 0}
RESOLUTIONS = ('HOUR', 'DAY', 'WEEK', 'MONTH')
VALUE_STATES = ('OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA')
PERIOD_CODES = ('30d', '90d', '12m', '5y', 'custom')
PERIOD_DAYS = {'30d': 30, '90d': 90, '12m': 365, '5y': 1826}
SEARCH_PROPERTIES = ('web', 'images', 'news', 'shopping', 'youtube')
SECTIONS = ('TOP', 'RISING')
CSV_SCHEMA = 'explore-csv-v1'         # trends_explore record_version 1 (the operator's CSV import)
WIDGET_SCHEMA = 'explore-widget-v1'   # the Explore widget JSON (multiline / comparedgeo / relatedsearches)
NORMALIZATION = {
    'TIME_SERIES': 'MAX_POINT_IN_REQUEST_100',        # highest point of all terms of the request = 100
    'GEO_SINGLE': 'TOP_REGION_100',                   # one term: its top region = 100
    'GEO_SHARE': 'SHARE_ACROSS_TERMS_PER_REGION',     # several terms: each region splits 100% among the terms
    'RELATED': 'TOP_RELATIVE_100_RISING_GROWTH_TEXT',
}
LOW_VOLUME_SHARE = 0.5   # a term with half or more of its points at 0, "<1" or empty says little in that request
LOW_VOLUME_PEAK = 10     # in a several-term request, a term that never passes 10 is drawn near the floor
MAX_TERMS = 5
_RESOLUTION_OF = {'day': 'DAY', 'week': 'WEEK', 'month': 'MONTH', 'time': 'HOUR'}
_STEP_DAYS = {'DAY': 1, 'WEEK': 7}


class BatchRejected(ValueError):
    """The content cannot be stored as a batch; reason is a short code."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def nfc(text):
    return unicodedata.normalize('NFC', str(text or '')).strip()


def term_names(term):
    """'두쫀쿠 + 두바이쫀득쿠키' -> {'두쫀쿠', '두바이쫀득쿠키'}: Explore's OR term with spacing and case ignored."""
    return frozenset(n for n in (nfc(x).replace(' ', '').casefold() for x in str(term).split('+')) if n)


def keyword_group(keywords):
    """The set of terms of a request, order and spacing ignored (two requests of the same set are still two scales)."""
    return ' | '.join(sorted('+'.join(sorted(term_names(k))) for k in keywords))


def state_of(value, text):
    if value is not None:
        return 'ZERO' if value == 0 else 'OBSERVED'
    if text == '<1':
        return 'BELOW_ONE'
    return 'NO_DATA'


def analysis_value(point):
    """The number analytics use for one raw point: OBSERVED/ZERO as shown, "<1" as 0.5, NO_DATA as None (never 0)."""
    if point['state'] in ('OBSERVED', 'ZERO'):
        return float(point['value'])
    if point['state'] == 'BELOW_ONE':
        return 0.5
    return None


def _month_after(d):
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def point_end(resolution, start):
    """Exclusive end day of a point that starts on `start` (YYYY-MM-DD)."""
    d = date.fromisoformat(start[:10])
    if resolution == 'MONTH':
        return _month_after(d).isoformat()
    return (d + timedelta(days=_STEP_DAYS.get(resolution, 1))).isoformat()


def is_partial(resolution, start, collected_on):
    """A point whose period had not ended on the day it was collected (Google marks it partial; a CSV does not say)."""
    if not collected_on or resolution == 'HOUR':
        return False
    return point_end(resolution, start) > (date.fromisoformat(collected_on) + timedelta(days=1)).isoformat() or \
        (resolution == 'DAY' and start[:10] >= collected_on)


def label_period(text):
    """'25. 12. 7.~26. 12. 7.' / '2025-12-07 - 2026-12-07' / 'Dec 7, 2025 - Dec 7, 2026' -> ('2025-12-07', '2026-12-07')."""
    text = nfc(text)
    m = re.search(r'(\d{2,4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*[~\-–]\s*(\d{2,4})\.\s*(\d{1,2})\.\s*(\d{1,2})', text)
    if m:
        y1, m1, d1, y2, m2, d2 = (int(x) for x in m.groups())
        y1, y2 = (y + 2000 if y < 100 else y for y in (y1, y2))
        try:
            return date(y1, m1, d1).isoformat(), date(y2, m2, d2).isoformat()
        except ValueError:
            return None
    m = re.search(r'(\d{4}-\d{2}-\d{2})\s*[~–]\s*(\d{4}-\d{2}-\d{2})|(\d{4}-\d{2}-\d{2})\s+-\s+(\d{4}-\d{2}-\d{2})', text)
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        return a, b
    m = re.search(r'([A-Z][a-z]{2} \d{1,2}, \d{4})\s*[-–~]\s*([A-Z][a-z]{2} \d{1,2}, \d{4})', text)
    if m:
        try:
            return tuple(datetime.strptime(x, '%b %d, %Y').date().isoformat() for x in m.groups())
        except ValueError:
            return None
    return None


def plan_period(period_code, collected_on):
    """The window a relative Explore period ('today 12-m' ...) covered on the day it was collected (an estimate)."""
    days = PERIOD_DAYS.get(period_code)
    if not days or not collected_on:
        return None, None
    end = date.fromisoformat(collected_on)
    return (end - timedelta(days=days)).isoformat(), end.isoformat()


def normalization_of(batch):
    if batch['kind'] == 'TIME_SERIES':
        return NORMALIZATION['TIME_SERIES']
    if batch['kind'] == 'GEO':
        shares = any((r.get('value_text') or '').endswith('%') for r in batch['regions'])
        return NORMALIZATION['GEO_SHARE'] if shares or len(batch['keywords']) > 1 else NORMALIZATION['GEO_SINGLE']
    return NORMALIZATION['RELATED']


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def payload_hash(batch):
    """sha256 of what Google answered to which query: identity + values. Not the method, the file name or the time."""
    body = {'kind': batch['kind'], 'keywords': [nfc(k) for k in batch['keywords']], 'geo': batch['geo'],
            'category': batch.get('category'), 'search_property': batch['search_property'],
            'period_start': batch.get('period_start'), 'period_end': batch.get('period_end'), 'resolution': batch.get('resolution')}
    if batch['kind'] == 'TIME_SERIES':
        body['points'] = [[p['term_no'], p['date'], p['value'], p['value_text']] for p in sorted(batch['points'], key=lambda p: (p['term_no'], p['date']))]
    elif batch['kind'] == 'GEO':
        body['regions'] = [[r['term_no'], r['region_key'], r['value'], r['value_text']] for r in sorted(batch['regions'], key=lambda r: (r['term_no'], r['region_key']))]
    else:
        body['related'] = [[r['term_no'], r['section'], r['rank'], r['label'], r['value'], r['value_text']]
                           for r in sorted(batch['related'], key=lambda r: (r['term_no'], r['section'], r['rank']))]
    return hashlib.sha256(_canonical(body).encode('utf-8')).hexdigest()


def normalization_group(digest):
    """Values compare only inside one group: one group per distinct request content."""
    return 'GTN_' + digest[:32]


def _step_ok(resolution, dates):
    if resolution == 'HOUR' or len(dates) < 2:
        return True
    days = [date.fromisoformat(d[:10]) for d in dates]
    if resolution == 'MONTH':
        return all(b == _month_after(a) and a.day == 1 for a, b in zip(days, days[1:]))
    step = _STEP_DAYS[resolution]
    return all((b - a).days == step for a, b in zip(days, days[1:]))


def term_quality(batch):
    """Per term: points (regions) at 0, "<1" or empty, the peak, and whether the term says little in this request."""
    if batch['kind'] == 'TIME_SERIES':
        cells = [[p for p in batch['points'] if p['term_no'] == i] for i in range(len(batch['keywords']))]
    elif batch['kind'] == 'GEO':
        cells = [[r for r in batch['regions'] if r['term_no'] == i] for i in range(len(batch['keywords']))]
    else:
        return [{'term_no': i, 'term': k, 'items': sum(1 for r in batch['related'] if r['term_no'] == i)}
                for i, k in enumerate(batch['keywords'])]
    out = []
    several = len(batch['keywords']) > 1
    for i, column in enumerate(cells):
        n = len(column)
        count = {s: sum(1 for c in column if c['state'] == s) for s in VALUE_STATES}
        values = [c['value'] for c in column if c['value'] is not None]
        peak = max(values) if values else None
        if batch['kind'] == 'GEO':
            low = bool(n) and not peak
        else:
            low = bool(n) and ((count['ZERO'] + count['BELOW_ONE'] + count['NO_DATA']) / n >= LOW_VOLUME_SHARE
                               or (several and (peak or 0) <= LOW_VOLUME_PEAK))
        out.append({'term_no': i, 'term': batch['keywords'][i], 'points': n, 'zero': count['ZERO'], 'below_one': count['BELOW_ONE'],
                    'no_data': count['NO_DATA'], 'peak': peak, 'low_volume': low})
    return out


def validate(batch):
    """Checks a batch before it is stored. Hard problems raise BatchRejected; the rest become quality issues.
    Returns (quality_state, issues, terms): EMPTY (no value at all), LOW_VOLUME (some term says little), OK."""
    kind = batch.get('kind')
    if kind not in KINDS:
        raise BatchRejected('kind', '알 수 없는 종류입니다.')
    if batch.get('acquisition_method') not in METHODS:
        raise BatchRejected('method', '알 수 없는 수집 방법입니다.')
    keywords = batch.get('keywords') or []
    if not 1 <= len(keywords) <= MAX_TERMS or any(not nfc(k) for k in keywords):
        raise BatchRejected('keywords', '검색어는 1~5개여야 합니다.')
    if len({keyword_group([k]) for k in keywords}) != len(keywords):
        raise BatchRejected('keywords', '같은 검색어가 두 번 있습니다.')
    if not re.fullmatch(r'[A-Z]{2}(-[A-Z0-9]{1,3})?|WORLDWIDE', batch.get('geo') or ''):
        raise BatchRejected('geo', '지역 코드가 올바르지 않습니다.')
    if batch.get('search_property') not in SEARCH_PROPERTIES:
        raise BatchRejected('property', '검색 유형이 올바르지 않습니다.')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', batch.get('collected_on') or ''):
        raise BatchRejected('collected_on', '수집일이 없습니다.')
    term_foods = batch.get('term_foods')
    if term_foods is not None and len(term_foods) != len(keywords):
        raise BatchRejected('term_foods', '검색어와 음식 연결 수가 다릅니다.')
    issues = []
    if kind == 'TIME_SERIES':
        if batch.get('resolution') not in RESOLUTIONS:
            raise BatchRejected('resolution', '시계열 단위를 알 수 없습니다.')
        seen = set()
        for p in batch['points']:
            if not 0 <= p['term_no'] < len(keywords) or (p['term_no'], p['date']) in seen:
                raise BatchRejected('points', '중복되었거나 검색어 번호가 잘못된 점이 있습니다.')
            seen.add((p['term_no'], p['date']))
            if p['value'] is not None and not 0 <= p['value'] <= 100:
                raise BatchRejected('range', '0~100을 벗어난 값이 있습니다.')
            if p['state'] != state_of(p['value'], p['value_text']):
                raise BatchRejected('state', '값 상태가 값과 맞지 않습니다.')
        for i in range(len(keywords)):
            dates = sorted(p['date'] for p in batch['points'] if p['term_no'] == i)
            if not dates:
                raise BatchRejected('points', '검색어 하나에 점이 없습니다.')
            if not _step_ok(batch['resolution'], dates):
                raise BatchRejected('step', '날짜 간격이 일정하지 않습니다(빠진 날짜가 있거나 단위가 섞였습니다).')
        if len({tuple(sorted(p['date'] for p in batch['points'] if p['term_no'] == i)) for i in range(len(keywords))}) != 1:
            raise BatchRejected('points', '검색어마다 날짜가 다릅니다.')
        values = [p['value'] for p in batch['points'] if p['value'] is not None]
        if values and max(values) != 100 and not any(p['partial'] for p in batch['points']):
            issues.append('MAX_NOT_100')  # Explore scales the highest point of the request to 100
        span = (date.fromisoformat(batch['period_end']) - date.fromisoformat(batch['period_start'])).days
        if batch['resolution'] == 'DAY' and span > 270 or batch['resolution'] == 'MONTH' and span < 365 * 4:
            issues.append('RESOLUTION_UNEXPECTED_FOR_SPAN')
    elif kind == 'GEO':
        seen = set()
        for r in batch['regions']:
            if (r['term_no'], r['region_key']) in seen or not 0 <= r['term_no'] < len(keywords):
                raise BatchRejected('regions', '같은 지역이 두 번 있습니다.')
            seen.add((r['term_no'], r['region_key']))
            if r['value'] is not None and not 0 <= r['value'] <= 100:
                raise BatchRejected('range', '0~100을 벗어난 값이 있습니다.')
    else:
        seen = set()
        for r in batch['related']:
            if r['section'] not in SECTIONS or (r['term_no'], r['section'], r['rank']) in seen or not nfc(r['label']):
                raise BatchRejected('related', '연관 항목 순위가 겹치거나 이름이 비었습니다.')
            seen.add((r['term_no'], r['section'], r['rank']))
            if r['section'] == 'TOP' and r['value'] is not None and not 0 <= r['value'] <= 100:
                raise BatchRejected('range', '0~100을 벗어난 값이 있습니다.')
    terms = term_quality(batch)
    if kind in ('TIME_SERIES', 'GEO'):
        cells = batch['points'] if kind == 'TIME_SERIES' else batch['regions']
        if not any(c['state'] == 'OBSERVED' for c in cells):
            return 'EMPTY', issues + ['NO_OBSERVED_VALUE'], terms
        if any(t['low_volume'] for t in terms):
            return 'LOW_VOLUME', issues, terms
    elif not batch['related']:
        return 'EMPTY', issues + ['NO_RELATED_ITEM'], terms
    return 'OK', issues, terms


def finish(batch):
    """Validate, then add payload_hash, normalisation and quality. Returns the batch (raises BatchRejected)."""
    state, issues, terms = validate(batch)
    batch['payload_hash'] = payload_hash(batch)
    batch['normalization'] = normalization_of(batch)
    batch['normalization_group'] = normalization_group(batch['payload_hash'])
    batch['keyword_group'] = keyword_group(batch['keywords'])
    batch['quality'] = {'state': state, 'issues': issues, 'terms': terms}
    batch['is_empty'] = state == 'EMPTY'
    return batch


# ---------------------------------------------------------------- the operator's CSV import (trends_explore record v1)

def _align_foods(keywords, food_ids, food_names, planned):
    """term -> [food ID]. By names when every food's names are known; else by position when a plan row built both lists
    (Explore keeps the query's column order); else None (the batch is linked to its foods, the terms are not)."""
    if not food_ids:
        return None
    if len(keywords) == 1 and len(food_ids) == 1:
        return [[food_ids[0]]]
    if food_names and all(f in food_names for f in food_ids):
        out = []
        for k in keywords:
            names = term_names(k)
            out.append([f for f in food_ids if names & {''.join(n.split()).casefold() for n in food_names[f]}])
        if all(len(x) == 1 for x in out) and len({x[0] for x in out}) == len(out):
            return out
        return None
    if planned and len(keywords) == len(food_ids):
        return [[f] for f in food_ids]
    return None


def from_csv_record(record, plan_period_code=None, food_names=None):
    """A trends_explore import record (one CSV) -> a batch. food_names: {food_id: [canonical name and aliases]}."""
    q = record['query']
    data = record['data']
    kind = record['kind']
    collected_on = q['retrieved_on']
    keywords = [nfc(k) for k in q['terms']]
    suffix = str(q.get('plan_id') or '').rsplit('-', 1)[-1]
    period_code = plan_period_code or (suffix if suffix in PERIOD_DAYS else 'custom')
    batch = {'kind': kind, 'provider': PROVIDER, 'acquisition_method': 'MANUAL_CSV', 'adapter_version': 'trends_explore-v1',
             'source_schema_version': CSV_SCHEMA, 'keywords': keywords, 'food_ids': list(record.get('food_ids') or []),
             'geo': q['geo'], 'category': q.get('category'), 'search_property': q.get('search_property') or 'web',
             'period_code': period_code, 'period_label': q.get('period_label'), 'collected_on': collected_on, 'collected_at': None,
             'origin_ref': record['import_id'], 'resolution': None, 'period_start': None, 'period_end': None, 'period_basis': None,
             'points': [], 'regions': [], 'related': [],
             'provenance': {'import_id': record['import_id'], 'file_name': record['file'].get('name'),
                            'normalized_name': record['file'].get('normalized_name'), 'file_sha256': record['file'].get('sha256'),
                            'plan_id': q.get('plan_id'), 'imported_at': record.get('imported_at'), 'imported_by': 'admin'}}
    batch['term_foods'] = _align_foods(keywords, batch['food_ids'], food_names, bool(q.get('plan_id')))
    if kind == 'TIME_SERIES':
        resolution = _RESOLUTION_OF[data['resolution']]
        batch['resolution'] = resolution
        by_term = {nfc(s['term']): s for s in data['series']}
        for i, k in enumerate(keywords):
            series = by_term.get(k)
            if series is None:
                raise BatchRejected('keywords', '검색어 열을 찾을 수 없습니다: ' + k)
            for p in series['points']:
                at = p['at'] if resolution == 'HOUR' else p['at'][:10]
                batch['points'].append({'term_no': i, 'date': at, 'value': p['value'], 'value_text': p['value_text'],
                                        'state': state_of(p['value'], p['value_text']),
                                        'partial': is_partial(resolution, at, collected_on)})
        dates = sorted({p['date'][:10] for p in batch['points']})
        batch['period_start'], batch['period_end'], batch['period_basis'] = dates[0], point_end(resolution, dates[-1]), 'FILE'
    elif kind == 'GEO':
        labels = [t.get('header_label') for t in data['terms']]
        window = next((w for w in (label_period(x) for x in labels if x) if w), None)
        if window:
            batch['period_start'], batch['period_end'], batch['period_basis'] = window[0], window[1], 'FILE'
        else:
            batch['period_start'], batch['period_end'] = plan_period(period_code, collected_on)
            batch['period_basis'] = 'PLAN' if batch['period_start'] else None
        index = {nfc(t['term']): n for n, t in enumerate(data['terms'])}
        for i, k in enumerate(keywords):
            if k not in index:
                raise BatchRejected('keywords', '검색어 열을 찾을 수 없습니다: ' + k)
            for r in data['regions']:
                cell = r['values'][index[k]]
                batch['regions'].append({'term_no': i, 'region_key': nfc(r['region']), 'region_name': nfc(r['region']),
                                         'value': cell['value'], 'value_text': cell['value_text'],
                                         'state': state_of(cell['value'], cell['value_text'])})
        batch['geo_level'] = data.get('geo_level')
    else:
        batch['period_start'], batch['period_end'] = plan_period(period_code, collected_on)
        batch['period_basis'] = 'PLAN' if batch['period_start'] else None
        if len(keywords) != 1:
            raise BatchRejected('keywords', '연관 항목은 검색어 하나의 조회만 받습니다.')
        for item in data['related']:
            topic_type = item.get('topic_type') if kind == 'RELATED_TOPICS' else None
            label = item['label']
            if topic_type:
                label = re.sub(r'\s-\s' + re.escape(topic_type) + r'$', '', label).strip() or label
            batch['related'].append({'term_no': 0, 'section': item['section'], 'rank': item['rank'], 'label': nfc(label),
                                     'topic_mid': None, 'topic_type': topic_type, 'value': item['value'],
                                     'value_text': item['value_text'], 'breakout': bool(item.get('breakout'))})
    return finish(batch)
