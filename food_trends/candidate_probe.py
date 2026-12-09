"""Limited active tracking of new candidates (top-level request §7, 2026-12-09): the rule-only choice of which unapproved
names would get their own Instagram hashtag search inside the existing free budget, and when one would stop.

What exists today: the Instagram collector searches the hashtags of approved foods only (tracking_targets need an approved
food); a candidate is observed automatically (simple-v1 OBSERVE / RANK, every cycle, no admin) but nothing is collected for
it by name. Searching a candidate's hashtag before approval needs the collector to take a candidate (a term, not a food)
and the owner's decision, since it spends the shared 7-day budget (30 unique hashtags per account, soft limit 28,
IG_SOFT_LIMIT) for names nobody approved. Until then this module runs in SHADOW: it records what it would search, so the
selection, the budget and the stop rule are measured on production data (12-15 / 12-22) before anything is spent.

Selection (no LLM, no admin): candidates of the semantic new-discovery list (public, or its shadow while
simple.semantic_public is off) -- specific names with >= 3 own mentions in 7 days -- names found independently of the
approved foods (press, the trending feed) first, then by own score; at most candidate_probe.max_probes, and only while
the approved foods' tracking keeps candidate_probe.min_free_hashtags of the soft limit free.
Stop: a selected name that leaves the list (its own mentions fell below 3 in 7 days, it was merged, excluded or approved)
is released; a released name may be selected again later.
"""
from datetime import timedelta

IG_SOFT_LIMIT = 28
MODE = 'SHADOW'


def _active_targets(store):
    try:
        with store.tx() as t:
            return int(t.scalar("SELECT count(*) n FROM tracking_targets WHERE source_id='instagram_graph' AND status='ACTIVE'") or 0)
    except Exception:   # no core tables (an isolated trend store): the budget is unknown
        return None


def plan(store, lists, shadow, now, s):
    from .trend_ranking import _path
    cfg = s.get('candidate_probe') or {}
    max_probes = int(cfg.get('max_probes', 3))
    reserve = int(cfg.get('min_free_hashtags', 6))
    source = lists.get('new_candidates') if 'new_candidates' not in shadow else shadow['new_candidates']
    semantic = 'new_candidates' in shadow or (s.get('simple') or {}).get('semantic_public')
    items = []
    for r, score in source or ():
        parts = (r.get('info') or {}).get('discovery_parts') or {}
        if r.get('subject_kind') != 'TERM' or (semantic and (parts.get('semantic') or {}).get('decision') != 'KEEP'):
            continue
        items.append((0 if _path(parts) == 'INDEPENDENT' else 1, -score, r['subject_name'], r['subject_id'], _path(parts), score))
    items.sort()
    active = _active_targets(store)
    free = None if active is None else max(0, IG_SOFT_LIMIT - reserve - active)
    room = max_probes if free is None else min(max_probes, free)
    chosen = items[:room]
    out = {'mode': MODE, 'budget': {'soft_limit': IG_SOFT_LIMIT, 'reserve': reserve, 'active_targets': active, 'free_for_probes': free},
           'eligible': len(items), 'selected': [{'term_id': x[3], 'path': x[4], 'score': round(x[5], 1)} for x in chosen],
           'waiting': max(0, len(items) - len(chosen)), 'events': {}}
    ids = {x[3] for x in chosen}
    eligible = {x[3] for x in items}
    with store.tx() as t:
        last = {}
        for e in t.rows("SELECT subject_id, action FROM tr_events WHERE subject_kind='TERM' AND action IN ('PROBE_SELECTED','PROBE_RELEASED') "
                        "AND occurred_at>=:b_c ORDER BY occurred_at", {'b_c': now - timedelta(days=30)}, 'tr_events'):
            last[e['subject_id']] = e['action']
        for x in chosen:
            if last.get(x[3]) != 'PROBE_SELECTED':
                store.event(t, 'TERM', x[3], 'PROBE_SELECTED', 'candidate-probe', MODE,
                            details={'path': x[4], 'score': round(x[5], 1), 'mode': MODE, 'free_for_probes': free})
                out['events']['selected'] = out['events'].get('selected', 0) + 1
        for tid, action in last.items():
            if action == 'PROBE_SELECTED' and tid not in ids:
                why = 'NOT_ON_LIST' if tid not in eligible else 'BUDGET_OR_PRIORITY'
                store.event(t, 'TERM', tid, 'PROBE_RELEASED', 'candidate-probe', why, details={'mode': MODE})
                out['events']['released'] = out['events'].get('released', 0) + 1
    return out
