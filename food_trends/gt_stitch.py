"""GT-PIPELINE-1: long daily series from overlapping Explore windows, as ESTIMATES kept apart from the raw values.

Explore gives daily points only for short windows, each scaled on its own (its highest day = 100). Placing those windows
end to end would join unrelated scales, which the service never does. This module chains windows of ONE term through
their overlapping days (median ratio), then calibrates the result against one weekly request covering the whole range.
The result is an estimate in the weekly request's scale; it is stored in gt_stitch_runs / gt_stitched_points and shown
as an estimate. Anything that does not meet the checks below fails with a reason and produces no points: nothing is
filled in, guessed or carried over.

Ported from google-trends-browser-fetch (https://github.com/wan-huiyan/google-trends-browser-fetch, commit e9f4adbf,
cloud-run-google-trends-scraper/plan_chunks.py and stitch_daily.py), rewritten without pandas/numpy. Changes:
  - a join with fewer than MIN_OVERLAP_SIGNAL usable days fails (upstream warned at < 3 days and used ratio 1.0 when no
    day was usable, which silently glues two scales);
  - a weekly calibration without MIN_CALIBRATION_WEEKS usable weeks fails (upstream used scalar 1.0 and went on);
  - weekly reference points are matched to the 7 days they cover as Google dates them (a week starting on the point's
    date; Sunday in KR). Upstream re-bucketed both sides by ISO week, which puts a Sunday-dated reference week into the
    ISO week before it, 6 of its 7 days apart from the daily days it is compared with;
  - "<1" stays BELOW_ONE: it is not a ratio input and becomes no estimated value (upstream read it as 0.5);
  - each join reports the spread of its day ratios (relative median absolute deviation); a join above
    MAX_JOIN_DISPERSION fails. Upstream's std of the join ratios is reported too, but it is not a quality measure here: the
    ratio between two windows depends on where each window's own peak falls, so it varies across joins by design;
  - the optional min-max renormalisation (which wrote 50.0 into a flat series) is not ported;
  - the last chunk is moved back to full length, so it overlaps more, never less.

    MIT License, Copyright (c) 2026 Huiyan Wan (google-trends-browser-fetch)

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
import math
from datetime import date, timedelta
from statistics import median

UPSTREAM = {'name': 'google-trends-browser-fetch', 'commit': 'e9f4adbf96ceae1529da5fcce832b621df04b099', 'license': 'MIT',
            'files': ['cloud-run-google-trends-scraper/plan_chunks.py', 'cloud-run-google-trends-scraper/stitch_daily.py']}
METHOD = 'median-ratio-weekly-calibrated-v1'
CHUNK_DAYS = 90             # Explore answers daily up to ~269 days; shorter windows keep more integer resolution
OVERLAP_DAYS = 30           # upstream default 15; validated on our series in reports/google-trends-automation/TEST_RESULTS.md
MIN_OVERLAP_SIGNAL = 10     # overlap days where both windows show a value > 0 (not "<1", not empty)
MAX_JOIN_DISPERSION = 0.35  # relative median absolute deviation of the day ratios of one join
MIN_CALIBRATION_WEEKS = 4   # complete weeks with a reference value > 0 and a stitched mean > 0
MIN_REFERENCE_CORR = 0.3    # stitched weekly means vs the reference (upstream: below 0.3 "means you have a bug")
FAILURES = {
    'NO_CHUNKS': '창이 없습니다.',
    'CHUNK_GAP': '창 사이에 빈 기간이 있습니다.',
    'OVERLAP_TOO_SHORT': '창끼리 겹치는 날이 너무 적습니다.',
    'LOW_OVERLAP_SIGNAL': '겹치는 기간에 두 창 모두 1 이상인 날이 부족합니다(검색량이 낮거나 0이 많음).',
    'RATIO_UNSTABLE': '겹치는 기간의 비율이 날마다 크게 달라 두 창을 잇기 어렵습니다.',
    'NO_REFERENCE': '전체 기간을 덮는 주간 기준 파일이 없습니다.',
    'REFERENCE_SHORT': '주간 기준 파일이 이어 붙인 기간을 덮지 못합니다.',
    'NO_CALIBRATION_WINDOW': '주간 기준과 맞춰 볼 수 있는 완전한 주가 부족합니다.',
    'REFERENCE_MISMATCH': '이어 붙인 일별 값이 주간 기준과 맞지 않습니다(상관 낮음).',
}


def plan_chunks(start, end, chunk_days=CHUNK_DAYS, overlap_days=OVERLAP_DAYS):
    """Inclusive [start, end] windows of chunk_days; each next window starts chunk_days - overlap_days later; the last one
    ends on `end` with full length. Returns [(start_iso, end_iso)]."""
    start, end = (d if isinstance(d, date) else date.fromisoformat(d) for d in (start, end))
    if end < start:
        raise ValueError('end must be on or after start')
    if chunk_days < 10 or not 1 <= overlap_days < chunk_days:
        raise ValueError('chunk_days >= 10 and 1 <= overlap_days < chunk_days')
    if (end - start).days + 1 <= chunk_days:
        return [(start.isoformat(), end.isoformat())]
    step = chunk_days - overlap_days
    out, cur = [], start
    while True:
        last = cur + timedelta(days=chunk_days - 1)
        if last >= end:
            first = end - timedelta(days=chunk_days - 1)
            out.append((first.isoformat(), end.isoformat()))
            break
        out.append((cur.isoformat(), last.isoformat()))
        cur += timedelta(days=step)
    return out


def _value(point):
    """A ratio / output input: OBSERVED or ZERO as a number, else None ("<1" and NO_DATA carry no number here)."""
    if point is None or point['state'] not in ('OBSERVED', 'ZERO'):
        return None
    return float(point['value'])


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def _fail(reason, metrics):
    return {'status': 'FAILED', 'reason': reason, 'message': FAILURES[reason], 'points': [], 'metrics': metrics}


def _all_zero(chunk):
    return all(p['state'] == 'ZERO' for p in chunk['points'].values())


def stitch(chunks, reference, min_overlap_days=OVERLAP_DAYS // 2, step_days=1, min_signal=MIN_OVERLAP_SIGNAL):
    """chunks: [{'batch_id', 'points': {iso_day: point}}] of one term, daily, in any order; reference: {'batch_id',
    'points': {iso_week_start: point}} weekly, or None. Returns {'status', 'reason', 'points', 'metrics'}.
    points: [{'date', 'value' (estimate in the reference's scale) or None, 'state', 'windows'}].
    step_days: 1 for daily windows (production); 7 lets the validation run the same arithmetic on weekly windows.
    min_overlap_days and min_signal count points.

    A window where Google showed 0 on every day is 0 on any scale, so all-zero windows before the first window with a
    signal (a food that did not exist yet) or after the last one are kept as zeros without a ratio; the chain anchors on
    the first window with a signal. An all-zero window between two windows with a signal breaks the chain (fails)."""
    metrics = {'method': METHOD, 'joins': [], 'calibration': None, 'chunks': len(chunks or []),
               'thresholds': {'min_overlap_signal': min_signal, 'max_join_dispersion': MAX_JOIN_DISPERSION,
                              'min_calibration_weeks': MIN_CALIBRATION_WEEKS, 'min_reference_corr': MIN_REFERENCE_CORR,
                              'min_overlap_days': min_overlap_days}}
    if not chunks or not all(c.get('points') for c in chunks):
        return _fail('NO_CHUNKS', metrics)
    chunks = sorted(chunks, key=lambda c: min(c['points']))
    for a, b in zip(chunks, chunks[1:]):
        if min(b['points']) > (date.fromisoformat(max(a['points'])) + timedelta(days=step_days)).isoformat():
            return _fail('CHUNK_GAP', metrics)
    signal = [i for i, c in enumerate(chunks) if not _all_zero(c)]
    if not signal:
        return _fail('LOW_OVERLAP_SIGNAL', metrics)
    zero_chunks = chunks[:signal[0]] + chunks[signal[-1] + 1:]
    chain = chunks[signal[0]:signal[-1] + 1]
    metrics['zero_windows'] = [c['batch_id'] for c in zero_chunks]
    aligned = [{d: (_value(p), p['state']) for d, p in chain[0]['points'].items()}]
    scales = [1.0]
    for i in range(1, len(chain)):
        prev, curr = aligned[-1], chain[i]['points']
        overlap = sorted(set(prev) & set(curr))
        if len(overlap) < min_overlap_days:
            metrics['joins'].append({'join': i, 'overlap_days': len(overlap)})
            return _fail('OVERLAP_TOO_SHORT', metrics)
        pairs = [(prev[d][0], _value(curr[d])) for d in overlap]
        pairs = [(a, b) for a, b in pairs if a and b]  # both > 0
        join = {'join': i, 'overlap_days': len(overlap), 'usable_days': len(pairs), 'from': chain[i - 1]['batch_id'], 'to': chain[i]['batch_id']}
        metrics['joins'].append(join)
        if len(pairs) < min_signal:
            return _fail('LOW_OVERLAP_SIGNAL', metrics)
        ratios = [a / b for a, b in pairs]
        ratio = median(ratios)
        dispersion = median(abs(r - ratio) for r in ratios) / ratio
        join.update(ratio=round(ratio, 6), dispersion=round(dispersion, 4))
        if dispersion > MAX_JOIN_DISPERSION:
            return _fail('RATIO_UNSTABLE', metrics)
        scales.append(ratio)
        aligned.append({d: (None if v is None else v * ratio, state) for d, (v, state) in
                        ((d, (_value(p), p['state'])) for d, p in curr.items())})
    covered = {d for chunk in aligned for d in chunk}
    for chunk in zero_chunks:  # zeros only where no window with a signal speaks
        aligned.append({d: (0.0, 'ZERO') for d in chunk['points'] if d not in covered})
    joined = sorted({d for chunk in aligned for d in chunk})
    for a, b in zip(joined, joined[1:]):
        if (date.fromisoformat(b) - date.fromisoformat(a)).days != step_days:
            return _fail('CHUNK_GAP', metrics)
    merged = {}
    for d in joined:
        seen = [chunk[d] for chunk in aligned if d in chunk]
        numbers = [v for v, _ in seen if v is not None]
        states = {s for _, s in seen}
        state = ('OBSERVED' if numbers and any(v > 0 for v in numbers) else 'ZERO' if numbers else 'BELOW_ONE' if 'BELOW_ONE' in states else 'NO_DATA')
        merged[d] = (sum(numbers) / len(numbers) if numbers else None, state, len(seen))
    ratios_of_joins = [j['ratio'] for j in metrics['joins'] if 'ratio' in j]
    metrics['upstream_std_ratio'] = round(_std(ratios_of_joins), 6) if ratios_of_joins else 0.0
    metrics['chunk_scales'] = [round(s, 6) for s in scales]
    if not reference or not reference.get('points'):
        return _fail('NO_REFERENCE', metrics)
    weeks = sorted(reference['points'])
    if weeks[0] > joined[0] or (date.fromisoformat(weeks[-1]) + timedelta(days=6)).isoformat() < joined[-1]:
        metrics['reference_range'] = [weeks[0], weeks[-1]]
        return _fail('REFERENCE_SHORT', metrics)
    used = []
    per_week = max(1, 7 // step_days)
    for w in weeks:
        days = [(date.fromisoformat(w) + timedelta(days=k * step_days)).isoformat() for k in range(per_week)]
        values = [merged[d][0] for d in days if d in merged and merged[d][0] is not None]
        ref = _value(reference['points'][w])
        if len(values) == per_week and ref and sum(values) > 0:
            used.append((w, sum(values) / per_week, ref))
    calibration = {'reference': reference.get('batch_id'), 'weeks_used': len(used), 'weeks_in_reference': len(weeks)}
    metrics['calibration'] = calibration
    if len(used) < MIN_CALIBRATION_WEEKS:
        return _fail('NO_CALIBRATION_WINDOW', metrics)
    scalar = median(r / m for _, m, r in used)
    corr = _pearson([m * scalar for _, m, _ in used], [r for _, _, r in used])
    errors = [abs(m * scalar - r) for _, m, r in used]
    calibration.update(scalar=round(scalar, 6), corr=None if corr is None else round(corr, 4),
                       mae=round(sum(errors) / len(errors), 4), mape=round(sum(e / r for e, (_, _, r) in zip(errors, used)) / len(used), 4))
    if corr is None or corr < MIN_REFERENCE_CORR:
        return _fail('REFERENCE_MISMATCH', metrics)
    points = [{'date': d, 'value': None if v is None else round(v * scalar, 4), 'state': s, 'windows': n} for d, (v, s, n) in sorted(merged.items())]
    return {'status': 'SUCCEEDED', 'reason': None, 'message': None, 'points': points, 'metrics': metrics}


def _std(values):
    if not values:
        return 0.0
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / len(values))
