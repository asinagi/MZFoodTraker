"""trend-v2.3 rule-based automatic approval (2026-12-15, owner request "유행 탐지 알고리즘 단순화" §5).

Before this, a discovered name reached the public lists only through an admin: automatic approval needs an LLM judgement,
and the only configured provider (the NVIDIA trial) may not be used for a public service (trend_pipeline.mode keeps it
SHADOW). This path uses no LLM output at all -- rules and the service's own measurements only -- so no provider's terms
apply:

  1. the name already has its own Instagram search: a candidate probe (candidate_probe; chosen by rules inside the hashtag
     budget), active or released in the last 7 days;
  2. the rule-only semantic refinement keeps it as a specific food subject (candidate_probe.eligibility: decision KEEP, not a
     store row, not merged into or the same as an approved food, not an admin rejection, a valid hashtag);
  3. its own search measured the trend-v2.3 A volume: on its last v2.new_min_days consecutive complete KST days (the latest at
     most max_age_days old) at least v2.new_min_posts_3d posts, on at least v2.new_min_active_days of them;
  4. not an approved name or alias, no failed earlier execution, at most max_per_day such approvals in 24 hours.

It records the same decision an automatic approval records (tr_decisions APPROVE, stage ON, PENDING_EXECUTION; actor
rule-auto-approval; gates_json says which rule and evidence) and moves the term to AUTO_APPROVED; the admin runtime's bridge
(trend_bridge) then creates the food with the rule's entity type and no model alias, and tracking. The hashtag is the
probe's own, already inside the 7-day window, so the approval costs no new unique tag; when the active Instagram targets
are at the budget the bridge gives a low-interest food's search up first (trend_bridge._make_room). Being approved is being
worth tracking, not a trend: the public lists still come from trend_v2 alone. An admin can revoke it (non-destructive).
"""
from datetime import datetime, timedelta

from .candidate_probe import active_map, eligibility
from .term_extract import flat
from .trend_store import new_id

ACTOR = 'rule-auto-approval'
VERSION = 'rule-approval-v1'
# the semantic refinement's or the rule judge's type -> the trend layer's entity type (metadata; the bridge maps it to a core kind)
TYPE_OF = {'FOOD': 'FOOD', 'DISH': 'FOOD', 'FOOD_PRODUCT': 'FOOD_PRODUCT', 'PRODUCT': 'FOOD_PRODUCT', 'INGREDIENT': 'INGREDIENT',
           'BRAND': 'BRAND', 'STORE': 'STORE', 'RESTAURANT': 'STORE', 'FOOD_TYPE': 'FOOD_TYPE', 'RECIPE': 'RECIPE', 'METHOD': 'METHOD'}
DONE_STATES = ('TRACKING', 'MERGED', 'AUTO_APPROVED', 'MANUALLY_APPROVED')


def _day(text):
    return datetime.fromisoformat(str(text)[:10]).date()


def evidence(stats, v, today, max_age_days):
    """(passed, detail) of a probe's own observation: its last v2.new_min_days complete days, consecutive, the latest at most
    max_age_days before today (KST), with the A volume."""
    stats = stats or {}
    by_day = stats.get('posts_by_day') or {}
    complete = sorted({str(d)[:10] for d in stats.get('complete_days') or []})
    n = v['new_min_days']
    last = complete[-n:]
    detail = {'days': last, 'posts': [by_day.get(d, 0) for d in last], 'min_posts': v['new_min_posts_3d'], 'min_active_days': v['new_min_active_days']}
    if len(last) < n:
        return False, dict(detail, reason='NOT_ENOUGH_COMPLETE_DAYS')
    dates = [_day(d) for d in last]
    if any((b - a).days != 1 for a, b in zip(dates, dates[1:])):
        return False, dict(detail, reason='NOT_CONSECUTIVE')
    if (today - dates[-1]).days > max_age_days:
        return False, dict(detail, reason='OLD_OBSERVATION')
    posts = detail['posts']
    if sum(posts) < v['new_min_posts_3d'] or sum(1 for x in posts if x > 0) < v['new_min_active_days']:
        return False, dict(detail, reason='BELOW_VOLUME')
    return True, dict(detail, posts_sum=sum(posts))


def entity_type(row, term):
    """The rule's type: the semantic refinement's, else the rule judge's class; FOOD when neither names a food subject type."""
    sem = (((row.get('info') or {}).get('discovery_parts') or {}).get('semantic') or {})
    for cand in (sem.get('entity_type'), term.get('term_class')):
        if cand in TYPE_OF:
            return TYPE_OF[cand]
    return 'FOOD'


def run(store, term_rows, now, s):
    """One cycle (called after the probe loop). Returns a report for the worker status."""
    from .trend_v2 import kst_day
    cfg = s.get('rule_auto_approval') or {}
    if not cfg.get('enabled'):
        return {'mode': 'OFF'}
    v = s['v2']
    rows = {r['subject_id']: r for r in term_rows or () if r.get('subject_kind') == 'TERM'}
    probes = active_map(store, now)
    out = {'mode': 'ON', 'version': VERSION, 'checked': 0, 'passed': 0, 'approved': [], 'held': {}}
    if not probes:
        return out
    with store.tx() as t:
        done = int(t.scalar("SELECT count(*) n FROM tr_decisions WHERE actor_ref=:b_a AND decided_at>=:b_d",
                            {'b_a': ACTOR, 'b_d': now - timedelta(hours=24)}) or 0)
        failed = {r['term_id'] for r in t.rows("SELECT DISTINCT term_id FROM tr_decisions WHERE status='FAILED' "
                                               "AND outcome IN ('APPROVE','MANUAL_APPROVE')")}
        known = {flat(r['canonical_name']) for r in t.rows("SELECT canonical_name FROM food_entities WHERE status='ACTIVE'")}
        known |= {flat(r['normalized_form']) for r in t.rows("SELECT normalized_form FROM food_aliases WHERE status='ACTIVE'")}
    today = kst_day(now)

    def hold(why):
        out['held'][why] = out['held'].get(why, 0) + 1

    for term_id, probe in sorted(probes.items(), key=lambda kv: str(kv[1].get('selected_at'))):
        row = rows.get(term_id)
        if row is None:
            hold('NOT_IN_TERM_ROWS')
            continue
        ok, why = eligibility(row)
        if not ok:
            hold(why)
            continue
        out['checked'] += 1
        passed, detail = evidence(probe.get('stats_json'), v, today, int(cfg.get('max_age_days', 2)))
        if not passed:
            hold(detail['reason'])
            continue
        out['passed'] += 1
        if done >= int(cfg.get('max_per_day', 3)):
            hold('DAILY_CAP')
            continue
        with store.tx() as t:
            term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': term_id}, 'tr_terms')
            if term is None or term['food_id'] or term['state'] in DONE_STATES or term_id in failed or (term['override_json'] or {}).get('revoked'):
                hold('ALREADY_DECIDED')
                continue
            if flat(term['surface_form']) in known:
                hold('APPROVED_NAME')
                continue
            etype = entity_type(row, term)
            gates = {'set': VERSION, 'llm_used': False, 'entity_type': etype, 'evidence': detail, 'probe_id': probe['probe_id'],
                     'tag': probe['tag'], 'semantic_decision': 'KEEP', 'checked_at': now.isoformat()}
            reason = '규칙 기반 자동 편입(LLM 미사용): 자체 검색 최근 %d일 게시물 %d건, 의미 규칙 KEEP' % (len(detail['days']), detail['posts_sum'])
            # optimistic, as the pipeline writes terms: a concurrent writer changed the row -> nothing here, the next cycle re-reads
            if not t.update('tr_terms', {'term_id': term_id, 'revision': term['revision']},
                            {'state': 'AUTO_APPROVED', 'state_changed_at': now, 'gates_json': gates, 'next_review_at': None,
                             'revision': term['revision'] + 1, 'updated_at': now}):
                hold('CONCURRENT_CHANGE')
                continue
            t.insert('tr_decisions', dict(decision_id=new_id('TRDC'), term_id=term_id, decided_at=now, stage='ON', outcome='APPROVE',
                                          gates_json=gates, status='PENDING_EXECUTION', request_key='rule-auto:%s:%d' % (term_id, term['revision']),
                                          food_id=None, candidate_id=None, target_id=None, actor_ref=ACTOR, reason=reason,
                                          executed_at=None, error=None, result_json={}))
            store.event(t, 'TERM', term_id, 'STATE', ACTOR, reason, from_state=term['state'], to_state='AUTO_APPROVED', details=gates)
        done += 1
        out['approved'].append({'term_id': term_id, 'entity_type': etype, 'posts': detail['posts_sum']})
    return out
