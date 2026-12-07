"""Validates gt_stitch's thresholds on this service's own Google Trends data (no request to Google).

    python reports/google-trends-automation/validation/stitch_validation.py <GTX_time_series.json> [out.json]

A. Real shapes, weekly windows: the operator's real 12-month comparison CSV (5 foods, weekly). Each food's column is cut
   into overlapping windows; each window is rescaled the way Explore scales a one-term request (its highest point = 100,
   whole numbers, "<1" below 1); the full range rescaled the same way is the weekly reference. The windows are stitched
   with gt_stitch (step 7) and compared with the reference.
B. Volume sweep, daily windows (simulation): the real weekly shape of each food, spread over days, sets the expected
   searches per day at five volume levels; daily counts are drawn from a Poisson law (seeded). Explore's per-window scaling
   is applied to 90-day and 75-day windows; the weekly reference is the same counts summed by week. Every run is stitched
   with gt_stitch, and estimates are compared with the expected (noise-free) daily values. This measures what the
   thresholds accept and reject; it is a simulation and says so in every output.
C. As B with 90/30 windows, but every window and the reference draw their own counts (Explore samples each request), with
   the dispersion check off; the errors are then grouped by each run's largest join dispersion to set MAX_JOIN_DISPERSION.
"""
import json
import math
import random
import zlib
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from food_trends import gt_model, gt_stitch  # noqa: E402

LEVELS = (1, 3, 10, 30, 100)       # expected searches per day at the food's own peak
CONFIGS = ((90, 30), (75, 15))     # (chunk_days, overlap_days): ours and upstream's default
SEEDS = 30


def explore_scale(values):
    """One Explore request: highest = 100, whole numbers; (0,1) -> "<1"; 0 -> 0. Returns points by index."""
    top = max(values) if values else 0
    out = []
    for v in values:
        if top <= 0 or v <= 0:
            out.append({'value': 0, 'value_text': '0', 'state': 'ZERO'})
            continue
        x = 100.0 * v / top
        if x < 0.5:
            out.append({'value': None, 'value_text': '<1', 'state': 'BELOW_ONE'})
        else:
            n = int(math.floor(x + 0.5))
            out.append({'value': n, 'value_text': str(n), 'state': 'OBSERVED' if n else 'ZERO'})
    return out


def windows_by_index(n, size, overlap):
    out, start = [], 0
    while True:
        end = start + size - 1
        if end >= n - 1:
            out.append((max(0, n - size), n - 1))
            return out
        out.append((start, end))
        start += size - overlap


def corr(xs, ys):
    return gt_stitch._pearson(xs, ys)


def compare(points, truth_by_day):
    """Scale-free error of an estimate against a truth: the best scalar (least squares through 0), then WAPE
    (sum |error| / sum truth) and correlation, over days where both exist."""
    pairs = [(p['value'], truth_by_day[p['date']]) for p in points if p['value'] is not None and p['date'] in truth_by_day]
    if len(pairs) < 5 or not any(t for _, t in pairs):
        return None
    den = sum(e * e for e, _ in pairs)
    a = sum(e * t for e, t in pairs) / den if den else 0.0
    wape = sum(abs(e * a - t) for e, t in pairs) / sum(t for _, t in pairs)
    return {'days': len(pairs), 'wape': round(wape, 4), 'corr': round(corr([e for e, _ in pairs], [t for _, t in pairs]) or 0, 4)}


def experiment_a(batch):
    out = []
    weeks = sorted({p['date'] for p in batch['points']})
    for i, term in enumerate(batch['keywords']):
        col = {p['date']: gt_model.analysis_value(p) for p in batch['points'] if p['term_no'] == i and not p['partial']}
        days = [d for d in weeks if d in col and col[d] is not None]
        truth = [col[d] for d in days]
        ref_points = dict(zip(days, explore_scale(truth)))
        for size, overlap in ((20, 8), (16, 6), (12, 4)):
            chunks = []
            for n, (s, e) in enumerate(windows_by_index(len(days), size, overlap)):
                chunks.append({'batch_id': 'W%d' % n, 'points': dict(zip(days[s:e + 1], explore_scale(truth[s:e + 1])))})
            result = gt_stitch.stitch(chunks, {'batch_id': 'REF', 'points': ref_points}, min_overlap_days=overlap, step_days=7,
                                      min_signal=overlap // 2)  # weekly windows hold 7x fewer points than daily ones
            row = {'term': term, 'window_weeks': size, 'overlap_weeks': overlap, 'status': result['status'], 'reason': result['reason'],
                   'joins': [{k: j.get(k) for k in ('usable_days', 'ratio', 'dispersion')} for j in result['metrics']['joins']],
                   'calibration': result['metrics'].get('calibration'), 'peak_in_comparison': max(truth),
                   'note': 'real 12-month weekly comparison CSV; windows rescaled as one-term requests'}
            if result['status'] == 'SUCCEEDED':
                ref = {d: (p['value'] if p['state'] == 'OBSERVED' else 0.5 if p['state'] == 'BELOW_ONE' else 0) for d, p in ref_points.items()}
                row['vs_reference'] = compare(result['points'], ref)
            out.append(row)
    return out


def poisson(rng, lam):
    if lam <= 0:
        return 0
    if lam > 50:
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def daily_shape(batch, i):
    """The real weekly shape of term i spread over days (linear between week starts), scaled to peak 1."""
    pts = sorted((p['date'], gt_model.analysis_value(p)) for p in batch['points'] if p['term_no'] == i and not p['partial'])
    pts = [(date.fromisoformat(d), v) for d, v in pts if v is not None]
    top = max(v for _, v in pts) or 1
    out = {}
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        span = (d1 - d0).days
        for k in range(span):
            out[(d0 + timedelta(days=k)).isoformat()] = (v0 + (v1 - v0) * k / span) / top
    return out


def experiment_b(batch):
    rows = []
    for i, term in enumerate(batch['keywords']):
        shape = daily_shape(batch, i)
        days = sorted(shape)
        first = date.fromisoformat(days[0])
        days = days[(6 - first.weekday()) % 7:]  # start on a Sunday, as KR weeks do
        for level in LEVELS:
            for chunk_days, overlap in CONFIGS:
                stats = {'runs': 0, 'succeeded': 0, 'reasons': {}, 'wape_counts': [], 'corr_counts': [], 'wape_expected': [],
                         'dispersion': [], 'usable': []}
                for seed in range(SEEDS):
                    rng = random.Random(zlib.crc32(("%s|%d|%d|%d" % (term, level, chunk_days, seed)).encode("utf-8")))
                    expected = [shape[d] * level for d in days]
                    counts = [poisson(rng, x) for x in expected]
                    chunks = []
                    for n, (s, e) in enumerate(windows_by_index(len(days), chunk_days, overlap)):
                        chunks.append({'batch_id': 'C%d' % n, 'points': dict(zip(days[s:e + 1], explore_scale(counts[s:e + 1])))})
                    week_starts = days[::7]
                    sums = [sum(counts[k:k + 7]) for k in range(0, len(days) - 6, 7)]
                    reference = {'batch_id': 'REF', 'points': dict(zip(week_starts, explore_scale(sums)))}
                    result = gt_stitch.stitch(chunks, reference)
                    stats['runs'] += 1
                    stats['dispersion'] += [j['dispersion'] for j in result['metrics']['joins'] if 'dispersion' in j]
                    stats['usable'] += [j['usable_days'] for j in result['metrics']['joins'] if 'usable_days' in j]
                    if result['status'] == 'SUCCEEDED':
                        stats['succeeded'] += 1
                        err = compare(result['points'], dict(zip(days, counts)))       # stitching error alone
                        if err:
                            stats['wape_counts'].append(err['wape'])
                            stats['corr_counts'].append(err['corr'])
                        err = compare(result['points'], dict(zip(days, expected)))     # plus the sampling noise
                        if err:
                            stats['wape_expected'].append(err['wape'])
                    else:
                        stats['reasons'][result['reason']] = stats['reasons'].get(result['reason'], 0) + 1
                rows.append({'term': term, 'searches_per_day_at_peak': level, 'chunk_days': chunk_days, 'overlap_days': overlap,
                             'runs': stats['runs'], 'succeeded': stats['succeeded'], 'failures': stats['reasons'],
                             'wape_vs_counts_median': round(median(stats['wape_counts']), 4) if stats['wape_counts'] else None,
                             'wape_vs_counts_max': round(max(stats['wape_counts']), 4) if stats['wape_counts'] else None,
                             'corr_vs_counts_median': round(median(stats['corr_counts']), 4) if stats['corr_counts'] else None,
                             'wape_vs_expected_median': round(median(stats['wape_expected']), 4) if stats['wape_expected'] else None,
                             'join_dispersion_median': round(median(stats['dispersion']), 4) if stats['dispersion'] else None,
                             'join_dispersion_p90': round(sorted(stats['dispersion'])[int(0.9 * (len(stats['dispersion']) - 1))], 4) if stats['dispersion'] else None,
                             'usable_overlap_days_median': median(stats['usable']) if stats['usable'] else None,
                             'note': 'SIMULATION: real weekly shape, Poisson daily counts, Explore-like per-window scaling'})
    return rows


def experiment_c(batch):
    """Per-request sampling: every window and the reference draw their own Poisson counts (Explore samples each request).
    Run with the dispersion check off, then bucket the errors by the largest join dispersion of each run."""
    saved = gt_stitch.MAX_JOIN_DISPERSION
    gt_stitch.MAX_JOIN_DISPERSION = float('inf')
    buckets = {}
    rows = []
    try:
        for i, term in enumerate(batch['keywords']):
            shape = daily_shape(batch, i)
            days = sorted(shape)
            first = date.fromisoformat(days[0])
            days = days[(6 - first.weekday()) % 7:]
            for level in LEVELS:
                ok, wapes, disp = 0, [], []
                for seed in range(SEEDS):
                    rng = random.Random(zlib.crc32(("C|%s|%d|%d" % (term, level, seed)).encode("utf-8")))
                    expected = [shape[d] * level for d in days]
                    chunks = []
                    for n, (s0, e0) in enumerate(windows_by_index(len(days), gt_stitch.CHUNK_DAYS, gt_stitch.OVERLAP_DAYS)):
                        counts = [poisson(rng, x) for x in expected[s0:e0 + 1]]
                        chunks.append({'batch_id': 'C%d' % n, 'points': dict(zip(days[s0:e0 + 1], explore_scale(counts)))})
                    ref_counts = [poisson(rng, x) for x in expected]
                    sums = [sum(ref_counts[k:k + 7]) for k in range(0, len(days) - 6, 7)]
                    result = gt_stitch.stitch(chunks, {'batch_id': 'REF', 'points': dict(zip(days[::7], explore_scale(sums)))})
                    joins = [j['dispersion'] for j in result['metrics']['joins'] if 'dispersion' in j]
                    if result['status'] != 'SUCCEEDED':
                        continue
                    err = compare(result['points'], dict(zip(days, expected)))
                    if not err:
                        continue
                    ok += 1
                    worst = max(joins) if joins else 0.0
                    disp.append(worst)
                    wapes.append(err['wape'])
                    key = '<=0.10' if worst <= 0.10 else '<=0.20' if worst <= 0.20 else '<=0.35' if worst <= 0.35 else '>0.35'
                    buckets.setdefault(key, []).append(err['wape'])
                rows.append({'term': term, 'searches_per_day_at_peak': level, 'runs': SEEDS, 'stitched': ok,
                             'wape_vs_expected_median': round(median(wapes), 4) if wapes else None,
                             'worst_join_dispersion_median': round(median(disp), 4) if disp else None,
                             'worst_join_dispersion_max': round(max(disp), 4) if disp else None,
                             'note': 'SIMULATION: each window and the reference sampled independently; dispersion check off'})
    finally:
        gt_stitch.MAX_JOIN_DISPERSION = saved
    summary = {k: {'runs': len(v), 'wape_median': round(median(v), 4), 'wape_p90': round(sorted(v)[int(0.9 * (len(v) - 1))], 4)}
               for k, v in sorted(buckets.items())}
    return {'rows': rows, 'error_by_worst_join_dispersion': summary}


def main(argv):
    record = json.loads(Path(argv[1]).read_text(encoding='utf-8'))
    batch = gt_model.from_csv_record(record)
    out = {'source': {'import_id': record['import_id'], 'kind': record['kind'], 'period': [batch['period_start'], batch['period_end']],
                      'resolution': batch['resolution'], 'terms': batch['keywords']},
           'thresholds': {k: getattr(gt_stitch, k) for k in ('CHUNK_DAYS', 'OVERLAP_DAYS', 'MIN_OVERLAP_SIGNAL', 'MAX_JOIN_DISPERSION',
                                                              'MIN_CALIBRATION_WEEKS', 'MIN_REFERENCE_CORR')},
           'experiment_a_real_weekly': experiment_a(batch), 'experiment_b_simulated_daily': experiment_b(batch),
           'experiment_c_independent_sampling': experiment_c(batch)}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if len(argv) > 2:
        Path(argv[2]).write_text(text, encoding='utf-8')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
