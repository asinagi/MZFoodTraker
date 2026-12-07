"""Google Trends Explore: CSV files an operator downloads by hand from trends.google.com and imports here.

No request is ever sent to Google from this module (the official Google Trends API is an alpha with application-only access;
unofficial scraping is not used). An operator downloads a CSV from the Explore page and uploads it on the admin screen with
the query facts the file itself does not carry (the day it was retrieved, region, period, search property).

Every import is kept as ONE self-contained JSON record (data/google_trends/explore/<import_id>.json). Google scales each
Explore request on its own: in a time-series file the highest point of all terms in that file is 100; in a region file each
region is relative to the top region; related queries/topics are TOP (relative to the first, 100) and RISING (growth text such
as "+250%" or "Breakout"). So values of two imports are never joined, averaged or put on one axis; the record says which
normalisation applies, and the app shows each import on its own.

Values are kept as the file shows them: "<1" stays text (value null, value_text "<1"), an empty cell is null (no data), and
growth texts are not turned into numbers.

    kinds: TIME_SERIES (multiTimeline.csv), GEO (geoMap.csv), RELATED_QUERIES (relatedQueries.csv),
           RELATED_TOPICS (relatedEntities.csv)
"""
import csv
import hashlib
import io
import json
import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from .paths import PROJECT_ROOT

RECORD_DIR = PROJECT_ROOT / 'data' / 'google_trends' / 'explore'
RECORD_VERSION = 1
KST = timezone(timedelta(hours=9))  # the admin form and the download guide state the retrieved-on day in KST
MAX_CSV_BYTES = 512 * 1024
MAX_ROWS = 6000
IMPORT_ID = re.compile(r'GTX_[0-9a-f]{32}')
FOOD_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
KINDS = ('TIME_SERIES', 'GEO', 'RELATED_QUERIES', 'RELATED_TOPICS')
PROPERTIES = ('web', 'images', 'news', 'shopping', 'youtube')
NORMALIZATION = {
    'TIME_SERIES': 'RELATIVE_0_100_MAX_POINT_IN_FILE',
    'GEO': 'RELATIVE_0_100_TOP_REGION_IN_FILE',
    'RELATED_QUERIES': 'TOP_RELATIVE_0_100_RISING_GROWTH_TEXT',
    'RELATED_TOPICS': 'TOP_RELATIVE_0_100_RISING_GROWTH_TEXT',
}
NOTES = (
    'Google 트렌드 Explore 화면에서 운영자가 직접 내려받은 CSV입니다(자동 수집 아님).',
    '값은 이 파일 안에서만 의미가 있는 상대값입니다(가장 높은 지점 또는 지역=100). 검색량이 아니며, 다른 가져오기와 이어 붙이거나 비교하지 않습니다.',
    '"<1"은 0보다 크지만 1 미만이라는 뜻이고, 빈 칸은 데이터 부족입니다. 둘 다 숫자로 바꾸지 않았습니다.',
)
_TIME_HEADERS = {'day': 'day', 'week': 'week', 'month': 'month', 'time': 'time', '일': 'day', '주': 'week', '월': 'month',
                 '시간': 'time', '날짜': 'day', 'date': 'day'}
_GEO_HEADERS = ('region', 'country', 'metro', 'city', 'subregion', 'dma', '지역', '국가', '시/도', '도시', '대도시권', '하위 지역')
_SECTIONS = {'top': 'TOP', 'rising': 'RISING', '인기': 'TOP', '급상승': 'RISING', '상위': 'TOP'}
_BREAKOUT = ('breakout', '급등', '급상승')
KST = timezone(timedelta(hours=9))
EXPLORE_URL = 'https://trends.google.com/trends/explore'
# The planned queries (manual downloads). Explore picks the resolution from the period; the span check catches a file
# downloaded with another period (days between the first and the last point).
PLAN_PERIODS = {
    '30d': {'date': 'today 1-m', 'label': '지난 30일', 'resolution': ('day',), 'span': (25, 35)},
    '90d': {'date': 'today 3-m', 'label': '지난 90일', 'resolution': ('day',), 'span': (80, 95)},
    '12m': {'date': 'today 12-m', 'label': '지난 12개월', 'resolution': ('week',), 'span': (340, 371)},
    '5y': {'date': 'today 5-y', 'label': '지난 5년', 'resolution': ('week', 'month'), 'span': (1750, 1860)},
}
KIND_CODES = {'TIME_SERIES': 'TS', 'GEO': 'GEO', 'RELATED_QUERIES': 'RQ', 'RELATED_TOPICS': 'RT'}
MAX_TERM_NAMES = 4          # canonical name + up to 3 aliases joined with " + " (Explore's OR) in one term
LOW_RESOLUTION_SHARE = 0.5  # a term with at least half of its points at 0 or "<1" says little in that file
LOW_VOLUME_PEAK = 10        # in a comparison file, a term whose highest point is <= 10 is drawn near the floor


class ImportRejected(ValueError):
    """The upload cannot be imported; reason is a short code, message is shown to the operator."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _clean(text):
    return unicodedata.normalize('NFC', str(text or '')).strip()


def _term_label(header):
    """'탕후루: (South Korea)' -> ('탕후루', 'South Korea'); 'tanghulu' -> ('tanghulu', None)."""
    header = _clean(header)
    match = re.fullmatch(r'(.+?):\s*\((.*)\)', header)
    return (match.group(1).strip(), match.group(2).strip() or None) if match else (header, None)


def _value(cell):
    """(value, value_text): '57' -> (57, '57'); '<1' -> (None, '<1'); '' -> (None, None); '45%' -> (45, '45%')."""
    text = _clean(cell)
    if not text:
        return None, None
    plain = text.rstrip('%').replace(',', '')
    if re.fullmatch(r'\d{1,3}', plain) and int(plain) <= 100:
        return int(plain), text
    return None, text


def _day(text, header_kind):
    text = _clean(text)
    if header_kind == 'time':  # hourly exports: 2025-12-01T10
        try:
            moment = datetime.fromisoformat(text if len(text) > 13 else text + ':00')
            return moment.strftime('%Y-%m-%dT%H:00')
        except ValueError:
            raise ImportRejected('invalid_date', '시각 형식을 읽을 수 없는 행이 있습니다: ' + text[:40]) from None
    if header_kind == 'month' and re.fullmatch(r'\d{4}-\d{2}', text):
        return text + '-01'
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise ImportRejected('invalid_date', '날짜 형식을 읽을 수 없는 행이 있습니다: ' + text[:40]) from None


def _rows(text):
    if len(text.encode('utf-8')) > MAX_CSV_BYTES:
        raise ImportRejected('too_large', 'CSV가 512KB를 넘습니다.')
    rows = list(csv.reader(io.StringIO(text.lstrip('﻿'))))
    if len(rows) > MAX_ROWS:
        raise ImportRejected('too_many_rows', 'CSV 행이 너무 많습니다.')
    return [[_clean(c) for c in row] for row in rows]


def parse_csv(text):
    """Parse one Explore CSV. Returns {'kind', 'category', ...kind specific fields}. Raises ImportRejected."""
    if not isinstance(text, str) or not text.strip():
        raise ImportRejected('empty', 'CSV 내용이 비어 있습니다.')
    if '\x00' in text:
        raise ImportRejected('binary', '텍스트 CSV가 아닙니다.')
    rows = _rows(text)
    category = None
    body = []
    for row in rows:
        if not any(row):
            body.append([])
            continue
        first = row[0]
        if category is None and len(row) == 1 and re.match(r'^(category|카테고리)\s*:', first, re.I):
            category = first.split(':', 1)[1].strip() or None
            continue
        body.append(row)
    while body and not body[0]:
        body.pop(0)
    if not body:
        raise ImportRejected('no_data', '데이터 행이 없습니다.')
    header = body[0]
    head = header[0].casefold()
    if len(header) == 1 and head in _SECTIONS:
        kind = 'RELATED_TOPICS' if any(re.search(r'\s-\s', r[0]) for r in body[1:] if r and r[0].casefold() not in _SECTIONS) else 'RELATED_QUERIES'
        return dict(_related(body), kind=kind, category=category)
    if len(header) < 2:
        raise ImportRejected('unknown_format', 'Google 트렌드 Explore CSV 형식이 아닙니다(시간·지역·연관 검색어/주제 표만 지원).')
    if head in _TIME_HEADERS:
        return dict(_time_series(header, body[1:], _TIME_HEADERS[head]), kind='TIME_SERIES', category=category)
    if head in _GEO_HEADERS:
        return dict(_geo(header, body[1:]), kind='GEO', category=category)
    raise ImportRejected('unknown_format', 'Google 트렌드 Explore CSV 형식이 아닙니다(첫 열 머리글: %s).' % header[0][:30])


def _terms(header):
    terms, labels = [], set()
    for cell in header[1:]:
        term, label = _term_label(cell)
        if not term:
            raise ImportRejected('invalid_header', '검색어 머리글이 비어 있습니다.')
        if term in [t['term'] for t in terms]:
            raise ImportRejected('invalid_header', '같은 검색어 열이 두 번 있습니다: ' + term[:40])
        terms.append({'term': term, 'header_label': label})
        labels.add(label)
    if len(terms) > 5:
        raise ImportRejected('invalid_header', 'Explore는 검색어 최대 5개까지 비교합니다.')
    return terms


def _time_series(header, rows, resolution):
    terms = _terms(header)
    points, seen = [], set()
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ImportRejected('ragged_row', '열 수가 머리글과 다른 행이 있습니다.')
        at = _day(row[0], resolution)
        if at in seen:
            raise ImportRejected('duplicate_point', '같은 날짜가 두 번 있습니다: ' + at)
        seen.add(at)
        values = [_value(c) for c in row[1:]]
        points.append({'at': at, 'values': [{'value': v, 'value_text': t} for v, t in values]})
    if not points:
        raise ImportRejected('no_data', '시계열 행이 없습니다.')
    points.sort(key=lambda p: p['at'])
    series = [{'term': t['term'], 'header_label': t['header_label'],
               'points': [{'at': p['at'], **p['values'][i]} for p in points]} for i, t in enumerate(terms)]
    peak = [v['value'] for p in points for v in p['values'] if v['value'] is not None]
    return {'resolution': resolution, 'start': points[0]['at'][:10], 'end': points[-1]['at'][:10], 'point_count': len(points),
            'series': series, 'max_value_in_file': max(peak) if peak else None}


def _geo(header, rows):
    terms = _terms(header)
    regions, seen = [], set()
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ImportRejected('ragged_row', '열 수가 머리글과 다른 행이 있습니다.')
        name = row[0]
        if not name or name in seen:
            raise ImportRejected('duplicate_region', '지역 이름이 비었거나 두 번 있습니다.')
        seen.add(name)
        regions.append({'region': name, 'values': [dict(zip(('value', 'value_text'), _value(c))) for c in row[1:]]})
    if not regions:
        raise ImportRejected('no_data', '지역 행이 없습니다.')
    return {'geo_level': header[0], 'terms': terms, 'regions': regions}


def _related(body):
    section, items, seen = None, [], set()
    for row in body:
        if not row:
            continue
        key = row[0].casefold()
        if len(row) == 1 and key in _SECTIONS:
            section = _SECTIONS[key]
            continue
        if section is None or len(row) != 2:
            raise ImportRejected('unknown_format', '연관 검색어·주제 CSV 형식이 아닙니다.')
        label, raw = row
        if (section, label) in seen:
            continue  # the same label twice in one section: keep the first, as the file ranks it
        seen.add((section, label))
        value, text = _value(raw)
        if text and value is None and not (text == '<1' or text.casefold() in _BREAKOUT or re.fullmatch(r'[+-]?[\d,]+%', text)):
            raise ImportRejected('invalid_value', '연관 항목 값을 읽을 수 없습니다: ' + text[:20])
        entry = {'section': section, 'rank': sum(1 for i in items if i['section'] == section) + 1, 'label': label,
                 'value': value if section == 'TOP' else None, 'value_text': text,
                 'breakout': bool(text and text.casefold() in _BREAKOUT)}
        topic = re.fullmatch(r'(.+?)\s-\s(.+)', label)
        entry['topic_type'] = topic.group(2).strip() if topic else None
        items.append(entry)
    if not items:
        raise ImportRejected('no_data', '연관 항목이 없습니다.')
    return {'related': items}


def build_record(csv_text, *, file_name, retrieved_on, geo, period_label, search_property='web', food_ids=(), note=None,
                 imported_by='admin', now=None, plan=None, encoding='utf-8'):
    """Validate operator metadata, parse the CSV and return the record to store.

    plan: one row of build_plan(). The query facts then come from the plan (period, region, terms, foods), and the file must
    match them: same search terms in the header, a time series of that period's length, related lists only for one-term
    queries. encoding: what the browser decoded the file as (recorded only)."""
    if isinstance(csv_text, str) and '\ufffd' in csv_text:
        raise ImportRejected('encoding', '글자가 깨진 파일입니다. Google 트렌드에서 받은 CSV를 열어 다시 저장하지 말고 그대로 올리세요(UTF-8).')
    parsed = parse_csv(csv_text)
    if plan is not None:
        geo, period_label, search_property, food_ids = plan['geo'], plan['period_label'], 'web', plan['food_ids']
    hint = _clean(file_name).casefold().replace(' ', '')
    if parsed['kind'] in ('RELATED_QUERIES', 'RELATED_TOPICS'):  # the exported file name settles queries vs topics
        if 'relatedentities' in hint or 'relatedtopics' in hint or '_rt_' in hint:  # _RT_/_RQ_: the plan's file names
            parsed['kind'] = 'RELATED_TOPICS'
        elif 'relatedqueries' in hint or '_rq_' in hint:
            parsed['kind'] = 'RELATED_QUERIES'
        if parsed['kind'] == 'RELATED_QUERIES':
            for item in parsed['related']:
                item['topic_type'] = None  # a query with ' - ' in it is still a query
    try:
        retrieved = date.fromisoformat(str(retrieved_on))
    except ValueError:
        raise ImportRejected('invalid_retrieved_on', '조회일(내려받은 날)을 YYYY-MM-DD로 입력하세요.') from None
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    # today in KST, not UTC: from 00:00 to 09:00 KST the UTC date is still the day before, and an operator's
    # same-day download would be refused as a future date
    if retrieved > now.astimezone(KST).date() or retrieved < date(2004, 1, 1):
        raise ImportRejected('invalid_retrieved_on', '조회일이 범위를 벗어났습니다.')
    geo = _clean(geo).upper()
    if not re.fullmatch(r'[A-Z]{2}(-[A-Z0-9]{1,3})?|WORLDWIDE', geo):
        raise ImportRejected('invalid_geo', '지역은 KR, KR-11 같은 코드 또는 WORLDWIDE로 입력하세요.')
    period_label = _clean(period_label)
    if not 1 <= len(period_label) <= 60:
        raise ImportRejected('invalid_period', 'Explore 화면의 기간 표시(예: 지난 12개월, 2025-01-01 - 2025-12-31)를 입력하세요.')
    if search_property not in PROPERTIES:
        raise ImportRejected('invalid_property', '검색 유형은 web, images, news, shopping, youtube 중 하나입니다.')
    food_ids = list(dict.fromkeys(food_ids or ()))
    if len(food_ids) > 5 or any(not isinstance(f, str) or not FOOD_ID.fullmatch(f) for f in food_ids):
        raise ImportRejected('invalid_food', '연결할 음식 ID가 올바르지 않습니다(최대 5개).')
    file_name = _clean(file_name)[:120] or 'upload.csv'
    note = _clean(note)[:300] or None
    if parsed['kind'] == 'TIME_SERIES' and parsed['end'] > retrieved.isoformat():
        raise ImportRejected('retrieved_before_data', '조회일이 데이터의 마지막 날짜보다 이릅니다.')
    terms = [s['term'] for s in parsed.get('series', [])] or [t['term'] for t in parsed.get('terms', [])]
    if plan is not None:
        _check_plan(parsed, terms, plan)
        if parsed['kind'] in ('RELATED_QUERIES', 'RELATED_TOPICS'):
            terms = list(plan['terms'])  # the file does not name its term; a one-term plan row does
    digest = hashlib.sha256(csv_text.lstrip('﻿').replace('\r\n', '\n').encode('utf-8')).hexdigest()
    data = {k: v for k, v in parsed.items() if k not in ('kind', 'category')}
    data['quality'] = quality(parsed)
    plan_id = plan['plan_id'] if plan is not None else None
    normalized = 'GT_%s_%s_%s_%s.csv' % (plan_id or 'manual', geo, KIND_CODES[parsed['kind']], retrieved.strftime('%Y%m%d'))
    return {
        'record_version': RECORD_VERSION, 'import_id': 'GTX_' + uuid.uuid4().hex, 'kind': parsed['kind'],
        'provider': 'Google 트렌드 Explore (수동 CSV)', 'origin': 'manual_csv',
        'query': {'terms': terms, 'geo': geo, 'period_label': period_label, 'category': parsed.get('category'),
                  'search_property': search_property, 'retrieved_on': retrieved.isoformat(), 'plan_id': plan_id},
        'normalization': NORMALIZATION[parsed['kind']],
        'food_ids': food_ids, 'file': {'name': file_name, 'normalized_name': normalized, 'sha256': digest,
                                       'bytes': len(csv_text.encode('utf-8')), 'encoding': _clean(encoding)[:20] or 'utf-8'},
        'imported_at': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'imported_by': imported_by, 'note': note,
        'data': data,
    }


def _names(term):
    """'두쫀쿠 + 두바이쫀득쿠키' -> frozenset({'두쫀쿠', '두바이쫀득쿠키'}): Explore's OR term, spacing and case ignored."""
    return frozenset(n for n in (unicodedata.normalize('NFC', x).replace(' ', '').casefold() for x in str(term).split('+')) if n)


def _check_plan(parsed, terms, plan):
    kind = parsed['kind']
    if kind not in plan['accepts']:
        raise ImportRejected('kind_not_planned', '이 계획 행은 %s 파일을 받지 않습니다(%s).' % (
            KIND_LABELS.get(kind, kind), ', '.join(KIND_LABELS[k] for k in plan['accepts'])))
    if kind in ('TIME_SERIES', 'GEO'):
        if sorted(map(sorted, map(_names, terms))) != sorted(map(sorted, map(_names, plan['terms']))):
            raise ImportRejected('term_mismatch', '파일의 검색어(%s)가 계획한 검색어(%s)와 다릅니다. 다른 조회에서 받은 파일인지 확인하세요.' % (
                ', '.join(terms)[:120], ', '.join(plan['terms'])[:120]))
    if kind == 'TIME_SERIES':
        rule = PLAN_PERIODS[plan['period']]
        span = (date.fromisoformat(parsed['end']) - date.fromisoformat(parsed['start'])).days
        if parsed['resolution'] not in rule['resolution'] or not rule['span'][0] <= span <= rule['span'][1]:
            raise ImportRejected('period_mismatch', '파일의 기간(%s ~ %s, %s 단위)이 계획한 기간(%s)과 다릅니다.' % (
                parsed['start'], parsed['end'], parsed['resolution'], rule['label']))


KIND_LABELS = {'TIME_SERIES': '시간별 관심도', 'GEO': '지역별 관심도', 'RELATED_QUERIES': '연관 검색어', 'RELATED_TOPICS': '연관 주제'}


def quality(parsed):
    """Per term: how many points (regions) are 0, "<1" or empty. A term that is mostly at the floor says little in this file
    (a low-volume food next to a popular one); low_resolution flags it, values stay as the file has them."""
    if parsed['kind'] == 'TIME_SERIES':
        columns = [(s['term'], s['points']) for s in parsed['series']]
    elif parsed['kind'] == 'GEO':
        columns = [(t['term'], [r['values'][i] for r in parsed['regions']]) for i, t in enumerate(parsed['terms'])]
    else:
        return None
    out = []
    for term, cells in columns:
        n = len(cells)
        zero = sum(1 for c in cells if c['value'] == 0)
        below = sum(1 for c in cells if c['value_text'] == '<1')
        missing = sum(1 for c in cells if c['value'] is None and c['value_text'] is None)
        values = [c['value'] for c in cells if c['value'] is not None]
        peak = max(values) if values else None
        if parsed['kind'] == 'GEO':  # few regions above "<1" is how a small or local term looks, not a resolution problem
            low = bool(n) and not peak
        else:
            low = bool(n) and ((zero + below + missing) / n >= LOW_RESOLUTION_SHARE or (len(columns) > 1 and (peak or 0) <= LOW_VOLUME_PEAK))
        out.append({'term': term, 'points': n, 'zero': zero, 'below_one': below, 'missing': missing, 'peak': peak,
                    'low_resolution': low})
    if parsed['kind'] == 'GEO':
        warnings = ['"%s"는 이 파일에서 값이 있는 지역이 없습니다.' % t['term'] for t in out if t['low_resolution']]
    else:
        warnings = ['"%s"는 이 파일에서 대부분 0이거나 1 미만이라 모양을 읽기 어렵습니다. 단독 조회를 쓰세요.' % t['term']
                    for t in out if t['low_resolution']]
    return {'terms': out, 'warnings': warnings}


def term_for(food):
    """One Explore term per food: the canonical name OR its approved aliases ('두쫀쿠 + 두바이쫀득쿠키')."""
    names, seen = [], set()
    for name in [food['canonical_name']] + list(food.get('aliases') or []):
        flat = unicodedata.normalize('NFC', name).replace(' ', '').casefold()
        if name and flat not in seen and '+' not in name and ',' not in name:
            seen.add(flat)
            names.append(unicodedata.normalize('NFC', name).strip())
    return ' + '.join(names[:MAX_TERM_NAMES])


def explore_url(terms, period, geo='KR', hl='ko'):
    """The Explore page with the query filled in (the operator opens it and downloads; nothing is fetched here)."""
    return '%s?date=%s&geo=%s&q=%s&hl=%s' % (EXPLORE_URL, quote(PLAN_PERIODS[period]['date']), quote(geo),
                                            ','.join(quote(t, safe='') for t in terms), hl)


def _row(plan_id, kind, title, foods, period, accepts, recommended, geo):
    terms = [term_for(f) for f in foods]
    return {'plan_id': plan_id, 'kind': kind, 'title': title, 'period': period, 'period_label': PLAN_PERIODS[period]['label'],
            'geo': geo, 'food_ids': [f['food_id'] for f in foods], 'foods': [f['canonical_name'] for f in foods], 'terms': terms,
            'explore_url': explore_url(terms, period, geo), 'accepts': list(accepts), 'recommended': list(recommended),
            'file_names': {k: 'GT_%s_%s_%s_<조회일>.csv' % (plan_id, geo, KIND_CODES[k]) for k in accepts}}


def _low_volume(records, row):
    """Food IDs whose term sat near the floor in the newest import of this comparison row (same terms)."""
    mine = [r for r in records if r['query'].get('plan_id') == row['plan_id'] and r['kind'] == 'TIME_SERIES'
            and sorted(map(sorted, map(_names, r['query']['terms']))) == sorted(map(sorted, map(_names, row['terms'])))]
    if not mine:
        return []
    newest = max(mine, key=lambda r: (r['query']['retrieved_on'], r['imported_at']))
    flags = {frozenset(_names(t['term'])): t['low_resolution'] for t in (newest['data'].get('quality') or quality(
        dict(newest['data'], kind='TIME_SERIES')))['terms']}
    return [fid for fid, term in zip(row['food_ids'], row['terms']) if flags.get(frozenset(_names(term)))]


def build_plan(foods, records=(), geo='KR'):
    """The downloads that cover every approved food, as rows an operator works through (open the URL, download, import).

    - group rows: up to 5 foods in one request, 12 months and 5 years; the only place where foods share one 0~100 scale.
    - a low-volume row appears after a 12-month group import shows two or more foods near the floor: those foods are then
      compared among themselves (a new request; its values are never joined with the group's).
    - solo rows: each food on its own scale for 30 days, 90 days, 12 months (+ regions and related lists) and 5 years.
    foods: [{'food_id', 'canonical_name', 'aliases': [surface forms]}], ACTIVE only."""
    foods = sorted(foods, key=lambda f: (f['canonical_name'], f['food_id']))
    records = list(records)
    rows = []
    groups = -(-len(foods) // 5)  # Explore compares at most 5 terms; split evenly so no food is left alone
    chunks = [foods[i::groups] for i in range(groups)] if len(foods) >= 2 else []
    for n, chunk in enumerate(chunks, 1):
        for period in ('12m', '5y'):
            group = _row('group%d-%s' % (n, period), 'GROUP', '비교 그룹 %d · %s' % (n, PLAN_PERIODS[period]['label']), chunk, period,
                         ('TIME_SERIES', 'GEO'), ('TIME_SERIES',), geo)
            rows.append(group)
            if period == '12m':
                low = set(_low_volume(records, group))
                low_foods = [f for f in chunk if f['food_id'] in low]
                if len(low_foods) >= 2:
                    rows.append(_row('low%d-12m' % n, 'LOW_VOLUME', '저검색량 비교 %d · 지난 12개월' % n, low_foods, '12m',
                                     ('TIME_SERIES',), ('TIME_SERIES',), geo))
    shorts = [f['food_id'].replace('FOOD_', '', 1)[:8].lower() for f in foods]
    for food, short in zip(foods, shorts):
        if shorts.count(short) > 1:
            short = food['food_id'].replace('FOOD_', '', 1).lower()
        for period in ('30d', '90d', '12m', '5y'):
            accepts = tuple(KIND_CODES) if period == '12m' else ('TIME_SERIES',)
            rows.append(_row('solo-%s-%s' % (short, period), 'SOLO', '%s · %s' % (food['canonical_name'], PLAN_PERIODS[period]['label']),
                             [food], period, accepts, accepts, geo))
    for row in rows:
        done = {}
        for r in records:
            if r['query'].get('plan_id') == row['plan_id'] and (r['kind'] not in ('TIME_SERIES', 'GEO') or sorted(
                    map(sorted, map(_names, r['query']['terms']))) == sorted(map(sorted, map(_names, row['terms'])))):
                best = done.get(r['kind'])
                if best is None or (r['query']['retrieved_on'], r['imported_at']) > (best['retrieved_on'], best['imported_at']):
                    done[r['kind']] = {'import_id': r['import_id'], 'retrieved_on': r['query']['retrieved_on'], 'imported_at': r['imported_at'],
                                       'low_resolution_terms': [t['term'] for t in ((r['data'].get('quality') or {}).get('terms') or [])
                                                                if t['low_resolution']]}
        row['imported'] = done
        row['done'] = all(k in done for k in row['recommended'])
    return rows


class FileTrendsExploreStore:
    """One JSON file per import. The admin server writes; the app API only reads."""

    def __init__(self, directory=RECORD_DIR):
        self.directory = Path(directory)

    def _path(self, import_id):
        if not IMPORT_ID.fullmatch(import_id or ''):
            raise ValueError('invalid import_id')
        return self.directory / (import_id + '.json')

    def all(self):
        out = []
        if not self.directory.is_dir():
            return out
        for path in sorted(self.directory.glob('GTX_*.json')):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue  # a broken file is skipped; list() reports how many
            if isinstance(record, dict) and record.get('record_version') == RECORD_VERSION and record.get('import_id') == path.stem:
                out.append(record)
        return sorted(out, key=lambda r: (r['query']['retrieved_on'], r['imported_at']), reverse=True)

    def broken(self):
        if not self.directory.is_dir():
            return 0
        return sum(1 for _ in self.directory.glob('GTX_*.json')) - len(self.all())

    def for_food(self, food_ids):
        wanted = set(food_ids)
        return [r for r in self.all() if wanted & set(r['food_ids'])]

    def put(self, record):
        existing = self.all()
        if any(r['file']['sha256'] == record['file']['sha256'] and r['query'] == record['query'] for r in existing):
            raise ImportRejected('duplicate', '같은 파일과 조회 조건이 이미 가져와져 있습니다.')
        plan_id = record['query'].get('plan_id')
        if plan_id and any(r['query'].get('plan_id') == plan_id and r['kind'] == record['kind']
                           and r['query']['retrieved_on'] == record['query']['retrieved_on'] for r in existing):
            raise ImportRejected('already_imported', '이 계획 행의 같은 종류 파일을 같은 조회일에 이미 가져왔습니다. 바꾸려면 먼저 삭제하세요.')
        path = self._path(record['import_id'])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(path)
        return record

    def delete(self, import_id):
        path = self._path(import_id)
        if not path.is_file():
            return False
        path.unlink()
        return True


def summary(record):
    """Admin list row: no data points."""
    data = record['data']
    size = (len(data.get('series', [{}])[0].get('points', [])) if record['kind'] == 'TIME_SERIES'
            else len(data.get('regions', [])) if record['kind'] == 'GEO' else len(data.get('related', [])))
    return {'import_id': record['import_id'], 'kind': record['kind'], 'query': record['query'], 'food_ids': record['food_ids'],
            'file': record['file'], 'imported_at': record['imported_at'], 'note': record['note'], 'rows': size,
            'normalization': record['normalization'], 'warnings': ((data.get('quality') or {}).get('warnings') or [])}


def api_item(record):
    """The app API view of one import (everything except who imported it)."""
    data = record['data']
    q = record['query']
    return {'import_id': record['import_id'], 'kind': record['kind'],
            'query': {k: q.get(k) for k in ('terms', 'geo', 'period_label', 'category', 'search_property', 'retrieved_on', 'plan_id')},
            'normalization': record['normalization'], 'imported_at': record['imported_at'], 'note': record['note'],
            'quality': data.get('quality') or quality(dict(data, kind=record['kind'])) if record['kind'] in ('TIME_SERIES', 'GEO') else None,
            'time_series': ({'resolution': data['resolution'], 'start': data['start'], 'end': data['end'],
                             'max_value_in_file': data['max_value_in_file'], 'series': data['series']}
                            if record['kind'] == 'TIME_SERIES' else None),
            'geo': ({'geo_level': data['geo_level'], 'terms': data['terms'], 'regions': data['regions']}
                    if record['kind'] == 'GEO' else None),
            'related': data['related'] if record['kind'] in ('RELATED_QUERIES', 'RELATED_TOPICS') else []}
