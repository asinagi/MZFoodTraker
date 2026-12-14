"""trend-v2.0 (2026-12-14 integrated round, request F02-F06): the observation protocol, the detection and tracking scores,
the three independent axes (verification, collection lifecycle, public status) and the public TOP lists.

Observation protocol (F02). Only an approved food's own direct Instagram hashtag search counts (natural discovery -- co-tags,
press, the RSS feed -- feeds diffusion and recency, never the series). A food's series is the number of unique posts its
searches returned, by the post's publication KST day. A day is COMPLETE only when the time the searches really read covers
the whole day for every query of the food that read any of it: a search reads Instagram's 24 h of recent media, one stopped
by the page cap (LIMITED, or a PARTIAL run) only back to the oldest post it returned (discovery_engine.read_spans does the
same for the candidate probes). A day read only in part is LIMITED: its count is a lower bound and never enters a score. A
day no search read is NOT_OBSERVED (null), never 0; 0 is a COMPLETE day without posts. Because a day is counted by
publication time over what was read, running the search every hour or every six hours gives the same count: the collection
frequency cannot create growth. A change in the food's query set (an alias added or removed) makes the windows on both
sides incomparable, so growth and acceleration are not computed across it.

Scores (F03), all 0-100 on fixed scales (never relative to the other foods):
  P popularity    100*ln(1+x7)/ln(1+x_ref), x7 = the 7-day posts (complete days only, >= p_min_days of the 7; with fewer
                  than 7 the mean is scaled to 7 days and marked estimated), x_ref a versioned constant
  G growth        50+50*tanh(ln((c+1)/(p+1))/scale), c = the last 3 complete days, p = the 3 before (all 6 complete, same
                  query set); the raw rate (c-p)/p only when p > 0
  A acceleration  50+50*tanh((g2-g1)/scale), g1, g2 the log growth of three consecutive 3-day intervals (9 complete days)
  B diffusion     independent channels with a mention in the 7 days (own search, Google Trends RSS, press) and press outlets
  R recency       100*exp(-hours/half) since the last real evidence before the end of the day
  S sustain       share of the complete days of the last 14 with >= sustain_min_posts posts (>= sustain_min_days complete)
  D detection = .10P+.40G+.20A+.15B+.10R+.05S, T tracking = .40P+.15G+.05A+.10B+.10R+.20S; null when any part is null
  (no zero-filling, no re-weighting). detection_short (P, G, B, R re-weighted) is shown to the admin only, never ranked.

Axes (F04/F05): verification (CANDIDATE / VERIFIED / REJECTED: an approved food is VERIFIED; the candidates are tr_terms),
collection lifecycle (PROVISIONAL = a candidate probe; ACTIVE / COOLING / DORMANT for approved foods, evaluated once per
completed KST day with hysteresis; a day without a popularity value is UNKNOWN and breaks every streak) and public status
(RISING / SUSTAINED / NONE / UNKNOWN). Every evaluated day is a row of tr_food_days; the state, its streaks and episode are
tr_food_state, written in the same transaction (idempotent: a day already evaluated is skipped; restart-safe).

trend-v2.3 (2026-12-15, owner request "유행 탐지 알고리즘 단순화"): the rising list is the union of two independent detectors
and needs no composite score (D, acceleration and sustain are still computed and shown to the admin, never required):
  A emergence (rising_basis NEW_INTEREST)  the last new_min_days days read whole with >= new_min_posts_3d posts on
        >= new_min_active_days of them, AND the name was absent or rare before: the posts found by the service's OTHER
        Instagram searches that mention it (the background; never its own hashtag, so starting to search a name never makes it
        new) number <= emerge_max_prior_per_day per read day over the read days of the emerge_prior_days ending
        emerge_gap_days before the day (>= emerge_min_prior_observed_days read; an unread day is never 0), AND it spreads: >= emerge_min_spread background posts in the last 7 days, or a press or
        Google Trends RSS mention. No growth rate is made up (growth_rate stays the 3-day comparison or null).
  B surge (rising_basis GROWTH)  for a window of 24 h, 72 h or 7 days ending the day, all read whole: its posts against the
        usual level (the mean of the read days in the surge_baseline_days before the window, >= surge_min_baseline_days; a read
        day with 0 posts is 0, an unread day is left out) -- at least a minimum count, a minimum absolute increase and a
        minimum ratio (+1 smoothed, so a baseline of 0 or a few posts still compares while the absolute floors keep a handful
        of posts from looking like a surge).
  Either one makes the subject RISING (B named when both). Brands and stores use both detectors too; their own steady volume
  is handled by the baselines (A needs absence before, B a rise over their usual level), and they need food context: >=
  brand_min_food_context background posts (posts of other food searches naming them) in the last 7 days. The rising list is
  ordered by rising_score = mean(ratio score, recent-scale P); at most rising_max_brand_store brands and stores.
  Sustained: P (the absolute level) and persistence; P >= 60 (~62 posts in 7 days) for 3 days in a row enters, the list keeps
  it while P >= 50 (~31 posts) and >= 30 posts in 7 days, and it leaves the first day below; a negative growth rate never
  removes it. Past days are never deleted.
"""
import json
import math
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, time, timedelta, timezone

from .trend_store import digest, new_id

POLICY_VERSION = 'trend-v2.3'   # 2026-12-15: rising = A emergence (absent before, by the background) or B surge (over the usual
                                # level, 24 h / 72 h / 7 days); no D gate; brands use both; sustained keep P 50 (was 40)
# What a tracked subject is (metadata, never a reason to leave it out): the trend layer's own type, kept on the approval
# (tr_terms.override_json.entity_type, else the LLM's or the rule judge's type) or, for a food approved in the core, from
# its core kind. BRAND and STORE are the subjects with a steady volume of their own (trend-v2.3: food context, list cap).
ENTITY_TYPES = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'BRAND', 'STORE', 'FOOD_TYPE', 'RECIPE', 'METHOD')
BRAND_STORE = ('BRAND', 'STORE')
CORE_KIND_TYPE = {'DISH': 'FOOD', 'PRODUCT': 'FOOD_PRODUCT', 'INGREDIENT': 'INGREDIENT', 'FOOD_CONCEPT': 'FOOD_TYPE'}
TERM_TYPE = {'RESTAURANT': 'STORE', 'UNCERTAIN': None, 'GENERAL_KEYWORD': None, 'PERSON': None, 'NON_FOOD': None}
KST = timezone(timedelta(hours=9))
READ_HOURS = 24                      # Instagram recent media: a search reads the 24 h before it
DAY_STATES = ('COMPLETE', 'LIMITED', 'NOT_OBSERVED')
LIFECYCLE = ('PROVISIONAL', 'ACTIVE', 'COOLING', 'DORMANT')
PUBLIC_STATUS = ('RISING', 'SUSTAINED', 'NONE', 'UNKNOWN')
VERIFICATION = ('CANDIDATE', 'VERIFIED', 'REJECTED')
LIST_STATUS = ('OK', 'EMPTY', 'INSUFFICIENT_DATA')
COMPONENTS = ('popularity', 'growth', 'acceleration', 'diffusion', 'recency', 'sustain')
SHORT = ('popularity', 'growth', 'diffusion', 'recency')
NEW_INTEREST = ('popularity', 'diffusion', 'recency')   # the new-interest score: P on the last v2.new_min_days days
RISING_BASIS = ('GROWTH', 'NEW_INTEREST')
TOP_LIMIT = 10
ACTOR = 'trend-v2'


def kst_day(moment):
    return moment.astimezone(KST).date()


def day_bounds(day):
    start = datetime.combine(day, time.min, KST)
    return start, start + timedelta(days=1)


def aware(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace('Z', '+00:00'))
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def clamp(v):
    return None if v is None else round(max(0.0, min(100.0, v)), 1)


def _merge(spans):
    merged = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return merged


# ---------------------------------------------------------------- observation protocol (F02)

def run_spans(runs):
    """{query_id: merged [start, end] spans the food's successful searches really read}. A run: query_id, observed_at,
    coverage (COMPLETE / LIMITED / PARTIAL / ...), observed (the run returned a result), oldest (publication time of the
    oldest post it returned). Only a COMPLETE run is known to have read its full 24 h; any other read only back to its
    oldest post (nothing, when it returned none)."""
    by = defaultdict(list)
    for r in runs:
        at = aware(r.get('observed_at'))
        if not r.get('observed') or at is None:
            continue
        lo = at - timedelta(hours=READ_HOURS)
        if r.get('coverage') != 'COMPLETE':
            first = aware(r.get('oldest'))
            lo = max(lo, first) if first is not None else at
        by[r.get('query_id') or '-'].append([min(lo, at), at])
    return {q: _merge(v) for q, v in by.items()}


def protocol_days(runs, posts, days):
    """{day: {'state', 'posts', 'lower_bound', 'queries'}} for each KST day in `days`. posts: (item_key, published_at,
    query_id) of every post the food's own searches returned; a post counts once a day however many runs returned it."""
    spans = run_spans(runs)
    seen = {}
    for key, published, query in posts:
        at = aware(published)
        if at is None:
            continue
        rec = seen.setdefault(key, [at, set()])
        rec[1].add(query or '-')
    out = {}
    for day in days:
        start, end = day_bounds(day)
        full, part = set(), set()
        for q, sp in spans.items():
            if any(lo <= start and end <= hi for lo, hi in sp):
                full.add(q)
            elif any(lo < end and start < hi for lo, hi in sp):
                part.add(q)
        if not full and not part:
            out[day] = {'state': 'NOT_OBSERVED', 'posts': None, 'lower_bound': None, 'queries': []}
            continue
        read = full | part
        n = sum(1 for at, qs in seen.values() if start <= at < end and qs & read)
        if part:
            out[day] = {'state': 'LIMITED', 'posts': None, 'lower_bound': n, 'queries': sorted(read)}
        else:
            out[day] = {'state': 'COMPLETE', 'posts': n, 'lower_bound': None, 'queries': sorted(full)}
    return out


def max_read_posts(runs, posts, day):
    """The most posts one successful search of `day` returned from its own read span (the wake-up signal of a DORMANT food,
    searched weekly: one search cannot make a complete day). A lower bound when the search was page-capped."""
    best = None
    stamps = [aware(p[1]) for p in posts if aware(p[1]) is not None]
    for r in runs:
        at = aware(r.get('observed_at'))
        if not r.get('observed') or at is None or kst_day(at) != day:
            continue
        lo = at - timedelta(hours=READ_HOURS)
        n = sum(1 for s in stamps if lo <= s <= at)
        best = n if best is None else max(best, n)
    return best


# ---------------------------------------------------------------- components (F03)

def _window(days_map, end, n):
    return [days_map.get(end - timedelta(days=i)) for i in range(n - 1, -1, -1)]   # oldest first


def _complete(recs):
    return all(r is not None and r['state'] == 'COMPLETE' for r in recs)


def _same_queries(recs):
    return len({tuple(r['queries']) for r in recs}) == 1


def _states(recs):
    return [r['state'] if r else 'NOT_OBSERVED' for r in recs]


def popularity(days_map, d, v):
    recs = _window(days_map, d, 7)
    comp = [r['posts'] for r in recs if r and r['state'] == 'COMPLETE']
    if len(comp) < v['p_min_days']:
        return None, {'complete_days': len(comp), 'reason': 'NOT_ENOUGH_COMPLETE_DAYS', 'states': _states(recs)}
    x7 = sum(comp) * 7.0 / len(comp)
    p = clamp(100 * math.log1p(x7) / math.log1p(v['x_ref_posts_7d']))
    return p, {'posts_7d': round(x7, 1), 'complete_days': len(comp), 'estimated': len(comp) < 7, 'x_ref_posts_7d': v['x_ref_posts_7d'],
               'formula': '100*ln(1+x7)/ln(1+x_ref)'}


def growth(days_map, d, v):
    recs = _window(days_map, d, 6)
    if not _complete(recs):
        return None, {'reason': 'INCOMPLETE_WINDOW', 'states': _states(recs)}
    if not _same_queries(recs):
        return None, {'reason': 'QUERY_SET_CHANGED'}
    p = sum(r['posts'] for r in recs[:3])
    c = sum(r['posts'] for r in recs[3:])
    g = math.log((c + 1.0) / (p + 1.0))
    return clamp(50 + 50 * math.tanh(g / v['growth_scale'])), {
        'recent_72h': c, 'previous_72h': p, 'recent_days': [r['posts'] for r in recs[3:]], 'log_growth': round(g, 4),
        'rate': round((c - p) / p, 4) if p > 0 else None, 'formula': '50+50*tanh(ln((c+1)/(p+1))/%s)' % v['growth_scale']}


def acceleration(days_map, d, v):
    recs = _window(days_map, d, 9)
    if not _complete(recs):
        return None, {'reason': 'INCOMPLETE_WINDOW', 'states': _states(recs)}
    if not _same_queries(recs):
        return None, {'reason': 'QUERY_SET_CHANGED'}
    i1, i2, i3 = (sum(r['posts'] for r in recs[k:k + 3]) for k in (0, 3, 6))
    g1, g2 = math.log((i2 + 1.0) / (i1 + 1.0)), math.log((i3 + 1.0) / (i2 + 1.0))
    return clamp(50 + 50 * math.tanh((g2 - g1) / v['acceleration_scale'])), {'intervals': [i1, i2, i3], 'g1': round(g1, 4),
                                                                              'g2': round(g2, 4)}


def sustain(days_map, d, v):
    recs = _window(days_map, d, v['sustain_days'])
    comp = [r['posts'] for r in recs if r and r['state'] == 'COMPLETE']
    if len(comp) < v['sustain_min_days']:
        return None, {'complete_days': len(comp), 'reason': 'NOT_ENOUGH_COMPLETE_DAYS'}
    share = sum(1 for x in comp if x >= v['sustain_min_posts']) / float(len(comp))
    return clamp(100 * share), {'complete_days': len(comp), 'active_share': round(share, 3), 'min_posts': v['sustain_min_posts']}


def diffusion(days_map, d, ctx, v):
    seven = [d - timedelta(days=i) for i in range(7)]
    ig = [days_map.get(x) for x in seven]
    ig_seen = any(r and r['state'] == 'COMPLETE' for r in ig)
    press_seen = any(x in ctx.get('press_observed', ()) for x in seven)
    rss_seen = any(x in ctx.get('rss_observed', ()) for x in seven)
    if not (ig_seen or press_seen or rss_seen):
        return None, {'reason': 'NO_CHANNEL_OBSERVED'}
    active = []
    if any(r and r['state'] == 'COMPLETE' and r['posts'] > 0 for r in ig):
        active.append('instagram_search')
    if any((ctx.get('rss') or {}).get(x, 0) > 0 for x in seven):
        active.append('google_trends_rss')
    if any((ctx.get('press') or {}).get(x, 0) > 0 for x in seven):
        active.append('press')
    outlets = set()
    for x in seven:
        outlets |= set((ctx.get('outlets') or {}).get(x, ()))
    e = len(active) + 0.5 * max(0, min(len(outlets), 5) - 1)
    return clamp(100 * (1 - math.exp(-e / v['diffusion_scale']))), {'channels': active, 'press_outlets': len(outlets),
                                                                      'observed': {'instagram_search': ig_seen, 'press': press_seen,
                                                                                   'google_trends_rss': rss_seen}}


def recency(days_map, d, ctx, post_times, v):
    _, end = day_bounds(d)
    horizon = end - timedelta(days=30)
    times = [t for t in list(post_times) + list(ctx.get('evidence_times') or ()) if t is not None and horizon <= t < end]
    if times:
        last = max(times)
        hours = max(0.0, (end - last).total_seconds() / 3600.0)
        return clamp(100 * math.exp(-hours / v['recency_half_hours'])), {'last_evidence_at': last.isoformat(), 'hours': round(hours, 1)}
    observed = any((r or {}).get('state') == 'COMPLETE' for r in _window(days_map, d, 30))
    if observed:   # searched and read, nothing in 30 days: a real zero
        return 0.0, {'reason': 'NO_EVIDENCE_IN_30_DAYS'}
    return None, {'reason': 'NOT_OBSERVED'}


def recent_scale(days_map, d, v):
    """The new-interest scale (trend-v2.1): P on the last v2.new_min_days days, all read whole by the same searches. None when
    they are not (a LIMITED day is a lower bound and never becomes a value here)."""
    n = v['new_min_days']
    recs = _window(days_map, d, n)
    if not _complete(recs):
        return None, {'reason': 'INCOMPLETE_WINDOW', 'states': _states(recs)}
    if not _same_queries(recs):
        return None, {'reason': 'QUERY_SET_CHANGED'}
    posts = [r['posts'] for r in recs]
    x7 = sum(posts) * 7.0 / n
    med = sorted(posts)[len(posts) // 2]   # the median day: one viral day never carries the early sustained entry
    read9 = sum(1 for r in _window(days_map, d, 9) if r and r['state'] == 'COMPLETE')
    return clamp(100 * math.log1p(x7) / math.log1p(v['x_ref_posts_7d'])), {
        'days': n, 'posts': posts, 'complete_days_9': read9, 'posts_sum': sum(posts), 'active_days': sum(1 for x in posts if x > 0), 'posts_7d_estimate': round(x7, 1),
        'median_posts': med, 'median_posts_7d': med * 7, 'median_popularity': round(clamp(100 * math.log1p(med * 7) / math.log1p(v['x_ref_posts_7d'])), 1)}


def combine(c, weights, keys=COMPONENTS):
    if any(c.get(k) is None for k in keys):
        return None
    total = sum(weights[k] for k in keys)
    return round(sum(weights[k] * c[k] for k in keys) / total, 1)


SURGE_WINDOWS = ((1, '24h'), (3, '72h'), (7, '7d'))


def baseline(days_map, start, v):
    """The usual daily posts before the window that starts on `start`: the mean of the days read whole among the
    surge_baseline_days before it (a read day with 0 posts is 0; a LIMITED or unread day is left out, never 0). None under
    surge_min_baseline_days such days."""
    recs = [days_map.get(start - timedelta(days=i)) for i in range(1, v['surge_baseline_days'] + 1)]
    comp = [r for r in recs if r and r['state'] == 'COMPLETE']
    if len(comp) < v['surge_min_baseline_days']:
        return None
    return {'mean': sum(r['posts'] for r in comp) / float(len(comp)), 'days': len(comp), 'queries': {tuple(r['queries']) for r in comp}}


def surge(days_map, d, v):
    """B (trend-v2.3): a rise over the subject's usual level. For each window of 24 h, 72 h and 7 days ending d, all read whole
    by the same searches as its baseline: c its posts, e = the window's days x the baseline mean. The window fires when
    c >= surge_min_recent_<w>, c - e >= surge_min_increase_<w> and (c+1)/(e+1) >= surge_min_ratio_<w>."""
    out = {'windows': {}, 'fired': [], 'best_ratio': None}
    for w, label in SURGE_WINDOWS:
        recs = _window(days_map, d, w)
        if not _complete(recs):
            out['windows'][label] = {'reason': 'INCOMPLETE_WINDOW'}
            continue
        base = baseline(days_map, d - timedelta(days=w - 1), v)
        if base is None:
            out['windows'][label] = {'reason': 'NO_BASELINE'}
            continue
        if len(base['queries'] | {tuple(r['queries']) for r in recs}) != 1:
            out['windows'][label] = {'reason': 'QUERY_SET_CHANGED'}
            continue
        c = sum(r['posts'] for r in recs)
        e = base['mean'] * w
        ratio = (c + 1.0) / (e + 1.0)
        fired = (c >= v['surge_min_recent_' + label] and c - e >= v['surge_min_increase_' + label]
                 and ratio >= v['surge_min_ratio_' + label])
        out['windows'][label] = {'recent': c, 'expected': round(e, 1), 'baseline_days': base['days'], 'ratio': round(ratio, 3), 'fired': fired}
        if fired:
            out['fired'].append(label)
            out['best_ratio'] = round(max(out['best_ratio'] or 0.0, ratio), 3)
    return bool(out['fired']), out


def _iso(v):
    return v.isoformat() if hasattr(v, 'isoformat') else v


def novelty(bg, observed, d, ctx, v, horizon):
    """A's "it was not there before" (trend-v2.3) from the background (load_background): posts that mention the subject and
    were found by the service's other Instagram searches, by publication KST day. prior = those of the read days among the
    emerge_prior_days ending emerge_gap_days before d (cut at the data kept, horizon); absent before = prior <=
    emerge_max_prior_per_day x those read days; recent_background = those of the 7 days ending d; spread = recent_background
    >= emerge_min_spread or a press / Google Trends RSS mention in those 7 days. (None, info) when fewer than
    emerge_min_prior_observed_days of the prior days were read by any Instagram search (an unread day is never 0)."""
    days = (bg or {}).get('days') or {}
    seven = [d - timedelta(days=i) for i in range(7)]
    recent = sum(days.get(x, 0) for x in seven)
    press = any((ctx.get('press') or {}).get(x, 0) > 0 for x in seven)
    rss = any((ctx.get('rss') or {}).get(x, 0) > 0 for x in seven)
    info = {'recent_background': recent if bg is not None else None, 'press_7d': press, 'rss_7d': rss,
            'spread': (bg is not None and recent >= v['emerge_min_spread']) or press or rss,
            'first_published_at': _iso((bg or {}).get('first_published')), 'first_collected_at': _iso((bg or {}).get('first_collected')),
            'first_discovered_at': _iso((bg or {}).get('first_discovered'))}
    if bg is None or observed is None:
        return None, dict(info, reason='NO_BACKGROUND')
    last = d - timedelta(days=v['emerge_gap_days'])
    prior_days = [x for x in (last - timedelta(days=i) for i in range(v['emerge_prior_days'])) if horizon is None or x >= horizon]
    read_days = [x for x in prior_days if x in observed]
    if len(read_days) < v['emerge_min_prior_observed_days']:
        return None, dict(info, reason='PRIOR_NOT_READ', prior_read_days=len(read_days))
    prior = sum(days.get(x, 0) for x in read_days)
    limit = v['emerge_max_prior_per_day'] * len(read_days)
    return prior <= limit, dict(info, prior=prior, prior_limit=round(limit, 2), prior_read_days=len(read_days),
                                prior_from=min(read_days).isoformat(), prior_to=max(read_days).isoformat())


def emergence(c, info, novel, v):
    """A (trend-v2.3): the recent scale (the last new_min_days days read whole, >= new_min_posts_3d posts on >=
    new_min_active_days of them), absent or rare before (novelty) and spreading. (passed, checks)."""
    n = info.get('popularity_new') or {}
    checks = {'recent_days_read': c.get('popularity_new') is not None,
              'posts': (n.get('posts_sum') or 0) >= v['new_min_posts_3d'],
              'active_days': (n.get('active_days') or 0) >= v['new_min_active_days'],
              'absent_before': novel is True,
              'spread': bool((info.get('novelty') or {}).get('spread'))}
    return all(checks.values()), checks


def rising_score(c, info, v, surged, emerged):
    """The rising list's order (trend-v2.3): the mean of a ratio score -- 50+50*tanh(ln(ratio)/growth_scale) of the surge's best
    window, or for an emergence of its background in the last 7 days against the prior rate -- and the recent-scale P (the
    last 3 days read whole, else the 7-day P). None when neither detector fired."""
    scale = v['growth_scale']
    if surged:
        rel = 50 + 50 * math.tanh(math.log(info['surge']['best_ratio']) / scale)
    elif emerged:
        nov = info['novelty']
        prior7 = nov['prior'] * 7.0 / nov['prior_read_days']
        rel = 50 + 50 * math.tanh(math.log((nov['recent_background'] + 1.0) / (prior7 + 1.0)) / scale)
    else:
        return None
    size = c.get('popularity_new') if c.get('popularity_new') is not None else c.get('popularity')
    parts = [rel] + ([size] if size is not None else [])
    return clamp(sum(parts) / len(parts))


def evaluate_day(days_map, d, ctx, post_times, s, verified=True, bg=None, observed=None, horizon=None, entity_type='FOOD'):
    """Every component, D, T and the two rising detectors of one food as of the end of KST day d (data read so far). bg,
    observed, horizon: the background of load_background (A needs it; without it A cannot fire)."""
    v = s['v2']
    c, info = {}, {}
    c['popularity'], info['popularity'] = popularity(days_map, d, v)
    c['growth'], info['growth'] = growth(days_map, d, v)
    c['acceleration'], info['acceleration'] = acceleration(days_map, d, v)
    c['diffusion'], info['diffusion'] = diffusion(days_map, d, ctx, v)
    c['recency'], info['recency'] = recency(days_map, d, ctx, post_times, v)
    c['sustain'], info['sustain'] = sustain(days_map, d, v)
    c['detection'] = combine(c, s['v2_detection_weights'])
    c['tracking'] = combine(c, s['v2_tracking_weights'])
    c['detection_short'] = combine(c, s['v2_detection_weights'], SHORT)
    c['popularity_new'], info['popularity_new'] = recent_scale(days_map, d, v)
    # P on the last days stands in for P in this score only (null when any of its parts is)
    c['detection_new'] = combine(dict(c, popularity=c['popularity_new']), s['v2_detection_weights'], NEW_INTEREST)
    missing = [k for k in COMPONENTS if c[k] is None]
    if missing:
        info['missing'] = missing
    surged, info['surge'] = surge(days_map, d, v)
    novel, info['novelty'] = novelty(bg, observed, d, ctx, v, horizon)
    emerged, new_gate = emergence(c, info, novel, v)
    gate = {'verified': bool(verified), 'surge': surged, 'surge_windows': info['surge']['fired'], 'emergence': emerged}
    if entity_type in BRAND_STORE:
        # a brand or a store rises only where food posts name it (posts of the other food searches), whichever detector fired
        food_ctx = (info['novelty'] or {}).get('recent_background')
        gate['brand_food_context'] = food_ctx is not None and food_ctx >= v['brand_min_food_context']
        surged, emerged = surged and gate['brand_food_context'], emerged and gate['brand_food_context']
    surged, emerged = surged and bool(verified), emerged and bool(verified)
    gate['failed'] = ([] if surged or emerged else
                      ['surge:' + ','.join('%s=%s' % (k, w.get('reason') or 'below') for k, w in info['surge']['windows'].items())] +
                      ['emergence:' + ','.join(k for k, ok in new_gate.items() if not ok)] +
                      (['brand_food_context'] if gate.get('brand_food_context') is False else []))
    c['rising_score'] = rising_score(c, info, v, surged, emerged)
    rec = days_map.get(d) or {'state': 'NOT_OBSERVED', 'posts': None}
    return {'day': d.isoformat(), 'day_state': rec['state'], 'posts': rec.get('posts'), 'lower_bound': rec.get('lower_bound'),
            'posts_7d': (info['popularity'] or {}).get('posts_7d'), 'components': c, 'info': info, 'rising': surged, 'gate': gate,
            'new_interest': emerged and not surged, 'new_interest_gate': new_gate, 'entity_type': entity_type}


# ---------------------------------------------------------------- lifecycle and public status (F04/F05)

def new_state():
    return {'lifecycle': 'ACTIVE', 'episode_no': 1, 'sustained': False, 'public_status': 'UNKNOWN',
            'streaks': {'low': 0, 'high': 0, 'dormant': 0, 'sustain': 0, 'unknown': 0}}


def advance(state, row, s):
    """One finalized day: the next state and the transitions it made. Pure. A day without a popularity value is UNKNOWN:
    it breaks every streak and changes no state (fail closed). The thresholds are v2_lifecycle."""
    L = s['v2_lifecycle']
    st = deepcopy(state)
    k = st['streaks']
    c = row['components']
    P, G, posts7 = c.get('popularity'), c.get('growth'), row.get('posts_7d')
    events = []
    # trend-v2.1 early sustained entry: a food without P yet (fewer than p_min_days read days: new, or back after a gap) whose
    # last v2.new_min_days days were read whole counts a day toward the entry from their median day (never toward keeping,
    # never for a lifecycle move); still sustained_enter_days days in a row
    early = None
    if P is None and L.get('sustained_early') and c.get('popularity_new') is not None:
        early = ((row.get('info') or {}).get('popularity_new') or {})

    def move(to, reason):
        events.append({'axis': 'LIFECYCLE', 'from': st['lifecycle'], 'to': to, 'reason': reason})
        st['lifecycle'] = to
        k['low'] = k['high'] = 0
        if to in ('DORMANT', 'ACTIVE'):   # the dormancy count runs across ACTIVE and COOLING, ends on entering or leaving DORMANT
            k['dormant'] = 0

    known = P is not None
    if not known:
        for key in ('low', 'high', 'dormant') + (() if early else ('sustain',)):
            k[key] = 0
        k['unknown'] += 1
    else:
        k['unknown'] = 0
    lc = st['lifecycle']
    if lc == 'DORMANT':
        wake = (known and P >= L['reactivate_p']) or (row.get('max_read_posts') or 0) >= L['wake_posts_24h']
        if wake:
            move('ACTIVE', 'WAKE_P' if known and P >= L['reactivate_p'] else 'WAKE_SEARCH_POSTS')
            st['episode_no'] += 1
            events.append({'axis': 'EPISODE', 'from': None, 'to': st['episode_no'], 'reason': 'REENTRY'})
    elif known:
        dorm = P < L['dormant_p'] and posts7 is not None and posts7 < L['dormant_max_posts_7d'] and not (G is not None and G >= L['reversal_growth'])
        k['dormant'] = k['dormant'] + 1 if dorm else 0
        if lc == 'ACTIVE':
            k['low'] = k['low'] + 1 if P < L['cooling_p'] else 0
            fast = P < L['cooling_fast_p'] and G is not None and G <= L['decline_max_growth']
            if k['dormant'] >= L['dormant_days']:
                move('DORMANT', 'LOW_FOR_%d_DAYS' % L['dormant_days'])
            elif k['low'] >= L['cooling_days'] or fast:
                move('COOLING', 'LOW_AND_DECLINING' if fast else 'LOW_FOR_%d_DAYS' % L['cooling_days'])
        elif lc == 'COOLING':
            k['high'] = k['high'] + 1 if P >= L['reactivate_p'] else 0
            if k['dormant'] >= L['dormant_days']:
                move('DORMANT', 'LOW_FOR_%d_DAYS' % L['dormant_days'])
            elif k['high'] >= L['reactivate_days']:
                move('ACTIVE', 'RECOVERED_FOR_%d_DAYS' % L['reactivate_days'])
    if st['lifecycle'] == 'DORMANT':
        if st['sustained']:
            events.append({'axis': 'SUSTAINED', 'from': True, 'to': False, 'reason': 'DORMANT'})
        st['sustained'] = False
        k['sustain'] = 0
    elif known:
        enter = P >= L['sustained_enter_p'] and posts7 is not None and posts7 >= L['sustained_enter_posts_7d']
        keep = P >= L['sustained_keep_p'] and posts7 is not None and posts7 >= L['sustained_keep_posts_7d']
        k['sustain'] = k['sustain'] + 1 if enter else 0
        if not st['sustained'] and k['sustain'] >= L['sustained_enter_days']:
            st['sustained'] = True
            events.append({'axis': 'SUSTAINED', 'from': False, 'to': True, 'reason': 'ENTER_%d_DAYS' % L['sustained_enter_days']})
        elif st['sustained'] and not keep:
            st['sustained'] = False
            events.append({'axis': 'SUSTAINED', 'from': True, 'to': False, 'reason': 'BELOW_KEEP'})
    elif early:
        enter = (early.get('median_popularity') or 0) >= L['sustained_enter_p'] and (early.get('median_posts_7d') or 0) >= L['sustained_enter_posts_7d']
        k['sustain'] = k['sustain'] + 1 if enter else 0
        if not st['sustained'] and k['sustain'] >= L['sustained_enter_days']:
            st['sustained'] = True
            events.append({'axis': 'SUSTAINED', 'from': False, 'to': True, 'reason': 'EARLY_ENTER_%d_DAYS' % L['sustained_enter_days']})
    # trend-v2.3: either detector makes it RISING (B surge: rising_basis GROWTH; A emergence: NEW_INTEREST, never a growth
    # claim), ahead of SUSTAINED; nothing waits for D or for a long history
    if row.get('rising'):
        status = 'RISING'
    elif row.get('new_interest') and st['lifecycle'] != 'DORMANT':
        status = 'RISING'
    elif not known and not (early and st['sustained']):
        status = 'UNKNOWN'
    elif st['lifecycle'] == 'DORMANT':
        status = 'NONE'
    elif st['sustained']:
        status = 'SUSTAINED'
    else:
        status = 'NONE'
    if status != st['public_status']:
        events.append({'axis': 'PUBLIC', 'from': st['public_status'], 'to': status, 'reason': 'DAILY_EVALUATION'})
    st['public_status'] = status
    return st, events


def cadence_seconds(lifecycle, s):
    """The search interval a lifecycle asks for (None: the target's own interval). Applied only when v2_lifecycle.mode is ON."""
    L = s['v2_lifecycle']
    if L.get('mode') != 'ON':
        return None
    return {'COOLING': int(L['cooling_hours'] * 3600), 'DORMANT': int(L['dormant_hours'] * 3600)}.get(lifecycle)


# ---------------------------------------------------------------- public lists (F06)

def _key_rising(it):
    """trend-v2.3: both detectors by rising_score (a ratio score and the recent scale), ties by the recent-scale P, then id."""
    c = it['components']
    size = c.get('popularity_new') if c.get('popularity_new') is not None else c.get('popularity')
    return (-(c.get('rising_score') or 0), -(size or 0), it['food_id'])


def _key_sustained(it):
    c = it['components']
    return (-(c.get('popularity') or 0), -(c.get('tracking') if c.get('tracking') is not None else -1), it['food_id'])


def _capped(ranked, max_brand_store):
    """trend-v2.2: at most max_brand_store brands and stores in one list (a big brand's steady volume never fills it); the
    others keep their order. None: no cap."""
    if max_brand_store is None:
        return ranked
    out, n = [], 0
    for it in ranked:
        if it.get('entity_type') in BRAND_STORE:
            n += 1
            if n > max_brand_store:
                continue
        out.append(it)
    return out


def build_lists(items, previous=None, limit=TOP_LIMIT, max_brand_store=None):
    """The two public lists from one evaluation of every verified food (items: food_id, name, public_status, components,
    sparkline, ...). rising: status RISING by rising_score (ties: P, then food_id); sustained: status SUSTAINED by P (ties: T, then
    food_id). At most `limit`, never padded, at most max_brand_store brands and stores in the rising list (trend-v2.2).
    A list's status: OK, EMPTY (foods were evaluated, none qualified) or INSUFFICIENT_DATA (no food had the score the list
    ranks by). previous: the last snapshot's {list: {food_id: rank}}."""
    previous = previous or {}
    out = {}
    for name, status, key, score in (('rising', 'RISING', _key_rising, 'rising_score'), ('sustained', 'SUSTAINED', _key_sustained, 'popularity')):
        ranked = sorted((it for it in items if it['public_status'] == status), key=key)
        chosen = (_capped(ranked, max_brand_store) if name == 'rising' else ranked)[:limit]
        before = previous.get(name) or {}
        rows = []
        for n, it in enumerate(chosen, 1):
            was = before.get(it['food_id'])
            rows.append(dict(it, rank=n, previous_rank=was, rank_change=(was - n) if was else None,
                             movement='NEW' if was is None else 'UP' if was > n else 'DOWN' if was < n else 'SAME'))
        # rising: a food with a recent day read whole could be judged by either detector; sustained: one with a P
        evaluable = any(it['components'].get('popularity') is not None or it['components'].get('popularity_new') is not None
                        if name == 'rising' else it['components'].get(score) is not None for it in items)
        out[name] = {'status': 'OK' if rows else ('EMPTY' if evaluable else 'INSUFFICIENT_DATA'), 'items': rows,
                     'ranked_by': score, 'tie_break': ['popularity' if name == 'rising' else 'tracking', 'food_id']}
    return out


# ---------------------------------------------------------------- reading the observations

def _rows(t, sql, binds=None):
    return [dict(r) for r in t.rows(sql, binds or {})]


SETTING_KEYS = ('v2', 'v2_lifecycle', 'v2_detection_weights', 'v2_tracking_weights')


def settings_trace(store, s):
    """Which settings a day was evaluated with (request F03: every score traceable to its settings): the tr_settings
    revision of each v2 key (0 = the code default) and a hash of the effective values."""
    try:
        with store.tx() as t:
            rev = {r['setting_key']: r['revision'] for r in _rows(t, 'SELECT setting_key, revision FROM tr_settings')}
    except Exception:
        rev = {}
    return {'revisions': {k: int(rev.get(k) or 0) for k in SETTING_KEYS},
            'hash': digest(json.dumps({k: s.get(k) for k in SETTING_KEYS}, sort_keys=True, default=str))[:16]}


def load_observations(store, since):
    """{food_id: {'runs': [...], 'posts': [(item_key, published_at, query_id)]}} of every food's own Instagram searches
    since `since` (core B5 tables: metric_observations, ingest_runs, run_items, source_items, food_mentions). {} when the
    core tables are not there (an isolated trend store)."""
    out = defaultdict(lambda: {'runs': [], 'posts': []})
    try:
        with store.tx() as t:
            runs = _rows(t, "SELECT mo.food_id AS food_id, mo.ingest_run_id AS run_id, mo.observed_at AS observed_at, "
                            "mo.coverage AS coverage, mo.value_state AS value_state, g.query_id AS query_id "
                            "FROM metric_observations mo JOIN ingest_runs g ON g.ingest_run_id=mo.ingest_run_id "
                            "WHERE mo.source_code='instagram_graph' AND mo.metric_code='instagram.observed_posts' "
                            "AND mo.subject_kind='FOOD' AND mo.status='ACTIVE' AND mo.observed_at>=:b_s", {'b_s': since})
            oldest = {r['run_id']: r['oldest'] for r in _rows(
                t, "SELECT ri.ingest_run_id AS run_id, MIN(s.published_at) AS oldest FROM run_items ri "
                   "JOIN source_items s ON s.item_key=ri.item_key JOIN ingest_runs g ON g.ingest_run_id=ri.ingest_run_id "
                   "WHERE g.source_code='instagram_graph' AND g.observed_at>=:b_s GROUP BY ri.ingest_run_id", {'b_s': since})}
            posts = _rows(t, "SELECT DISTINCT m.food_id AS food_id, m.item_key AS item_key, s.published_at AS published_at, "
                             "g.query_id AS query_id FROM food_mentions m JOIN source_items s ON s.item_key=m.item_key "
                             "JOIN run_items ri ON ri.item_key=m.item_key "
                             "JOIN metric_observations mo ON mo.ingest_run_id=ri.ingest_run_id AND mo.food_id=m.food_id "
                             "JOIN ingest_runs g ON g.ingest_run_id=ri.ingest_run_id "
                             "WHERE m.source_code='instagram_graph' AND m.status IN ('ACTIVE','EXPIRED') "
                             "AND mo.source_code='instagram_graph' AND mo.metric_code='instagram.observed_posts' AND mo.subject_kind='FOOD' "
                             "AND mo.status='ACTIVE' AND s.published_at>=:b_p", {'b_p': since - timedelta(days=1)})
            # trend-v2.1 (2026-12-15): the same search before approval. One query_id is one search specification (the planner
            # hashes source, account, hashtag, page limits and versions, never the kind), so the runs a food's own query made
            # before the food's first own run of it -- a candidate probe of the same hashtag -- read the same posts the same way;
            # they count through the same exact-hashtag food mentions (food_observations re-links that probe's posts when the
            # alias is approved). Only runs before the first own run of that query, so nothing is counted twice.
            first_own = {(r['food_id'], r['query_id']): r['first_at'] for r in _rows(
                t, "SELECT mo.food_id AS food_id, g.query_id AS query_id, MIN(mo.observed_at) AS first_at FROM metric_observations mo "
                   "JOIN ingest_runs g ON g.ingest_run_id=mo.ingest_run_id WHERE mo.source_code='instagram_graph' "
                   "AND mo.metric_code='instagram.observed_posts' AND mo.subject_kind='FOOD' AND mo.status='ACTIVE' "
                   "GROUP BY mo.food_id, g.query_id")}
            own_queries = sorted({q for _, q in first_own if q})
            pre_runs, pre_posts = [], []
            for i in range(0, len(own_queries), 200):
                chunk = own_queries[i:i + 200]
                names = ','.join(':b_q%d' % j for j in range(len(chunk)))
                binds = dict({'b_q%d' % j: q for j, q in enumerate(chunk)}, b_s=since)
                bare = ("NOT EXISTS (SELECT 1 FROM metric_observations m3 WHERE m3.ingest_run_id=g.ingest_run_id AND m3.subject_kind='FOOD' "
                        "AND m3.metric_code='instagram.observed_posts')")
                pre_runs += _rows(t, "SELECT g.ingest_run_id AS run_id, g.query_id AS query_id, g.observed_at AS observed_at, g.coverage AS coverage "
                                     "FROM ingest_runs g WHERE g.source_code='instagram_graph' AND g.observed_at>=:b_s AND g.query_id IN (%s) AND %s"
                                     % (names, bare), binds)
                pre_posts += _rows(t, "SELECT DISTINCT m.food_id AS food_id, m.item_key AS item_key, s.published_at AS published_at, "
                                      "g.query_id AS query_id, g.ingest_run_id AS run_id FROM food_mentions m JOIN source_items s ON s.item_key=m.item_key "
                                      "JOIN run_items ri ON ri.item_key=m.item_key JOIN ingest_runs g ON g.ingest_run_id=ri.ingest_run_id "
                                      "WHERE m.source_code='instagram_graph' AND m.status IN ('ACTIVE','EXPIRED') AND g.source_code='instagram_graph' "
                                      "AND g.observed_at>=:b_s AND g.query_id IN (%s) AND %s" % (names, bare), binds)
    except Exception:
        # {} only for a store without the core tables; any other failure stops the step (nothing written, retried next
        # hour) instead of reading as "not observed", which would break every streak and empty the public lists
        try:
            with store.tx() as t:
                core = store._exists(t, 'metric_observations')
        except Exception:
            core = True
        if core:
            raise
        return {}
    for r in runs:
        out[r['food_id']]['runs'].append({'run_id': r['run_id'], 'query_id': r['query_id'], 'observed_at': aware(r['observed_at']),
                                          'coverage': r['coverage'], 'observed': r['value_state'] == 'OBSERVED',
                                          'oldest': aware(oldest.get(r['run_id']))})
    for r in posts:
        out[r['food_id']]['posts'].append((r['item_key'], aware(r['published_at']), r['query_id']))
    reused = defaultdict(set)   # food_id -> pre-approval run ids
    for r in pre_runs:
        at = aware(r['observed_at'])
        for (fid, q), first in first_own.items():
            if q == r['query_id'] and at is not None and aware(first) is not None and at < aware(first):
                reused[fid].add(r['run_id'])
                out[fid]['runs'].append({'run_id': r['run_id'], 'query_id': r['query_id'], 'observed_at': at, 'coverage': r['coverage'],
                                         'observed': r['coverage'] in ('COMPLETE', 'PARTIAL', 'LIMITED'), 'oldest': aware(oldest.get(r['run_id'])),
                                         'pre_approval': True})
    for r in pre_posts:
        if r['run_id'] in reused.get(r['food_id'], ()):
            out[r['food_id']]['posts'].append((r['item_key'], aware(r['published_at']), r['query_id']))
    return dict(out)


def load_background(store, since):
    """trend-v2.3 A: ({food_id: {'days': {KST day: posts}, 'first_published', 'first_collected', 'first_discovered'}},
    observed days). 'days' counts the distinct posts that mention the subject and were returned by an Instagram search other
    than its own (a query no run of its own used; a probe of its own hashtag before approval has the same query, so it is its
    own too), by publication KST day. observed: the KST days some successful Instagram search read (a day without one is
    unknown, never 0). The first dates tell apart when a post naming it was first published, when the service first collected
    one, and when the name was first discovered as a candidate. ({}, None) without the core tables."""
    out = {}
    try:
        with store.tx() as t:
            own = defaultdict(set)
            for r in _rows(t, "SELECT DISTINCT mo.food_id AS food_id, g.query_id AS query_id FROM metric_observations mo "
                              "JOIN ingest_runs g ON g.ingest_run_id=mo.ingest_run_id WHERE mo.source_code='instagram_graph' "
                              "AND mo.metric_code='instagram.observed_posts' AND mo.subject_kind='FOOD'"):
                own[r['food_id']].add(r['query_id'])
            rows = _rows(t, "SELECT m.food_id AS food_id, m.item_key AS item_key, g.query_id AS query_id, MIN(s.published_at) AS published_at "
                            "FROM food_mentions m JOIN source_items s ON s.item_key=m.item_key JOIN run_items ri ON ri.item_key=m.item_key "
                            "JOIN ingest_runs g ON g.ingest_run_id=ri.ingest_run_id WHERE m.source_code='instagram_graph' "
                            "AND m.status IN ('ACTIVE','EXPIRED') AND g.source_code='instagram_graph' AND s.published_at>=:b_s "
                            "GROUP BY m.food_id, m.item_key, g.query_id", {'b_s': since})
            runs = _rows(t, "SELECT observed_at FROM ingest_runs WHERE source_code='instagram_graph' AND observed_at>=:b_s "
                            "AND coverage IN ('COMPLETE','PARTIAL','LIMITED')", {'b_s': since})
            firsts = _rows(t, "SELECT m.food_id AS food_id, MIN(s.published_at) AS first_published, MIN(s.first_seen) AS first_collected "
                              "FROM food_mentions m JOIN source_items s ON s.item_key=m.item_key WHERE m.source_code='instagram_graph' "
                              "GROUP BY m.food_id")
            found = _rows(t, "SELECT food_id, MIN(first_seen_at) AS first_at FROM tr_terms WHERE food_id IS NOT NULL GROUP BY food_id")
    except Exception:
        try:
            with store.tx() as t:
                core = store._exists(t, 'metric_observations')
        except Exception:
            core = True
        if core:
            raise
        return {}, None
    items = defaultdict(dict)
    for r in rows:
        at = aware(r['published_at'])
        if at is None or r['query_id'] in own.get(r['food_id'], ()):
            continue
        seen = items[r['food_id']].get(r['item_key'])
        items[r['food_id']][r['item_key']] = at if seen is None else min(seen, at)
    for fid, posts in items.items():
        days = defaultdict(int)
        for at in posts.values():
            days[kst_day(at)] += 1
        out[fid] = {'days': dict(days)}
    for r in firsts:
        out.setdefault(r['food_id'], {'days': {}}).update(first_published=aware(r['first_published']), first_collected=aware(r['first_collected']))
    for r in found:
        out.setdefault(r['food_id'], {'days': {}})['first_discovered'] = aware(r['first_at'])
    observed = set()
    for r in runs:
        at = aware(r['observed_at'])
        if at is not None:
            observed |= {kst_day(at), kst_day(at - timedelta(hours=READ_HOURS) + timedelta(seconds=1))}
    return out, observed


def pending_entity_foods(store, now):
    """Foods with an approved alias or food decision the core has not reprocessed yet (food_events without an
    entity_change_effects row, the selection food_observations.apply_entity_changes works through). Their mentions are not
    complete -- a newly approved alias's earlier posts are linked only then -- so such a food waits a cycle instead of
    having days written once from a partial series (trend-v2.1). Only decisions of the last 48 hours: one the core never
    reprocesses cannot hold a food's evaluation back for good. Empty when the core tables are not there."""
    try:
        with store.tx() as t:
            rows = _rows(t, "SELECT e.subject_type AS kind, e.subject_id AS subject FROM food_events e WHERE e.subject_type IN ('alias','food') "
                            "AND e.action IN ('APPROVED','CHANGED','REVERTED','MERGED') "
                            "AND e.occurred_at>=:b_s AND NOT EXISTS (SELECT 1 FROM entity_change_effects x WHERE x.food_event_id=e.event_id)",
                         {'b_s': now - timedelta(hours=48)})
            out = {r['subject'] for r in rows if r['kind'] == 'food'}
            for r in rows:
                if r['kind'] == 'alias':
                    out |= {a['food_id'] for a in _rows(t, 'SELECT food_id FROM food_aliases WHERE alias_id=:b_a', {'b_a': r['subject']})}
            return out
    except Exception:
        return set()


def entity_types(store, kinds):
    """{food_id: entity type} of the tracked foods (kinds: {food_id: core entity_kind}). The approval's own type comes first
    (an admin's override, else the LLM's or the rule judge's type of the term the food was approved from); a food approved
    in the core alone takes its core kind's. Metadata only: no type ever drops a food."""
    out = {fid: CORE_KIND_TYPE.get(k, 'FOOD') for fid, k in kinds.items()}
    try:
        with store.tx() as t:
            rows = _rows(t, "SELECT food_id, term_class, llm_entity_type, override_json FROM tr_terms WHERE food_id IS NOT NULL "
                            "AND state IN ('TRACKING','MANUALLY_APPROVED','AUTO_APPROVED')")
    except Exception:
        return out
    for r in rows:
        if r['food_id'] not in out:
            continue
        ov = r['override_json'] or {}
        if isinstance(ov, str):
            ov = json.loads(ov)
        for cand in (ov.get('entity_type'), r['llm_entity_type'], r['term_class']):
            cand = TERM_TYPE.get(cand, cand) if cand else None
            if cand in ENTITY_TYPES:
                out[r['food_id']] = cand
                break
    return out


def brand_context(store, food_id, end, v, names):
    """trend-v2.2: is a brand's or store's interest its own, or that of the foods it is mentioned with? Over the Instagram
    posts of the last 7 KST days that mention it, the share that also mention another tracked food (each post once). None
    under brand_min_posts posts."""
    start = day_bounds(end - timedelta(days=6))[0]
    stop = day_bounds(end)[1]
    try:
        with store.tx() as t:
            total = t.scalar("SELECT count(DISTINCT m.item_key) n FROM food_mentions m JOIN source_items i ON i.item_key=m.item_key "
                             "WHERE m.food_id=:b_f AND m.status='ACTIVE' AND m.source_code='instagram_graph' AND i.published_at>=:b_s "
                             "AND i.published_at<:b_e", {'b_f': food_id, 'b_s': start, 'b_e': stop})
            co = _rows(t, "SELECT o.food_id, count(DISTINCT m.item_key) AS n FROM food_mentions m JOIN source_items i ON i.item_key=m.item_key "
                          "JOIN food_mentions o ON o.item_key=m.item_key AND o.food_id<>m.food_id AND o.status='ACTIVE' "
                          "WHERE m.food_id=:b_f AND m.status='ACTIVE' AND m.source_code='instagram_graph' AND i.published_at>=:b_s "
                          "AND i.published_at<:b_e GROUP BY o.food_id", {'b_f': food_id, 'b_s': start, 'b_e': stop})
            shared = t.scalar("SELECT count(DISTINCT m.item_key) n FROM food_mentions m JOIN source_items i ON i.item_key=m.item_key "
                              "WHERE m.food_id=:b_f AND m.status='ACTIVE' AND m.source_code='instagram_graph' AND i.published_at>=:b_s "
                              "AND i.published_at<:b_e AND EXISTS (SELECT 1 FROM food_mentions o WHERE o.item_key=m.item_key "
                              "AND o.food_id<>m.food_id AND o.status='ACTIVE')", {'b_f': food_id, 'b_s': start, 'b_e': stop})
    except Exception:
        return None
    total = int(total or 0)
    if total < v['brand_min_posts']:
        return {'basis': None, 'posts_7d': total, 'with_other_food_share': None, 'top_foods': []}
    share = round(int(shared or 0) / total, 2)
    top = sorted(((int(r['n']), r['food_id']) for r in co if r['food_id'] in names), reverse=True)[:3]
    return {'basis': 'PRODUCT_DRIVEN' if share >= v['brand_product_share'] else 'BRAND_ITSELF', 'posts_7d': total,
            'with_other_food_share': share, 'top_foods': [{'food_id': f, 'name': names[f], 'posts': n} for n, f in top]}


def load_context(store, analytics, settings, food_id, end):
    """Natural evidence of one food for diffusion and recency: press title mentions (full-panel days only) and Google
    Trends RSS (B8 timeline). Never part of the series."""
    from .trend_scoring import FoodScorer, series_from_timeline
    ctx = {'press': {}, 'press_observed': set(), 'outlets': {}, 'rss': {}, 'rss_observed': set(), 'evidence_times': []}
    try:
        press = FoodScorer(store, analytics, settings)._press_series(food_id, end)
        ctx['press'] = {d: v for d, (v, _) in press.days.items()}
        ctx['press_observed'] = set(press.days)
        ctx['outlets'] = {d: set(o) for d, o in (getattr(press, 'outlets', {}) or {}).items()}
        if press.last_at:
            ctx['evidence_times'].append(aware(press.last_at))
    except Exception:
        pass
    if analytics is not None:
        try:
            tl = analytics.timeline(food_id, 45, end)
            for entry in tl['series']:
                if entry.get('source_code') == 'google_trends_rss' and entry.get('points'):
                    rss = series_from_timeline(entry['points'], 'google_trends_rss')
                    ctx['rss'] = {d: v for d, (v, _) in rss.days.items()}
                    ctx['rss_observed'] = set(rss.days)
                    for d, v in ctx['rss'].items():
                        if v > 0:
                            ctx['evidence_times'].append(day_bounds(d)[1] - timedelta(seconds=1))
        except Exception:
            pass
    return ctx


# ---------------------------------------------------------------- the worker step

class TrendV2:
    """Evaluates every approved food once per completed KST day (after grace_hours, so late reads of the day are in),
    advances its lifecycle and public status and writes the public snapshot. Idempotent and restart-safe: a (food, day)
    row is written once, with the state it produced, in one transaction."""

    def __init__(self, store, analytics, settings):
        self.store, self.analytics, self.settings = store, analytics, settings
        self.kinds = {}

    def foods(self):
        """Approved (VERIFIED) foods: food_id, canonical name."""
        try:
            with self.store.tx() as t:
                rows = [dict(r) for r in t.rows("SELECT food_id, canonical_name, entity_kind FROM food_entities WHERE status='ACTIVE'")]
        except Exception:
            return {}
        self.kinds = {r['food_id']: r['entity_kind'] for r in rows}
        return {r['food_id']: r['canonical_name'] for r in rows}

    def _state(self, t, food_id):
        return t.one('SELECT * FROM tr_food_state WHERE food_id=:b_f', {'b_f': food_id}, 'tr_food_state')

    def run(self, now=None):
        s = self.settings.load()
        v, L = s['v2'], s['v2_lifecycle']
        if L.get('mode') == 'OFF':
            return {'skipped': 'mode_off'}
        now = now or self.store.now()
        last_final = kst_day(now - timedelta(hours=v['grace_hours'])) - timedelta(days=1)
        horizon = last_final - timedelta(days=v['backfill_days'])
        since = day_bounds(horizon - timedelta(days=30))[0]
        foods = self.foods()
        obs = load_observations(self.store, since)
        trace = settings_trace(self.store, s)
        waiting = pending_entity_foods(self.store, now)
        types = entity_types(self.store, {f: self.kinds.get(f) for f in foods})
        # trend-v2.3 A: the background, read back to the Instagram retention (older days have no background to compare)
        from .contracts import SOURCES
        keep = int(SOURCES['instagram_graph']['policy']['retention_days'] or 30)
        horizon_bg = kst_day(now) - timedelta(days=keep - 1)
        background, observed = load_background(self.store, day_bounds(horizon_bg)[0])
        counts = defaultdict(int)
        for fid, name in sorted(foods.items()):
            if fid in waiting:
                counts['waiting_entity_changes'] += 1
                continue
            data = obs.get(fid) or {'runs': [], 'posts': []}
            with self.store.tx() as t:
                row = self._state(t, fid)
            first_obs = min((kst_day(r['observed_at']) for r in data['runs'] if r['observed_at']), default=None)
            if row is None and first_obs is None:
                counts['not_observed_yet'] += 1
                continue
            # a state written by another policy version is replayed from the start under this one (trend-v2.1, 2026-12-15): the
            # earlier version's day rows, snapshots and events stay as they were (tr_food_days is keyed by policy_version)
            replay = row is not None and row.get('policy_version') != POLICY_VERSION
            if replay and first_obs is None:
                counts['not_observed_yet'] += 1
                continue
            done = row['last_day_key'] if row and not replay else None
            start = (datetime.strptime(done, '%Y-%m-%d').date() + timedelta(days=1)) if done else max(first_obs, horizon)
            if start > last_final:
                counts['up_to_date'] += 1
                continue
            all_days = [start - timedelta(days=30) + timedelta(days=i) for i in range((last_final - start).days + 31)]
            days_map = protocol_days(data['runs'], data['posts'], all_days)
            ctx = load_context(self.store, self.analytics, s, fid, last_final)
            post_times = sorted(p[1] for p in data['posts'] if p[1] is not None)
            state = (row['state_json'] if isinstance(row['state_json'], dict) else json.loads(row['state_json'])) if row and not replay else new_state()
            counts['replayed'] += 1 if replay else 0
            bg = background.get(fid) or ({'days': {}} if observed is not None else None)
            d = start
            while d <= last_final:
                ev = evaluate_day(days_map, d, ctx, post_times, s, verified=True, bg=bg, observed=observed, horizon=horizon_bg,
                                  entity_type=types.get(fid, 'FOOD'))
                ev['max_read_posts'] = max_read_posts(data['runs'], data['posts'], d)
                state, events = advance(state, ev, s)
                ev['rising_basis'] = 'GROWTH' if ev['rising'] else 'NEW_INTEREST' if state['public_status'] == 'RISING' else None
                ev['sustained_basis'] = ('EARLY' if ev['components'].get('popularity') is None else 'SEVEN_DAY') if state['sustained'] else None
                ev.update(lifecycle=state['lifecycle'], public_status=state['public_status'], sustained=state['sustained'],
                          episode_no=state['episode_no'], backfilled=(now - day_bounds(d)[1]) > timedelta(hours=v['grace_hours'] + 24),
                          settings=trace)
                self._write_day(fid, name, d, ev, state, events, now, s)
                counts['days'] += 1
                counts['events'] += len(events)
                d += timedelta(days=1)
            counts['foods'] += 1
        snap = self.snapshot(now, foods)
        return dict(counts, last_final_day=last_final.isoformat(), snapshot=snap)

    def _write_day(self, fid, name, d, ev, state, events, now, s):
        key = d.isoformat()
        c = ev['components']
        with self.store.tx() as t:
            inserted = t.insert_ignore('tr_food_days', dict(
                food_id=fid, day_key=key, policy_version=POLICY_VERSION, evaluated_at=now, day_state=ev['day_state'], posts=ev['posts'],
                posts_7d=ev['posts_7d'], popularity=c['popularity'], growth=c['growth'], acceleration=c['acceleration'],
                diffusion=c['diffusion'], recency=c['recency'], sustain=c['sustain'], detection=c['detection'], tracking=c['tracking'],
                rising=1 if ev['rising'] else 0, lifecycle=state['lifecycle'], public_status=state['public_status'],
                episode_no=state['episode_no'], components_json=_jsonable(ev)))
            if not inserted:
                return   # evaluated by an earlier (interrupted) cycle: the state row was written with it
            old = self._state(t, fid)
            cad = cadence_seconds(state['lifecycle'], s)
            values = dict(food_name=name, lifecycle=state['lifecycle'], public_status=state['public_status'],
                          sustained=1 if state['sustained'] else 0, episode_no=state['episode_no'], last_day_key=key,
                          cadence_seconds=cad, state_json=state, policy_version=POLICY_VERSION, updated_at=now)
            if old:
                changed = old['lifecycle'] != state['lifecycle']
                values.update(revision=old['revision'] + 1, lifecycle_since=now if changed else old['lifecycle_since'])
                t.update('tr_food_state', {'food_id': fid}, values)
            else:
                t.insert('tr_food_state', dict(values, food_id=fid, verification='VERIFIED', lifecycle_since=now, revision=1, created_at=now))
                t.insert('tr_food_episodes', dict(episode_id=new_id('TREP'), food_id=fid, episode_no=1, started_day=key, ended_day=None,
                                                  start_reason='FIRST_EVALUATION', end_reason=None, created_at=now, updated_at=now))
            for e in events:
                self.store.event(t, 'FOOD', fid, 'V2_' + e['axis'], ACTOR, e['reason'], from_state=_s(e['from']), to_state=_s(e['to']),
                                 details={'day': key, 'policy': POLICY_VERSION})
                if e['axis'] == 'LIFECYCLE' and e['to'] == 'DORMANT':
                    t.execute("UPDATE tr_food_episodes SET ended_day=:b_d, end_reason=:b_r, updated_at=:b_n "
                              "WHERE food_id=:b_f AND ended_day IS NULL", {'b_d': key, 'b_r': e['reason'], 'b_n': now, 'b_f': fid})
                if e['axis'] == 'EPISODE':
                    t.insert('tr_food_episodes', dict(episode_id=new_id('TREP'), food_id=fid, episode_no=e['to'], started_day=key,
                                                      ended_day=None, start_reason=e['reason'], end_reason=None, created_at=now, updated_at=now))

    def _sparkline(self, t, fid, end_key, n=7):
        rows = {r['day_key']: r for r in t.rows("SELECT day_key, day_state, posts FROM tr_food_days WHERE food_id=:b_f AND policy_version=:b_p "
                                                "AND day_key<=:b_e", {'b_f': fid, 'b_p': POLICY_VERSION, 'b_e': end_key}, 'tr_food_days')}
        end = datetime.strptime(end_key, '%Y-%m-%d').date()
        out = []
        for i in range(n - 1, -1, -1):
            k = (end - timedelta(days=i)).isoformat()
            r = rows.get(k)
            out.append({'date': k, 'value': r['posts'] if r and r['day_state'] == 'COMPLETE' else None,
                        'state': r['day_state'] if r else 'NOT_OBSERVED'})
        return out

    def snapshot(self, now, foods=None):
        """The public lists from the latest evaluated day of every verified food (one snapshot; written only when it differs
        from the last one)."""
        foods = foods if foods is not None else self.foods()
        v = self.settings.load()['v2']
        types = entity_types(self.store, {f: self.kinds.get(f) for f in foods})
        with self.store.tx() as t:
            keys = [r['last_day_key'] for r in t.rows('SELECT food_id, last_day_key FROM tr_food_state', table='tr_food_state')
                    if r['food_id'] in foods]
        end = datetime.strptime(max(keys), '%Y-%m-%d').date() if keys else None
        contexts = {f: brand_context(self.store, f, end, v, foods) for f in foods if types.get(f) in BRAND_STORE} if end else {}
        with self.store.tx() as t:
            states = {r['food_id']: r for r in t.rows('SELECT * FROM tr_food_state', table='tr_food_state') if r['food_id'] in foods}
            if not states:
                as_of = None
            else:
                as_of = max(r['last_day_key'] for r in states.values())
            items = []
            for fid, st in sorted(states.items()):
                day = t.one('SELECT * FROM tr_food_days WHERE food_id=:b_f AND day_key=:b_d AND policy_version=:b_p',
                            {'b_f': fid, 'b_d': as_of, 'b_p': POLICY_VERSION}, 'tr_food_days')
                et = types.get(fid, 'FOOD')
                if day is None:   # not evaluated for the snapshot's day: unknown, never last week's status
                    items.append({'food_id': fid, 'name': foods[fid], 'public_status': 'UNKNOWN', 'components': {}, 'lifecycle': st['lifecycle'],
                                  'entity_type': et})
                    continue
                ev = day['components_json'] or {}
                g = (ev.get('info') or {}).get('growth') or {}
                items.append({'food_id': fid, 'name': foods[fid], 'public_status': day['public_status'], 'lifecycle': day['lifecycle'],
                              'entity_type': et,
                              'brand_context': contexts.get(fid),
                              'components': {k: (ev.get('components') or {}).get(k) for k in COMPONENTS + ('detection', 'tracking', 'popularity_new',
                                                                                                          'detection_new', 'rising_score')},
                              'surge_windows': (((ev.get('info') or {}).get('surge') or {}).get('fired')) or None,
                              'rising_basis': ev.get('rising_basis'), 'sustained_basis': ev.get('sustained_basis'),
                              'posts_recent': (((ev.get('info') or {}).get('popularity_new') or {}).get('posts_sum')),
                              'posts_7d': day['posts_7d'], 'estimated_7d': ((ev.get('info') or {}).get('popularity') or {}).get('estimated'),
                              'growth_rate': g.get('rate'), 'recent_72h': g.get('recent_72h'), 'previous_72h': g.get('previous_72h'),
                              'sparkline': self._sparkline(t, fid, as_of)})
            last = t.one('SELECT * FROM tr_top_snapshots ORDER BY calculated_at DESC' + t.limit(1), table='tr_top_snapshots')
            # rank change is against the last snapshot of an EARLIER day; a re-run of the same day keeps that comparison
            lp = (last or {}).get('payload_json') or {}
            if last and last['as_of_day'] != as_of:
                previous = {name: {it['food_id']: it['rank'] for it in (lp.get(name) or {}).get('items') or []} for name in ('rising', 'sustained')}
                previous_day = last['as_of_day']
            else:
                previous, previous_day = lp.get('previous_ranks') or {}, lp.get('previous_as_of_day')
            lists = build_lists(items, previous, max_brand_store=v['rising_max_brand_store'])
            payload = {'policy_version': POLICY_VERSION, 'as_of_day': as_of, 'foods_evaluated': len(items),
                       'previous_ranks': previous, 'previous_as_of_day': previous_day, **lists}
            key = digest(json.dumps(_jsonable(payload), sort_keys=True, ensure_ascii=False))
            if last and last['snapshot_key'] == key:
                return {'snapshot_id': last['snapshot_id'], 'unchanged': True, 'as_of_day': as_of}
            sid = new_id('TRTOP')
            t.insert('tr_top_snapshots', dict(snapshot_id=sid, snapshot_key=key, as_of_day=as_of, calculated_at=now, policy_version=POLICY_VERSION,
                                              payload_json=_jsonable(payload)))
        return {'snapshot_id': sid, 'unchanged': False, 'as_of_day': as_of,
                'rising': lists['rising']['status'], 'sustained': lists['sustained']['status']}


def _s(v):
    return None if v is None else str(v)


def _jsonable(v):
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in (sorted(v) if isinstance(v, set) else v)]
    if isinstance(v, datetime):
        return v.isoformat()
    if hasattr(v, 'isoformat'):
        return v.isoformat()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


# ---------------------------------------------------------------- readers for the API and the admin

def latest_snapshot(store):
    try:
        with store.tx() as t:
            return t.one('SELECT * FROM tr_top_snapshots ORDER BY calculated_at DESC' + t.limit(1), table='tr_top_snapshots')
    except Exception:
        return None


def food_cadence(read_one, food_id, default_seconds):
    """The interval the core scheduler uses for a food's next search: the lifecycle's (COOLING / DORMANT, written only when
    v2_lifecycle.mode is ON) when longer than the target's own, else the target's. Any failure reading the trend table keeps
    the target's interval (the core never depends on the trend tables)."""
    try:
        row = read_one(food_id)
    except Exception:
        return default_seconds
    sec = (row or {}).get('cadence_seconds')
    try:
        sec = int(sec) if sec is not None else None
    except (TypeError, ValueError):
        sec = None
    return max(default_seconds, sec) if sec else default_seconds
