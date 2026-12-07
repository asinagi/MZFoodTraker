"""GT-PIPELINE-1: what the app shows from the Explore batches of one food (GET /api/v1/foods/{id}/search-trends).

Every figure is computed inside ONE batch (one Explore request, one normalization_group): a period panel reads one
one-term request; a comparison reads one several-term request; a region list reads one region request. Nothing is joined
or averaged across batches. The only multi-batch series is gt_stitch's estimate, returned apart and labelled as one.
"<1" counts as 0.5 and an empty cell as nothing (gt_model.analysis_value); partial points are shown but not analysed.
"""
import unicodedata

from .gt_model import PRECEDENCE, analysis_value, term_names

PERIOD_LABELS = {'30d': '지난 30일', '90d': '지난 90일', '12m': '지난 12개월', '5y': '지난 5년'}
MA_WINDOW = {'DAY': 7, 'WEEK': 4, 'MONTH': 3, 'HOUR': 6}
LIFECYCLE_LABELS = {'RISING': '상승 중', 'PEAK': '정점 부근', 'RESURGING': '재유행', 'REBOUNDING': '반등', 'DECLINING': '하락 중',
                    'FADED': '정점보다 크게 낮음', 'STEADY': '큰 변화 없음', 'INSUFFICIENT': '판단할 점이 부족함', 'NO_SIGNAL': '값이 없음'}
ATTRIBUTION = 'Data source: Google Trends (https://www.google.com/trends)'
NOTES = (
    '값은 Google 트렌드가 조회 1건마다 따로 매긴 0~100 상대값입니다(그 조회에서 가장 높은 지점 = 100). 검색량이 아닙니다.',
    '서로 다른 조회의 값은 잇거나 비교하지 않습니다. 비교 그래프는 한 조회에 함께 넣은 음식끼리만 그립니다.',
    '"<1"은 0보다 크지만 1 미만, 빈 칸은 데이터 부족입니다. 분석에서 "<1"은 0.5로, 빈 칸은 빼고 계산합니다. 진행 중인 마지막 구간은 분석에서 뺍니다.',
    '장기 일별 추정은 겹치는 일별 조회를 비율로 이어 주간 기준에 맞춘 추정치이며, 원본 값과 따로 보관합니다.',
)


def _flat(text):
    return ''.join(unicodedata.normalize('NFC', text or '').split()).casefold()


def _mean(values):
    return sum(values) / len(values) if values else None


def _r(value, digits=2):
    return None if value is None else round(value, digits)


def term_of(batch, kind, sid):
    """The term number of a subject in a batch, or None when not known (a one-term batch linked to it counts as term 0)."""
    terms = {s['term_no'] for s in batch['subjects'] if s['subject_kind'] == kind and s['subject_id'] == sid}
    if terms - {-1}:
        return min(terms - {-1})
    if terms and len(batch['keywords']) == 1:
        return 0
    return None


def _series(batch, term_no):
    return sorted((p for p in batch['points'] if p['term_no'] == term_no), key=lambda p: p['date'])


def _resurgences(values, dates):
    """Waves after the first one: a wave ends when the (moving-averaged) value falls to half its own peak; a new wave starts
    when the value climbs back to twice the trough and to a quarter of the top value. Returns the trough and the new peak."""
    top = max((v for v in values if v is not None), default=0)
    if not top:
        return []
    events, in_wave, wave_peak, trough, trough_i = [], False, 0.0, None, None
    for i, x in enumerate(values):
        if x is None:
            continue
        if not in_wave and trough is None:
            if x >= 0.25 * top:
                in_wave, wave_peak = True, x
            continue
        if in_wave:
            if x > wave_peak:
                wave_peak = x
                if events and events[-1]['_open']:
                    events[-1].update(peak_date=dates[i], peak_value=_r(x))
            elif x <= 0.5 * wave_peak:
                in_wave, trough, trough_i = False, x, i
                if events:
                    events[-1]['_open'] = False
        else:
            if x < trough:
                trough, trough_i = x, i
            elif x >= max(2 * trough, 0.25 * top):
                in_wave, wave_peak = True, x
                events.append({'trough_date': dates[trough_i], 'trough_value': _r(trough), 'peak_date': dates[i], 'peak_value': _r(x), '_open': True})
    return [{k: v for k, v in e.items() if k != '_open'} for e in events]


def analyze(points, resolution):
    """Peak, recent change, moving average, lifecycle and resurgences of one term inside one batch."""
    k = MA_WINDOW.get(resolution or 'DAY', 7)
    usable = [p for p in points if not p['partial']]
    dates = [p['date'] for p in usable]
    values = [analysis_value(p) for p in usable]
    observed = [(d, v) for d, v in zip(dates, values) if v is not None]
    moving = []
    for i in range(len(values)):
        window = values[max(0, i - k + 1):i + 1]
        moving.append({'date': dates[i], 'value': _r(_mean(window)) if i >= k - 1 and None not in window else None})
    out = {'ma_window': k, 'moving_average': moving, 'peak': None, 'recent': None, 'resurgences': [], 'lifecycle': 'INSUFFICIENT'}
    if observed:
        top = max(v for _, v in observed)
        first = next(d for d, v in observed if v == top)
        out['peak'] = {'date': first, 'value': _r(top)}
    if len(observed) >= 2 * k:
        recent = _mean([v for _, v in observed[-k:]])
        previous = _mean([v for _, v in observed[-2 * k:-k]])
        change = (recent / previous - 1) * 100 if previous else None
        out['recent'] = {'window_points': k, 'recent_mean': _r(recent), 'previous_mean': _r(previous), 'change_pct': _r(change, 1)}
    if len(observed) < max(8, 2 * k):
        out['lifecycle_label'] = LIFECYCLE_LABELS[out['lifecycle']]
        return out
    top = out['peak']['value']
    smooth = [m['value'] if m['value'] is not None else v for m, v in zip(moving, values)]
    out['resurgences'] = _resurgences(smooth, dates)
    recent, change = out['recent']['recent_mean'], out['recent']['change_pct']
    if not top:
        state = 'NO_SIGNAL'
    elif recent >= 0.8 * top and (change or 0) > 10:
        state = 'RISING'
    elif recent >= 0.8 * top:
        state = 'PEAK'
    elif out['resurgences'] and out['resurgences'][-1]['peak_date'] >= dates[max(0, len(dates) - 2 * k)] and (change or 0) > 0:
        state = 'RESURGING'
    elif change is not None and change > 25:
        state = 'REBOUNDING'
    elif recent < 0.3 * top:
        state = 'FADED'
    elif change is not None and change < -10:
        state = 'DECLINING'
    else:
        state = 'STEADY'
    out['lifecycle'] = state
    out['lifecycle_label'] = LIFECYCLE_LABELS[state]
    return out


def batch_ref(b):
    return {'batch_id': b['batch_id'], 'normalization_group': b['normalization_group'], 'normalization': b['normalization'],
            'method': b['method'], 'collected_on': b['collected_on'], 'resolution': b.get('resolution'), 'period_code': b['period_code'],
            'period_start': b.get('period_start'), 'period_end': b.get('period_end'), 'keywords': list(b['keywords']),
            'quality_state': b['quality_state']}


def _newest(batches):
    return sorted(batches, key=lambda b: (b['collected_on'], PRECEDENCE.get(b['method'], 0), b.get('loaded_at') or ''), reverse=True)


def _food_index(foods):
    out = {}
    for f in foods:
        for n in [f['canonical_name']] + list(f.get('aliases') or []):
            if len(_flat(n)) >= 2:
                out.setdefault(_flat(n), f)
    return out


def _food_ref(f):
    return {k: f.get(k) for k in ('food_id', 'canonical_name', 'entity_kind')} if f else None


def long_term(food_id, batches):
    panels = []
    for period in ('30d', '90d', '12m', '5y'):
        mine = [b for b in batches if b['kind'] == 'TIME_SERIES' and b['period_code'] == period and len(b['keywords']) == 1
                and term_of(b, 'FOOD', food_id) == 0]
        if not mine:
            continue
        b = _newest(mine)[0]
        pts = _series(b, 0)
        panels.append({'period_code': period, 'label': PERIOD_LABELS[period], 'batch': batch_ref(b),
                       'points': [{'date': p['date'], 'value': p['value'], 'value_text': p['value_text'], 'state': p['state'],
                                   'partial': bool(p['partial'])} for p in pts],
                       'analysis': analyze(pts, b['resolution'])})
    return panels


def estimate(stitches):
    done = [s for s in stitches if s['status'] == 'SUCCEEDED']
    if not done:
        return None
    s = done[0]
    m = s.get('metrics_json') or {}
    joins = [j.get('dispersion') for j in m.get('joins') or [] if j.get('dispersion') is not None]
    cal = m.get('calibration') or {}
    return {'stitch_id': s['stitch_id'], 'method': s['method'], 'period_start': s['period_start'], 'period_end': s['period_end'],
            'reference_batch_id': s['reference_batch_id'], 'chunk_count': len(s.get('chunk_batch_ids_json') or []),
            'metrics': {'joins': len(m.get('joins') or []), 'worst_dispersion': max(joins) if joins else None,
                        'calibration_corr': cal.get('corr'), 'calibration_mape': cal.get('mape')},
            'points': [{'date': p['obs_date'], 'value': _r(p['estimated_value']), 'state': p['value_state']} for p in s.get('points') or []],
            'note': '추정치: 겹치는 일별 조회 %d개를 이어 주간 기준 조회에 맞춘 값입니다. 원본 값이 아니며 주간 기준 조회의 척도를 따릅니다.'
                    % len(s.get('chunk_batch_ids_json') or [])}


def _related_items(b, section, index, self_id):
    out = []
    for r in sorted((r for r in b['related'] if r['section'] == section), key=lambda r: r['rank']):
        f = index.get(_flat(r['label']))
        out.append({'rank': r['rank'], 'label': r['label'], 'value': r['value'] if section == 'TOP' else None, 'value_text': r['value_text'],
                    'breakout': bool(r['breakout']), 'topic_type': r.get('topic_type'),
                    'food': _food_ref(f) if f and f['food_id'] != self_id else None})
    return out


def _changes(latest, previous):
    if previous is None:
        return None
    out = {'compared_batch_id': previous['batch_id'], 'compared_collected_on': previous['collected_on'], 'new': [], 'dropped': [], 'moved': []}
    for section in ('TOP', 'RISING'):
        now = {_flat(r['label']): r for r in latest['related'] if r['section'] == section}
        before = {_flat(r['label']): r for r in previous['related'] if r['section'] == section}
        out['new'] += [{'section': section, 'label': now[k]['label'], 'rank': now[k]['rank']} for k in now if k not in before]
        out['dropped'] += [{'section': section, 'label': before[k]['label'], 'rank': before[k]['rank']} for k in before if k not in now]
        out['moved'] += [{'section': section, 'label': now[k]['label'], 'from': before[k]['rank'], 'to': now[k]['rank']}
                         for k in now if k in before and now[k]['rank'] != before[k]['rank']]
    return out


def related(food_id, batches, foods):
    index = _food_index(foods)
    out = {}
    for kind, key in (('RELATED_QUERIES', 'queries'), ('RELATED_TOPICS', 'topics')):
        mine = _newest([b for b in batches if b['kind'] == kind and term_of(b, 'FOOD', food_id) == 0])
        if not mine:
            out[key] = None
            continue
        latest = mine[0]
        previous = next((b for b in mine[1:] if b['period_code'] == latest['period_code'] and b['collected_on'] < latest['collected_on']), None)
        out[key] = {'batch': batch_ref(latest), 'top': _related_items(latest, 'TOP', index, food_id),
                    'rising': _related_items(latest, 'RISING', index, food_id), 'changes': _changes(latest, previous)}
    edges = {}
    for key in ('queries', 'topics'):
        block = out.get(key)
        if not block:
            continue
        for section, items in (('TOP', block['top']), ('RISING', block['rising'])):
            for it in items:
                if it['food']:
                    e = edges.setdefault(it['food']['food_id'], {'food': it['food'], 'via': [], 'sections': []})
                    if it['label'] not in e['via']:
                        e['via'].append(it['label'])
                    if section not in e['sections']:
                        e['sections'].append(section)
    return out, sorted(edges.values(), key=lambda e: (-len(e['via']), e['food']['canonical_name']))


def regions(food_id, batches):
    out = []
    for scope in ('SOLO', 'GROUP'):
        mine = _newest([b for b in batches if b['kind'] == 'GEO' and (len(b['keywords']) == 1) == (scope == 'SOLO')
                        and term_of(b, 'FOOD', food_id) is not None])
        if not mine:
            continue
        b = mine[0]
        t = term_of(b, 'FOOD', food_id)
        rows = [r for r in b['regions'] if r['term_no'] == t]
        rows.sort(key=lambda r: (-(r['value'] if r['value'] is not None else -1), r['region_name']))
        out.append({'batch': batch_ref(b), 'scope': scope, 'term': b['keywords'][t], 'normalization': b['normalization'],
                    'regions': [{'region': r['region_name'], 'value': r['value'], 'value_text': r['value_text'], 'state': r['state']} for r in rows]})
    return out


def comparison(b, foods_by_id):
    """One several-term TIME_SERIES batch: per term recent and previous means (same scale), growth, ranks, shares."""
    k = MA_WINDOW.get(b.get('resolution') or 'WEEK', 4)
    quality = {q['term_no']: q for q in (b.get('quality') or {}).get('terms', [])}
    members = []
    for t, term in enumerate(b['keywords']):
        obs = [analysis_value(p) for p in _series(b, t) if not p['partial']]
        obs = [v for v in obs if v is not None]
        recent = _mean(obs[-k:]) if len(obs) >= k else None
        previous = _mean(obs[-2 * k:-k]) if len(obs) >= 2 * k else None
        fid = next((s['subject_id'] for s in b['subjects'] if s['subject_kind'] == 'FOOD' and s['term_no'] == t), None)
        members.append({'food': _food_ref(foods_by_id.get(fid)) if fid else None, 'term': term, 'term_no': t, 'mean_recent': _r(recent),
                        'mean_previous': _r(previous), 'growth_pct': _r((recent / previous - 1) * 100, 1) if recent is not None and previous else None,
                        'low_volume': bool(quality.get(t, {}).get('low_volume')), 'peak': quality.get(t, {}).get('peak')})
    for field, rank in (('mean_recent', 'rank'), ('mean_previous', 'previous_rank')):
        order = sorted((m for m in members if m[field] is not None), key=lambda m: (-m[field], m['term']))
        for i, m in enumerate(order, 1):
            m[rank] = i
    total = sum(m['mean_recent'] or 0 for m in members)
    for m in members:
        m.setdefault('rank', None)
        m.setdefault('previous_rank', None)
        m['rank_change'] = m['previous_rank'] - m['rank'] if m['rank'] and m['previous_rank'] else None
        m['share_pct'] = _r(100 * m['mean_recent'] / total, 1) if total and m['mean_recent'] is not None else None
    return {'batch': batch_ref(b), 'period_code': b['period_code'], 'label': PERIOD_LABELS.get(b['period_code'], b['period_code']),
            'window_points': k, 'members': members,
            'note': '한 조회에 함께 넣은 음식끼리의 상대값입니다(같은 정규화 그룹). 최근 %d개 구간 평균과 그 앞 %d개 구간 평균을 비교합니다.' % (k, k)}


def comparisons(food_id, batches, foods):
    by_id = {f['food_id']: f for f in foods}
    out = []
    for period in ('12m', '5y', '90d', '30d', 'custom'):
        mine = _newest([b for b in batches if b['kind'] == 'TIME_SERIES' and len(b['keywords']) > 1 and b['period_code'] == period
                        and term_of(b, 'FOOD', food_id) is not None])
        if mine:
            out.append(comparison(mine[0], by_id))
    return out


def search_trends(food, batches, stitches, foods, origin='database'):
    """The response data of one food. food: FoodRef dict; batches: in-memory batches (see from_store / from_model)."""
    fid = food['food_id']
    rel, network = related(fid, batches, foods)
    data = {'food': {k: food.get(k) for k in ('food_id', 'canonical_name', 'entity_kind')}, 'origin': origin, 'attribution': ATTRIBUTION,
            'long_term': long_term(fid, batches), 'estimate': estimate(stitches), 'related': rel, 'network': network,
            'regions': regions(fid, batches), 'comparisons': comparisons(fid, batches, foods), 'notes': list(NOTES)}
    data['state'] = 'AVAILABLE' if any((data['long_term'], data['estimate'], rel.get('queries'), rel.get('topics'), data['regions'],
                                         data['comparisons'])) else 'NOT_COLLECTED'
    return data


def from_store(store, food_ids, methods=None):
    """In-memory batches (with values) of the given food IDs from gt_store, ACTIVE methods only by default."""
    seen, out = set(), []
    for fid in food_ids:
        for b in store.batches('FOOD', fid, methods=methods):
            if b['batch_id'] in seen:
                continue
            seen.add(b['batch_id'])
            values = store.values(b)
            subjects = [dict(s, subject_id=food_ids[0] if s['subject_kind'] == 'FOOD' and s['subject_id'] in food_ids else s['subject_id'])
                        for s in b['subjects']]
            out.append({'batch_id': b['batch_id'], 'kind': b['kind'], 'keywords': b['keywords_json'], 'method': b['acquisition_method'],
                        'collected_on': b['collected_on'], 'loaded_at': str(b['loaded_at']), 'resolution': b['resolution'],
                        'period_code': b['period_code'], 'period_start': b['period_start'], 'period_end': b['period_end'],
                        'normalization': b['normalization'], 'normalization_group': b['normalization_group'], 'quality_state': b['quality_state'],
                        'quality': b['quality_json'], 'subjects': subjects,
                        'points': [{'term_no': p['term_no'], 'date': p['obs_date'], 'value': p['relative_value'], 'value_text': p['value_text'],
                                    'state': p['value_state'], 'partial': bool(p['is_partial'])} for p in values.get('points', [])],
                        'regions': [{'term_no': r['term_no'], 'region_name': r['region_name'], 'value': r['relative_value'],
                                     'value_text': r['value_text'], 'state': r['value_state']} for r in values.get('regions', [])],
                        'related': [{'term_no': r['term_no'], 'section': r['section'], 'rank': r['rank_no'], 'label': r['label'],
                                     'value': r['relative_value'], 'value_text': r['value_text'], 'breakout': bool(r['breakout']),
                                     'topic_type': r['topic_type']} for r in values.get('related', [])]})
    return out


def from_model(batch, batch_id):
    """An in-memory batch from a finished gt_model batch (the mock data path; nothing stored)."""
    subjects = []
    if batch.get('term_foods'):
        subjects = [{'subject_kind': 'FOOD', 'subject_id': f, 'term_no': t} for t, fs in enumerate(batch['term_foods']) for f in fs]
    else:
        subjects = [{'subject_kind': 'FOOD', 'subject_id': f, 'term_no': -1} for f in batch.get('food_ids') or []]
    return {'batch_id': batch_id, 'kind': batch['kind'], 'keywords': batch['keywords'], 'method': batch['acquisition_method'],
            'collected_on': batch['collected_on'], 'loaded_at': '', 'resolution': batch.get('resolution'), 'period_code': batch['period_code'],
            'period_start': batch.get('period_start'), 'period_end': batch.get('period_end'), 'normalization': batch['normalization'],
            'normalization_group': batch['normalization_group'], 'quality_state': batch['quality']['state'], 'quality': batch['quality'],
            'subjects': subjects, 'points': batch['points'], 'regions': batch['regions'], 'related': batch['related']}


def matches_food(term, food):
    names = {_flat(n) for n in [food['canonical_name']] + list(food.get('aliases') or [])}
    return bool(term_names(term) & names)
