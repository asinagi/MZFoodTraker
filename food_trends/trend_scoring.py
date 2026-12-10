"""TREND-UPGRADE-1 Scoring Engine: separate scores, never one number for everything (request §9).

Scores (0-100 unless noted), each stored with its parts, basis and the settings used (tr_scores.components_json):
  food_confidence     food_judge rule score (terms) / 100 for an approved food
  discovery_score     new-candidate score: 0.30 food + 0.25 mention growth + 0.20 independent evidence + 0.15 recency + 0.10 novelty
  popularity          current level on ONE comparable basis for the whole population (instagram_7d or a shared search batch)
  growth (momentum)   50 + 50*tanh(g/0.7), g = ln((recent+a)/(baseline+a)), recent = mean per observed day of the last 7
                      complete KST days, baseline = the 23 before; needs >= 5 and >= 16 observed days
  acceleration        change of the log-slope between the last two weeks
  diffusion           independent sources and outlets with a mention in the last 7 days
  recency             100*exp(-hours since the latest mention / 72)
  persistence         share of observed days of the last 30 with activity
  trend_score         0.20P + 0.25G + 0.15A + 0.15D + 0.15R + 0.10Pe, ONLY when all six exist (no zero-fill, no re-weighting)
  market_expansion    식품안전나라 record: monthly new reports (3 vs 9 months), distinct makers and food types; never in the trend score
  evidence_confidence HIGH / MEDIUM / LOW / INSUFFICIENT

Rules kept: a day that was not observed is not a zero; today (still being collected) is left out of every window;
LIMITED Instagram days are lower bounds, so a growth rate is exact only when both windows are exact, a lower bound when
only the recent one is limited, and unknown when the baseline is limited; independent 0-100 search requests are never
compared as volumes (popularity across foods needs one shared request); unit-different signals are never summed.
"""
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .source_policy import PRESS_PANEL, PRESS_SOURCES, SOURCES
from .trend_settings import ALGORITHM_VERSION
from .trend_store import new_id

KST = timezone(timedelta(hours=9))
DOC_SOURCES = PRESS_SOURCES + ('google_trends_rss',)   # sources whose read log gives observed days
# A maker's own newsroom (owned media, every item promo): it finds names, it is never a basis of mention growth.
GROWTH_SOURCES = tuple(s for s in DOC_SOURCES if not SOURCES.get(s, {}).get('owned_media'))


def kst_day(moment):
    return moment.astimezone(KST).date()


def growth_value(recent, baseline, alpha):
    return math.log((recent + alpha) / (baseline + alpha))


def tanh_score(x, scale):
    return round(50 + 50 * math.tanh(x / scale), 1)


def clamp(v):
    return None if v is None else round(max(0.0, min(100.0, v)), 1)


# ---------------------------------------------------------------- discovery score (terms)

def _per_day(events, source_filter, days, promo_excluded=True):
    out = defaultdict(set)
    for source, at, key, promo in events:
        if source_filter(source) and not (promo_excluded and promo):
            d = kst_day(at)
            if d in days:
                out[d].add(key)
    return {d: len(v) for d, v in out.items()}


def window_days(end, recent_days, baseline_days):
    recent = [end - timedelta(days=i) for i in range(recent_days)]
    baseline = [end - timedelta(days=recent_days + i) for i in range(baseline_days)]
    return recent, baseline


def observed_growth(counts, observed, end, s, min_baseline, alpha):
    """counts {day: n}, observed set of days. None when either window lacks observed days (unknown, not zero)."""
    recent, baseline = window_days(end, s['windows']['recent_days'], s['windows']['baseline_days'])
    r_obs = [d for d in recent if d in observed]
    b_obs = [d for d in baseline if d in observed]
    if len(r_obs) < s['coverage']['recent_min_days'] or len(b_obs) < min_baseline:
        return None, {'recent_observed_days': len(r_obs), 'baseline_observed_days': len(b_obs), 'reason': 'NOT_ENOUGH_OBSERVED_DAYS'}
    r = sum(counts.get(d, 0) for d in r_obs) / len(r_obs)
    b = sum(counts.get(d, 0) for d in b_obs) / len(b_obs)
    g = growth_value(r, b, alpha)
    return g, {'recent_per_day': round(r, 3), 'baseline_per_day': round(b, 3), 'g': round(g, 4), 'alpha': alpha,
               'recent_observed_days': len(r_obs), 'baseline_observed_days': len(b_obs)}


def discovery_score(info, verdict, agg, observed, term, now, s):
    """(score or None, parts). Growth comes from the source with the strongest growth among sources whose baseline was
    observed; without any such source the score is None (the term can still be watched by its evidence count)."""
    end = kst_day(now) - timedelta(days=1)
    w = s['discovery_weights']
    parts = {'food': verdict['food_confidence']}
    growths = {}
    for source in GROWTH_SOURCES:
        days = set(observed.get(source, {}))
        counts = _per_day(agg['events'], lambda x, src=source: x == src, days)
        g, detail = observed_growth(counts, days, end, s, s['coverage']['discovery_baseline_min_days'], s['alpha']['documents'])
        growths[source] = (g, detail)
    found_by = agg.get('found_by') or set()
    if found_by:
        by_food = observed.get('instagram_by_food', {})
        days = set.intersection(*[set(by_food.get(f, ())) for f in found_by]) if all(f in by_food for f in found_by) else set()
        counts = _per_day(agg['events'], lambda x: x == 'instagram_cotag', days, promo_excluded=False)
        g, detail = observed_growth(counts, days, end, s, s['coverage']['discovery_baseline_min_days'], s['alpha']['instagram'])
        growths['instagram_cotag'] = (g, detail)
    valid = {k: v for k, v in growths.items() if v[0] is not None}
    if valid:
        best = max(valid, key=lambda k: valid[k][0])
        parts['growth'] = tanh_score(valid[best][0], s['growth_scale'])
        parts['growth_source'] = best
    else:
        parts['growth'] = None
        parts['growth_source'] = None
    parts['growth_detail'] = {k: v[1] for k, v in growths.items()}
    sources = set(info['sources'])
    nonpromo = len({key for src, at, key, promo in agg['events'] if not promo and src != 'foodsafety_reports'})
    e = nonpromo + 2 * max(0, len(sources - {'foodsafety_reports'}) - 1) + (0.5 if 'foodsafety_reports' in sources else 0)
    parts['evidence'] = clamp(100 * (1 - math.exp(-e / 4)))
    hours = (now - agg['last']).total_seconds() / 3600 if agg.get('last') else None
    parts['recency'] = clamp(100 * math.exp(-max(0.0, hours) / s['recency_half_hours'])) if hours is not None else None
    age = (now - term['first_seen_at']).days if term.get('first_seen_at') else 0
    base = 30.0 if verdict.get('generic') else 50.0 if verdict['reasons'] and any('사전 일치' in r for r in verdict['reasons']) else 100.0
    parts['novelty'] = clamp(base * math.exp(-max(0, age - 14) / 30))
    parts['weights'] = w
    if parts['growth'] is None or parts['recency'] is None:
        parts['incomplete'] = [k for k in ('growth', 'recency') if parts[k] is None]
        return None, parts
    score = sum(w[k] * parts[k] for k in ('food', 'growth', 'evidence', 'recency', 'novelty'))
    return round(score, 1), parts


# ---------------------------------------------------------------- early discovery and short-term momentum (terms, v2)

def _independent(events, now, hours):
    """Independent non-promotional mentions (document clusters / signals) of the last `hours`, by source."""
    out = defaultdict(set)
    for source, at, key, promo in events:
        if promo or source == 'foodsafety_reports':
            continue
        if 0 <= (now - at).total_seconds() < hours * 3600:
            out[source].add(key)
    return out


def early_discovery(info, verdict, agg, term, now, s):
    """(score or None, parts): request §4 A. Needs no baseline, so it exists from a name's first day; promotional
    documents and repeated headlines (one cluster) count once or not at all. None only when nothing non-promotional was
    seen in 7 days. A ranking and queue signal; the approval gates never use it (the experimental early gates record it)."""
    e, w = s['early'], s['early_weights']
    parts = {'version': 'early-v1'}
    week = _independent(agg['events'], now, 24 * 7)
    if not any(week.values()):
        parts['missing'] = {'early_discovery_score': 'PROMO_ONLY' if agg['events'] else 'NO_RECENT_EVIDENCE'}
        return None, parts
    burst = _independent(agg['events'], now, e['burst_hours'])
    day = _independent(agg['events'], now, 24)
    n_burst = len(set().union(*burst.values())) if burst else 0
    parts['docs_24h'] = len(set().union(*day.values())) if day else 0
    parts['docs_72h'] = n_burst
    parts['docs_7d'] = len(set().union(*week.values()))
    parts['sources_7d'] = sorted(k for k, v in week.items() if v)
    outlets = {o for at, o in agg.get('outlet_events', []) if (now - at).total_seconds() <= 7 * 86400}
    spread_n = len(parts['sources_7d']) + 0.5 * max(0, min(len(outlets), 5) - 1)
    parts['food'] = verdict['food_confidence']
    parts['burst'] = clamp(100 * (1 - math.exp(-n_burst / e['burst_scale'])))
    parts['spread'] = clamp(100 * (1 - math.exp(-spread_n / 2.5)))
    first = term.get('first_seen_at')
    age_h = (now - first).total_seconds() / 3600 if first else 0.0
    base = 30.0 if verdict.get('generic') else 50.0 if any('사전 일치' in r for r in verdict.get('reasons') or ()) else 100.0
    parts['newness'] = clamp(base * (1.0 if age_h <= e['new_hours'] else math.exp(-(age_h - e['new_hours']) / e['newness_decay_hours'])))
    ctx = agg.get('contexts') or {}
    cues = (ctx.get('trend', 0) + 0.5 * ctx.get('product', 0) + 0.5 * agg.get('quoted_docs', 0))
    parts['context'] = clamp(100 * (1 - math.exp(-cues / e['context_scale'])))
    parts['weights'] = w
    score = sum(w[k] * parts[k] for k in ('food', 'burst', 'spread', 'newness', 'context'))
    return round(score, 1), parts


def prior_observed_days(term, agg, observed):
    """How long the term's sources were already being read, without the term, before it was first seen (left censoring of
    newness): per source the term appears in, the observed days before the term's first sighting anywhere (40-day horizon of
    DiscoveryEngine._observed). A name seen on a feed's first day of collection may be old: we cannot tell."""
    first = term.get('first_seen_at')
    if not first or not agg:
        return {}
    first_day = kst_day(first)
    out = {}
    for src in {e[0] for e in agg['events']}:
        if src == 'instagram_cotag':
            by_food = observed.get('instagram_by_food', {})
            found = [set(by_food.get(f, ())) for f in agg.get('found_by') or ()]
            days = set.intersection(*found) if found and all(found) else set()
        else:
            days = set((observed.get(src) or {}).keys())
        out[src] = sum(1 for d in days if d < first_day)
    return out


def early_discovery_v2(info, verdict, agg, term, now, s, observed):
    """EXPERIMENTAL 'early-v2' (2026-12-08 round, request §9), computed beside early-v1 and never used by the queue, the
    lists or any gate; its discrimination on labelled real cases decides whether it may ever replace v1.

    Two changes to v1, each aimed at a measured defect, same weights:
      newness  x credibility = min(1, prior observed days / early_v2.prior_days): 98.9 % of production terms had newness >= 99
               because every name is 'first seen' after collection began; a name first seen on a source's first days may be
               old, so its newness is not credited (left censoring), and a name absent from a long-read source is.
      context  trend cues and quoted coinages only: product-launch cues (출시, 신제품) made new advertised products score
               high in v1 although a launch is not a trend.
    """
    v1, p1 = early_discovery(info, verdict, agg, term, now, s)
    parts = {'version': 'early-v2-experimental', 'applied': False}
    if v1 is None:
        parts['missing'] = p1.get('missing')
        return None, parts
    e, w = s['early'], s['early_weights']
    prior = prior_observed_days(term, agg, observed)
    need = float((s.get('early_v2') or {}).get('prior_days', 14))
    credibility = max((min(1.0, n / need) for n in prior.values()), default=0.0)
    parts.update(prior_observed_days=prior, credibility=round(credibility, 3), newness_v1=p1['newness'], context_v1=p1['context'])
    parts['newness'] = clamp(p1['newness'] * credibility)
    ctx = agg.get('contexts') or {}
    parts['context'] = clamp(100 * (1 - math.exp(-(ctx.get('trend', 0) + 0.5 * agg.get('quoted_docs', 0)) / e['context_scale'])))
    for k in ('food', 'burst', 'spread'):
        parts[k] = p1[k]
    score = sum(w[k] * parts[k] for k in ('food', 'burst', 'spread', 'newness', 'context'))
    return round(score, 1), parts


def window_covered(runs, start, end, max_gap_hours):
    """True when successful reads cover [start, end): one at or before start (the feed reached back), one at or after end,
    and no two consecutive reads in between further apart than max_gap. runs: sorted (at, gap_possible) of one source."""
    gap = timedelta(hours=max_gap_hours)
    inside = [(at, g) for at, g in runs if start - gap <= at <= end + gap]
    if not inside or inside[0][0] > start or inside[-1][0] < end:
        return False
    if any(g for at, g in inside if start < at <= end + gap):
        return False  # the reader itself said items may have been missed
    return all(b[0] - a[0] <= gap for a, b in zip(inside, inside[1:]))


def momentum_events(agg):
    """(source, at, key) of the independent non-promotional mentions short-term momentum counts (product reports left out)."""
    return [(src, at, key) for src, at, key, promo in agg['events'] if not promo and src != 'foodsafety_reports']


def window_change(events, coverage, found_by, hours, s, memo=None):
    """One momentum window pair: the last `hours` vs the `hours` before, each ending at a source's latest successful read.
    A source counts only when both of its windows were read without a gap (Instagram: every food whose search found the
    post); an unread window is unknown, never zero, and fewer than momentum.min_events events in the pair is unknown too.
    Returns the window dict short_momentum (momentum-v1) and simple_trend (simple-v1) both store. memo: an optional dict
    kept for one run over one coverage, so the window reads of a source are checked once rather than once per term."""
    m = s['momentum']
    min_events = int(m.get('min_events', 3))
    alpha = s['alpha']['documents']

    def runs_of(src):
        if src == 'instagram_cotag':
            if not found_by:
                return None
            lists = [coverage.get('instagram_by_food', {}).get(f) for f in found_by]
            if any(not x for x in lists):
                return None
            latest = min(x[-1][0] for x in lists)   # every food that found the post must have been read
            return lists, latest
        r = coverage.get(src)
        return ([r], r[-1][0]) if r else None

    def windows_of(src):
        got = runs_of(src)
        if got is None:
            return None
        lists, end = got
        gap_h = m['instagram_max_gap_hours'] if src == 'instagram_cotag' else m['max_gap_hours']
        mid, start = end - timedelta(hours=hours), end - timedelta(hours=2 * hours)
        if not all(window_covered(runs, start, end, gap_h) for runs in lists):
            return None
        return start, mid, end

    recent = previous = 0
    used, unread = [], []
    for src in sorted({e[0] for e in events} | {k for k in DOC_SOURCES if k in coverage}):
        if memo is None:
            got = windows_of(src)
        else:
            key = (src, hours, tuple(found_by) if src == 'instagram_cotag' else None)
            if key not in memo:
                memo[key] = windows_of(src)
            got = memo[key]
        if got is None:
            unread.append(src)
            continue
        start, mid, end = got
        keys_r = {k for x, at, k in events if x == src and mid <= at < end}
        keys_p = {k for x, at, k in events if x == src and start <= at < mid}
        recent += len(keys_r)
        previous += len(keys_p)
        used.append(src)
    evidence_sources = {e[0] for e in events}
    if not used or not (evidence_sources & set(used)):
        return {'value': None, 'reason': 'WINDOW_NOT_OBSERVED', 'unread_sources': unread}
    if recent + previous < min_events:
        return {'value': None, 'reason': 'TOO_FEW_EVENTS', 'recent': recent, 'previous': previous, 'sources': used, 'unread_sources': unread}
    g = growth_value(recent, previous, alpha)
    return {'value': tanh_score(g, m['scale']), 'recent': recent, 'previous': previous, 'sources': used, 'unread_sources': unread}


def short_momentum(agg, coverage, observed, now, s):
    """(score or None, parts): request §4 B. Windows 24h/24h and 72h/72h end at each source's latest successful read (so
    both are complete); 3d/3d uses complete KST days. Sources are summed only where both of their windows were read
    without a gap; an unread window is unknown (never zero). A window pair with fewer than momentum.min_events events in
    total is unknown too (TOO_FEW_EVENTS): one post against none is not a 88-point momentum. Headline = 72h, else 3d, else 24h."""
    m = s['momentum']
    min_events = int(m.get('min_events', 3))
    alpha = s['alpha']['documents']
    parts = {'version': 'momentum-v1', 'windows': {}}
    events = momentum_events(agg)
    found_by = sorted(agg.get('found_by') or ())
    for label, hours in (('24h', 24), ('72h', 72)):
        parts['windows'][label] = window_change(events, coverage, found_by, hours, s)
    # 3 complete KST days vs the 3 before (the long-term machinery's observed days, COMPLETE only)
    end_day = kst_day(now) - timedelta(days=1)
    n = s['windows']['short_days']
    recent_days = [end_day - timedelta(days=i) for i in range(n)]
    prev_days = [end_day - timedelta(days=n + i) for i in range(n)]
    recent = previous = 0
    used = []
    for src in DOC_SOURCES:
        days = observed.get(src) or {}
        if all(days.get(d) == 'COMPLETE' for d in recent_days + prev_days):
            recent += len({k for x, at, k in events if x == src and kst_day(at) in recent_days})
            previous += len({k for x, at, k in events if x == src and kst_day(at) in prev_days})
            used.append(src)
    if used and {e[0] for e in events} & set(used) and recent + previous < min_events:
        parts['windows']['3d'] = {'value': None, 'reason': 'TOO_FEW_EVENTS', 'recent': recent, 'previous': previous, 'sources': used}
    elif used and {e[0] for e in events} & set(used):
        parts['windows']['3d'] = {'value': tanh_score(growth_value(recent, previous, alpha), m['scale']), 'recent': recent,
                                  'previous': previous, 'sources': used}
    else:
        parts['windows']['3d'] = {'value': None, 'reason': 'DAYS_NOT_COMPLETE'}
    for label in ('72h', '3d', '24h'):
        if parts['windows'][label]['value'] is not None:
            parts['basis'] = label
            return parts['windows'][label]['value'], parts
    few = any(w.get('reason') == 'TOO_FEW_EVENTS' for w in parts['windows'].values())
    parts['missing'] = {'short_term_momentum': 'TOO_FEW_EVENTS' if few else 'WINDOW_NOT_OBSERVED'}
    return None, parts


# ---------------------------------------------------------------- food series

class Series:
    """Daily values of one source for one food: {day: (value, bound)} with bound EXACT or LOWER; absent = not observed."""

    def __init__(self, source, unit):
        self.source, self.unit, self.days, self.last_at, self.note = source, unit, {}, None, None

    def put(self, day, value, bound='EXACT'):
        self.days[day] = (value, bound)


def series_from_timeline(points, source):
    s = Series(source, 'items_per_day')
    for p in points:
        if p.get('value_state') == 'OBSERVED' and p.get('value') is not None and p.get('complete', True):
            s.put(date.fromisoformat(p['start_date']), float(p['value']), 'LOWER' if p.get('coverage') == 'LIMITED' else 'EXACT')
    return s


def window_growth(series, end, s, alpha):
    recent, baseline = window_days(end, s['windows']['recent_days'], s['windows']['baseline_days'])
    r = [series.days[d] for d in recent if d in series.days]
    b = [series.days[d] for d in baseline if d in series.days]
    info = {'source': series.source, 'recent_observed_days': len(r), 'baseline_observed_days': len(b)}
    if len(r) < s['coverage']['recent_min_days'] or len(b) < s['coverage']['baseline_min_days']:
        info['reason'] = 'NOT_ENOUGH_OBSERVED_DAYS'
        return None, info
    rv, bv = sum(v for v, _ in r) / len(r), sum(v for v, _ in b) / len(b)
    r_lower, b_lower = any(x == 'LOWER' for _, x in r), any(x == 'LOWER' for _, x in b)
    g = growth_value(rv, bv, alpha)
    info.update(recent_mean=round(rv, 3), baseline_mean=round(bv, 3), g=round(g, 4), alpha=alpha)
    if b_lower and not r_lower:
        info.update(bound='UPPER', reason='BASELINE_LIMITED')  # the true growth is at most g
        return None, info
    if b_lower and r_lower:
        info.update(bound='UNKNOWN', reason='BOTH_WINDOWS_LIMITED')
        return None, info
    info['bound'] = 'LOWER' if r_lower else 'EXACT'  # a limited recent window makes g a lower bound
    return g, info


def log_slope(values, alpha):
    n = len(values)
    if n < 3:
        return None
    ys = [math.log(v + alpha) for v in values]
    mx, my = (n - 1) / 2, sum(ys) / n
    den = sum((i - mx) ** 2 for i in range(n))
    return sum((i - mx) * (y - my) for i, y in enumerate(ys)) / den


def acceleration(series, end, alpha):
    last = [end - timedelta(days=i) for i in range(6, -1, -1)]
    prev = [end - timedelta(days=i) for i in range(13, 6, -1)]
    if not all(d in series.days and series.days[d][1] == 'EXACT' for d in last + prev):
        return None, {'reason': 'NEEDS_14_EXACT_DAYS'}
    a, b = log_slope([series.days[d][0] for d in last], alpha), log_slope([series.days[d][0] for d in prev], alpha)
    return (a - b) * 7, {'slope_last_week': round(a, 4), 'slope_previous_week': round(b, 4)}


def persistence(series, end, s, active=lambda v: v > 0):
    days = [end - timedelta(days=i) for i in range(30)]
    seen = [series.days[d][0] for d in days if d in series.days]
    if len(seen) < s['coverage']['baseline_min_days']:
        return None, {'observed_days': len(seen), 'reason': 'NOT_ENOUGH_OBSERVED_DAYS'}
    share = sum(1 for v in seen if active(v)) / len(seen)
    return 100 * share, {'observed_days': len(seen), 'active_share': round(share, 3)}


# ---------------------------------------------------------------- search-interest batches (automated + manual CSV)

def search_series(batches, names):
    """The newest daily batch (>= 30 points) for any of the food's names -> Series (0-100 within that batch only; two
    batches are never joined or averaged: each is its own scale). Newest by fetched_at, then the method precedence a gt
    batch carries (OFFICIAL_API > MANUAL_CSV); a low-volume term (gt term quality) is marked weak, and the scorer then
    prefers another growth basis (an older batch is never preferred over a newer one)."""
    wanted = {''.join(n.split()).casefold() for n in names}
    best = None
    for b in batches:
        if b['resolution'] != 'day':
            continue
        for keyword, points in b['series'].items():
            if ''.join(keyword.split()).casefold() in wanted and len(points) >= 30:
                key = (b['fetched_at'], b.get('method_rank', 0))
                if best is None or key > best[3]:
                    best = (b, keyword, points, key)
    if best is None:
        return None
    b, keyword, points, _ = best
    s = Series('search_interest', 'relative_0_100_within_request')
    s.note = {'batch_id': b['batch_id'], 'provider': b['provider'], 'keyword': keyword, 'normalization': b['normalization'],
              'timeframe': b['timeframe'], 'fetched_at': b['fetched_at'].isoformat() if hasattr(b['fetched_at'], 'isoformat') else b['fetched_at']}
    if b.get('weak'):
        s.note['weak'] = 'LOW_VOLUME'
    if b.get('solo') is False:
        s.note['group_request'] = True
    for p in points:
        if p['value'] is not None and not p.get('partial'):
            s.put(p['day'], float(p['value']), 'EXACT')
    return s


GT_METHOD_RANK = {'OFFICIAL_API': 2, 'MANUAL_CSV': 1}


def gt_batches(db, food_id, environ=None, subject_kind='FOOD'):
    """mz-cf's gt_* TIME_SERIES batches of one food (or, with subject_kind='TERM', one candidate term: trend_tracks) in
    search_series' batch shape, or None when the gt schema is not
    there (the caller then reads the shared CSV folder instead; once gt_* is migrated every folder CSV is also in gt_*,
    so a food uses one of the two, never both). GtStore.scorer_batches keeps STORED batches of policy-ACTIVE methods and
    only that food's term. Values follow gt_model.analysis_value ("<1" = 0.5, no data = no value, never 0); partial
    points are dropped. Estimates (gt_stitched_points) are never read."""
    try:
        from .gt_model import analysis_value
        from .gt_store import GtStore
        store = GtStore(db, environ=environ)
        if not store.ready():
            return None
        rows = store.scorer_batches(subject_kind, food_id)
    except Exception:
        return None
    out = []
    for b in rows:
        pts = []
        for p in b['points']:
            value = analysis_value(p)
            if p['partial'] or value is None:
                continue
            pts.append({'day': date.fromisoformat(str(p['date'])[:10]), 'value': value, 'partial': False})
        collected = b.get('collected_at')
        if not isinstance(collected, datetime):
            collected = datetime.combine(date.fromisoformat(str(b['collected_on'])[:10]), datetime.min.time(), timezone.utc)
        elif collected.tzinfo is None:
            collected = collected.replace(tzinfo=timezone.utc)
        out.append({'batch_id': b['batch_id'], 'provider': 'gt_' + str(b['method']).lower(), 'resolution': str(b['resolution'] or '').lower(),
                    'normalization': b['normalization'], 'timeframe': b['period_code'], 'fetched_at': collected, 'geo': b['geo'],
                    'series': {b['keyword']: pts}, 'method_rank': GT_METHOD_RANK.get(b['method'], 0), 'solo': b['solo'],
                    'weak': bool((b.get('term_quality') or {}).get('low_volume'))})
    return out


def manual_batches(directory, food_id):
    """mz-cf's manual CSV imports (record_version 1, kind TIME_SERIES) for one food, each its own batch."""
    out = []
    folder = Path(directory) if directory else None
    if folder is None or not folder.is_dir():
        return out
    for path in folder.glob('GTX_*.json'):
        try:
            rec = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if rec.get('record_version') != 1 or rec.get('kind') != 'TIME_SERIES' or food_id not in (rec.get('food_ids') or []):
            continue
        data = rec.get('data') or {}
        series = {}
        for s in data.get('series') or []:
            pts = []
            for p in s.get('points') or []:
                at = str(p.get('at') or '')
                if len(at) != 10:
                    continue
                pts.append({'day': date.fromisoformat(at), 'value': p['value'] if isinstance(p.get('value'), int) else None})
            series[s.get('term') or ''] = pts
        fetched = rec.get('imported_at') or ''
        out.append({'batch_id': rec.get('import_id'), 'provider': 'manual_csv', 'resolution': data.get('resolution'),
                    'normalization': rec.get('normalization'), 'timeframe': (rec.get('query') or {}).get('period_label'),
                    'fetched_at': datetime.fromisoformat(fetched.replace('Z', '+00:00')) if fetched else datetime.min.replace(tzinfo=timezone.utc),
                    'series': series, 'geo': (rec.get('query') or {}).get('geo')})
    return out


def stored_batches(store, names):
    """Automated batches in tr_query_batches whose keywords include one of the names."""
    wanted = {''.join(n.split()).casefold() for n in names}
    out = []
    with store.tx() as t:
        rows = t.rows("SELECT * FROM tr_query_batches WHERE status='STORED' ORDER BY fetched_at DESC", table='tr_query_batches')
        for b in rows:
            kws = [k for k in b['keywords_json'] if ''.join(k.split()).casefold() in wanted]
            if not kws:
                continue
            pts = t.rows('SELECT keyword, point_start, value, value_state, is_partial FROM tr_series_points WHERE batch_id=:b_b ORDER BY point_start',
                         {'b_b': b['batch_id']}, 'tr_series_points')
            series = defaultdict(list)
            for p in pts:
                series[p['keyword']].append({'day': kst_day(p['point_start']) if b['resolution'] == 'day' else p['point_start'].date(),
                                             'value': p['value'], 'partial': bool(p['is_partial'])})
            out.append({'batch_id': b['batch_id'], 'provider': b['provider'], 'resolution': b['resolution'], 'normalization': b['normalization'],
                        'timeframe': b['timeframe'], 'fetched_at': b['fetched_at'], 'series': dict(series), 'geo': b['geo']})
    return out


# ---------------------------------------------------------------- market expansion (식품안전나라 JSON)

def market_expansion(record, now):
    """From the food's 식품안전나라 record (public_supply): new-report growth by month and, from the v2 'market' summary,
    distinct makers and food types. None without a record, and None (no re-weighting) while the record has no market summary.

    growth: products reported per month in the last 3 complete KST months vs the 9 complete months before (the record lists
    every month with a report; a month it does not list had none). makers/types: all related products the record covers.
    Reports are a productisation signal, not sales or consumer interest; never added to the trend score."""
    if not record:
        return None, {'reason': 'NO_PUBLIC_SUPPLY_RECORD'}
    today = now.astimezone(KST).date()
    y, m = today.year, today.month
    months = []
    for _ in range(12):  # the 12 complete months before the current one, newest first
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        months.append('%04d-%02d' % (y, m))
    per_month = {str(r.get('month')): int(r.get('products') or 0) for r in record.get('monthly_permits') or []}
    recent, before = sum(per_month.get(k, 0) for k in months[:3]), sum(per_month.get(k, 0) for k in months[3:])
    g = growth_value(recent / 3.0, before / 9.0, 1.0)
    info = {'recent_3m': recent, 'previous_9m': before, 'months': [months[-1], months[0]],
            'products': (record.get('counts') or {}).get('products'), 'basis': '식품안전나라 품목제조보고(신고 ≠ 판매·유행)'}
    parts = {'growth': tanh_score(g, 0.7)}
    market = record.get('market')
    if not market:
        return None, dict(parts, **info, reason='NO_MARKET_SUMMARY')
    makers = int(((market.get('makers') or {}).get('distinct')) or 0)
    types = len([t for t in market.get('food_types') or [] if t.get('name') and not str(t['name']).startswith('(')])
    parts.update(makers=clamp(100 * (1 - math.exp(-makers / 10))), types=clamp(100 * (1 - math.exp(-types / 3))))
    score = round(0.5 * parts['growth'] + 0.3 * parts['makers'] + 0.2 * parts['types'], 1)
    return score, dict(parts, **info, makers_distinct=makers, food_types=types, truncated=market.get('truncated'))


# ---------------------------------------------------------------- lifecycle

def lifecycle(c, history, s, first_seen_days):
    """Observed-state label, not a forecast. c: component scores (None = not computed)."""
    L = s['lifecycle']
    P, G, A, Pe = c.get('popularity'), c.get('growth'), c.get('acceleration'), c.get('persistence')
    if G is None and P is None:
        return 'NEW' if first_seen_days is not None and first_seen_days <= L['new_days'] else 'INSUFFICIENT_DATA'
    was_low = any(h in ('DORMANT', 'DECLINING') for h in history)
    if G is not None and G >= L['rising_growth'] and (was_low or c.get('prior_peak')):
        return 'RESURGENT'
    if P is not None and Pe is not None and Pe < L['dormant_persistence'] and (G is None or G < L['flat_high']):
        return 'DORMANT'
    if G is None:
        return 'INSUFFICIENT_DATA'
    if P is not None and P >= L['high_popularity'] and G >= 55 and A is not None and A < L['peaking_acceleration']:
        return 'PEAKING'
    if P is not None and P >= L['hot_popularity'] and G >= L['hot_growth']:
        return 'HOT'
    if G >= L['rising_growth']:
        return 'EMERGING' if P is not None and P < L['flat_low'] else 'RISING'
    if G < L['declining_growth']:
        return 'DECLINING'
    if G < L['cooling_growth']:
        return 'COOLING'
    if P is not None and P >= L['high_popularity'] and (Pe is None or Pe >= L['sustained_persistence']):
        return 'SUSTAINED'
    if first_seen_days is not None and first_seen_days <= L['new_days']:
        return 'NEW'
    return 'SUSTAINED' if Pe is not None and Pe >= L['sustained_persistence'] else 'COOLING' if G < 45 else 'SUSTAINED'


def term_lifecycle(parts, age_days, s=None):
    """A candidate name's lifecycle from its own mentions (2026-12-10, final service spec F05): the approved foods' rule
    (lifecycle()) on the name's own popularity and momentum (semantic record 'own'; the simple mention popularity and
    momentum where there is none; momentum, like growth, is 50 for no change). No momentum yet: NEW within
    lifecycle.new_days of the system's first sighting (an early signal), else INSUFFICIENT_DATA -- never a guessed state.
    A name first seen more than 30 days ago whose own mentions of the last 30 days all fall in the last 7 (quiet in between)
    was low, so a rise makes it RESURGENT. Until 2026-12-10 every name 14 days old or younger was NEW."""
    if s is None:
        from .trend_settings import DEFAULTS as s
    own = (parts.get('semantic') or {}).get('own') or (parts.get('simple') or {})
    P, G = own.get('popularity'), own.get('momentum')
    rise = own.get('rise')
    if isinstance(rise, dict):
        # 2026-12-11 (final spec F04 re-check): the constant-scope view and its rise. An increase without enough mentions
        # (EARLY_SIGNAL) or no comparison (UNKNOWN) is no momentum: the name is early or short of data, never "rising"
        base = own.get('base') or {}
        P = base.get('popularity', P)
        G = rise.get('momentum') if rise.get('status') in ('RISING', 'STEADY', 'FALLING') else None
        own = dict(own, mentions_7d=base.get('mentions_7d', own.get('mentions_7d')), mentions_30d=base.get('mentions_30d', own.get('mentions_30d')))
    if G is None:
        return 'NEW' if age_days <= s['lifecycle']['new_days'] else 'INSUFFICIENT_DATA'
    n7, n30 = own.get('mentions_7d') or 0, own.get('mentions_30d')
    quiet = age_days > 30 and n7 > 0 and n30 is not None and n30 <= n7
    return lifecycle({'popularity': P, 'growth': G}, ['DORMANT'] if quiet else [], s, age_days)


def food_confidence_level(c, info):
    days = info.get('basis_observed_days', 0)
    if c.get('trend_score') is not None and days >= 27 and info.get('sources', 0) >= 2 and info.get('growth_bound') == 'EXACT':
        return 'HIGH'
    if c.get('growth') is not None and days >= 21:
        return 'MEDIUM'
    if any(c.get(k) is not None for k in ('popularity', 'growth', 'recency', 'persistence')):
        return 'LOW'
    return 'INSUFFICIENT'


# ---------------------------------------------------------------- food scoring

class FoodScorer:
    """Scores every approved (ACTIVE) food on the data the policy allows: Instagram and Google Trends RSS observations (B8
    read models), press mentions of its names (tr_evidence), search-interest batches, 식품안전나라 records."""

    def __init__(self, store, analytics, settings, manual_dir=None, supply=None, observed=None, environ=None):
        self.store, self.analytics, self.s = store, analytics, settings
        self.manual_dir, self.supply, self.environ = manual_dir, supply, environ
        self.observed = observed or {}

    def _press_series(self, food_id, end):
        from .press_rss import observed_days
        start = end - timedelta(days=40)
        observed = {}
        for src in PRESS_PANEL:
            for d, cov in observed_days(self.store, src, start, end).items():
                observed.setdefault(d, set()).add(src)
        with self.store.tx() as t:
            rows = t.rows("SELECT e.observed_at, e.cluster_id, e.outlet, d.promo FROM tr_evidence e JOIN tr_terms m ON m.term_id=e.term_id "
                          "LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE (m.food_id=:b_f OR m.alias_of_food_id=:b_f) "
                          "AND e.evidence_kind='TITLE_MENTION' AND e.source_code IN (%s) AND e.status='ACTIVE' AND e.observed_at>=:b_s" % ",".join("'%s'" % x for x in PRESS_PANEL),
                          {'b_f': food_id, 'b_s': datetime.combine(start, datetime.min.time(), KST)}, 'tr_evidence')
        per_day, outlets, last = defaultdict(set), defaultdict(set), None
        for r in rows:
            if r['promo']:
                continue
            d = kst_day(r['observed_at'])
            per_day[d].add(r['cluster_id'])
            outlets[d].add(r['outlet'])
            last = max(last or r['observed_at'], r['observed_at'])
        s = Series('press', 'documents_per_day')
        for d in observed:
            if d <= end and len(observed[d]) == len(PRESS_PANEL):  # every panel paper read that day (the unit stays the same)
                s.put(d, float(len(per_day.get(d, ()))), 'EXACT')
        s.last_at = last
        s.outlets = outlets
        return s

    def score_all(self, now):
        s = self.s
        end = kst_day(now) - timedelta(days=1)
        foods = self.analytics.foods()
        rows = []
        population = {}
        for f in foods:
            fid = f['food_id']
            names = [f['canonical_name']] + list(f.get('aliases') or [])
            tl = self.analytics.timeline(fid, 45, end)
            series = {}
            for entry in tl['series']:
                if entry.get('points'):
                    series[entry['source_code']] = series_from_timeline(entry['points'], entry['source_code'])
            series['press'] = self._press_series(fid, end)
            gt = gt_batches(self.store.db, fid, self.environ)   # gt_* when migrated, else the shared CSV folder (never both)
            batches = stored_batches(self.store, names) + (gt if gt is not None else manual_batches(self.manual_dir, fid))
            search = search_series(batches, names)
            if search is not None:
                series['search_interest'] = search
            # the food's last B8 observation (Instagram, Google Trends RSS) and its last press mention
            last = datetime.fromisoformat(f['last_observed_at'].replace('Z', '+00:00')) if f.get('last_observed_at') else None
            if series['press'].last_at:
                last = max(last or series['press'].last_at, series['press'].last_at)
            population[fid] = {'food': f, 'series': series, 'last': last, 'batches': batches}
        # Popularity basis: one shared search request covering every food, else Instagram 7-day level (same unit for all).
        pop = {}
        for fid, p in population.items():
            ig = p['series'].get('instagram_graph')
            recent = [ig.days[end - timedelta(days=i)] for i in range(7) if ig and (end - timedelta(days=i)) in ig.days]
            if len(recent) >= s['coverage']['recent_min_days']:
                pop[fid] = (sum(v for v, _ in recent) / len(recent), any(b == 'LOWER' for _, b in recent))
        top = max((v for v, _ in pop.values()), default=None)
        for fid, p in population.items():
            f, series = p['food'], p['series']
            c, info = {}, {'sources': 0}
            if fid in pop and top:
                c['popularity'] = clamp(100 * math.log1p(pop[fid][0]) / math.log1p(top)) if top > 0 else 0.0
                info['popularity'] = {'basis': 'instagram_7d', 'mean_per_day': round(pop[fid][0], 2), 'lower_bound': pop[fid][1],
                                      'population': len(pop), 'formula': '100*ln(1+x)/ln(1+max)'}
            else:
                c['popularity'] = None
                info['popularity'] = {'basis': 'instagram_7d', 'reason': 'NOT_ENOUGH_OBSERVED_DAYS'}
            # Growth: the search series when present (a within-request ratio), else Instagram, else press.
            growth, ginfo, basis = None, {}, None
            order = (('search_interest', s['alpha']['search']), ('instagram_graph', s['alpha']['instagram']), ('press', s['alpha']['documents']))
            if 'search_interest' in series and series['search_interest'].note.get('weak'):
                order = order[1:] + order[:1]   # a low-volume search term is weak evidence: the other bases first
            for src, alpha in order:
                if src in series:
                    g, gi = window_growth(series[src], end, s, alpha)
                    ginfo[src] = gi
                    if g is not None and growth is None:
                        growth, basis = g, src
            c['growth'] = tanh_score(growth, s['growth_scale']) if growth is not None else None
            info['growth'] = {'basis': basis, 'detail': ginfo, 'bound': ginfo.get(basis, {}).get('bound') if basis else None}
            info['growth_bound'] = info['growth']['bound']
            c['momentum'] = c['growth']
            if basis:
                acc, ainfo = acceleration(series[basis], end, s['alpha']['search' if basis == 'search_interest' else 'instagram'])
                c['acceleration'] = tanh_score(acc, s['acceleration_scale']) if acc is not None else None
                info['acceleration'] = ainfo
                if basis == 'search_interest':
                    peak = max((v for v, _ in series[basis].days.values()), default=0)
                    per, pinfo = persistence(series[basis], end, s, active=lambda v, pk=peak: pk > 0 and v >= 0.2 * pk)
                else:
                    per, pinfo = persistence(series[basis], end, s)
                c['persistence'] = clamp(per)
                info['persistence'] = pinfo
                info['basis_observed_days'] = sum(1 for i in range(30) if (end - timedelta(days=i)) in series[basis].days)
            else:
                c['acceleration'] = c['persistence'] = None
            # Diffusion: independent sources with a mention in the last 7 days; outlets of the press beside.
            seven = [end - timedelta(days=i) for i in range(7)]
            active_sources = [src for src in ('instagram_graph', 'google_trends_rss', 'press')
                              if src in series and any(series[src].days.get(d, (0, ''))[0] > 0 for d in seven)]
            press_outlets = set().union(*[getattr(series['press'], 'outlets', {}).get(d, set()) for d in seven])
            e = len(active_sources) + 0.5 * max(0, min(len(press_outlets), 5) - 1)
            c['diffusion'] = clamp(100 * (1 - math.exp(-e / 2.5))) if active_sources else (0.0 if series else None)
            info['diffusion'] = {'sources': active_sources, 'press_outlets': len(press_outlets), 'author_diversity': 'NOT_AVAILABLE'}
            info['sources'] = len(active_sources)
            if p['last'] is not None:
                hours = max(0.0, (now - p['last']).total_seconds() / 3600)
                c['recency'] = clamp(100 * math.exp(-hours / s['recency_half_hours']))
                info['recency'] = {'last_mention_at': p['last'].isoformat(), 'hours': round(hours, 1)}
            else:
                c['recency'] = None
                info['recency'] = {'reason': 'NO_MENTION_SEEN'}
            weights = s['trend_weights']
            parts = ('popularity', 'growth', 'acceleration', 'diffusion', 'recency', 'persistence')
            if all(c.get(k) is not None for k in parts):
                c['trend_score'] = round(sum(weights[k] * c[k] for k in parts), 1)
            else:
                c['trend_score'] = None
                info['trend_score'] = {'missing': [k for k in parts if c.get(k) is None], 'rule': '핵심 항목 누락 시 산출하지 않음(0 채움·가중치 재분배 없음)'}
            record = self.supply(fid) if self.supply else None
            c['market_expansion'], info['market'] = market_expansion(record, now)
            history = self._history(fid)
            created = f.get('created_at')
            first_days = None
            if created:
                try:
                    first_days = (now - datetime.fromisoformat(str(created).replace('Z', '+00:00'))).days
                except ValueError:
                    first_days = None
            c['prior_peak'] = False
            state = lifecycle(c, history, s, first_days)
            c['missing'] = food_missing(c, info)
            confidence = food_confidence_level(c, info)
            rows.append({'subject_kind': 'FOOD', 'subject_id': fid, 'subject_name': f['canonical_name'], 'components': c, 'info': info,
                         'lifecycle': state, 'confidence': confidence, 'entity_kind': f.get('entity_kind'),
                         'series_notes': {k: getattr(v, 'note', None) for k, v in series.items() if getattr(v, 'note', None)}})
        return rows

    def _history(self, food_id):
        with self.store.tx() as t:
            return [r['lifecycle_state'] for r in t.rows("SELECT lifecycle_state FROM tr_scores WHERE subject_kind='FOOD' AND subject_id=:b_f "
                                                          "ORDER BY calculated_at DESC" + t.limit(60), {'b_f': food_id})]


FOOD_MISSING = {'popularity': 'NO_SHARED_BASIS', 'growth': 'NOT_ENOUGH_OBSERVED_DAYS', 'acceleration': 'NOT_ENOUGH_OBSERVED_DAYS',
                'persistence': 'NOT_ENOUGH_OBSERVED_DAYS', 'diffusion': 'NO_SOURCE_OBSERVED', 'recency': 'NO_MENTION_SEEN',
                'trend_score': 'MISSING_COMPONENTS', 'market_expansion': 'NO_PRODUCT_RECORD'}


def food_missing(c, info):
    """{component: reason} for every food component left uncomputed (published with the scores, request decision 7)."""
    out = {}
    for k, reason in FOOD_MISSING.items():
        if c.get(k) is None:
            if k == 'trend_score':
                reason = 'MISSING_COMPONENTS:' + ','.join((info.get('trend_score') or {}).get('missing') or [])
            elif k == 'market_expansion':
                reason = (info.get('market') or {}).get('reason') or reason
            out[k] = reason
    return out


# Candidate terms whose score history is kept (2026-12-08 round, request §11). Every 6 h one row per foodish term
# (~12,700 in production, mostly NLP_FILTERED names never sent to the LLM) wrote ~51,000 rows / ~130 MB a day into
# tr_scores although nothing reads TERM rows (the lists use the in-memory rows, the public pages FOOD rows only). A term
# under review keeps its history; the rest are still scored and ranked every cycle, only not written.
TERM_SCORE_HISTORY_STATES = ('LLM_PENDING', 'LLM_VALIDATED', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL', 'REACTIVATED',
                             'AUTO_APPROVED', 'MANUALLY_APPROVED')


def save_scores(store, rows, term_rows, now, settings):
    """One tr_scores row per food, and per candidate term under review (TERM_SCORE_HISTORY_STATES); a lifecycle
    transition when the state changes. Returns the rows written."""
    saved = 0
    kept_terms = [r for r in term_rows if (r.get('info') or {}).get('state') in TERM_SCORE_HISTORY_STATES]
    with store.tx() as t:
        for r in rows + kept_terms:
            c = r['components']
            t.insert('tr_scores', dict(score_id=new_id('TRSC'), calculated_at=now, subject_kind=r['subject_kind'], subject_id=r['subject_id'],
                                       subject_name=r['subject_name'][:1000], algorithm_version=ALGORITHM_VERSION,
                                       popularity=c.get('popularity'), growth=c.get('growth'), acceleration=c.get('acceleration'),
                                       diffusion=c.get('diffusion'), recency=c.get('recency'), persistence=c.get('persistence'),
                                       trend_score=c.get('trend_score'), momentum=c.get('momentum'), discovery_score=c.get('discovery_score'),
                                       food_confidence=c.get('food_confidence'), market_expansion=c.get('market_expansion'),
                                       evidence_confidence=r['confidence'], lifecycle_state=r['lifecycle'],
                                       components_json={'info': r.get('info', {}), 'series': r.get('series_notes', {}), 'missing': c.get('missing') or {},
                                                        'settings': {k: settings[k] for k in ('trend_weights', 'discovery_weights', 'alpha',
                                                                                              'windows', 'coverage', 'growth_scale')}}))
            saved += 1
            cur = t.one('SELECT * FROM tr_lifecycle WHERE subject_kind=:b_k AND subject_id=:b_i', {'b_k': r['subject_kind'], 'b_i': r['subject_id']},
                        'tr_lifecycle')
            if cur is None:
                t.insert('tr_lifecycle', dict(subject_kind=r['subject_kind'], subject_id=r['subject_id'], subject_name=r['subject_name'][:1000],
                                              state=r['lifecycle'], since=now, previous_state=None, peak_at=None, updated_at=now))
                store.event(t, r['subject_kind'], r['subject_id'], 'LIFECYCLE', 'scoring', '첫 판정', to_state=r['lifecycle'])
            elif cur['state'] != r['lifecycle']:
                t.update('tr_lifecycle', {'subject_kind': r['subject_kind'], 'subject_id': r['subject_id']},
                         {'state': r['lifecycle'], 'since': now, 'previous_state': cur['state'], 'updated_at': now, 'subject_name': r['subject_name'][:1000]})
                store.event(t, r['subject_kind'], r['subject_id'], 'LIFECYCLE', 'scoring', '상태 변화', from_state=cur['state'], to_state=r['lifecycle'])
            else:
                t.update('tr_lifecycle', {'subject_kind': r['subject_kind'], 'subject_id': r['subject_id']}, {'updated_at': now})
    return saved


# The discovery parts a row outside the score history carries (2026-12-09, worker memory): what trend_ranking._entries reads
# (the simple tier, generic, lexicon, clusters, the filter's high_recall). The full parts were about 19 KB a row in memory
# and 12,588 rows qualified on 2026-12-08 (most extracted names have an early discovery score). A row the score history
# keeps (TERM_SCORE_HISTORY_STATES) keeps all of them, so what save_scores writes is unchanged. None keeps everything.
LIST_PARTS = ('simple', 'semantic', 'generic', 'lexicon', 'clusters', 'filter')


def term_row_used(term, parts):
    """Whether a candidate term's score row is read by anything: the score history (TERM_SCORE_HISTORY_STATES, save_scores)
    or a list (trend_ranking._entries: new_candidates needs the simple tier RANK, public or internal, or the long-term
    discovery score; early_candidates needs the early discovery score). Every other row was built and dropped every 6 hours,
    13,833 rows on 2026-12-08 (about 20 KB each in memory)."""
    simple = parts.get('simple') or {}
    return (term['state'] in TERM_SCORE_HISTORY_STATES or term['discovery_score'] is not None
            or parts.get('early_discovery_score') is not None
            or 'RANK' in (simple.get('tier'), (simple.get('internal') or {}).get('tier'))
            or (parts.get('semantic') or {}).get('decision') == 'KEEP'
            or ((parts.get('semantic') or {}).get('decision') == 'GENERIC' and (parts.get('semantic') or {}).get('interest')))


def term_rows(store, now, environ=None):
    """Candidate terms as score rows (discovery side only). Rule judgement and the service's own scores; the LLM verdict is
    kept in info for the admin and is not a component.

    While the LLM output is not public (TREND_LLM_OUTPUT_PUBLIC, see trend_ranking), a term the LLM alone rejected or merged
    stays in the rows exactly as the rule judgement left it (info['llm_hidden']=True), so the public lists are the same as
    without the LLM. Admin and rule decisions still remove a term.

    simple-v1 (2026-12-08): a food brand or food store the rule judge classed BRAND / RESTAURANT (and so rejected) is kept
    when simple-v1 finds it food-related, marked info['simple_only'] so only the simple list reads it. Components
    candidate_score, mention_popularity, mention_momentum and candidate_type come from parts['simple'] (rule path only).

    Only the rows something reads are built (2026-12-09, worker memory): a row a list can take or the score history keeps
    (term_row_used), and a row outside the score history carries only the parts the lists read (LIST_PARTS); the terms are
    read a batch at a time (TrendStore.term_batches)."""
    from .llm_client import llm_output_public
    public_llm = llm_output_public(environ)
    last = {}
    if not public_llm:
        with store.tx() as t:
            for e in t.rows("SELECT e.subject_id, e.actor_ref, e.to_state FROM tr_events e JOIN tr_terms m ON m.term_id=e.subject_id "
                            "WHERE e.subject_kind='TERM' AND e.action='STATE' AND m.state IN ('REJECTED','MERGED') ORDER BY e.occurred_at",
                            table='tr_events'):
                last[e['subject_id']] = e
    terms = (term for batch in store.term_batches(
        "state IN ('NLP_FILTERED','LLM_PENDING','PROVISIONAL_TRACKING','WATCHLIST','PENDING_APPROVAL','REACTIVATED','REJECTED','MERGED') "
        "AND (term_class IN ('FOOD','FOOD_PRODUCT','INGREDIENT','UNCERTAIN') OR (state='REJECTED' AND term_class IN ('BRAND','RESTAURANT')))")
        for term in batch)
    out = []
    for term in terms:
        hidden = simple_only = False
        parts = term['discovery_parts_json'] or {}
        if not term_row_used(term, parts):
            continue
        if term['term_class'] in ('BRAND', 'RESTAURANT'):
            simple_only = True
            if term['override_json'] or (parts.get('simple') or {}).get('relevant') is not True:
                continue
        elif term['state'] in ('REJECTED', 'MERGED'):
            e = last.get(term['term_id'])
            hidden = (not public_llm and not term['override_json'] and e is not None and e['actor_ref'] == 'llm'
                      and e['to_state'] == term['state'])
            if not hidden:
                continue
        # v2: three separate scores (request §4). discovery_score/growth = long-term (7 d vs 23 d), early_discovery_score needs
        # no baseline, momentum = short-term momentum (it was a copy of the long-term growth in v1).
        c = {'discovery_score': term['discovery_score'], 'food_confidence': term['food_confidence'], 'rule_confidence': term['food_confidence'],
             'recency': parts.get('recency'), 'growth': parts.get('growth'), 'momentum': parts.get('short_term_momentum'),
             'early_discovery_score': parts.get('early_discovery_score'), 'short_term_momentum': parts.get('short_term_momentum')}
        missing = {}
        if c['discovery_score'] is None:
            missing['discovery_score'] = 'NOT_ENOUGH_OBSERVED_DAYS' if parts.get('incomplete') else 'NOT_COMPUTED'
        if c['growth'] is None:
            missing['growth'] = 'NOT_ENOUGH_OBSERVED_DAYS'
        if c['early_discovery_score'] is None:
            missing['early_discovery_score'] = ((parts.get('early') or {}).get('missing') or {}).get('early_discovery_score', 'NOT_COMPUTED')
        if c['short_term_momentum'] is None:
            missing['short_term_momentum'] = ((parts.get('momentum') or {}).get('missing') or {}).get('short_term_momentum', 'NOT_COMPUTED')
        simple = parts.get('simple') or {}
        c.update(candidate_score=simple.get('score'), mention_popularity=simple.get('popularity'), mention_momentum=simple.get('momentum'),
                 candidate_type=simple.get('type'))
        sem = parts.get('semantic') or {}
        if sem.get('decision'):   # rule-only semantic refinement (2026-12-09): kept with the rank row, not a score component
            c['semantic'] = {k: sem.get(k) for k in ('version', 'decision', 'canonical_name', 'entity_type', 'parent_entity', 'related_brand',
                                                     'specificity', 'reason')}
            c['semantic']['own_mentions_7d'] = (sem.get('context_relevance') or {}).get('own_7d')
            c['semantic']['aliases'] = list(sem.get('aliases') or [])[:10]
            c['semantic']['interest'] = bool(sem.get('interest'))
            if sem.get('own'):   # v2: the name's own evidence (the semantic lists rank by these)
                c['semantic']['own'] = {k: sem['own'].get(k) for k in ('mentions_7d', 'popularity', 'momentum', 'score')}
                if isinstance(sem['own'].get('rise'), dict):   # 2026-12-11: the constant-scope rise (simple_trend.rise_view)
                    c['semantic']['own']['rise'] = dict(sem['own']['rise'])
                    c['semantic']['own']['base_popularity'] = (sem['own'].get('base') or {}).get('popularity')
        if simple.get('version') and simple.get('momentum') is None:
            why = sorted({w.get('reason') for w in (simple.get('windows') or {}).values() if w.get('reason')})
            missing['mention_momentum'] = missing['candidate_score'] = (
                'TOO_FEW_EVENTS' if 'TOO_FEW_EVENTS' in why else 'WINDOW_NOT_OBSERVED' if why else 'NO_RECENT_EVIDENCE')
        c['missing'] = missing
        age = (now - term['first_seen_at']).days
        life = term_lifecycle(parts, age)
        if term['state'] not in TERM_SCORE_HISTORY_STATES and LIST_PARTS is not None:
            parts = {k: parts[k] for k in LIST_PARTS if k in parts}   # only what the lists read; history rows keep everything
        out.append({'subject_kind': 'TERM', 'subject_id': term['term_id'], 'subject_name': term['surface_form'], 'components': c,
                    'info': {'discovery_parts': parts, 'state': term['state'], 'term_class': term['term_class'], 'llm_hidden': hidden,
                             'simple_only': simple_only,
                             'llm': {'entity_type': term['llm_entity_type'], 'food_confidence': term['llm_food_confidence']}},
                    'lifecycle': life, 'age_days': age, 'confidence': term['evidence_confidence'] or 'INSUFFICIENT'})
    return out
