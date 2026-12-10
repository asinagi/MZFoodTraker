"""Limited active tracking of new candidates (round 4, 2026-12-09, owner decisions 1 and §2-§5 of the request): unapproved names
get their own Instagram hashtag search inside the existing free budget, chosen by rules alone (no LLM, no admin), and are
dropped again when their own observation says the search is not worth it.

The loop, each trend cycle (food_trends.trend_ranking.snapshot calls manage()):
  1. candidates: the term rows the lists already read (trend_scoring.term_rows) -- a specific food entity by the rule-only
     semantic refinement (decision KEEP), the representative of its entity, not a store, an approved or an admin-rejected
     name, a valid hashtag (letters, digits, underscore, no space), and at least one own mention in 7 days. A name needs no
     ranking and no >= 3 mentions: a launch with one or two articles is worth a look (request §4); being worth a search is
     not being a trend.
  2. order: round robin over how a name was found -- INDEPENDENT (press, the trending feed, product reports), then the approved
     foods' Instagram co-tags, then a probe's own co-tags (PROBE_COTAG) -- so independent discoveries get a share of the
     searches; inside one path new names first (first seen <= 14 days), then more own mentions, then the score.
  3. budget: the core ledger of the account's unique hashtags inside their 7-day windows (quota_usage_ledger, quota_charges);
     a name whose hashtag is already inside a window costs nothing; a new one only while the soft limit (28) less the reserve
     kept for approved foods (min_free_hashtags, the core's quota.PROBE_RESERVE_TAGS) leaves room. A release never gives a
     tag back: its window runs its 7 days. At most max_probes (core cap query_planner.PROBE_MAX = 5; 3 until 2026-12-10).
  4. the probe: one tr_probes row (status ACTIVE). The core planner (query_planner._probe_drafts, in the app's collection loop)
     plans a target-less Instagram search of it every 3 hours; the core runtime runs it under the shared quota, lease, retry
     and writer rules. DiscoveryEngine.ingest_probes reads its posts: their co-hashtags become evidence (found by the probe,
     path PROBE_COTAG: the loop of step 2) and the probe's own post counts become its observation (stats_json), kept apart
     from press mentions (a different collection scope is never added to or ranked against them).
  5. continuation: a probe is released when its name is resolved (approved, rejected, merged, excluded as not food), when
     Instagram has no such hashtag (2 searches), when after min_hours of searches it has fewer than min_posts_72h posts in 72
     hours (LOW_ACTIVITY), after max_days (MAX_DURATION), or when the switch is off. A released name waits cooldown_days.
  6. rotation (2026-12-10, final service spec F03; switch rotate): when every slot is taken and an eligible name waits that
     the budget can pay for, the longest-searched probe with a SUFFICIENT observation is released (ROTATED), one per cycle,
     and the waiting name takes the slot. SUFFICIENT (2026-12-11, scope check after the final spec): 2 x
     simple_trend.TRACKING_DAYS = 6 consecutive complete days, the two periods its name's rise compares in the search's own
     scope (3 days released a search before it could ever compare two periods); a name whose rise is RISING keeps its slot
     (until max_days), so a confirmed rise is not dropped the cycle it appears.

Events (tr_events, subject TERM): PROBE_SELECTED and PROBE_RELEASED (details carry mode LIVE, the probe, the path, the
reason), the same actions the shadow plan of round 3 recorded, so the forward measurement reads one ledger.
"""
import math
from collections import Counter
from datetime import datetime, timedelta

from .query_planner import PROBE_MAX, probe_tag
from .simple_trend import TRACKING_DAYS
from .trend_store import new_id

IG_SOFT_LIMIT = 28
VERSION = 'probe-v1'
PATH_ORDER = ('INDEPENDENT', 'APPROVED_FOOD_INSTAGRAM', 'PROBE_COTAG', 'OTHER')
RESOLVED_TYPES = ('STORE', 'APPROVED_FOOD', 'ADMIN_REJECTED')
DEFAULTS = {'enabled': True, 'max_probes': 5, 'min_free_hashtags': 6, 'min_hours': 72, 'max_days': 14, 'min_posts_72h': 3,
            'cooldown_days': 7, 'not_found_runs': 2, 'rotate': True}


def settings_of(s):
    cfg = dict(DEFAULTS, **((s or {}).get('candidate_probe') or {}))
    cfg['max_probes'] = max(0, min(PROBE_MAX, int(cfg['max_probes'])))
    cfg['min_free_hashtags'] = max(6, int(cfg['min_free_hashtags']))   # never below the core's reserve
    return cfg


def tag_of(name):
    return probe_tag(''.join(str(name or '').split()))


def _when(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))


def budget(store, now, cfg):
    """{used: set of tags inside a 7-day window, soft_limit, reserve, room}; None when the core tables are not there."""
    try:
        with store.tx() as t:
            used = {r['distinct_key'] for r in t.rows(
                "SELECT distinct_key FROM quota_usage_ledger WHERE quota_type='instagram.unique_tags' AND window_end>:b_n", {'b_n': now})}
            used |= {r['distinct_key'] for r in t.rows(
                "SELECT c.distinct_key FROM quota_charges c JOIN quota_reservations r ON r.reservation_id=c.reservation_id "
                "WHERE c.resource_code='instagram.unique_tags' AND c.cost>0 AND c.window_end>:b_n "
                "AND (r.state='ATTEMPTED' OR (r.state='RESERVED' AND r.expires_at>:b_n))", {'b_n': now})}
    except Exception:   # an isolated trend store (no core tables): the budget is unknown, nothing is started
        return None
    used.discard(None)
    reserve = cfg['min_free_hashtags']
    return {'used': used, 'soft_limit': IG_SOFT_LIMIT, 'reserve': reserve, 'room': max(0, IG_SOFT_LIMIT - reserve - len(used))}


def path_of(parts):
    from .trend_ranking import _path
    return _path(parts)


def eligibility(row):
    """(eligible, why not) of one term row for a probe."""
    info = row.get('info') or {}
    parts = info.get('discovery_parts') or {}
    sem, simple = parts.get('semantic') or {}, parts.get('simple') or {}
    if row.get('subject_kind') != 'TERM':
        return False, 'NOT_A_TERM'
    # a food brand or store row, or a name merged into an existing food; a rule-state REJECTED name the semantic record keeps
    # (a specific name the old classifier did not know) stays eligible -- an admin's rejection is simple.type ADMIN_REJECTED
    if info.get('simple_only') or info.get('state') == 'MERGED':
        return False, 'RESOLVED'
    if simple.get('type') in RESOLVED_TYPES:
        return False, 'RESOLVED'
    if simple.get('merged_into'):
        return False, 'MERGED_INTO_ENTITY'
    if sem.get('decision') != 'KEEP':
        return False, 'NOT_SPECIFIC_FOOD'
    if tag_of(row.get('subject_name')) is None:
        return False, 'NOT_A_HASHTAG'
    own = (sem.get('own') or {}).get('mentions_7d')
    if not max(own or 0, simple.get('mentions_7d') or 0):
        return False, 'NO_RECENT_EVIDENCE'
    return True, None


def _new_name(row):
    """First seen by the service at most 14 days ago (the term row's age; its lifecycle said NEW for that until 2026-12-10)."""
    age = row.get('age_days')
    return row.get('lifecycle') == 'NEW' if age is None else age <= 14


def candidates(term_rows):
    """[(path, sort key, row)] of the eligible rows."""
    out = []
    for r in term_rows or ():
        ok, _ = eligibility(r)
        if not ok:
            continue
        parts = (r.get('info') or {}).get('discovery_parts') or {}
        own = ((parts.get('semantic') or {}).get('own') or {}).get('mentions_7d') or 0
        score = ((parts.get('semantic') or {}).get('own') or {}).get('score') or (parts.get('simple') or {}).get('score') or 0
        new = _new_name(r)
        out.append((path_of(parts), (0 if new else 1, -own, -score, r['subject_name']), r))
    return out


def order(cands):
    """Round robin over PATH_ORDER (independent discoveries get a share), best first inside a path."""
    queues = {p: sorted((c for c in cands if c[0] == p), key=lambda c: c[1]) for p in PATH_ORDER}
    out = []
    while any(queues.values()):
        for p in PATH_ORDER:
            if queues[p]:
                out.append(queues[p].pop(0))
    return out


def _rising(row):
    """The name's rise is a confirmed increase (simple_trend.rise_view RISING): its search keeps the slot."""
    sem = (((row or {}).get('info') or {}).get('discovery_parts') or {}).get('semantic') or {}
    return ((sem.get('own') or {}).get('rise') or {}).get('status') == 'RISING'


def stop_reason(probe, row, now, cfg):
    """Why an active probe ends now, or None."""
    if not cfg['enabled']:
        return 'DISABLED'
    if row is not None:
        ok, why = eligibility(row)
        if not ok and why in ('RESOLVED', 'MERGED_INTO_ENTITY'):
            return 'TERM_' + why
        sem = ((row.get('info') or {}).get('discovery_parts') or {}).get('semantic') or {}
        if sem.get('decision') == 'EXCLUDE':
            return 'NOT_FOOD'
    stats = probe.get('stats_json') or {}
    if (stats.get('not_found_runs') or 0) >= cfg['not_found_runs'] and not stats.get('hashtag_found'):
        return 'HASHTAG_NOT_FOUND'
    first = stats.get('first_run_at')
    if first and (now - _when(first)).total_seconds() / 3600 >= cfg['min_hours'] and (stats.get('posts_72h') or 0) < cfg['min_posts_72h']:
        return 'LOW_ACTIVITY'
    if now - _when(probe['selected_at']) >= timedelta(days=cfg['max_days']):
        return 'MAX_DURATION'
    return None


def manage(store, term_rows, now, s):
    """One cycle of the probe loop (module docstring). Returns the report the scores step logs."""
    cfg = settings_of(s)
    rows = {r['subject_id']: r for r in term_rows or () if r.get('subject_kind') == 'TERM'}
    out = {'mode': 'LIVE' if cfg['enabled'] else 'OFF', 'version': VERSION, 'started': [], 'released': []}
    with store.tx() as t:
        active = t.rows("SELECT * FROM tr_probes WHERE status='ACTIVE' ORDER BY selected_at", table='tr_probes')
        recent = {r['term_id'] for r in t.rows("SELECT term_id FROM tr_probes WHERE status='RELEASED' AND released_at>=:b_c",
                                               {'b_c': now - timedelta(days=cfg['cooldown_days'])}, 'tr_probes')}
    def release(p, why):
        with store.tx() as t:
            t.update('tr_probes', {'probe_id': p['probe_id']}, {'status': 'RELEASED', 'released_at': now, 'release_reason': why,
                                                                'revision': p['revision'] + 1, 'updated_at': now})
            store.event(t, 'TERM', p['term_id'], 'PROBE_RELEASED', 'candidate-probe', why,
                        details={'mode': 'LIVE', 'probe_id': p['probe_id'], 'tag': p['tag'], 'stats': p.get('stats_json') or {}})
        recent.add(p['term_id'])
        out['released'].append({'probe_id': p['probe_id'], 'reason': why})

    # 5. continuation
    keep = []
    for p in active:
        why = stop_reason(p, rows.get(p['term_id']), now, cfg)
        if why is None:
            keep.append(p)
        else:
            release(p, why)
    # 1-3. selection inside the budget
    cands = order(candidates(rows.values()))
    out['eligible'] = len(cands)
    out['eligible_by_path'] = dict(Counter(c[0] for c in cands))
    room = cfg['max_probes'] - len(keep)
    b = budget(store, now, cfg) if cfg['enabled'] and (room > 0 or (room == 0 and keep and cfg['rotate'])) else None
    busy_terms = {p['term_id'] for p in keep} | recent
    busy_tags = {p['tag'] for p in keep}
    # 6. rotation (2026-12-10, final service spec F03): every slot taken and a name waiting that the budget can pay for -> the
    # longest-searched probe whose observation is SUFFICIENT (6 consecutive complete days since 2026-12-11: the two periods its
    # rise compares in its own scope) and whose name is not rising gives its slot up, one per cycle. No name holds a slot to
    # max_days while others wait, except a confirmed rise; a slot is never emptied for nobody.
    if b is not None and room == 0:
        waiting = [c for c in cands if c[2]['subject_id'] not in busy_terms and tag_of(c[2]['subject_name']) not in busy_tags
                   and (tag_of(c[2]['subject_name']) in b['used'] or b['room'] > 0)]
        done = [p for p in keep if observation(p.get('stats_json'), now)['sufficiency'] == 'SUFFICIENT' and not _rising(rows.get(p['term_id']))]
        if waiting and done:
            release(done[0], 'ROTATED')   # keep is in selected_at order
            keep.remove(done[0])
            busy_tags.discard(done[0]['tag'])
            busy_terms.add(done[0]['term_id'])
            room = 1
        else:
            b = None
    if b is not None:
        out['budget'] = {'used_tags_7d': len(b['used']), 'soft_limit': b['soft_limit'], 'reserve': b['reserve'], 'room': b['room']}
        free = b['room']
        for path, _, r in cands:
            if room <= 0:
                break
            tag = tag_of(r['subject_name'])
            if r['subject_id'] in busy_terms or tag in busy_tags:
                continue
            cost = 0 if tag in b['used'] else 1
            if cost > free:
                continue
            free -= cost
            room -= 1
            parts = (r.get('info') or {}).get('discovery_parts') or {}
            sem, simple = parts.get('semantic') or {}, parts.get('simple') or {}
            reason = {'version': VERSION, 'path': path, 'decision': sem.get('decision'), 'entity_type': sem.get('entity_type'),
                      'own_mentions_7d': (sem.get('own') or {}).get('mentions_7d'), 'mentions_7d': simple.get('mentions_7d'),
                      'sources_7d': simple.get('sources_7d'), 'new_name': _new_name(r), 'tag_cost': cost,
                      'why': 'SPECIFIC_FOOD_WORTH_A_SEARCH'}
            probe_id = new_id('PROBE')
            with store.tx() as t:
                t.insert('tr_probes', dict(probe_id=probe_id, term_id=r['subject_id'], tag=tag, status='ACTIVE', selected_at=now, released_at=None,
                                           release_reason=None, found_path=path, reason_json=reason, stats_json={}, observed_at=None,
                                           revision=1, updated_at=now))
                store.event(t, 'TERM', r['subject_id'], 'PROBE_SELECTED', 'candidate-probe', path,
                            details=dict(reason, mode='LIVE', probe_id=probe_id, tag=tag))
            busy_terms.add(r['subject_id'])
            busy_tags.add(tag)
            out['started'].append({'probe_id': probe_id, 'path': path, 'cost': cost})
        out['budget']['room_after'] = free
    out['active'] = len(keep) + len(out['started'])
    out['events'] = {'selected': len(out['started']), 'released': len(out['released'])}
    return out


def active_map(store, now, days=7):
    """{term_id: probe row} of the active probes and of those released in the last `days` (the newest per term)."""
    with store.tx() as t:
        rows = t.rows("SELECT * FROM tr_probes WHERE status='ACTIVE' OR released_at>=:b_c ORDER BY selected_at",
                      {'b_c': now - timedelta(days=days)}, 'tr_probes')
    return {r['term_id']: r for r in rows}


def tracking_block(probe, now):
    """The active_tracking object of a list item (trend_public): the probe and its own observation, or None."""
    if not probe:
        return None
    return {'status': probe['status'], 'started_at': _when(probe['selected_at']).isoformat(),
            'released_at': _when(probe['released_at']).isoformat() if probe.get('released_at') else None,
            'release_reason': probe.get('release_reason'), 'found_path': probe.get('found_path'),
            'source': 'instagram_hashtag_recent_media', 'observation': observation(probe.get('stats_json'), now)}


def consecutive_complete(stats):
    """The length of the run of consecutive complete KST days that ends at the probe's latest complete day."""
    days = sorted({str(d) for d in (stats or {}).get('complete_days') or []})
    try:
        dates = [datetime.fromisoformat(d).date() for d in days]
    except ValueError:
        return 0
    n = 1 if dates else 0
    for a, b in zip(reversed(dates[:-1]), reversed(dates)):
        if (b - a).days != 1:
            break
        n += 1
    return n


def observation(stats, now):
    """The observation block of a probe from its stats_json: counts of its own posts by publication time, how much was
    observed, and its own growth (day over day, only with two complete KST days observed). Comparable over time for the same
    hashtag only; never added to press mentions or ranked against them. SUFFICIENT: the two periods the name's rise
    compares in this search's scope (simple_trend.tracking_window: 2 x TRACKING_DAYS consecutive complete days)."""
    stats = stats or {}
    days = stats.get('posts_by_day') or {}
    complete = sorted(stats.get('complete_days') or [])
    growth = None
    if len(complete) >= 2:
        r, p = days.get(complete[-1], 0), days.get(complete[-2], 0)
        growth = round(50 + 50 * math.tanh(math.log((r + 1) / (p + 1)) / 0.7), 1)
    hours = stats.get('observed_hours') or 0
    sufficiency = 'SUFFICIENT' if consecutive_complete(stats) >= 2 * TRACKING_DAYS else 'PARTIAL' if hours >= 24 else 'INSUFFICIENT'
    return {'posts_24h': stats.get('posts_24h'), 'posts_72h': stats.get('posts_72h'), 'posts_7d': stats.get('posts_7d'),
            'daily': [{'date': d, 'posts': days[d], 'complete': d in complete} for d in sorted(days)][-8:],
            'complete_days': len(complete), 'observed_hours': round(hours, 1), 'searches': stats.get('runs_ok') or 0,
            'failed_searches': stats.get('runs_failed') or 0, 'last_observed_at': stats.get('last_run_at'),
            'hashtag_found': stats.get('hashtag_found'), 'lower_bound': bool(stats.get('limited_runs')),
            'growth': growth, 'sufficiency': sufficiency}
