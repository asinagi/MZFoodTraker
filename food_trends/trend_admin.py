"""TREND-UPGRADE-2 Admin side of the candidate pipeline: exception handling and audit, not a mandatory approval queue.

Reads: the candidate list with the LLM verdict, gates and next review, one term's full record (judgements, decisions,
events, evidence of the last 31 days), LLM usage per model, the effective approval mode and settings, the source and LLM
transfer policy. Actions (each needs actor_ref and reason and is recorded in tr_events):
  approve      manual approval (MANUAL_APPROVE, carried out by trend_bridge with HUMAN_APPROVAL)
  reject       manual rejection; the label also goes to the evaluation export
  revoke       cancel an automatic or manual approval (tracking stopped by the bridge; the food is not deleted)
  undo_merge   undo an LLM merge with an approved food (the merge is never retried for that food)
  override     replace the semantic verdict (type, food confidence, canonical name, aliases); FOOD adds a lexicon entry
  requeue      send the term to the LLM again (resets the attempt count)
  setting      change a setting (auto_approval.mode, gates, weights) through TrendSettings with validation
"""
from datetime import datetime, timedelta, timezone

from . import source_policy
from .food_service import FoodError
from .llm_client import LlmClient, LlmConfig, public_use_allowed
from .term_extract import flat
from .trend_pipeline import mode as effective_mode
from .trend_settings import SettingsError, TrendSettings
from .trend_store import digest, new_id

LIST_STATES = ('NLP_FILTERED', 'LLM_PENDING', 'LLM_VALIDATED', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL', 'AUTO_APPROVED',
               'MANUALLY_APPROVED', 'TRACKING', 'REJECTED', 'MERGED', 'DORMANT', 'REACTIVATED')
OPEN = ('NLP_FILTERED', 'LLM_PENDING', 'LLM_VALIDATED', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL', 'REJECTED', 'DORMANT',
        'REACTIVATED', 'MERGED')
APPROVED = ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')
ENTITY = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'BRAND', 'RESTAURANT', 'GENERAL_KEYWORD', 'PERSON', 'NON_FOOD')


def _text(value, limit, field):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise FoodError('%s을(를) 확인하세요.' % field)
    return value.strip()


class TrendAdmin:
    def __init__(self, store, clock=None, environ=None, bridge=None):
        self.store, self.environ, self.bridge = store, environ, bridge
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.settings = TrendSettings(store)

    # reads ------------------------------------------------------------------------------------------------------

    def overview(self):
        s = self.settings.load()
        m, note = effective_mode(s, self.environ)
        with self.store.tx() as t:
            counts = {r['state']: r['n'] for r in t.rows('SELECT state, count(*) n FROM tr_terms GROUP BY state')}
            decisions = t.rows('SELECT decision_id, term_id, decided_at, stage, outcome, status, actor_ref, reason, executed_at, error, food_id '
                               'FROM tr_decisions ORDER BY decided_at DESC' + t.limit(50), table='tr_decisions')
        client = LlmClient(self.store, LlmConfig(self.environ))
        return {'mode': {'setting': s['auto_approval']['mode'], 'effective': m, 'note': note,
                         'auto_approval_enabled_env': str((self.environ or __import__('os').environ).get('AUTO_APPROVAL_ENABLED', '')).lower() == 'true'},
                'states': counts, 'gates': s['auto_approval_gates'], 'llm_settings': s['llm'], 'review_hours': s['review_hours'],
                'llm': dict(client.config.public(), usage=client.usage(self.clock())), 'decisions': decisions,
                'terms_notice': self._terms_notice()}

    def _terms_notice(self):
        allowed, terms = public_use_allowed(self.environ)
        if allowed:
            return '%s: 공개 사용 가능(%s)' % (terms['provider'], terms['reference'] or terms['scope'])
        return ('%s 약관 범위 %s: %s → 공개 서비스의 자동 승인·LLM 결과 공개는 보류, 섀도 모드에서 관리자만 결과 열람'
                % (terms['provider'], terms['scope'], terms['reference']))

    def candidates(self, state=None, limit=200):
        where, binds = "state IN (%s)" % ','.join("'%s'" % s for s in LIST_STATES), {}
        if state:
            if state not in LIST_STATES:
                raise FoodError('상태를 확인하세요.')
            where, binds = 'state=:b_s', {'b_s': state}
        with self.store.tx() as t:
            rows = t.rows('SELECT term_id, surface_form, canonical_name, category, term_class, food_confidence, llm_entity_type, llm_food_confidence, '
                          'trend_context, ad_risk, state, state_changed_at, discovery_score, evidence_confidence, next_review_at, provisional_since, '
                          'gates_json, override_json, food_id, alias_of_food_id, last_seen_at, llm_judgement_id, discovery_parts_json FROM tr_terms WHERE ' + where +
                          ' ORDER BY discovery_score DESC, last_seen_at DESC' + t.limit(limit), binds, 'tr_terms')
        for r in rows:
            g = r.pop('gates_json') or {}
            r['gates_failed'] = g.get('failed')
            r['gates_checked_at'] = g.get('checked_at')
            # simple-v1: the public (rule) tier and score, and the internal tier with the LLM's entity type (admin only)
            parts = r.pop('discovery_parts_json') or {}
            simple = parts.get('simple') or {}
            # semantic-rules-v1 (2026-12-09): the rule-only semantic record (decision, canonical name, parent, brand, specificity)
            sem = parts.get('semantic') or {}
            r['semantic'] = {k: sem.get(k) for k in ('decision', 'reason', 'canonical_name', 'entity_type', 'parent_entity', 'aliases',
                                                     'related_brand', 'specificity', 'interest')} if sem.get('decision') else None
            if r['semantic'] is not None:
                r['semantic']['own_mentions_7d'] = (sem.get('context_relevance') or {}).get('own_7d')
            r['simple'] = {k: simple.get(k) for k in ('tier', 'score', 'popularity', 'momentum', 'momentum_basis', 'mentions_7d', 'type',
                                                       'reason', 'track_recommended', 'tier_since')} if simple.get('version') else None
            if r['simple'] is not None:
                r['simple']['internal_tier'] = (simple.get('internal') or {}).get('tier')
        return rows

    def term(self, term_id):
        with self.store.tx() as t:
            term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': term_id}, 'tr_terms')
            if term is None:
                raise FoodError('후보를 찾을 수 없습니다.', 404)
            term['judgements'] = t.rows('SELECT * FROM tr_llm_judgements WHERE term_id=:b_t ORDER BY created_at DESC' + t.limit(10),
                                        {'b_t': term_id}, 'tr_llm_judgements')
            term['decisions'] = t.rows('SELECT * FROM tr_decisions WHERE term_id=:b_t ORDER BY decided_at DESC', {'b_t': term_id}, 'tr_decisions')
            term['events'] = t.rows("SELECT * FROM tr_events WHERE subject_kind='TERM' AND subject_id=:b_t ORDER BY occurred_at DESC" + t.limit(50),
                                    {'b_t': term_id}, 'tr_events')
            term['evidence'] = t.rows('SELECT e.source_code, e.evidence_kind, e.observed_at, e.outlet, d.title, d.url, d.promo, d.status doc_status '
                                      'FROM tr_evidence e LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE e.term_id=:b_t AND e.status=\'ACTIVE\' '
                                      'ORDER BY e.observed_at DESC' + t.limit(40), {'b_t': term_id})
            term['jobs'] = t.rows('SELECT job_kind, status, last_error, due_at FROM tr_jobs WHERE subject_id IN (:b_t, :b_f)',
                                  {'b_t': term_id, 'b_f': term['food_id'] or '-'})
        for e in term['evidence']:
            if e['source_code'] == 'instagram_cotag':
                e['title'] = None  # admin sees that an Instagram signal exists, never post content
        return term

    def policy(self):
        return source_policy.summary(self.environ)

    def export_labels(self):
        """Admin decisions as evaluation labels: name and label only (no source text), for LLM_EVALUATION."""
        with self.store.tx() as t:
            rows = t.rows("SELECT surface_form, override_json, state FROM tr_terms WHERE override_json IS NOT NULL", table='tr_terms')
        out = []
        for r in rows:
            ov = r['override_json'] or {}
            label = ov.get('entity_type') or ('NON_FOOD' if ov.get('manual') == 'REJECT' else 'FOOD' if ov.get('manual') == 'APPROVE' else None)
            if label:
                out.append({'name': r['surface_form'], 'label': label, 'source': 'admin'})
        return out

    # actions ----------------------------------------------------------------------------------------------------

    def act(self, action, body):
        if not isinstance(body, dict):
            raise FoodError('요청을 확인하세요.')
        actor, reason = _text(body.get('actor_ref'), 100, '처리자'), _text(body.get('reason'), 1000, '사유')
        if action == 'setting':
            try:
                self.settings.update(body.get('key'), body.get('value'), actor, reason)
            except SettingsError as exc:
                raise FoodError(str(exc)) from None
            return self.overview()
        handler = {'approve': self._approve, 'reject': self._reject, 'revoke': self._revoke, 'undo_merge': self._undo_merge,
                   'override': self._override, 'requeue': self._requeue}.get(action)
        if handler is None:
            raise FoodError('지원하지 않는 작업입니다.', 404)
        now = self.clock()
        with self.store.tx() as t:
            term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': body.get('term_id')}, 'tr_terms')
            if term is None:
                raise FoodError('후보를 찾을 수 없습니다.', 404)
            if body.get('expected_revision') is not None and body['expected_revision'] != term['revision']:
                raise FoodError('다른 처리로 후보가 바뀌었습니다. 새로 조회하세요.', 409)
            handler(t, term, body, actor, reason, now)
        if self.bridge is not None and action in ('approve', 'revoke'):
            try:
                self.bridge.run()
            except Exception:
                pass  # the admin loop retries; the decision stays PENDING_EXECUTION
        return self.term(term['term_id'])

    def _set(self, t, term, changes, now, actor, reason, action):
        changes = dict(changes, updated_at=now, revision=term['revision'] + 1)
        if 'state' in changes and changes['state'] != term['state']:
            changes['state_changed_at'] = now
        self.store.event(t, 'TERM', term['term_id'], action, actor, reason, from_state=term['state'], to_state=changes.get('state', term['state']),
                         details={k: v for k, v in changes.items() if k in ('override_json', 'alias_of_food_id')})
        t.update('tr_terms', {'term_id': term['term_id']}, changes)

    def _decision(self, t, term, outcome, status, actor, reason, now):
        t.insert('tr_decisions', dict(decision_id=new_id('TRDC'), term_id=term['term_id'], decided_at=now, stage='MANUAL', outcome=outcome,
                                      gates_json=term['gates_json'] or {}, status=status,
                                      request_key='trend-manual:%s:%s:%d' % (outcome, term['term_id'], term['revision']), food_id=term['food_id'],
                                      candidate_id=term['candidate_id'], target_id=None, actor_ref=actor, reason=reason, executed_at=None,
                                      error=None, result_json={}))

    def _approve(self, t, term, body, actor, reason, now):
        if term['state'] not in OPEN or term['state'] == 'MERGED':
            raise FoodError('승인할 수 있는 상태가 아닙니다.', 409)
        ov = dict(term['override_json'] or {}, manual='APPROVE', by=actor, at=now.isoformat())
        if body.get('canonical_name') is not None:
            ov['canonical_name'] = _text(body['canonical_name'], 60, '대표명')
        if body.get('entity_type') is not None:
            if body['entity_type'] not in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT'):
                raise FoodError('승인할 음식 유형을 확인하세요.')
            ov['entity_type'] = body['entity_type']
        if body.get('aliases') is not None:
            if not isinstance(body['aliases'], list) or len(body['aliases']) > 10:
                raise FoodError('별칭은 10개 이하 목록입니다.')
            ov['aliases'] = [_text(a, 60, '별칭') for a in body['aliases']]
        self._decision(t, term, 'MANUAL_APPROVE', 'PENDING_EXECUTION', actor, reason, now)
        self._set(t, term, {'state': 'MANUALLY_APPROVED', 'override_json': ov}, now, actor, reason, 'MANUAL_APPROVE')

    def _reject(self, t, term, body, actor, reason, now):
        if term['state'] in APPROVED:
            raise FoodError('승인된 후보는 승인 취소(revoke)를 쓰세요.', 409)
        self._decision(t, term, 'MANUAL_REJECT', 'RECORDED', actor, reason, now)
        ov = dict(term['override_json'] or {}, manual='REJECT', by=actor, at=now.isoformat())
        self._set(t, term, {'state': 'REJECTED', 'override_json': ov}, now, actor, reason, 'MANUAL_REJECT')

    def _revoke(self, t, term, body, actor, reason, now):
        if term['state'] not in APPROVED:
            raise FoodError('승인된 후보만 취소할 수 있습니다.', 409)
        self._decision(t, term, 'REVOKE', 'PENDING_EXECUTION', actor, reason, now)
        self.store.event(t, 'TERM', term['term_id'], 'REVOKE_REQUESTED', actor, reason)

    def _undo_merge(self, t, term, body, actor, reason, now):
        if term['state'] != 'MERGED' or not term['alias_of_food_id']:
            raise FoodError('병합된 후보가 아닙니다.', 409)
        ov = dict(term['override_json'] or {}, no_merge=term['alias_of_food_id'], by=actor, at=now.isoformat())
        self._decision(t, term, 'UNDO_MERGE', 'RECORDED', actor, reason, now)
        self._set(t, term, {'state': 'WATCHLIST', 'alias_of_food_id': None, 'merged_into': None, 'override_json': ov,
                            'next_review_at': now}, now, actor, reason, 'UNDO_MERGE')

    def _override(self, t, term, body, actor, reason, now):
        kind = body.get('entity_type')
        if kind not in ENTITY:
            raise FoodError('유형을 확인하세요.')
        conf = body.get('food_confidence', 95 if kind in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT') else 0)
        if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not 0 <= conf <= 100:
            raise FoodError('음식 확신은 0~100입니다.')
        ov = dict(term['override_json'] or {}, entity_type=kind, food_confidence=float(conf), by=actor, at=now.isoformat())
        if body.get('canonical_name'):
            ov['canonical_name'] = _text(body['canonical_name'], 60, '대표명')
        if body.get('trend_context') in ('POSITIVE', 'NEUTRAL', 'NEW_PRODUCT', 'PROMOTIONAL', 'RETROSPECTIVE', 'UNRELATED', 'UNKNOWN'):
            ov['trend_context'] = body['trend_context']
        is_food = kind in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')
        state = term['state']
        if not is_food and state not in APPROVED:
            state = 'REJECTED'
        elif is_food and state in ('REJECTED', 'NLP_FILTERED', 'LLM_PENDING', 'DORMANT', 'WATCHLIST'):
            state = 'PROVISIONAL_TRACKING'
        changes = {'override_json': ov, 'state': state, 'llm_entity_type': kind, 'llm_food_confidence': float(conf)}
        if state == 'PROVISIONAL_TRACKING' and term['state'] != state:
            changes.update(provisional_since=now, next_review_at=now)
        self._decision(t, term, 'OVERRIDE', 'RECORDED', actor, reason, now)
        self._set(t, term, changes, now, actor, reason, 'OVERRIDE')
        if is_food:  # the correction feeds the rule judge's lexicon (a name only, no source text)
            t.insert_ignore('tr_lexicon', dict(entry_id=digest('admin', flat(term['surface_form'])), normalized_form=flat(term['surface_form']),
                                               surface_form=term['surface_form'][:1000], category=kind, lexicon_source='admin_override',
                                               licence_note='관리자 판정', added_at=now))

    def _requeue(self, t, term, body, actor, reason, now):
        if term['state'] in APPROVED:
            raise FoodError('승인된 후보는 다시 보내지 않습니다.', 409)
        self._set(t, term, {'state': 'LLM_PENDING', 'llm_attempts': 0, 'llm_input_hash': None}, now, actor, reason, 'REQUEUE')
