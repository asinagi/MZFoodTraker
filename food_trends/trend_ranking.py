"""TREND-UPGRADE Rankings (request 1 §7): separate lists, each from one score, with the previous rank and the movement.

  popular        approved foods by popularity (one shared basis for all; never independent 0-100 indices)
  rising         approved foods by growth (momentum); a limited baseline gives no rank
  trend          approved foods by the six-part trend score (only where every part exists)
  sustained      lifecycle SUSTAINED by persistence
  resurgent      lifecycle RESURGENT by growth
  market         식품안전나라 market expansion (product reports; not consumer interest)
  new_candidates semantic-rules-v1 (2026-12-09, settings simple.semantic_public; public since 2026-12-10, a service decision
                 on production data, its pre-registered selection rule not evaluated): specific new food entities -- the rule-only
                 semantic refinement (semantic_refine) keeps the name as a subject of its own (KEEP: not an everyday name, a
                 part of a longer name, a brand beside its product, a homonym or a place) -- with >= 3 of their own
                 independent mentions in 7 days, by the simple-v1 score of its own mentions, or its own popularity while its
                 momentum is unknown (a brand-new name: 2026-12-10). No momentum floor and no long-term growth: a new
                 specific name is a discovery while it is mentioned (request §7).
                 simple-v1 (2026-12-08, the public list while simple.semantic_public is off): food-related names whose mentions are rising
                 now (simple_trend tier RANK: strict rule relevance, >= 3 independent mentions in 7 days, mention momentum
                 above 50), by 0.5 mention popularity + 0.5 mention momentum. Rule judgement and admin decisions only, no
                 LLM output, no long-term baseline and no approval needed; an everyday dish, a food brand or a food store
                 may be on it.
                 With simple.public_lists off: the legacy list, candidate names by the long-term discovery score (7 d vs
                 23 d growth needed). Either way built from this service's own rule judgement and scores only: the LLM
                 verdict stays admin-side while the NVIDIA trial terms allow evaluation use only (switch
                 TREND_LLM_OUTPUT_PUBLIC=true once a provider permits it); never mixed into the food lists.
  early_candidates (v2) the same candidates by the Early Discovery Score, which needs no baseline: names that appeared in
                 the last days with independent documents. Not a trend ranking and not an approval; the same rule-only
                 eligibility as new_candidates plus the high-recall noise filter.
  candidate_rising   (semantic-rules-v2, 2026-12-09, with simple.semantic_public only) names that are not approved foods whose
                 own mentions are rising: a specific name (KEEP), or an everyday name, ingredient or brand (GENERIC) with
                 interest of its own (its mentions outside the approved foods' Instagram searches), >= 3 own mentions in 7
                 days and a confirmed rise (since 2026-12-11: simple_trend.rise_view RISING, read without the candidate
                 probes' own searches, with enough mentions on both sides; an increase on a handful of mentions is an early
                 signal and stays off this list); by its momentum (simple_trend.candidate_value)
  candidate_popular  the same names by own popularity (a specific name without a rise is on it too), read without the
                 candidate probes' own searches since 2026-12-11 (a searched name is not lifted by being searched)
  Every candidate item carries its rise (status, reason, the window's counts) so a screen can tell a confirmed rise, an
  early signal and no rise apart.
  With simple.semantic_public off these two are empty and new_candidates is simple-v1: the semantic lists are then
  computed as a shadow, and only their first entries are recorded (discovery ledger, below).
  candidate_tracked  (probe-v1, round 4, 2026-12-09) the names the service is actively searching on Instagram right now
                 (candidate_probe: rule-chosen, no admin, at most 5 with rotation since 2026-12-10), by their own posts in the last 24 hours (log scale, 1,000
                 a day = 100). Their observation (posts by day, complete days, own growth, sufficiency) is the item's
                 active_tracking; a name being searched is not a trend and not an approved food. Every candidate list item
                 carries the same active_tracking (null when the name is not searched), so a list name links to its collected data.

Discovery ledger (2026-12-09, forward validation): the first time a candidate enters a candidate list (public, or the
shadow semantic lists) within 90 days, one tr_events row (subject TERM, action DISCOVERY, reason = the list, details =
rank, score, own and total mentions, sources, momentum, the path: independent sources or only the approved foods'
Instagram searches, and whether the list is public). The rows are what the 12-15 / 12-22 measurement reads.
Foods whose automatic or manual approval was revoked are left out of every list.
"""
import os
from datetime import datetime, timedelta

from . import simple_trend
from .llm_client import llm_output_public
from .trend_settings import ALGORITHM_VERSION
from .trend_store import new_id

SEMANTIC_VERSION = 'semantic-rules-v2'   # new_candidates by simple_trend.semantic_entry (semantic_refine.VERSION)

TYPES = ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates', 'early_candidates',
         'candidate_rising', 'candidate_popular', 'candidate_tracked')
PROBE_VERSION = 'probe-v1'   # candidate_tracked (candidate_probe.VERSION)
CANDIDATE_LISTS = ('new_candidates', 'early_candidates', 'candidate_rising', 'candidate_popular')
SEMANTIC_LISTS = ('new_candidates', 'candidate_rising', 'candidate_popular')
LIMIT = 30


def _truthy(v):
    return str(v or '').strip().lower() == 'true'


def _entries(food_rows, term_rows, s, environ, revoked):
    foods = [r for r in food_rows if r['subject_id'] not in revoked]
    c = lambda r, k: r['components'].get(k)  # noqa: E731
    lists = {
        'popular': [(r, c(r, 'popularity')) for r in foods if c(r, 'popularity') is not None],
        # rising = an increase was observed (growth above 50 = no change; 2026-12-09, request §7): a falling food is on
        # popular, never on rising
        'rising': [(r, c(r, 'growth')) for r in foods if c(r, 'growth') is not None and c(r, 'growth') > 50
                   and (r['info'].get('growth') or {}).get('bound') in ('EXACT', 'LOWER')],
        'trend': [(r, c(r, 'trend_score')) for r in foods if c(r, 'trend_score') is not None],
        'sustained': [(r, c(r, 'persistence')) for r in foods if r['lifecycle'] == 'SUSTAINED' and c(r, 'persistence') is not None],
        'resurgent': [(r, c(r, 'growth')) for r in foods if r['lifecycle'] == 'RESURGENT' and c(r, 'growth') is not None],
        'market': [(r, c(r, 'market_expansion')) for r in foods if c(r, 'market_expansion') is not None],
    }
    public_llm = llm_output_public(environ or os.environ)   # the switch, and only where the provider's terms allow public use
    entry = s['rank_entry']
    ss = simple_trend.settings_of(s)
    semantic_public = ss['semantic'] and ss['semantic_public']
    cands, early, simple = [], [], []
    rising, popular = [], []
    for r in term_rows:
        info = r['info']
        parts = info.get('discovery_parts') or {}
        entry_simple = simple_trend.public_entry(parts, use_llm=public_llm, s=s)
        if entry_simple is not None:
            own = simple_trend.entry_value((parts.get('semantic') or {}).get('own'))
            simple.append((r, own if semantic_public and own is not None and not public_llm else entry_simple['score']))
        if semantic_public and _candidate_ok(parts):
            for kind, out in (('rising', rising), ('popular', popular)):
                v = simple_trend.candidate_value(parts, kind, s)
                if v is not None:
                    out.append((r, v))
        if info.get('simple_only'):
            continue   # a food brand or store row: the simple list only
        # Rule-only path: a known name (an everyday dish by itself, or a name the public food lexicon lists as a food) is common,
        # not new (request §8); the LLM and admin paths still decide on it.
        known = parts.get('generic') or parts.get('lexicon') not in (None, 'BRAND')
        rule_ok = (info.get('term_class') in ('FOOD', 'FOOD_PRODUCT') and not known
                   and (r['components'].get('rule_confidence') or 0) >= s['watchlist']['min_food_confidence'])
        llm_ok = public_llm and info.get('state') in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL')
        enough = (parts.get('clusters') or 0) >= entry['min_documents'] - 1
        if (rule_ok or llm_ok) and r['components'].get('discovery_score') is not None and enough:
            cands.append((r, r['components']['discovery_score']))
        if (rule_ok or llm_ok) and r['components'].get('early_discovery_score') is not None and enough and \
                (parts.get('filter') or {}).get('high_recall', True):
            early.append((r, r['components']['early_discovery_score']))
    lists['new_candidates'] = simple if ss['public_lists'] else cands
    lists['early_candidates'] = early
    lists['candidate_rising'] = rising
    lists['candidate_popular'] = popular
    return lists


def _candidate_ok(parts):
    """A candidate list row: not merged into another name of its entity, not a food store or an approved name."""
    simple = parts.get('simple') or {}
    return not simple.get('merged_into') and simple.get('type') not in ('STORE', 'APPROVED_FOOD', 'ADMIN_REJECTED')


def list_version(rank_type, s):
    """The algorithm a list's rows were ranked by (tr_rank_history.algorithm_version)."""
    ss = simple_trend.settings_of(s)
    if rank_type == 'candidate_tracked':
        return PROBE_VERSION
    if rank_type in ('candidate_rising', 'candidate_popular'):
        return SEMANTIC_VERSION
    if rank_type == 'new_candidates' and ss['public_lists']:
        return SEMANTIC_VERSION if ss['semantic'] and ss['semantic_public'] else simple_trend.VERSION
    return ALGORITHM_VERSION


def shadow_lists(term_rows, s, environ=None):
    """The semantic lists as they would be with simple.semantic_public on (forward validation of the switch); {} when it is
    already on or the semantic records are off."""
    ss = simple_trend.settings_of(s)
    if not ss['semantic'] or ss['semantic_public'] or not ss['public_lists']:
        return {}
    on = dict(s, simple=dict(s.get('simple') or {}, semantic_public=True))
    got = _entries([], term_rows, on, environ, set())
    return {k: got[k] for k in SEMANTIC_LISTS}


def _path(parts):
    """How a candidate was found: INDEPENDENT (press, the trending feed or a product report named it in 7 days),
    APPROVED_FOOD_INSTAGRAM (only Instagram co-tags, found by an approved food's search: discovery that depends on the approved
    foods) or PROBE_COTAG (only Instagram co-tags found by a candidate probe's own search, round 4: the loop beyond the approved
    foods)."""
    simple = parts.get('simple') or {}
    sources = simple.get('sources_7d') or parts.get('sources') or []
    if any(str(x).startswith('press_') or x in ('google_trends_rss', 'foodsafety_reports', 'trends_explore_related') for x in sources):
        return 'INDEPENDENT'
    if 'instagram_cotag' in sources:
        return 'PROBE_COTAG' if simple.get('ig_found_by') == 'PROBES' else 'APPROVED_FOOD_INSTAGRAM'
    return 'OTHER'


def ledger(store, lists, shadow, now, s):
    """The discovery ledger: one DISCOVERY event the first time (in 90 days) a term enters a candidate list, public or shadow
    (reason 'new_candidates' or 'shadow:new_candidates'). Returns {list: new entries}."""
    # candidate_rising holds confirmed rises only since 2026-12-11 (simple_trend.rise_view): its entries are recorded under
    # their own reason, so a name that entered under the earlier rule (momentum > 50 on any count) is recorded again when its
    # rise is first confirmed, and the timeline's first_rising_at reads these only
    wanted = [(LEDGER_REASON.get(k, k), False, lists.get(k) or []) for k in CANDIDATE_LISTS] + \
        [('shadow:' + k, True, v) for k, v in shadow.items()]
    if not any(items for _, _, items in wanted):
        return {}
    out = {}
    with store.tx() as t:
        seen = {(r['subject_id'], r['reason']) for r in t.rows(
            "SELECT subject_id, reason FROM tr_events WHERE subject_kind='TERM' AND action='DISCOVERY' AND occurred_at>=:b_c",
            {'b_c': now - timedelta(days=90)}, 'tr_events')}
        for name, is_shadow, items in wanted:
            items = sorted(items, key=lambda x: (-x[1], x[0]['subject_name']))[:LIMIT]
            for n, (r, score) in enumerate(items, start=1):
                if r['subject_kind'] != 'TERM' or (r['subject_id'], name) in seen:
                    continue
                parts = (r['info'] or {}).get('discovery_parts') or {}
                simple, sem = parts.get('simple') or {}, parts.get('semantic') or {}
                store.event(t, 'TERM', r['subject_id'], 'DISCOVERY', 'trend-ranking', name, details={
                    'list': LIST_OF_REASON.get(name, name.split(':')[-1]), 'public': not is_shadow, 'rank': n, 'score': round(score, 1),
                    'algorithm_version': SEMANTIC_VERSION if is_shadow else list_version(LIST_OF_REASON.get(name, name), s),
                    'rise': ((sem.get('own') or {}).get('rise') or {}).get('status'),
                    'mentions_7d': simple.get('mentions_7d'), 'momentum': simple.get('momentum'), 'sources_7d': simple.get('sources_7d'),
                    'own': sem.get('own') and {k: sem['own'].get(k) for k in ('mentions_7d', 'momentum', 'score')},
                    'decision': sem.get('decision'), 'reason': sem.get('reason') or simple.get('reason'), 'type': simple.get('type'),
                    'path': _path(parts), 'state': (r['info'] or {}).get('state')})
                seen.add((r['subject_id'], name))
                out[name] = out.get(name, 0) + 1
    return out


def tracked(store, term_rows, now):
    """(candidate_tracked items, {term_id: active_tracking}) from the probes (candidate_probe). A probe whose name is no longer
    a term row (resolved since) is shown from tr_terms."""
    import math
    from .candidate_probe import active_map, tracking_block
    try:
        probes = active_map(store, now)
    except Exception:   # no tr_probes yet (an older trend schema)
        return [], {}
    blocks = {tid: tracking_block(p, now) for tid, p in probes.items()}
    rows = {r['subject_id']: r for r in term_rows if r.get('subject_kind') == 'TERM'}
    items = []
    for tid, p in probes.items():
        if p['status'] != 'ACTIVE':
            continue
        r = rows.get(tid)
        if r is None:
            with store.tx() as t:
                term = t.one('SELECT term_id, surface_form FROM tr_terms WHERE term_id=:b_t', {'b_t': tid}, 'tr_terms')
            r = {'subject_kind': 'TERM', 'subject_id': tid, 'subject_name': term['surface_form'] if term else p['tag'], 'components': {},
                 'info': {}, 'lifecycle': 'INSUFFICIENT_DATA', 'confidence': 'INSUFFICIENT'}
        posts = (blocks[tid]['observation'] or {}).get('posts_24h') or 0
        items.append((r, round(min(100.0, 100 * math.log1p(posts) / math.log1p(1000)), 1)))
    return items, blocks


LEDGER_REASON = {'candidate_rising': 'candidate_rising_confirmed'}   # list -> ledger reason, where they differ
LIST_OF_REASON = {v: k for k, v in LEDGER_REASON.items()}
# first_rising_at: the first confirmed rise (2026-12-11 rule). Entries of candidate_rising before it (momentum > 50 on any
# number of mentions, reasons 'candidate_rising' and 'shadow:candidate_rising') stay in the ledger and are not read here.
RISING_EVENTS = ('candidate_rising_confirmed', 'candidate_rising_confirmed')


def timelines(store, term_ids, now, rising_now=()):
    """timeline_rows() in one transaction of the store."""
    with store.tx() as t:
        return timeline_rows(t, term_ids, now, rising_now)


def timeline_rows(t, term_ids, now, rising_now=()):
    """{term_id: timeline} of the candidate names on this snapshot's lists (2026-12-10, final service spec F05): when the
    service first and last saw a mention of the name in its sources (tr_evidence, excluded evidence left out; the source's
    own time: publication or post time), when it first extracted the name (tr_terms.first_seen_at), when the name first
    entered the rising candidate list (the discovery ledger, public or shadow, recorded since 2026-12-09; a name entering it
    in this snapshot: now; since 2026-12-11 only a confirmed rise, simple_trend.rise_view) and when its active Instagram
    search started (tr_probes). Stored facts only: a time nobody
    recorded is null, never estimated. No mention before the service's collection began is known, so first_observed_at
    is the first mention in the collected data, not the start of a trend."""
    ids = sorted(set(term_ids))
    out = {tid: {'first_observed_at': None, 'discovered_at': None, 'first_rising_at': None, 'tracking_started_at': None,
                 'last_observed_at': None, 'age_days': None} for tid in ids}
    from .trend_store import aware, utc
    when = lambda v: None if v is None else aware(v) if isinstance(v, datetime) else utc(v)  # noqa: E731  (an aggregate: no column type)
    iso = lambda v: when(v).isoformat() if v is not None else None  # noqa: E731
    for i in range(0, len(ids), 200):
        part = ids[i:i + 200]
        binds = {'b_t%d' % n: v for n, v in enumerate(part)}
        marks = ','.join(':' + k for k in binds)
        for r in t.rows('SELECT term_id, first_seen_at FROM tr_terms WHERE term_id IN (%s)' % marks, binds, 'tr_terms'):
            out[r['term_id']]['discovered_at'] = iso(r['first_seen_at'])
        for r in t.rows("SELECT term_id, min(observed_at) first_at, max(observed_at) last_at FROM tr_evidence WHERE term_id IN (%s) "
                        "AND status<>'EXCLUDED' GROUP BY term_id" % marks, binds, 'tr_evidence'):
            out[r['term_id']].update(first_observed_at=iso(r['first_at']), last_observed_at=iso(r['last_at']),
                                     age_days=max(0, (now - when(r['first_at'])).days) if r['first_at'] else None)
        for r in t.rows('SELECT term_id, min(selected_at) first_at FROM tr_probes WHERE term_id IN (%s) GROUP BY term_id' % marks,
                        binds, 'tr_probes'):
            out[r['term_id']]['tracking_started_at'] = iso(r['first_at'])
        rb = dict(binds, b_r0=RISING_EVENTS[0], b_r1=RISING_EVENTS[1])
        for r in t.rows("SELECT subject_id, min(occurred_at) first_at FROM tr_events WHERE subject_kind='TERM' AND action='DISCOVERY' "
                        "AND reason IN (:b_r0,:b_r1) AND subject_id IN (%s) GROUP BY subject_id" % marks, rb, 'tr_events'):
            out[r['subject_id']]['first_rising_at'] = iso(r['first_at'])
    for tid in rising_now:
        if tid in out and out[tid]['first_rising_at'] is None:
            out[tid]['first_rising_at'] = iso(now)
    return out


def snapshot(store, food_rows, term_rows, now, s, environ=None):
    """Write one snapshot of every list; returns {type: count}."""
    with store.tx() as t:
        revoked = {r['food_id'] for r in t.rows("SELECT food_id, override_json FROM tr_terms WHERE food_id IS NOT NULL AND state='REJECTED'",
                                                 table='tr_terms') if (r['override_json'] or {}).get('revoked')}
    lists = _entries(food_rows, term_rows, s, environ, revoked)
    shadow = shadow_lists(term_rows, s, environ)
    # limited active tracking (round 4): start / release probes first, so the lists show the probes of this cycle
    try:
        from .candidate_probe import manage
        probe_report = manage(store, term_rows, now, s)
    except Exception as exc:   # the probe loop never stops the lists
        probe_report = {'error': type(exc).__name__}
    # trend-v2.3: rule-based automatic approval of probed names with the A volume (no LLM output; rule_approval)
    try:
        from .rule_approval import run as rule_approve
        probe_report['rule_approval'] = rule_approve(store, term_rows, now, s)
    except Exception as exc:   # never stops the lists
        probe_report['rule_approval'] = {'error': type(exc).__name__}
    lists['candidate_tracked'], blocks = tracked(store, term_rows, now)
    for r in term_rows:
        if r.get('subject_kind') == 'TERM':
            r['components']['active_tracking'] = blocks.get(r['subject_id'])
    top = lambda items: sorted(items, key=lambda x: (-x[1], x[0]['subject_name']))[:LIMIT]  # noqa: E731
    listed = {r['subject_id'] for items in lists.values() for r, _ in top(items) if r['subject_kind'] == 'TERM'}
    rising_now = {r['subject_id'] for k in ('candidate_rising',) for r, _ in top(lists.get(k) or [])}
    rising_now |= {r['subject_id'] for r, _ in top(shadow.get('candidate_rising') or [])}
    try:
        lines = timelines(store, listed, now, rising_now)
    except Exception:   # the timeline never stops the lists
        lines = {}
    # a listed name's age is its first collected mention, not the day the service extracted it (a name re-extracted on
    # 2026-12-07 but mentioned since November is not NEW)
    from .trend_scoring import term_lifecycle
    for r in term_rows:
        line = lines.get(r['subject_id']) if r.get('subject_kind') == 'TERM' else None
        if line and line.get('age_days') is not None:
            r['lifecycle'] = term_lifecycle((r.get('info') or {}).get('discovery_parts') or {}, line['age_days'])
    snap = new_id('SNAP')
    out = {}
    with store.tx() as t:
        for rank_type, items in lists.items():
            version = list_version(rank_type, s)
            items = sorted(items, key=lambda x: (-x[1], x[0]['subject_name']))[:LIMIT]
            last = t.one('SELECT snapshot_id FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1),
                         {'b_r': rank_type})
            previous = {}
            if last:
                previous = {r['subject_id']: r['rank_no'] for r in t.rows('SELECT subject_id, rank_no FROM tr_rank_history WHERE snapshot_id=:b_s '
                                                                          'AND rank_type=:b_r', {'b_s': last['snapshot_id'], 'b_r': rank_type})}
            ever = set()
            if items:
                ever = {r['subject_id'] for r in t.rows('SELECT DISTINCT subject_id FROM tr_rank_history WHERE rank_type=:b_r AND calculated_at>=:b_c',
                                                        {'b_r': rank_type, 'b_c': now - timedelta(days=90)})}
            for n, (r, score) in enumerate(items, start=1):
                if rank_type == 'candidate_tracked' and r['subject_kind'] == 'TERM':
                    r['components']['active_tracking'] = blocks.get(r['subject_id'])
                if r['subject_kind'] == 'TERM' and r['subject_id'] in lines:
                    r['components']['timeline'] = lines[r['subject_id']]
                prev = previous.get(r['subject_id'])
                movement = ('UP' if prev > n else 'DOWN' if prev < n else 'SAME') if prev else ('RETURNING' if r['subject_id'] in ever else 'NEW')
                t.insert('tr_rank_history', dict(entry_id=new_id('RANK'), snapshot_id=snap, calculated_at=now, rank_type=rank_type,
                                                 subject_kind=r['subject_kind'], subject_id=r['subject_id'], subject_name=r['subject_name'][:1000],
                                                 rank_no=n, previous_rank=prev, rank_change=(prev - n) if prev else None, movement=movement,
                                                 score=round(score, 1), components_json={k: v for k, v in r['components'].items() if k != 'prior_peak'},
                                                 evidence_confidence=r['confidence'], lifecycle_state=r['lifecycle'],
                                                 verified=1 if r['confidence'] in ('HIGH', 'MEDIUM') else 0, algorithm_version=version))
            out[rank_type] = len(items)
    out['shadow'] = {k: len(v) for k, v in shadow.items()}
    try:
        out['discoveries'] = ledger(store, lists, shadow, now, s)
    except Exception as exc:   # the ledger never stops the lists
        out['discoveries'] = {'error': type(exc).__name__}
    out['probes'] = probe_report
    return dict(out, snapshot_id=snap)


def latest(store, rank_type, limit=20):
    """The newest snapshot of one list, for the API (no recomputation)."""
    with store.tx() as t:
        last = t.one('SELECT snapshot_id, calculated_at FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1),
                     {'b_r': rank_type}, 'tr_rank_history')
        if not last:
            return {'rank_type': rank_type, 'calculated_at': None, 'items': []}
        rows = t.rows('SELECT subject_kind, subject_id, subject_name, rank_no, previous_rank, rank_change, movement, score, components_json, '
                      'evidence_confidence, lifecycle_state, verified, algorithm_version FROM tr_rank_history WHERE snapshot_id=:b_s AND rank_type=:b_r '
                      'ORDER BY rank_no' + t.limit(limit), {'b_s': last['snapshot_id'], 'b_r': rank_type}, 'tr_rank_history')
    return {'rank_type': rank_type, 'calculated_at': last['calculated_at'].isoformat(),
            'algorithm_version': rows[0]['algorithm_version'] if rows else ALGORITHM_VERSION, 'items': rows}
