"""Three evidence tracks of a candidate term, each computed only from its own data (2026-12-08 backend round, request §3).

  A search    Google Trends interest of the term itself (gt_* TERM batches: CANDIDATE_CHECK / backfill jobs, the official
              API once approved). Daily interest, short (7 vs 7 points) and long (7 vs 23) growth inside ONE batch, recent
              interest, persistence and rising related queries. Today no automated adapter runs and a manual CSV never
              links to a term (mz-cf, 2026-12-08), so the track is NOT_AVAILABLE with that reason; the data flows in with no
              user action once an adapter stores TERM batches.
  B mentions  Allowed RSS / trade-press titles, the trending-searches RSS and Instagram co-tags: independent documents per
              source, recent increase (the short-term momentum windows), document / outlet spread, long-term mention growth,
              days with NEW evidence (a one-day press-release burst is one day) and the share of the largest source.
  C market    식품안전나라 new product reports naming the term (PRODUCT_REPORT evidence): reports, makers, food types. A
              productisation signal; never a substitute for search interest or mentions, never in a trend score.

Rules: a track without data is NOT_AVAILABLE with a reason, never 0; one track's failure never blocks another (each is
computed in its own try block by the caller); nothing here changes the real approval gates. The search track's numbers
are relative to their own request (0-100 within the batch) and are never compared across terms.
"""
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

TRACKS_VERSION = 'tracks-v1'
KST = timezone(timedelta(hours=9))
MENTION_EXCLUDED = ('foodsafety_reports',)


def _kst_day(moment):
    return moment.astimezone(KST).date()


def _tanh(x, scale):
    return round(50 + 50 * math.tanh(x / scale), 1)


def _growth(recent, baseline, alpha):
    return math.log((recent + alpha) / (baseline + alpha))


# ---------------------------------------------------------------- A: search interest of the term (gt_* TERM batches)

def term_ids_with_search(db, environ=None):
    """The TERM subject ids that have at least one STORED TIME_SERIES batch of an active method (one query), or None when
    the gt schema is not there. Lets the engine skip the per-term read for the thousands of terms without one."""
    try:
        from .gt_store import GtStore
        store = GtStore(db, environ=environ)
        if not store.ready():
            return None
        out = set()
        for b in store.batches(kinds=('TIME_SERIES',)):
            out.update(s['subject_id'] for s in b.get('subjects') or () if s['subject_kind'] == 'TERM')
        return out
    except Exception:
        return None


def term_search_batches(db, term_id, environ=None):
    """search_series-shaped batches of one TERM (trend_scoring.gt_batches with subject kind TERM)."""
    from .trend_scoring import gt_batches
    return gt_batches(db, term_id, environ, subject_kind='TERM') or []


def rising_related(related_rows, names):
    """Related-query rows (GtStore.related) that concern the term: rows whose seed is the term, and RISING rows of any
    seed whose text is one of the term's names (the term rising beside a tracked food)."""
    wanted = {''.join(n.split()).casefold() for n in names if n}
    seeded, beside = [], []
    for r in related_rows or ():
        seed = ''.join(str(r.get('seed_term') or '').split()).casefold()
        text = ''.join(str(r.get('text') or '').split()).casefold()
        if seed in wanted:
            seeded.append(r)
        elif r.get('section') == 'RISING' and text in wanted:
            beside.append(r)
    return {'seed_rows': len(seeded), 'seed_rising': sum(1 for r in seeded if r.get('section') == 'RISING'),
            'rising_beside_other_seed': len(beside), 'breakout': sum(1 for r in seeded + beside if r.get('breakout')),
            'examples': [{'seed': r.get('seed_term'), 'text': r.get('text'), 'section': r.get('section'), 'value': r.get('value_text') or r.get('value')}
                         for r in (beside + seeded)[:5]]}


def search_track(batches, names, now, s, related=None, reason=None):
    """Track A from the term's own batches (newest daily batch with >= 30 points, method precedence as for foods)."""
    from .trend_scoring import search_series, window_growth
    out = {'track': 'A_search', 'available': False}
    rel = rising_related(related, names) if related is not None else None
    if rel is not None:
        out['related'] = rel
    if reason:
        out['reason'] = reason
        return out
    series = search_series(batches or [], names)
    if series is None:
        out['reason'] = 'NO_DAILY_TERM_BATCH' if batches else 'NO_TERM_BATCH'
        return out
    days = sorted(series.days)
    if not days:
        out['reason'] = 'NO_VALUES'
        return out
    end = days[-1]
    vals = [series.days[d][0] for d in days]
    alpha = s['alpha']['search']
    out.update(available=True, batch=series.note, daily_points=len(days), last_day=end.isoformat(),
               stale_days=(_kst_day(now) - end).days, weak=bool(series.note.get('weak')))
    last7 = [series.days[end - timedelta(days=i)][0] for i in range(7) if (end - timedelta(days=i)) in series.days]
    prev7 = [series.days[end - timedelta(days=7 + i)][0] for i in range(7) if (end - timedelta(days=7 + i)) in series.days]
    out['recent_interest'] = round(sum(last7) / len(last7), 1) if last7 else None
    if len(last7) >= 5 and len(prev7) >= 5:
        g = _growth(sum(last7) / len(last7), sum(prev7) / len(prev7), alpha)
        out['short_growth'] = _tanh(g, s['momentum']['scale'])
    else:
        out['short_growth'] = None
        out.setdefault('missing', {})['short_growth'] = 'NOT_ENOUGH_POINTS'
    g, info = window_growth(series, end, s, alpha)
    out['long_growth'] = _tanh(g, s['growth_scale']) if g is not None else None
    if g is None:
        out.setdefault('missing', {})['long_growth'] = info.get('reason')
    window = [series.days[end - timedelta(days=i)][0] for i in range(30) if (end - timedelta(days=i)) in series.days]
    peak = max(vals)
    out['persistence'] = round(100 * sum(1 for v in window if peak > 0 and v >= 0.2 * peak) / len(window), 1) if len(window) >= 16 else None
    if out['persistence'] is None:
        out.setdefault('missing', {})['persistence'] = 'NOT_ENOUGH_POINTS'
    return out


# ---------------------------------------------------------------- B: mentions (allowed RSS, trade press, Instagram co-tags)

def mention_track(agg, parts, now):
    """Track B from DiscoveryEngine.aggregate's events (promotional documents and product reports left out)."""
    out = {'track': 'B_mentions', 'available': False}
    if not agg:
        out['reason'] = 'NO_EVIDENCE'
        return out
    events = [(src, at, key) for src, at, key, promo in agg['events'] if not promo and src not in MENTION_EXCLUDED]
    promo = sum(1 for src, at, key, p in agg['events'] if p and src not in MENTION_EXCLUDED)
    if not events:
        out['reason'] = 'PROMO_ONLY' if promo else 'NO_MENTION'
        out['promo_mentions'] = promo
        return out
    first_of = {}
    for src, at, key in events:
        if key not in first_of or at < first_of[key][0]:
            first_of[key] = (at, src)
    week = now - timedelta(days=7)
    per_source = defaultdict(set)
    for src, at, key in events:
        if at >= week:
            per_source[src].add(key)
    docs = {k: len({key for src, at, key in events if (now - at).total_seconds() < h * 3600 and at <= now})
            for k, h in (('docs_24h', 24), ('docs_72h', 72), ('docs_7d', 168))}
    new_days = sorted({_kst_day(at) for key, (at, src) in first_of.items() if at >= week})
    total = sum(len(v) for v in per_source.values())
    top = max(per_source.items(), key=lambda kv: len(kv[1])) if per_source else None
    outlets = {o for at, o in agg.get('outlet_events', []) if at >= week}
    momentum = (parts or {}).get('momentum') or {}
    out.update(available=True, docs_31d=len(first_of), **docs, sources_7d=sorted(per_source),
               docs_by_source_7d={k: len(v) for k, v in sorted(per_source.items())}, outlets_7d=len(outlets),
               new_evidence_days_7d=len(new_days), promo_mentions=promo, mentions_31d=len(events),
               repeated_headline_share=round(1 - len(first_of) / len(events), 3) if events else None,
               top_source=top[0] if top else None, top_source_share=round(len(top[1]) / total, 3) if total else None,
               short_momentum=(parts or {}).get('short_term_momentum'), momentum_basis=momentum.get('basis'),
               momentum_missing=(momentum.get('missing') or {}).get('short_term_momentum'),
               long_growth=(parts or {}).get('growth'), long_growth_source=(parts or {}).get('growth_source'),
               first_mention_at=min(at for at, src in first_of.values()).isoformat(),
               last_mention_at=max(at for src, at, key in events).isoformat())
    return out


# ---------------------------------------------------------------- C: market expansion (식품안전나라 product reports)

def market_track(agg):
    """Track C from PRODUCT_REPORT evidence (the 식품안전나라 report files the core writes). Never interest."""
    out = {'track': 'C_market', 'available': False, 'basis': '식품안전나라 품목제조보고(신고 ≠ 판매·유행)'}
    if not agg or not agg.get('reports'):
        out['reason'] = 'NO_PRODUCT_REPORT'
        return out
    days = sorted({_kst_day(at) for src, at, key, promo in agg['events'] if src == 'foodsafety_reports'})
    out.update(available=True, reports=agg['reports'], makers=agg.get('makers') or 0, report_days=len(days),
               first_report_day=days[0].isoformat() if days else None, last_report_day=days[-1].isoformat() if days else None)
    return out


def tracks(agg, parts, now, s, search_batches=None, names=(), related=None, search_reason=None):
    """All three tracks; each computed in its own guard so a failure of one never removes the others."""
    out = {'version': TRACKS_VERSION}
    for key, fn in (('search', lambda: search_track(search_batches, names, now, s, related, search_reason)),
                    ('mentions', lambda: mention_track(agg, parts, now)),
                    ('market', lambda: market_track(agg))):
        try:
            out[key] = fn()
        except Exception as exc:   # one track's bug or data problem: recorded, the others stay
            out[key] = {'available': False, 'reason': 'ERROR:%s' % type(exc).__name__}
    out['available'] = [k for k in ('search', 'mentions', 'market') if out[k].get('available')]
    return out


# ---------------------------------------------------------------- shadow gate set for candidates without search data

def no_search_gates(term, checks, s):
    """EXPERIMENTAL gate set 'no-search-gates-v1' (request §3: a separate condition for candidates without search data,
    validated in SHADOW only; recorded beside the real gates, never applied, never a decision or a state change).

    The real semantic gates are reused as they are (LLM food confidence, primary model, trend context, ad risk, not an
    approved name, 24 h provisional). The quantity side uses track B only and asks for persistence instead of a long-term
    baseline: independent documents in 7 days, two independent sources, new evidence on two different days, no single
    source carrying most of it, and a short-term momentum that was actually measured and is not falling. Track C (product
    reports) is shown and never counts as a pass."""
    g = s['no_search_gates']
    parts = term['discovery_parts_json'] or {}
    b = (parts.get('tracks') or {}).get('mentions') or {}
    c = (parts.get('tracks') or {}).get('market') or {}
    out = {k: checks[k] for k in ('llm_food_confidence', 'llm_primary_model', 'trend_context', 'advertisement_risk', 'not_existing_food',
                                  'provisional_hours') if k in checks}
    docs, sources = b.get('docs_7d', 0), b.get('sources_7d') or []
    days, share, mom = b.get('new_evidence_days_7d', 0), b.get('top_source_share'), b.get('short_momentum')
    out['mention_track'] = {'passed': bool(b.get('available')), 'value': b.get('reason') or 'AVAILABLE'}
    out['docs_7d'] = {'passed': docs >= g['min_docs_7d'], 'value': docs}
    out['independent_sources_7d'] = {'passed': len(sources) >= g['min_sources'], 'value': sources}
    out['new_evidence_days_7d'] = {'passed': days >= g['min_new_evidence_days'], 'value': days}
    out['source_dominance'] = {'passed': share is not None and share <= g['max_top_source_share'], 'value': share}
    out['short_momentum'] = {'passed': mom is not None and mom >= g['min_momentum'],
                             'value': mom if mom is not None else b.get('momentum_missing') or 'NOT_COMPUTED'}
    failed = [k for k, v in out.items() if not v['passed']]
    return {'set': 'no-search-gates-v1', 'applied': False, 'passed': not failed, 'failed': failed, 'checks': out,
            'market_shown_only': {k: c.get(k) for k in ('available', 'reports', 'makers', 'reason') if k in c}}
