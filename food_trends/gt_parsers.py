"""GT-PIPELINE-1: parsers of the Google Trends Explore widget JSON into the common model (gt_model), pure functions only.

Ported from trendspyg 1.9.0 (https://github.com/flack0x/trendspyg, commit 9f07b257, trendspyg/explore/_parsers.py):
_strip_xssi, _parse_multiline(_comparison), _parse_comparedgeo(_comparison) and _parse_relatedsearches. Only the parsing
is taken. Nothing of trendspyg's request, cookie, header or User-Agent code is used, and this module never makes a
request: it turns a payload an approved adapter already holds into a batch. No adapter that could produce such a payload
is enabled (source_policy: the unofficial endpoints are BLOCKED_POLICY, the official API is NOT_CONFIGURED).

Changes from the original, all so that missing data is never mistaken for a value:
  - hasData=false is NO_DATA with a NULL value (trendspyg turned a missing value into 0 in time series and dropped such
    regions entirely);
  - formattedValue "<1" is BELOW_ONE with a NULL value (trendspyg kept the integer Google sends, 0);
  - isPartial is kept per point; region and related rows keep their rank and formatted text;
  - related topics (rankedKeyword[].topic) are parsed too (trendspyg has no topic parser);
  - a malformed timestamp or value rejects the whole payload instead of being skipped.

    MIT License, Copyright (c) 2025 AM (trendspyg)

    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
    rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
    persons to whom the Software is furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
    Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
    WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
    COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
    OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
import json
from datetime import datetime, timezone

from .gt_model import BatchRejected, PROVIDER, WIDGET_SCHEMA, finish, is_partial, nfc, point_end, state_of

UPSTREAM = {'name': 'trendspyg', 'version': '1.9.0', 'commit': '9f07b2573e7287df85df9202da206569024723e9', 'license': 'MIT',
            'file': 'trendspyg/explore/_parsers.py'}
_GPROP = {'': 'web', 'images': 'images', 'news': 'news', 'youtube': 'youtube', 'froogle': 'shopping'}


def strip_xssi(text):
    """Drop Google's ")]}'," anti-JSON-hijack prefix and parse (trendspyg _strip_xssi)."""
    if not isinstance(text, str):
        raise BatchRejected('payload', '응답이 텍스트가 아닙니다.')
    start = text.find('{')
    if start < 0:
        raise BatchRejected('payload', 'JSON 응답이 아닙니다.')
    try:
        return json.loads(text[start:])
    except ValueError:
        raise BatchRejected('payload', 'JSON을 읽을 수 없습니다.') from None


def _cell(entry, i):
    """(value, value_text) of keyword i in one widget row; hasData=false -> NO_DATA, "<1" -> BELOW_ONE."""
    has = entry.get('hasData')
    if isinstance(has, list):
        has = has[i] if i < len(has) else False
    if has is False:
        return None, None
    values = entry.get('value')
    raw = values[i] if isinstance(values, list) and i < len(values) else values if i == 0 and not isinstance(values, list) else None
    texts = entry.get('formattedValue')
    text = texts[i] if isinstance(texts, list) and i < len(texts) else texts if isinstance(texts, str) else None
    text = nfc(text) if text is not None else None
    if text == '<1':
        return None, '<1'
    if raw is None:
        return None, text or None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != int(raw) or not 0 <= raw <= 100:
        raise BatchRejected('value', '값을 읽을 수 없는 점이 있습니다.')
    return int(raw), text if text is not None else str(int(raw))


def _day(stamp, resolution):
    try:
        moment = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        raise BatchRejected('time', '시각을 읽을 수 없는 점이 있습니다.') from None
    return moment.strftime('%Y-%m-%dT%H:00') if resolution == 'HOUR' else moment.date().isoformat()


def _resolution(stamps):
    """Explore picks the resolution from the period; read it back from the spacing of the timestamps."""
    if len(stamps) < 2:
        return 'DAY'
    gap = (stamps[1] - stamps[0]) / 86400
    return 'HOUR' if gap < 1 else 'DAY' if gap < 2 else 'WEEK' if gap < 8 else 'MONTH'


def _base(kind, request, method, adapter_version):
    keywords = [nfc(k) for k in request['keywords']]
    return {'kind': kind, 'provider': PROVIDER, 'acquisition_method': method, 'adapter_version': adapter_version,
            'source_schema_version': WIDGET_SCHEMA, 'keywords': keywords, 'food_ids': list(request.get('food_ids') or []),
            'term_foods': request.get('term_foods'), 'geo': request['geo'], 'category': request.get('category'),
            'search_property': _GPROP.get(request.get('gprop', ''), request.get('gprop') or 'web'),
            'period_code': request.get('period_code') or 'custom', 'period_label': request.get('period_label'),
            'collected_on': request['collected_on'], 'collected_at': request.get('collected_at'),
            'origin_ref': request.get('origin_ref'), 'resolution': None, 'period_start': request.get('period_start'),
            'period_end': request.get('period_end'), 'period_basis': 'REQUEST' if request.get('period_start') else None,
            'points': [], 'regions': [], 'related': [], 'provenance': dict(request.get('provenance') or {}, parser=UPSTREAM)}


def parse_multiline(payload, request, method, adapter_version):
    """The TIMESERIES widget (default.timelineData) -> a TIME_SERIES batch; one value per keyword per point."""
    rows = ((payload or {}).get('default') or {}).get('timelineData')
    if not isinstance(rows, list) or not rows:
        raise BatchRejected('no_data', '시계열 점이 없습니다.')
    batch = _base('TIME_SERIES', request, method, adapter_version)
    try:
        stamps = sorted(int(r['time']) for r in rows)
    except (KeyError, TypeError, ValueError):
        raise BatchRejected('time', '시각을 읽을 수 없는 점이 있습니다.') from None
    resolution = _resolution(stamps)
    batch['resolution'] = resolution
    for entry in rows:
        at = _day(entry.get('time'), resolution)
        for i in range(len(batch['keywords'])):
            value, text = _cell(entry, i)
            batch['points'].append({'term_no': i, 'date': at, 'value': value, 'value_text': text, 'state': state_of(value, text),
                                    'partial': bool(entry.get('isPartial')) or is_partial(resolution, at, batch['collected_on'])})
    dates = sorted({p['date'][:10] for p in batch['points']})
    batch['period_start'], batch['period_end'], batch['period_basis'] = dates[0], point_end(resolution, dates[-1]), 'RESPONSE'
    return finish(batch)


def parse_comparedgeo(payload, request, method, adapter_version):
    """The GEO_MAP widget (default.geoMapData) -> a GEO batch. A region without data stays as NO_DATA."""
    rows = ((payload or {}).get('default') or {}).get('geoMapData')
    if not isinstance(rows, list) or not rows:
        raise BatchRejected('no_data', '지역 행이 없습니다.')
    batch = _base('GEO', request, method, adapter_version)
    for entry in rows:
        key = nfc(entry.get('geoCode') or entry.get('geoName'))
        if not key:
            raise BatchRejected('regions', '지역 코드가 없는 행이 있습니다.')
        for i in range(len(batch['keywords'])):
            value, text = _cell(entry, i)
            batch['regions'].append({'term_no': i, 'region_key': key, 'region_name': nfc(entry.get('geoName')) or key,
                                     'value': value, 'value_text': text, 'state': state_of(value, text)})
    return finish(batch)


def parse_relatedsearches(payload, request, method, adapter_version, topics=False):
    """The RELATED_QUERIES / RELATED_TOPICS widget (default.rankedList[0]=TOP, [1]=RISING) of one keyword -> a batch."""
    ranked = ((payload or {}).get('default') or {}).get('rankedList')
    if not isinstance(ranked, list):
        raise BatchRejected('no_data', '연관 목록이 없습니다.')
    batch = _base('RELATED_TOPICS' if topics else 'RELATED_QUERIES', request, method, adapter_version)
    if len(batch['keywords']) != 1:
        raise BatchRejected('keywords', '연관 항목은 검색어 하나의 조회만 받습니다.')
    for section, block in zip(('TOP', 'RISING'), ranked[:2]):
        for rank, item in enumerate((block or {}).get('rankedKeyword') or [], 1):
            topic = item.get('topic') if topics else None
            label = nfc((topic or {}).get('title') if topics else item.get('query'))
            text = nfc(item.get('formattedValue')) or None
            value = item.get('value') if section == 'TOP' else None
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100):
                raise BatchRejected('value', '연관 항목 값을 읽을 수 없습니다.')
            batch['related'].append({'term_no': 0, 'section': section, 'rank': rank, 'label': label,
                                     'topic_mid': nfc((topic or {}).get('mid')) or None, 'topic_type': nfc((topic or {}).get('type')) or None,
                                     'value': value, 'value_text': text,
                                     'breakout': bool(text and text.casefold() in ('breakout', '급등'))})
    return finish(batch)
