"""TREND-UPGRADE Rankings (request 1 §7): separate lists, each from one score, with the previous rank and the movement.

  popular        approved foods by popularity (one shared basis for all; never independent 0-100 indices)
  rising         approved foods by growth (momentum); a limited baseline gives no rank
  trend          approved foods by the six-part trend score (only where every part exists)
  sustained      lifecycle SUSTAINED by persistence
  resurgent      lifecycle RESURGENT by growth
  market         식품안전나라 market expansion (product reports; not consumer interest)
  new_candidates semantic-rules-v1 (2026-12-09, settings simple.semantic_public, default OFF: its pre-registered selection rule did
                 not pass on HOLDOUT, so it is computed for the admin and forward measurement only): specific new food entities -- the rule-only
                 semantic refinement (semantic_refine) keeps the name as a subject of its own (KEEP: not an everyday name, a
                 part of a longer name, a brand beside its product, a homonym or a place) -- with >= 3 of their own
                 independent mentions in 7 days and a known momentum, by the simple-v1 score. No momentum floor and no
                 long-term growth: a new specific name is a discovery while it is mentioned (request §7).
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
Foods whose automatic or manual approval was revoked are left out of every list.
"""
import os
from datetime import timedelta

from . import simple_trend
from .llm_client import llm_output_public
from .trend_settings import ALGORITHM_VERSION
from .trend_store import new_id

SEMANTIC_VERSION = 'semantic-rules-v1'   # new_candidates by simple_trend.semantic_entry (semantic_refine.VERSION)

TYPES = ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates', 'early_candidates')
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
    cands, early, simple = [], [], []
    for r in term_rows:
        info = r['info']
        parts = info.get('discovery_parts') or {}
        entry_simple = simple_trend.public_entry(parts, use_llm=public_llm, s=s)
        if entry_simple is not None:
            simple.append((r, entry_simple['score']))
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
    lists['new_candidates'] = simple if simple_trend.settings_of(s)['public_lists'] else cands
    lists['early_candidates'] = early
    return lists


def list_version(rank_type, s):
    """The algorithm a list's rows were ranked by (tr_rank_history.algorithm_version)."""
    if rank_type == 'new_candidates' and simple_trend.settings_of(s)['public_lists']:
        ss = simple_trend.settings_of(s)
        return SEMANTIC_VERSION if ss['semantic'] and ss['semantic_public'] else simple_trend.VERSION
    return ALGORITHM_VERSION


def snapshot(store, food_rows, term_rows, now, s, environ=None):
    """Write one snapshot of every list; returns {type: count}."""
    with store.tx() as t:
        revoked = {r['food_id'] for r in t.rows("SELECT food_id, override_json FROM tr_terms WHERE food_id IS NOT NULL AND state='REJECTED'",
                                                 table='tr_terms') if (r['override_json'] or {}).get('revoked')}
    lists = _entries(food_rows, term_rows, s, environ, revoked)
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
                prev = previous.get(r['subject_id'])
                movement = ('UP' if prev > n else 'DOWN' if prev < n else 'SAME') if prev else ('RETURNING' if r['subject_id'] in ever else 'NEW')
                t.insert('tr_rank_history', dict(entry_id=new_id('RANK'), snapshot_id=snap, calculated_at=now, rank_type=rank_type,
                                                 subject_kind=r['subject_kind'], subject_id=r['subject_id'], subject_name=r['subject_name'][:1000],
                                                 rank_no=n, previous_rank=prev, rank_change=(prev - n) if prev else None, movement=movement,
                                                 score=round(score, 1), components_json={k: v for k, v in r['components'].items() if k != 'prior_peak'},
                                                 evidence_confidence=r['confidence'], lifecycle_state=r['lifecycle'],
                                                 verified=1 if r['confidence'] in ('HIGH', 'MEDIUM') else 0, algorithm_version=version))
            out[rank_type] = len(items)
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
