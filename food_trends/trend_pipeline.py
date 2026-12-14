"""TREND-UPGRADE-2 Candidate pipeline: rules -> LLM semantic check -> provisional tracking -> quantitative gates -> decision.

  DISCOVERED -> NLP_FILTERED (rule judge: food-like, enough documents) -> LLM_PENDING -> (LLM_VALIDATED) ->
     PROVISIONAL_TRACKING (food, LLM confidence >= gate)      re-scored every 6 hours on the evidence the worker collects
     WATCHLIST (food, not enough)                             re-scored daily; a new LLM call only on new evidence
     MERGED (same as an approved food, merge grounded)        a trend-side link only; the core alias stays an admin decision
     REJECTED (not a food)                                    re-checked after 14 days only if new evidence came
  PROVISIONAL_TRACKING + every gate -> SHADOW: decision WOULD_APPROVE, state PENDING_APPROVAL (nothing approved)
                                     -> LIMITED/ON with AUTO_APPROVAL_ENABLED=true and LLM_ENABLED=true:
                                        decision APPROVE (PENDING_EXECUTION), state AUTO_APPROVED; the admin runtime's bridge
                                        (trend_bridge) creates the food, tracking and backfill jobs, then TRACKING
  Without the LLM (disabled, unconfigured, budget used up, or nothing about the term may be sent) a term stays reviewable
  by its rule judgement and can only be approved by an admin.

Gates (settings auto_approval_gates, request 2 §7): LLM food confidence >= 80 (an entry gate, never summed into a score),
LLM trend context POSITIVE (>= 60) and advertisement risk not HIGH, Discovery Score >= 75 (the new-candidate score of
request 1 §9.4: growth needs an observed baseline, so it is never computed on unobserved days), diffusion >= 60, a new
non-promotional mention in the last 72 hours, >= 3 independent documents, >= 2 independent sources, not an approved name,
provisional for >= 24 hours. A strong signal from one source only keeps the term provisional and re-scored.
Added by the 2026-12-07 follow-up validation (both only ever block): observed growth >= 65 (the lifecycle "rising" level;
steady everyday foods reached Discovery Score >= 75 on volume alone), and the judgement came from the primary model
(on 103 real production inputs the fallback model called 8 of 10 non-trending foods POSITIVE and 4 of 89 non-foods food).
An admin override stands in for the LLM judgement, so it passes the model gate.
"""
import math
import os
from collections import defaultdict
from datetime import timedelta

from . import food_judge, llm_judge
from .llm_client import LlmClient, LlmConfig, LlmUnavailable, public_use_allowed
from .term_extract import flat
from .trend_settings import TrendSettings
from .trend_store import digest, new_id
from .trend_tracks import no_search_gates

CANDIDATE_STATES = ('NLP_FILTERED', 'LLM_PENDING', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL')
PRE_LLM = ('DISCOVERED', 'VALIDATING', 'NLP_FILTERED', 'REACTIVATED')
FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'UNCERTAIN')


def _truthy(v):
    return str(v or '').strip().lower() == 'true'


def mode(settings, environ=None):
    """Effective approval mode: LIMITED/ON need both switches, and in a production deployment an LLM provider whose terms
    permit public use (the NVIDIA trial key does not: llm_client.PROVIDERS); anything else records but never approves.
    An isolated test deployment (TREND_ENVIRONMENT=isolated-test, no visitors) runs LIMITED/ON for end-to-end validation."""
    env = os.environ if environ is None else environ
    wanted = settings['auto_approval']['mode']
    real = _truthy(env.get('AUTO_APPROVAL_ENABLED')) and _truthy(env.get('LLM_ENABLED'))
    if wanted in ('LIMITED', 'ON') and not real:
        return 'SHADOW', '%s 설정이지만 AUTO_APPROVAL_ENABLED/LLM_ENABLED가 꺼져 있어 기록만 함' % wanted
    if wanted in ('LIMITED', 'ON'):
        allowed, terms = public_use_allowed(env)
        if not allowed:
            return 'SHADOW', ('%s 설정이지만 LLM 제공자(%s) 약관 범위가 %s라 공개 서비스에서는 자동 승인하지 않고 기록만 함(%s)'
                              % (wanted, terms['provider'], terms['scope'], terms['reference']))
    return wanted, ''


def term_metrics(a, now):
    """Mention counts and diffusion of one term from DiscoveryEngine.aggregate (promotional documents left out)."""
    from .trend_scoring import kst_day
    out = {'mentions_24h': 0, 'mentions_72h': 0, 'mentions_7d': 0, 'sources_7d': [], 'outlets_7d': 0, 'independent_docs': 0,
           'evidence_days': 0}
    if not a:
        out['diffusion'] = None
        return out
    sources, clusters, last_new, days = set(), set(), None, set()
    for source, at, key, promo in a['events']:
        if promo or source == 'foodsafety_reports':
            continue
        age = (now - at).total_seconds() / 3600
        clusters.add(key)
        days.add(kst_day(at))   # recorded only (follow-up §5: a "two evidence days" rule is compared in shadow, not applied)
        if age <= 24 * 7:
            out['mentions_7d'] += 1
            sources.add(source)
            if age <= 72:
                out['mentions_72h'] += 1
                if age <= 24:
                    out['mentions_24h'] += 1
        last_new = max(last_new or at, at)
    out['independent_docs'] = len(clusters)
    out['evidence_days'] = len(days)
    out['sources_7d'] = sorted(sources)
    outlets = {o for at, o in a.get('outlet_events', []) if (now - at).total_seconds() <= 7 * 86400}
    out['outlets_7d'] = len(outlets)
    out['last_mention_at'] = last_new.isoformat() if last_new else None
    e = len(sources) + 0.5 * max(0, min(len(outlets), 5) - 1)
    out['diffusion'] = round(100 * (1 - math.exp(-e / 2.5)), 1) if sources else 0.0
    out['diffusion_formula'] = '100*(1-exp(-(출처 수 + 0.5*(매체 수-1))/2.5)), 최근 7일, 홍보성 제외'
    return out


def good_aliases(interpreted, surface):
    """Grounded aliases that are a spacing variant or another name of the food, not a part of it (버터 is not an alias of
    버터떡) and not a generic word. Core aliases are exact strings, so 두바이쫀득쿠키 beside 두바이 쫀득 쿠키 is kept."""
    keep = []
    exact = {surface.strip(), interpreted['canonical_name'].strip()}
    base = {flat(x) for x in exact}
    for a in interpreted['aliases']:
        text, f = a['alias'].strip(), flat(a['alias'])
        if not a['grounded'] or not f or text in exact or len(f) < 2:
            continue
        if f not in base and any((f in b or b in f) for b in base if b):
            continue
        if f in food_judge.lex.GENERAL_SET or f in food_judge.lex.INGREDIENT_SET:
            continue
        keep.append(text)
    return list(dict.fromkeys(keep))


def approval_names(term, j):
    """The canonical name, model aliases and admin aliases an approval submits: one rule for the not_existing_food gate and
    the bridge. j is the term's judgement row (canonical_name, aliases_json, valid) or None."""
    ov = term['override_json'] or {}
    canonical = ov.get('canonical_name') or term['canonical_name'] or term['surface_form']
    model = []
    if j and j['valid']:
        model = good_aliases({'canonical_name': j['canonical_name'] or term['surface_form'], 'aliases': j['aliases_json']}, term['surface_form'])
    return canonical, model, list(ov.get('aliases') or [])


def name_clashes(term, j, known):
    """Names the approval would submit that are already an approved food's name or alias. An approved name of a food offered
    to the model counts as grounded, so a model that answers "not the same food" can still return that food's alias (E2E
    2026-12-08: 두바이 초콜릿 쿠키 with 두쫀쿠); the core then refuses the alias. Such a term needs a person, not an approval."""
    canonical, model, manual = approval_names(term, j)
    return [n for n in dict.fromkeys([canonical] + model + manual) if flat(n) in known]


class TrendPipeline:
    def __init__(self, store, engine, client=None, environ=None, settings=None):
        self.store, self.engine = store, engine
        self.environ = os.environ if environ is None else environ
        self.settings = settings or TrendSettings(store)
        self.client = client if client is not None else LlmClient(store, LlmConfig(self.environ))

    # -------------------------------------------------------------------------------------------------- one cycle

    def run(self, now=None, ingest=True, llm=True):
        now = now or self.store.now()
        report = {'discovery': self.engine.run(now, ingest=ingest)}
        s = self.settings.load()
        report['pre_llm'] = self.route(now, s)
        report['llm'] = self.step_llm(now, s) if llm else {'skipped': 'not requested'}
        report['decisions'] = self.step_quant(now, s)
        return report

    def _update(self, t, term, changes, now, actor, reason, details=None):
        changes = dict(changes, updated_at=now, revision=term['revision'] + 1)
        if 'state' in changes and changes['state'] != term['state']:
            changes['state_changed_at'] = now
            self.store.event(t, 'TERM', term['term_id'], 'STATE', actor, reason, from_state=term['state'], to_state=changes['state'],
                             details=details or {})
        # optimistic: a concurrent writer (the admin bridge) changed the row -> nothing is written, the next cycle re-reads it
        return t.update('tr_terms', {'term_id': term['term_id'], 'revision': term['revision']}, changes)

    def _terms(self, where, binds=None):
        with self.store.tx() as t:
            return t.rows('SELECT * FROM tr_terms WHERE ' + where, binds or {}, 'tr_terms')

    # -------------------------------------------------------------------------------------------------- routing

    def route(self, now, s):
        """Pre-LLM terms go to the LLM queue (or wait when it is off). With llm_queue.high_recall (default) the post-Kiwi
        high-recall filter decides who may go and a priority order inside a daily budget decides who goes first; without
        it the pre-round strict rule applies (food-like, rule confidence >= 30, >= 2 documents)."""
        llm_on = self.client.config.enabled and not self.client.config.problems()
        if llm_on and s['llm_queue']['high_recall']:
            return self._route_high_recall(now, s)
        moved = defaultdict(int)
        for term in self._terms("state IN ('NLP_FILTERED','DISCOVERED','VALIDATING','REACTIVATED')"):
            if term['term_class'] not in FOODISH or term['food_confidence'] < s['llm']['min_rule_confidence']:
                continue
            clusters = (term['discovery_parts_json'] or {}).get('clusters')
            if clusters is None:
                clusters = self._clusters(term['term_id'], now)
            w = s['watchlist']
            if llm_on and clusters >= s['llm']['min_clusters']:
                target, reason = 'LLM_PENDING', 'LLM 검토 대기'
            elif not llm_on and clusters >= w['min_clusters'] and term['food_confidence'] >= w['min_food_confidence']:
                target, reason = 'WATCHLIST', 'LLM 꺼짐: 규칙 판정으로 관찰(관리자만 승인 가능)'
            else:
                target, reason = 'NLP_FILTERED', '규칙 필터 통과(근거 수집 중)'
            if target != term['state']:
                extra = {'next_review_at': now + timedelta(hours=s['review_hours']['watchlist'])} if target == 'WATCHLIST' else {}
                with self.store.tx() as t:
                    self._update(t, term, dict(extra, state=target), now, 'pipeline', reason)
                moved[target] += 1
        return dict(moved)

    def _route_high_recall(self, now, s):
        """Request §5: every name the high-recall filter keeps and whose evidence may reach the LLM is queued by priority.
        Also takes rule-only WATCHLIST terms (never judged; e.g. first seen on Instagram only) once an independent,
        sendable source names them too (request §6: corroboration, never a transfer of the Instagram data)."""
        q, minimum = s['llm_queue'], s['llm']['min_clusters']
        with self.store.tx() as t:
            used = t.scalar("SELECT count(*) n FROM tr_events WHERE subject_kind='TERM' AND action='STATE' AND to_state='LLM_PENDING' "
                            "AND occurred_at>=:b_d", {'b_d': now - timedelta(hours=24)}) or 0
        room = max(0, min(int(q['per_cycle']), int(q['daily_new_terms']) - int(used)))
        eligible, held = [], defaultdict(int)
        rows = self._terms("state IN ('NLP_FILTERED','DISCOVERED','VALIDATING','REACTIVATED') OR (state='WATCHLIST' AND llm_judgement_id IS NULL "
                           "AND override_json IS NULL)")
        for term in rows:
            parts = term['discovery_parts_json'] or {}
            filt = parts.get('filter') or {}
            prio = parts.get('queue_priority')
            if term['term_class'] not in FOODISH or not filt.get('high_recall'):
                held['noise'] += 1
                continue
            if not filt.get('sendable'):
                held['not_sendable'] += 1
                continue
            clusters = parts.get('clusters') or 0
            if prio is None or prio < q['min_priority'] or (clusters < minimum and prio < q['single_doc_priority']):
                held['low_priority'] += 1
                continue
            eligible.append((prio, term['last_seen_at'], term))
        eligible.sort(key=lambda x: (-x[0], -(x[1].timestamp() if x[1] else 0)))
        moved = defaultdict(int)
        for prio, _, term in eligible[:room]:
            with self.store.tx() as t:
                if self._update(t, term, {'state': 'LLM_PENDING'}, now, 'pipeline',
                                'LLM 검토 대기(고재현율 필터, 우선순위 %.1f)' % prio, {'priority': prio, 'from': term['state']}):
                    moved['LLM_PENDING'] += 1
        moved.update({'eligible': len(eligible), 'room': room, 'used_24h': int(used), **{'held_' + k: v for k, v in held.items()}})
        return dict(moved)

    def _clusters(self, term_id, now):
        with self.store.tx() as t:
            rows = t.rows("SELECT e.cluster_id, e.signal_key, d.promo FROM tr_evidence e LEFT JOIN tr_documents d ON d.doc_id=e.doc_id "
                          "WHERE e.term_id=:b_t AND e.status='ACTIVE' AND e.observed_at>=:b_h", {'b_t': term_id, 'b_h': now - timedelta(days=31)})
        return len({r['cluster_id'] or r['signal_key'] for r in rows if not r['promo']})

    # -------------------------------------------------------------------------------------------------- LLM

    def _recheck_due(self, term, inp, now, s):
        """A term already judged goes again only on new semantic evidence (and not more often than the minimum gap)."""
        if term['llm_input_hash'] is None:
            return True
        if inp.input_hash() == term['llm_input_hash']:
            return False
        with self.store.tx() as t:
            last = t.one('SELECT created_at, input_json FROM tr_llm_judgements WHERE judgement_id=:b_j', {'b_j': term['llm_judgement_id']},
                         'tr_llm_judgements') if term['llm_judgement_id'] else None
        if last is None:
            return True
        if (now - last['created_at']).total_seconds() < s['llm']['min_hours_between_calls'] * 3600:
            return False
        if term['state'] == 'REJECTED' and (now - last['created_at']).days < s['llm']['rejected_recheck_days']:
            return False
        before = len((last['input_json'] or {}).get('evidence') or [])
        return len(inp.items) - before >= s['llm']['recheck_new_evidence'] or len(inp.items) >= s['llm']['max_evidence'] > before

    def step_llm(self, now, s):
        from .discovery_engine import CoreView
        if not self.client.config.enabled:
            return {'skipped': 'LLM_DISABLED'}
        if self.client.config.problems():
            return {'skipped': 'LLM_CONFIG:' + ','.join(self.client.config.problems())}
        view = CoreView(self.store)
        queue = self._terms("state='LLM_PENDING' ORDER BY discovery_score DESC, last_seen_at DESC")
        recheck = self._terms("state IN ('WATCHLIST','PROVISIONAL_TRACKING','PENDING_APPROVAL','REJECTED') AND llm_judgement_id IS NOT NULL "
                              "AND override_json IS NULL AND last_seen_at>=:b_l", {'b_l': now - timedelta(days=14)})
        report = defaultdict(int)
        built = llm_judge.build_inputs(self.store, view, queue + recheck, s, self.environ)
        ready = []
        for term, (inp, why) in zip(queue + recheck, built):
            if inp is None:
                if term['state'] == 'LLM_PENDING':
                    with self.store.tx() as t:
                        self._update(t, term, {'state': 'WATCHLIST', 'gates_json': {'llm': why}, 'next_review_at': now + timedelta(
                            hours=s['review_hours']['watchlist'])}, now, 'pipeline', '외부 LLM에 보낼 수 있는 근거가 없음(규칙 판정으로 관찰)')
                    report['not_sendable'] += 1
                continue
            if term['state'] != 'LLM_PENDING' and not self._recheck_due(term, inp, now, s):
                continue
            if term['state'] == 'LLM_PENDING' and term['llm_input_hash'] == inp.input_hash() and term['llm_attempts'] >= s['llm']['max_attempts']:
                continue
            ready.append((term, inp))
        size = max(1, int(s['llm']['batch_size']))
        for i in range(0, len(ready), size):
            batch = ready[i:i + size]
            for n, (_, inp) in enumerate(batch):
                inp.label = 'C%d' % (n + 1)
            try:
                results, call = llm_judge.judge_batch(self.store, self.client, [inp for _, inp in batch], now)
            except LlmUnavailable as e:
                report['unavailable:' + e.kind] += 1
                break  # the rest stay queued for the next cycle
            report['calls'] += 1
            for term, inp in batch:
                got, errors, jid = results[term['term_id']]
                self.apply_judgement(term, inp, got, errors, jid, now, s)
                report['valid' if got else 'invalid'] += 1
        report['queued'] = len(ready)
        return dict(report)

    def apply_judgement(self, term, inp, got, errors, jid, now, s):
        if self._apply_judgement(term, inp, got, errors, jid, now, s):
            self.explore_check(term, now)   # after the commit: gt_jobs opens its own transactions

    def explore_check(self, term, now):
        """Ask the Explore pipeline (gt_jobs, mz-cf) for a candidate check of a term that just became provisional: 90-day
        search interest and related queries. Only for a name a sendable source gave us (never an Instagram-only name: that
        would pass Instagram-derived data to Google). gt_jobs does nothing while GT_JOBS_ENABLED is off or its schema is
        missing and caps TERM jobs per day; without the module (before the gt_* merge) this is a no-op."""
        parts = term.get('discovery_parts_json') or {}
        if not (parts.get('filter') or {}).get('sendable', bool(set(parts.get('sources') or ()) - {'instagram_cotag'})):
            return 0
        try:
            from .gt_jobs import enqueue
            from .gt_store import GtStore
        except ImportError:
            return 0
        try:
            return enqueue(GtStore(self.store.db, environ=self.environ), 'TERM', term['term_id'], [term['surface_form']],
                                   ['TS_90D', 'RELATED'], priority=8, reason='trend provisional candidate check', now=now,
                                   environ=self.environ) or 0
        except Exception:   # the Explore side must never stop the trend pipeline
            return 0

    def _apply_judgement(self, term, inp, got, errors, jid, now, s):
        """Returns True when the term has just become provisional."""
        with self.store.tx() as t:
            term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': term['term_id']}, 'tr_terms')
            if got is None:
                attempts = term['llm_attempts'] + 1
                changes = {'llm_attempts': attempts, 'llm_input_hash': inp.input_hash()}
                if term['state'] == 'LLM_PENDING' and attempts >= s['llm']['max_attempts']:
                    changes.update(state='WATCHLIST', next_review_at=now + timedelta(hours=s['review_hours']['watchlist']),
                                   gates_json={'llm': 'INVALID_RESPONSES', 'errors': errors[:5]})
                self._update(t, term, changes, now, 'llm', 'LLM 응답 검증 실패: ' + ','.join(errors[:3]))
                return False
            t.execute('UPDATE tr_llm_judgements SET superseded_at=:b_n WHERE term_id=:b_t AND judgement_id<>:b_j AND superseded_at IS NULL',
                      {'b_n': now, 'b_t': term['term_id'], 'b_j': jid})
            changes = {'llm_judgement_id': jid, 'llm_input_hash': inp.input_hash(), 'llm_attempts': 0, 'llm_entity_type': got['entity_type'],
                       'llm_food_confidence': got['food_confidence'], 'canonical_name': got['canonical_name'][:1000] if got['canonical_grounded'] else None,
                       'category': got['category'], 'trend_context': got['trend_context'], 'ad_risk': got['advertisement_risk']}
            gate = s['auto_approval_gates']['min_llm_food_confidence']
            d = got['decision']
            if d == 'MERGE_EXISTING' and got['existing_food_id'] and got['merge_grounded']:
                state, reason = 'MERGED', 'LLM: 기존 음식과 같음(띄어쓰기·동격 제목·줄임말로 확인)'
                changes.update(alias_of_food_id=got['existing_food_id'], merged_into=got['existing_food_id'])
            elif got['entity_type'] in ('BRAND', 'RESTAURANT') and got['category'] not in ('OTHER', 'UNKNOWN'):
                # trend-v2.2: a food brand or a food store (a food category) is a subject, its type metadata: watched, never
                # rejected for being a brand; an admin approves it like any other name
                state, reason = 'WATCHLIST', 'LLM: 식품 관련 %s(%s) → 관찰(유형은 메타데이터)' % (got['entity_type'], got['category'])
            elif not got['is_food'] or d == 'REJECT':
                state, reason = 'REJECTED', 'LLM: 음식 아님(%s)' % got['entity_type']
            elif d in ('PROVISIONAL_TRACKING', 'WATCHLIST') and got['food_confidence'] >= gate:
                state, reason = 'PROVISIONAL_TRACKING', 'LLM: 음식 확인(%.0f) → 임시 추적' % got['food_confidence']
            else:
                state, reason = 'WATCHLIST', 'LLM: 음식이지만 근거·구체성 부족 또는 병합 근거 없음(%s, %.0f)' % (d, got['food_confidence'])
            if term['state'] in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL') and state == 'WATCHLIST':
                state = term['state'] if got['food_confidence'] >= gate else 'WATCHLIST'
            if term['state'] in ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING', 'MERGED') or term['override_json']:
                state = term['state']  # decided terms keep their state; the judgement is kept for the record
            changes['state'] = state
            if state == 'PROVISIONAL_TRACKING' and term['state'] != 'PROVISIONAL_TRACKING':
                changes.update(provisional_since=now, next_review_at=now)
            elif state == 'WATCHLIST':
                changes['next_review_at'] = now + timedelta(hours=s['review_hours']['watchlist'])
            self._update(t, term, changes, now, 'llm', reason, {'judgement_id': jid, 'decision': d})
            if state == 'PROVISIONAL_TRACKING' and term['state'] != 'PROVISIONAL_TRACKING':
                queue_backfill(t, self.store, term, now, s, provisional=True)
                return True
        return False

    # -------------------------------------------------------------------------------------------------- quantitative

    def gates(self, term, a, now, s, view):
        g = s['auto_approval_gates']
        m = term_metrics(a, now)
        ov = term['override_json'] or {}
        conf = ov.get('food_confidence', term['llm_food_confidence'])
        growth = (term['discovery_parts_json'] or {}).get('growth')
        j = None
        if term['llm_judgement_id']:
            with self.store.tx() as t:
                j = t.one('SELECT trend_context_confidence, model, canonical_name, aliases_json, valid FROM tr_llm_judgements '
                          'WHERE judgement_id=:b_j', {'b_j': term['llm_judgement_id']}, 'tr_llm_judgements')
        clash = name_clashes(term, j, view.known)
        checks = {
            'llm_food_confidence': (conf is not None and conf >= g['min_llm_food_confidence'], conf),
            'llm_primary_model': (bool(ov), None),   # set below from the judgement row
            'trend_context': ((ov.get('trend_context') or term['trend_context']) == 'POSITIVE', term['trend_context']),
            'advertisement_risk': (term['ad_risk'] in ('LOW', 'MEDIUM'), term['ad_risk']),
            'discovery_score': (term['discovery_score'] is not None and term['discovery_score'] >= g['min_score'], term['discovery_score']),
            'growth': (growth is not None and growth >= g['min_growth'], growth),
            'diffusion': (m['diffusion'] is not None and m['diffusion'] >= g['min_diffusion'], m['diffusion']),
            'recent_evidence': (m['mentions_72h'] > 0, m['mentions_72h']),
            'independent_docs': (m['independent_docs'] >= g['min_independent_docs'], m['independent_docs']),
            'independent_sources': (len(m['sources_7d']) >= g['min_sources'], m['sources_7d']),
            'not_existing_food': (flat(term['surface_form']) not in view.known and not term['alias_of_food_id'] and not clash,
                                  clash or None),
            'provisional_hours': (term['provisional_since'] is not None and (now - term['provisional_since']).total_seconds() >=
                                  g['min_provisional_hours'] * 3600,
                                  round((now - term['provisional_since']).total_seconds() / 3600, 1) if term['provisional_since'] else None),
        }
        if j is not None:
            config = getattr(self.client, 'config', None)
            primary = config.primary if isinstance(config, LlmConfig) else LlmConfig(self.environ).primary
            checks['llm_primary_model'] = (bool(ov) or j['model'] == primary, j['model'])
        if term['trend_context'] is not None:
            c = j['trend_context_confidence'] if j else None
            checks['trend_context'] = (checks['trend_context'][0] and (c or 0) >= g['min_trend_context_confidence'], '%s/%s' % (term['trend_context'], c))
        return {k: {'passed': bool(v[0]), 'value': v[1]} for k, v in checks.items()}, m

    @staticmethod
    def early_gates(term, checks, metrics, s):
        """EXPERIMENTAL early-candidate gate set (request §4, §10), recorded beside the real gates and never applied: the same
        semantic gates (LLM food confidence, primary model, trend context, ad risk, not an approved name, 24 h provisional)
        with the Early Discovery Score, short-term momentum, 72-hour documents, sources and two evidence days in place of the
        long-term Discovery Score and 7-vs-23-day growth. Its pass rate on labelled real cases decides whether it may ever be
        proposed; until then it changes nothing."""
        e = s['early_gates']
        parts = term['discovery_parts_json'] or {}
        early, momentum = parts.get('early_discovery_score'), parts.get('short_term_momentum')
        docs_72h = (parts.get('early') or {}).get('docs_72h', metrics.get('mentions_72h', 0))
        out = {k: checks[k] for k in ('llm_food_confidence', 'llm_primary_model', 'advertisement_risk', 'not_existing_food') if k in checks}
        tc = checks.get('trend_context') or {'passed': False, 'value': None}
        out['trend_context'] = tc
        out['early_discovery_score'] = {'passed': early is not None and early >= e['min_early_score'], 'value': early}
        out['short_term_momentum'] = {'passed': momentum is not None and momentum >= e['min_momentum'], 'value': momentum}
        out['docs_72h'] = {'passed': docs_72h >= e['min_docs_72h'], 'value': docs_72h}
        out['independent_sources'] = {'passed': len(metrics.get('sources_7d') or ()) >= e['min_sources'], 'value': metrics.get('sources_7d')}
        out['evidence_days'] = {'passed': metrics.get('evidence_days', 0) >= e['min_evidence_days'], 'value': metrics.get('evidence_days', 0)}
        prov = checks.get('provisional_hours') or {}
        out['provisional_hours'] = {'passed': (prov.get('value') or 0) >= e['min_provisional_hours'], 'value': prov.get('value')}
        failed = [k for k, v in out.items() if not v['passed']]
        return {'set': 'early-gates-v0', 'applied': False, 'passed': not failed, 'failed': failed, 'checks': out}

    def step_quant(self, now, s):
        from .discovery_engine import CoreView
        view = CoreView(self.store)
        due = self._terms("state IN ('PROVISIONAL_TRACKING','PENDING_APPROVAL','WATCHLIST') AND (next_review_at IS NULL OR next_review_at<=:b_n)",
                          {'b_n': now})
        if not due:
            return {'reviewed': 0}
        aggregates = self.engine.aggregate(now)
        effective, why = mode(s, self.environ)
        report = defaultdict(int)
        report['mode'] = effective
        with self.store.tx() as t:
            approved_today = t.scalar("SELECT count(*) n FROM tr_decisions WHERE outcome='APPROVE' AND decided_at>=:b_d",
                                      {'b_d': now - timedelta(hours=24)})
            # the bridge could not carry out an approval of these: a person decides from here on (trend_bridge.reopen)
            execution_failed = {r['term_id'] for r in t.rows("SELECT DISTINCT term_id FROM tr_decisions WHERE status='FAILED' "
                                                             "AND outcome IN ('APPROVE','MANUAL_APPROVE')")}
        for term in due:
            if term['state'] == 'WATCHLIST' and term['llm_judgement_id'] is None and term['override_json'] is None:
                # rule-only watch (no LLM judgement): only the review time moves; an admin can still approve it
                with self.store.tx() as t:
                    self._update(t, term, {'next_review_at': now + timedelta(hours=s['review_hours']['watchlist'])}, now, 'pipeline', '')
                continue
            checks, metrics = self.gates(term, aggregates.get(term['term_id']), now, s, view)
            failed = [k for k, v in checks.items() if not v['passed']]
            g = s['auto_approval_gates']
            gates = {'checked_at': now.isoformat(), 'mode': effective, 'mode_note': why, 'checks': checks, 'metrics': metrics, 'failed': failed}
            gates['experimental_early'] = early = self.early_gates(term, checks, metrics, s)
            if early['passed']:
                report['early_would_pass'] += 1
                with self.store.tx() as t:
                    if not t.scalar("SELECT count(*) n FROM tr_events WHERE subject_kind='TERM' AND subject_id=:b_t AND action='EXPERIMENT_EARLY' "
                                    "AND occurred_at>=:b_d", {'b_t': term['term_id'], 'b_d': now - timedelta(hours=24)}):
                        self.store.event(t, 'TERM', term['term_id'], 'EXPERIMENT_EARLY', 'experiment',
                                         '실험용 조기 후보 기준 충족(기록만, 승인·상태 변경 없음)', details=early)
            # 2026-12-08 round (request §3): the gate set for candidates without search data, recorded the same way, never applied
            try:
                gates['experimental_no_search'] = ns = no_search_gates(term, checks, s)
            except Exception as exc:   # an experiment never stops the real review
                gates['experimental_no_search'] = ns = {'set': 'no-search-gates-v1', 'applied': False, 'passed': False,
                                                        'error': type(exc).__name__}
            if ns['passed']:
                report['no_search_would_pass'] += 1
                with self.store.tx() as t:
                    if not t.scalar("SELECT count(*) n FROM tr_events WHERE subject_kind='TERM' AND subject_id=:b_t AND action='EXPERIMENT_NO_SEARCH' "
                                    "AND occurred_at>=:b_d", {'b_t': term['term_id'], 'b_d': now - timedelta(hours=24)}):
                        self.store.event(t, 'TERM', term['term_id'], 'EXPERIMENT_NO_SEARCH', 'experiment',
                                         '실험용 검색 데이터 없는 후보 기준 충족(기록만, 승인·상태 변경 없음)', details=ns)
            if term['term_id'] in execution_failed:
                failed.append('previous_execution_failed')
            if effective == 'LIMITED' and not failed:
                strict =(term['discovery_score'] >= g['min_score'] + g['limited_margin'] and
                          (term['llm_food_confidence'] or 0) >= g['min_llm_food_confidence'] + g['limited_margin'])
                if not strict:
                    failed.append('limited_margin')
                elif approved_today >= g['limited_daily_cap']:
                    failed.append('limited_daily_cap')
            if effective == 'ON' and not failed and approved_today >= g['max_daily_approvals']:
                failed.append('max_daily_approvals')
            interval = s['review_hours']['provisional' if term['state'] != 'WATCHLIST' else 'watchlist']
            with self.store.tx() as t:
                if not failed and term['state'] in ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL'):
                    if effective in ('LIMITED', 'ON'):
                        key = 'trend-auto:%s:%d' % (term['term_id'], term['revision'])
                        t.insert('tr_decisions', dict(decision_id=new_id('TRDC'), term_id=term['term_id'], decided_at=now, stage=effective,
                                                      outcome='APPROVE', gates_json=gates, status='PENDING_EXECUTION', request_key=key,
                                                      food_id=None, candidate_id=None, target_id=None, actor_ref='auto-approval:' + effective,
                                                      reason='자동 승인 기준 모두 충족', executed_at=None, error=None, result_json={}))
                        self._update(t, term, {'state': 'AUTO_APPROVED', 'gates_json': gates, 'next_review_at': None}, now, 'auto-approval',
                                     '자동 승인(%s): 모든 기준 충족' % effective)
                        approved_today += 1
                        report['approved'] += 1
                    else:
                        if term['state'] != 'PENDING_APPROVAL' or not self._recent_would(t, term['term_id'], now):
                            t.insert('tr_decisions', dict(decision_id=new_id('TRDC'), term_id=term['term_id'], decided_at=now, stage='SHADOW',
                                                          outcome='WOULD_APPROVE', gates_json=gates, status='RECORDED',
                                                          request_key='trend-shadow:%s:%d' % (term['term_id'], term['revision']), food_id=None,
                                                          candidate_id=None, target_id=None, actor_ref='shadow', reason='섀도 모드: 승인하지 않고 기록',
                                                          executed_at=None, error=None, result_json={}))
                        self._update(t, term, {'state': 'PENDING_APPROVAL', 'gates_json': gates,
                                               'next_review_at': now + timedelta(hours=interval)}, now, 'shadow', '섀도 모드: 자동 승인 기준 충족(승인 안 함)')
                        report['would_approve'] += 1
                    continue
                changes = {'gates_json': gates, 'next_review_at': now + timedelta(hours=interval)}
                if term['state'] == 'PENDING_APPROVAL' and 'previous_execution_failed' in failed:
                    pass  # stays in the admin's approval queue
                elif term['state'] == 'PENDING_APPROVAL':
                    changes['state'] = 'PROVISIONAL_TRACKING'
                elif term['state'] == 'PROVISIONAL_TRACKING' and term['provisional_since'] and (now - term['provisional_since']).days >= 14 \
                        and metrics['mentions_7d'] == 0:
                    changes.update(state='WATCHLIST', next_review_at=now + timedelta(hours=s['review_hours']['watchlist']))
                elif term['state'] == 'WATCHLIST' and term['llm_food_confidence'] is not None and \
                        term['llm_food_confidence'] >= g['min_llm_food_confidence'] and metrics['mentions_72h'] > 0 and \
                        (term['discovery_score'] or 0) >= s['watchlist']['min_score']:
                    changes.update(state='PROVISIONAL_TRACKING', provisional_since=now, next_review_at=now + timedelta(hours=s['review_hours']['provisional']))
                elif term['state'] == 'WATCHLIST' and not metrics['mentions_7d'] and term['last_seen_at'] < now - timedelta(days=s['dormant_days']):
                    changes.update(state='DORMANT', next_review_at=now + timedelta(hours=s['review_hours']['low_frequency']))
                self._update(t, term, changes, now, 'pipeline', '정량 재평가: 미충족 ' + ','.join(failed[:6]))
                report['held'] += 1
        report['reviewed'] = len(due)
        return dict(report)

    @staticmethod
    def _recent_would(t, term_id, now):
        return bool(t.scalar("SELECT count(*) n FROM tr_decisions WHERE term_id=:b_t AND outcome='WOULD_APPROVE' AND decided_at>=:b_d",
                             {'b_t': term_id, 'b_d': now - timedelta(hours=24)}))


BACKFILL_KINDS = ('TS_90D', 'TS_12M', 'TS_5Y', 'RELATED', 'REGION')


def queue_backfill(t, store, term_or_food, now, s, provisional=False, food_id=None):
    """Search-interest backfill jobs (request 1 §5): one per kind and subject, idempotent by job_key. No automated provider
    is approved yet (trendspyg disguises its identity, the official Trends API needs the owner's application), so jobs wait
    as WAITING_PROVIDER and the scorer uses the admin's manual Explore CSV imports meanwhile; nothing is requested here."""
    from . import source_policy
    provider = 'trends_explore_trendspyg' if source_policy.status('trends_explore_trendspyg') == 'ACTIVE' else None
    kinds = [k for k in s['backfill']['enabled_kinds'] if k in BACKFILL_KINDS]
    if provisional:
        kinds = [k for k in kinds if k in ('TS_90D', 'RELATED')]  # a provisional term gets the small set only
    subject_kind, subject_id = ('FOOD', food_id) if food_id else ('TERM', term_or_food['term_id'])
    name = term_or_food.get('canonical_name') or term_or_food.get('surface_form') or term_or_food.get('canonical_name')
    made = 0
    for kind in kinds:
        key = digest('backfill', subject_kind, subject_id, kind)
        made += t.insert_ignore('tr_jobs', dict(job_id=new_id('TRJB'), job_key=key, job_kind=kind, subject_kind=subject_kind,
                                                subject_id=subject_id, subject_name=(name or '')[:1000],
                                                params_json={'geo': 'KR', 'provisional': provisional}, status='QUEUED' if provider else 'WAITING_PROVIDER',
                                                priority=5 if provisional else 3, due_at=now, attempts=0, last_error=None if provider else 'NO_ACTIVE_PROVIDER',
                                                lease_owner=None, lease_until=None, batch_id=None, created_at=now, started_at=None, finished_at=None,
                                                updated_at=now))
    return made
