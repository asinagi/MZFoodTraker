"""Automatic approval, end to end, in an isolated test environment (2026-12-08).

Why here and not in production: the NVIDIA API Trial Terms of Service (v2025-09-19) allow the key "for internal testing and
evaluation purposes, not in production" (§1.4), and Generated Content may not be made available to others (§4.2). So the
production worker keeps approval in SHADOW (trend_pipeline.mode refuses LIMITED/ON there), and this script is the internal
test: temporary SQLite targets on this PC (TREND_ENVIRONMENT=isolated-test, no visitors, nothing shown to anyone), the real
GLM judge through the production client and prompt, the production pipeline in LIMITED and ON, and the admin runtime's
bridge with the real food review and tracking services. Nothing is written to Oracle and nothing is collected: the
documents are the real_scenarios templates (no collected title; titles are never sent to the model anyway).

The model's replies are cached by request body (url + body, never the headers) in data/eval (git-ignored), so the LIMITED
run and the production-guard run replay the ON run's replies instead of calling again; the guard run never calls.

Checks: the effective mode; APPROVE decisions against the scenario labels (precision, recall, false approvals); for each
approval the bridge's records (decision EXECUTED, term TRACKING, food with its aliases, candidate RESOLVED by
AUTO_APPROVAL, one DISCOVERY tracking target, the backfill jobs) and that every gate passed; idempotency (a second bridge
run and a later cycle add nothing); LIMITED's margin and daily cap; a revoke (tracking STOPPED, food kept, term REJECTED);
and the production guard (the same inputs in a production deployment: SHADOW, no APPROVE, WOULD_APPROVE only).

    python scripts/llm_eval/auto_approval_e2e.py --env "<server env file>"      (reads only the LLM keys, see run_eval.KEYS)
"""
import argparse
import collections
import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

import real_scenarios as rs  # noqa: E402
from run_eval import load_env, prf  # noqa: E402

CACHE = ROOT / 'data' / 'eval' / 'auto_approval_e2e_cache.json'


class CachedTransport:
    """The production http_transport behind a reply cache keyed by url + body (the key header is not part of it). Live
    requests are paced here (at least 6.5 s apart, under 10 a minute) because the client's own per-minute limit would also
    count the instant replays."""
    MIN_INTERVAL = 6.5

    def __init__(self, path, live):
        self.path, self.live, self.last = path, live, 0.0
        self.cache = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        self.hits = self.live_requests = self.misses_refused = 0

    def __call__(self, url, body, headers, timeout):
        from food_trends.llm_client import LlmUnavailable, http_transport
        key = hashlib.sha256(json.dumps([url, body], sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        if key in self.cache:
            self.hits += 1
            status, text = self.cache[key]
            return status, text, {}
        if not self.live:
            self.misses_refused += 1
            raise LlmUnavailable('NETWORK', 'replay-only')
        wait = self.last + self.MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()
        self.live_requests += 1
        status, text, resp_headers = http_transport(url, body, headers, timeout)
        if status == 200:
            self.cache[key] = [status, text]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache, ensure_ascii=False), encoding='utf-8')
        return status, text, resp_headers


def tracking_service(a):
    from food_trends.oracle_tracking import OracleTrackingService
    from food_trends.tracking_access import Account
    # a test account in the temporary target: registering a target makes no request (collection is another runtime)
    live = Account('instagram_graph', 'ig-e2e-test', configured=True, permission_verified=True, policy_allowed=True, mode='live')
    return OracleTrackingService(a.backend.execution, accounts=[live])


def bridge_checks(a, d):
    """What the bridge left for one APPROVE decision."""
    with a.store.tx() as t:
        d = t.one('SELECT * FROM tr_decisions WHERE decision_id=:b_d', {'b_d': d['decision_id']}, 'tr_decisions')
        term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': d['term_id']}, 'tr_terms')
        food_id = term['food_id']
        method = t.scalar('SELECT resolution_method FROM food_candidates WHERE candidate_id=:b_c', {'b_c': term['candidate_id']}) \
            if term['candidate_id'] else None
        targets = t.rows('SELECT status, registration_method FROM tracking_targets WHERE food_id=:b_f', {'b_f': food_id}) if food_id else []
        jobs = t.rows("SELECT job_kind FROM tr_jobs WHERE subject_kind='FOOD' AND subject_id=:b_f", {'b_f': food_id}, 'tr_jobs') if food_id else []
    food = a.backend.foods.food(food_id) if food_id else None
    gates = d['gates_json'] or {}
    return {'decision_status': d['status'], 'decision_error': (str(d['error'])[:400] if d['error'] else None), 'stage': d['stage'],
            'term_state': term['state'], 'food_created': food is not None,
            'canonical_name': food and food['canonical_name'], 'aliases': sorted(x['surface_form'] for x in (food or {}).get('approved_aliases', [])),
            'candidate_method': method, 'tracking_targets': [(x['status'], x['registration_method']) for x in targets],
            'backfill_jobs': sorted(j['job_kind'] for j in jobs), 'gates_failed': gates.get('failed'),
            'gates_checked': sorted((gates.get('checks') or {}).keys()), 'actor': d['actor_ref'],
            'discovery_score': term['discovery_score'], 'llm_food_confidence': term['llm_food_confidence'],
            # time to approval (request §10): first sighting / provisional start -> decision -> bridge execution, in hours
            'hours_first_seen_to_decision': _hours(term['first_seen_at'], d['decided_at']),
            'hours_provisional_to_decision': _hours(term['provisional_since'], d['decided_at']),
            'hours_decision_to_executed': _hours(d['decided_at'], d['executed_at'])}


def _hours(a, b):
    return round((b - a).total_seconds() / 3600, 1) if a and b else None


# request §10: why a real trend food was not approved, kept apart: waiting (time / daily caps), the semantic judgement
# (LLM verdict, trend context, ad risk, an approved name), and the quantity side (scores, growth, documents, sources).
WAIT_GATES = ('provisional_hours', 'limited_daily_cap', 'max_daily_approvals', 'limited_margin', 'previous_execution_failed')
JUDGEMENT_GATES = ('llm_food_confidence', 'llm_primary_model', 'trend_context', 'advertisement_risk', 'not_existing_food')


def miss_kind(item):
    if not item['llm_judged']:
        return 'NOT_JUDGED'
    failed = set(item['gates_failed'] or ())
    if not failed:
        return 'NO_GATE_RECORD:' + str(item['final_state'])
    if failed & set(JUDGEMENT_GATES):
        return 'JUDGEMENT'
    if failed - set(WAIT_GATES):
        return 'QUANTITY'
    return 'WAIT_OR_CAP'


def run_mode(data, env, wanted, transport, deployment):
    from food_trends import trend_admin
    from food_trends.llm_client import LlmClient, LlmConfig
    from food_trends.trend_bridge import TrendBridge
    from food_trends.trend_pipeline import mode
    from food_trends.trend_settings import TrendSettings
    cfg = dict(env, LLM_ENABLED='true', AUTO_APPROVAL_ENABLED='true', TREND_ENVIRONMENT=deployment, LLM_DAILY_REQUEST_LIMIT='150',
               LLM_MAX_RPM='40', TREND_LLM_OUTPUT_PUBLIC='false')   # live pacing is the transport's (CachedTransport)
    out = {'wanted': wanted, 'deployment': deployment, 'arenas': {}, 'items': {}}
    calls = []
    for arena in ('A', 'B', 'C'):
        group = [i for i in data if i['arena'] == arena]
        a = rs.RealArena(arena, group, cfg)
        try:
            a.pipeline.client = LlmClient(a.store, LlmConfig(cfg), transport=transport)
            TrendSettings(a.store).update('auto_approval', {'mode': wanted}, 'e2e-test', '격리 시험 환경 자동 승인 E2E 검증')
            effective, note = mode(TrendSettings(a.store).load(), cfg)
            r1 = a.pipeline.run(a.clock())
            a.day2()
            r2 = a.pipeline.run(a.clock())
            bridge = TrendBridge(a.store, a.backend.foods, tracking_service(a), clock=a.clock)
            b1 = bridge.run(limit=100)
            b2 = bridge.run(limit=100)
            with a.store.tx() as t:
                decisions = t.rows('SELECT * FROM tr_decisions ORDER BY decided_at', table='tr_decisions')
            approvals = [d for d in decisions if d['outcome'] == 'APPROVE']
            checks = {d['term_id']: bridge_checks(a, d) for d in approvals}
            # a later cycle (T+37h) must not decide the same terms again
            a.clock.advance(hours=7)
            r3 = a.pipeline.run(a.clock())
            b3 = bridge.run(limit=100)
            with a.store.tx() as t:
                later = t.rows("SELECT term_id, outcome FROM tr_decisions WHERE outcome='APPROVE'", table='tr_decisions')
                held = t.rows("SELECT term_id, gates_json FROM tr_terms WHERE state IN ('PROVISIONAL_TRACKING','PENDING_APPROVAL')", table='tr_terms')
                calls += t.rows('SELECT model, status, latency_ms, prompt_tokens, completion_tokens, candidates, valid_items, error_kind '
                                'FROM tr_llm_calls', table='tr_llm_calls')
            cap_held = sorted(h['term_id'] for h in held if 'limited_daily_cap' in ((h['gates_json'] or {}).get('failed') or []))
            margin_held = sorted(h['term_id'] for h in held if 'limited_margin' in ((h['gates_json'] or {}).get('failed') or []))
            revoke = None
            if approvals and arena == 'A' and wanted == 'ON':
                d = approvals[0]
                admin = trend_admin.TrendAdmin(a.store, clock=a.clock, environ=cfg)
                admin.act('revoke', {'term_id': d['term_id'], 'actor_ref': 'e2e-reviewer', 'reason': 'E2E 검증: 자동 승인 취소 경로'})
                bridge.run(limit=100)
                with a.store.tx() as t:
                    term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': d['term_id']}, 'tr_terms')
                    statuses = [x['status'] for x in t.rows('SELECT status FROM tracking_targets WHERE food_id=:b_f', {'b_f': term['food_id']})]
                revoke = {'term_state': term['state'], 'revoked_flag': bool((term['override_json'] or {}).get('revoked')),
                          'tracking': statuses, 'food_kept': term['food_id'] in [f['food_id'] for f in a.backend.foods.foods()]}
            by_term = {}
            for it in group:
                term = a.term(it['name'])
                by_term[it['name']] = term['term_id'] if term else None
            ids = {v: k for k, v in by_term.items() if v}
            out['arenas'][arena] = {
                'effective_mode': effective, 'mode_note': note, 'pipeline_T': {k: r1.get(k) for k in ('mode', 'approved', 'would_approve', 'reviewed')},
                'pipeline_T30h': {k: r2.get(k) for k in ('mode', 'approved', 'would_approve', 'reviewed')},
                'pipeline_T37h': {k: r3.get(k) for k in ('mode', 'approved', 'would_approve', 'reviewed')},
                'bridge_first': b1, 'bridge_second': b2, 'bridge_after_later_cycle': b3,
                'decisions': dict(collections.Counter('%s/%s' % (d['outcome'], d['status']) for d in decisions)),
                'approve_terms_after_later_cycle': len(later), 'approve_terms_unique': len({x['term_id'] for x in later}),
                'limited_cap_held': [ids.get(x, x) for x in cap_held], 'limited_margin_held': [ids.get(x, x) for x in margin_held],
                'revoke': revoke}
            with a.store.tx() as t:
                all_decisions = t.rows('SELECT term_id, outcome FROM tr_decisions', table='tr_decisions')
            for it in group:
                tid = by_term[it['name']]
                approved = [d for d in all_decisions if d['term_id'] == tid and d['outcome'] == 'APPROVE']
                would = [d for d in all_decisions if d['term_id'] == tid and d['outcome'] == 'WOULD_APPROVE']
                term = a.term(it['name'])
                g = (term or {}).get('gates_json') or {}
                out['items'][arena + ':' + it['name']] = {
                    'category': it['category'], 'truth': it['approve'], 'approved': bool(approved), 'would_approve': bool(would),
                    'final_state': term and term['state'], 'gates_failed': g.get('failed'),
                    'gates_passed': {k: v.get('passed') for k, v in (g.get('checks') or {}).items()} or None,
                    'experimental_no_search_passed': (g.get('experimental_no_search') or {}).get('passed'),
                    'experimental_early_passed': (g.get('experimental_early') or {}).get('passed'),
                    'llm_judged': bool(term and term['llm_judgement_id']), 'trend_context': term and term['trend_context'],
                    'bridge': checks.get(tid) if approved else None}
            out['arenas'][arena]['non_item_decisions'] = sum(1 for d in all_decisions if d['term_id'] not in ids)
        finally:
            a.close()
    out['calls'] = calls
    return out


def summarize(data, res):
    items = res['items']
    labelled = [k for k, v in items.items() if v['truth'] is not None]
    s = {'mode': res['wanted'], 'deployment': res['deployment'],
         'effective': {a: v['effective_mode'] for a, v in res['arenas'].items()},
         'approval': prf([(items[k]['truth'], items[k]['approved']) for k in labelled]),
         'false_approvals': sorted('%s(%s)' % (k.split(':', 1)[1], items[k]['category']) for k in labelled if items[k]['approved'] and not items[k]['truth']),
         'burst_approved': sorted(k for k, v in items.items() if v['truth'] is None and v['approved']),
         'would_approve': sum(v['would_approve'] for v in items.values()), 'approved': sum(v['approved'] for v in items.values())}
    negatives = sum(1 for k in labelled if not items[k]['truth'])
    s['false_approval_rate'] = round(len(s['false_approvals']) / negatives, 3) if negatives else None
    bridged = [v['bridge'] for v in items.values() if v['bridge']]
    full = {'decision_status': 'EXECUTED', 'term_state': 'TRACKING', 'candidate_method': 'AUTO_APPROVAL'}
    s['bridge'] = {'approvals': len(bridged),
                   'complete': sum(1 for b in bridged if all(b[k] == v for k, v in full.items()) and b['food_created']
                                   and len(b['tracking_targets']) == 1 and b['tracking_targets'][0][1] == 'DISCOVERY' and b['backfill_jobs']),
                   'gates_all_passed': sum(1 for b in bridged if b['gates_failed'] == []),
                   'targets': dict(collections.Counter(str(b['tracking_targets']) for b in bridged)),
                   'backfill_jobs': dict(collections.Counter(','.join(b['backfill_jobs']) for b in bridged)),
                   'actors': dict(collections.Counter(b['actor'] for b in bridged))}
    s['missed_reasons'] = dict(collections.Counter(
        'not judged' if not v['llm_judged'] else ','.join(sorted(v['gates_failed'] or [])) or (v['final_state'] or 'none')
        for v in items.values() if v['truth'] and not v['approved']))
    # request §10 additions: per-gate pass rate over the judged items, registration success, time to approval, admin
    # interventions (decisions a person must pick up), and the misses split by kind
    judged = [v for v in items.values() if v.get('gates_passed')]
    gates = sorted({k for v in judged for k in v['gates_passed']})
    s['gate_pass_rate'] = {k: round(sum(1 for v in judged if v['gates_passed'].get(k)) / len(judged), 3) for k in gates} if judged else {}
    s['gate_pass_rate_n'] = len(judged)
    s['registration_success_rate'] = round(s['bridge']['complete'] / len(bridged), 3) if bridged else None
    for key in ('hours_first_seen_to_decision', 'hours_provisional_to_decision', 'hours_decision_to_executed'):
        vals = sorted(b[key] for b in bridged if b.get(key) is not None)
        s['time_' + key] = {'n': len(vals), 'median': vals[len(vals) // 2] if vals else None, 'max': vals[-1] if vals else None}
    s['admin_interventions'] = {'failed_executions': sum(1 for b in bridged if b['decision_status'] == 'FAILED'),
                                'left_for_admin': sum(1 for v in items.values() if v['final_state'] == 'PENDING_APPROVAL' and not v['approved'])}
    s['missed_by_kind'] = dict(collections.Counter(miss_kind(v) for v in items.values() if v['truth'] and not v['approved']))
    s['experimental_sets_on_labelled'] = {
        name: prf([(items[k]['truth'], bool(items[k].get(key))) for k in labelled])
        for name, key in (('no_search', 'experimental_no_search_passed'), ('early', 'experimental_early_passed'))}
    s['idempotent'] = all(v['approve_terms_after_later_cycle'] == v['approve_terms_unique'] and v['bridge_second'] == {'executed': 0, 'failed': 0}
                          for v in res['arenas'].values())
    s['arenas'] = {a: {k: v[k] for k in ('pipeline_T', 'pipeline_T30h', 'pipeline_T37h', 'bridge_first', 'bridge_second', 'bridge_after_later_cycle',
                                         'decisions', 'limited_cap_held', 'limited_margin_held', 'revoke', 'mode_note')}
                   for a, v in res['arenas'].items()}
    calls = res['calls']
    if calls:
        lat = [c['latency_ms'] for c in calls if c['latency_ms'] is not None]
        s['calls'] = {'requests': len(calls), 'succeeded': sum(c['status'] == 'SUCCEEDED' for c in calls),
                      'by_model': dict(collections.Counter(c['model'] for c in calls)),
                      'errors': dict(collections.Counter(c['error_kind'] for c in calls if c['error_kind'])),
                      'candidates': sum(c['candidates'] or 0 for c in calls), 'valid_items': sum(c['valid_items'] or 0 for c in calls),
                      'prompt_tokens': sum(c['prompt_tokens'] or 0 for c in calls), 'completion_tokens': sum(c['completion_tokens'] or 0 for c in calls),
                      'latency_ms_mean': round(sum(lat) / len(lat)) if lat else None}
    return s


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--env', required=True)
    p.add_argument('--out', default=str(ROOT / 'data' / 'eval'))
    p.add_argument('--modes', default='ON,LIMITED,GUARD')
    a = p.parse_args(argv)
    env = load_env(a.env)
    from food_trends.llm_judge import PROMPT_VERSION
    data = rs.items()
    live = CachedTransport(CACHE, live=True)
    replay = CachedTransport(CACHE, live=False)
    t0 = time.time()
    result = {'at': datetime.now(timezone.utc).isoformat(), 'prompt_version': PROMPT_VERSION, 'items': len(data),
              'models': {'primary': env.get('LLM_PRIMARY_MODEL'), 'fallback': env.get('LLM_FALLBACK_MODEL')}, 'runs': {}}
    for m in a.modes.split(','):
        if m == 'GUARD':   # the same inputs in a production deployment (replies replayed; a batch that differs is asked live)
            live.cache = json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.is_file() else {}
            res = run_mode(data, env, 'ON', live, 'production')
        else:
            res = run_mode(data, env, m, live, 'isolated-test')
        result['runs'][m] = {'summary': summarize(data, res), 'items': res['items']}
        print(json.dumps({m: {k: result['runs'][m]['summary'][k] for k in ('effective', 'approval', 'false_approvals', 'false_approval_rate',
                                                                          'approved', 'would_approve', 'bridge', 'idempotent',
                                                                          'registration_success_rate', 'missed_by_kind', 'admin_interventions',
                                                                          'time_hours_provisional_to_decision', 'experimental_sets_on_labelled')}},
                         ensure_ascii=False, default=str), flush=True)
    result['transport'] = {'live_requests': live.live_requests, 'cache_hits': live.hits + replay.hits, 'guard_refused_misses': replay.misses_refused}
    result['seconds'] = round(time.time() - t0)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ('auto_approval_e2e_%s.json' % datetime.now().strftime('%Y%m%d_%H%M%S'))
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'transport': result['transport'], 'seconds': result['seconds'], 'written': str(path)}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
