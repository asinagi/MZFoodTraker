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
from datetime import date, datetime, timezone
from pathlib import Path

from .paths import PROJECT_ROOT

RECORD_DIR = PROJECT_ROOT / 'data' / 'google_trends' / 'explore'
RECORD_VERSION = 1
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
                 imported_by='admin', now=None):
    """Validate operator metadata, parse the CSV and return the record to store."""
    parsed = parse_csv(csv_text)
    hint = _clean(file_name).casefold().replace(' ', '')
    if parsed['kind'] in ('RELATED_QUERIES', 'RELATED_TOPICS'):  # the exported file name settles queries vs topics
        if 'relatedentities' in hint or 'relatedtopics' in hint:
            parsed['kind'] = 'RELATED_TOPICS'
        elif 'relatedqueries' in hint:
            parsed['kind'] = 'RELATED_QUERIES'
        if parsed['kind'] == 'RELATED_QUERIES':
            for item in parsed['related']:
                item['topic_type'] = None  # a query with ' - ' in it is still a query
    try:
        retrieved = date.fromisoformat(str(retrieved_on))
    except ValueError:
        raise ImportRejected('invalid_retrieved_on', '조회일(내려받은 날)을 YYYY-MM-DD로 입력하세요.') from None
    now = now or datetime.now(timezone.utc)
    if retrieved > now.date() or retrieved < date(2004, 1, 1):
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
    digest = hashlib.sha256(csv_text.lstrip('﻿').replace('\r\n', '\n').encode('utf-8')).hexdigest()
    return {
        'record_version': RECORD_VERSION, 'import_id': 'GTX_' + uuid.uuid4().hex, 'kind': parsed['kind'],
        'provider': 'Google 트렌드 Explore (수동 CSV)', 'origin': 'manual_csv',
        'query': {'terms': terms, 'geo': geo, 'period_label': period_label, 'category': parsed.get('category'),
                  'search_property': search_property, 'retrieved_on': retrieved.isoformat()},
        'normalization': NORMALIZATION[parsed['kind']],
        'food_ids': food_ids, 'file': {'name': file_name, 'sha256': digest, 'bytes': len(csv_text.encode('utf-8'))},
        'imported_at': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'imported_by': imported_by, 'note': note,
        'data': {k: v for k, v in parsed.items() if k not in ('kind', 'category')},
    }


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
        if any(r['file']['sha256'] == record['file']['sha256'] and r['query'] == record['query'] for r in self.all()):
            raise ImportRejected('duplicate', '같은 파일과 조회 조건이 이미 가져와져 있습니다.')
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
            'normalization': record['normalization']}


def api_item(record):
    """The app API view of one import (everything except who imported it)."""
    data = record['data']
    return {'import_id': record['import_id'], 'kind': record['kind'], 'query': record['query'],
            'normalization': record['normalization'], 'imported_at': record['imported_at'], 'note': record['note'],
            'time_series': ({'resolution': data['resolution'], 'start': data['start'], 'end': data['end'],
                             'max_value_in_file': data['max_value_in_file'], 'series': data['series']}
                            if record['kind'] == 'TIME_SERIES' else None),
            'geo': ({'geo_level': data['geo_level'], 'terms': data['terms'], 'regions': data['regions']}
                    if record['kind'] == 'GEO' else None),
            'related': data['related'] if record['kind'] in ('RELATED_QUERIES', 'RELATED_TOPICS') else []}
