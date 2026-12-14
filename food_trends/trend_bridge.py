"""TREND-UPGRADE-2 Bridge: the admin runtime carries out trend decisions with the existing approval and tracking code.

The trend worker writes only tr_* tables. Core changes (food, aliases, candidate, tracking target) are made here, in the
admin runtime that owns core writes, through the same services an admin uses (FoodService review, TrackingService
register/activate/stop), so an automatic and a manual approval produce the same records. Every step has a request key
derived from the decision id, so a retry after a crash or a restart replays instead of duplicating (request 2 §8, §15).

  APPROVE / MANUAL_APPROVE  trend-submit (core candidate, source trend_discovery) -> trend-review create (AUTO_APPROVAL or
                            HUMAN_APPROVAL) -> Instagram tracking when the 7-day hashtag budget keeps its reserve
                            -> backfill jobs -> term TRACKING; a failed execution sends a term without a food back to
                            PENDING_APPROVAL for a person (reopen). trend-v2.3: a rule-based approval (actor
                            rule-auto-approval, rule_approval.py) uses the rule's entity type and the term's own name, never an
                            LLM type, name or alias; a full budget first stops the least-interest food's search (_make_room)
  REVOKE                   tracking stop; the food entity is kept (no deletion) and hidden from trend rankings
"""
from datetime import datetime, timezone

from .food_service import FoodError
from .term_extract import flat
from .trend_pipeline import approval_names, queue_backfill
from .trend_settings import TrendSettings

# The core's kind of an approved subject. trend-v2.2: a brand, a store, a food type or a way of eating is a FOOD_CONCEPT in the
# core (food-related, not one dish) and a recipe a DISH; the finer type stays with the approval (tr_terms) as metadata.
KIND = {'FOOD': 'DISH', 'FOOD_PRODUCT': 'PRODUCT', 'INGREDIENT': 'INGREDIENT', 'BRAND': 'FOOD_CONCEPT', 'RESTAURANT': 'FOOD_CONCEPT',
        'STORE': 'FOOD_CONCEPT', 'FOOD_TYPE': 'FOOD_CONCEPT', 'RECIPE': 'DISH', 'METHOD': 'FOOD_CONCEPT'}
IG_SOFT_LIMIT = 28


class TrendBridge:
    def __init__(self, store, foods, tracking, settings=None, clock=None):
        self.store, self.foods, self.tracking = store, foods, tracking
        self.settings = settings or TrendSettings(store)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def run(self, limit=10):
        if not self.store.ready():
            return {'skipped': 'TREND_SCHEMA_NOT_READY'}
        now = self.clock()
        with self.store.tx() as t:
            pending = t.rows("SELECT * FROM tr_decisions WHERE status='PENDING_EXECUTION' ORDER BY decided_at" + t.limit(limit),
                             table='tr_decisions')
        report = {'executed': 0, 'failed': 0}
        for d in pending:
            progress = {}
            try:
                result = self.execute(d, now, progress)
                self._finish(d, 'EXECUTED', result, None, now)
                report['executed'] += 1
            except (FoodError, ValueError, KeyError) as exc:
                self._finish(d, 'FAILED', progress, str(exc)[:500], now)
                self.reopen(d, progress, str(exc), now)
                report['failed'] += 1
        return report

    def reopen(self, d, progress, error, now):
        """A failed approval does not leave its term looking approved without a food. With no food created the term returns to
        the approval queue for a person (the pipeline does not approve it automatically again: previous_execution_failed);
        when the food was created and a later step failed, the term keeps its state and is linked to the food, so revoke and
        tracking work as usual. The decision row keeps the error for the admin screen."""
        if d['outcome'] not in ('APPROVE', 'MANUAL_APPROVE'):
            return
        try:
            term, _ = self._term(d['term_id'])
            if term['state'] not in ('AUTO_APPROVED', 'MANUALLY_APPROVED'):
                return
            if progress.get('food_id'):
                self._set_term(term, {'food_id': progress['food_id'], 'candidate_id': progress.get('candidate_id')}, now,
                               '음식 생성 후 단계 실패: ' + error[:200])
            else:
                self._set_term(term, {'state': 'PENDING_APPROVAL', 'next_review_at': None}, now,
                               '승인 실행 실패 — 관리자 검토 필요: ' + error[:200])
        except (FoodError, ValueError, KeyError):
            pass  # the FAILED decision and its event already say what happened

    def _finish(self, d, status, result, error, now):
        with self.store.tx() as t:
            t.update('tr_decisions', {'decision_id': d['decision_id']},
                     {'status': status, 'result_json': result, 'error': error, 'executed_at': now, 'food_id': result.get('food_id'),
                      'candidate_id': result.get('candidate_id'), 'target_id': result.get('target_id')})
            self.store.event(t, 'DECISION', d['decision_id'], 'BRIDGE_' + status, 'trend-bridge', error or d['outcome'],
                             details={'term_id': d['term_id'], 'result': result})

    def _term(self, term_id):
        with self.store.tx() as t:
            term = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': term_id}, 'tr_terms')
            j = t.one('SELECT * FROM tr_llm_judgements WHERE judgement_id=:b_j', {'b_j': term['llm_judgement_id']},
                      'tr_llm_judgements') if term and term['llm_judgement_id'] else None
        if term is None:
            raise KeyError('term')
        return term, j

    def _set_term(self, term, changes, now, reason):
        with self.store.tx() as t:
            cur = t.one('SELECT * FROM tr_terms WHERE term_id=:b_t', {'b_t': term['term_id']}, 'tr_terms')
            changes = dict(changes, updated_at=now, revision=cur['revision'] + 1)
            if changes.get('state') and changes['state'] != cur['state']:
                changes['state_changed_at'] = now
                self.store.event(t, 'TERM', cur['term_id'], 'STATE', 'trend-bridge', reason, from_state=cur['state'], to_state=changes['state'])
            t.update('tr_terms', {'term_id': cur['term_id']}, changes)

    def execute(self, d, now, progress=None):
        if d['outcome'] in ('APPROVE', 'MANUAL_APPROVE'):
            return self._approve(d, now, {} if progress is None else progress)
        if d['outcome'] == 'REVOKE':
            return self._revoke(d, now)
        raise ValueError('UNSUPPORTED_OUTCOME')

    def _approve(self, d, now, progress):
        from .discovery_engine import CoreView
        term, j = self._term(d['term_id'])
        ov = term['override_json'] or {}
        gates = d['gates_json'] or {}
        if isinstance(gates, str):
            import json
            gates = json.loads(gates)
        rule = d['actor_ref'] == 'rule-auto-approval'
        if rule:
            # trend-v2.3 rule-based approval: the rule's type and the term's own name only -- no LLM type, name or alias
            entity = gates.get('entity_type') or (term['term_class'] if term['term_class'] in KIND else 'FOOD')
            canonical, model, manual = term['surface_form'], [], []
            summary = '유행 탐지 rule: 규칙 기반 자동 편입(LLM 미사용), 결정 %s' % d['decision_id']
        else:
            entity = ov.get('entity_type') or term['llm_entity_type'] or (term['term_class'] if term['term_class'] in KIND else 'FOOD')
            canonical, model, manual = approval_names(term, j)
            summary = '유행 탐지 %s: 발견 점수 %s, LLM 음식 확신 %s, 결정 %s' % (
                'automatic' if d['outcome'] == 'APPROVE' else 'manual', term['discovery_score'], term['llm_food_confidence'], d['decision_id'])
        kind = KIND.get(entity)
        if kind is None:
            raise ValueError('NOT_A_FOOD_TYPE')
        # one key per decision: the payload names the decision, so a per-term key made a second approval after a failed one a
        # request-key conflict; the core still keeps one candidate per name (candidate_key), so nothing is duplicated
        sub = self.foods.trend_command('trend-submit', {'request_key': 'trend-submit:%s:%s' % (term['term_id'], d['decision_id']),
                                                        'name': term['surface_form'][:60],
                                                        'entity_kind': kind, 'aliases': [], 'evidence': {'summary': summary,
                                                        'term_id': term['term_id'], 'decision_id': d['decision_id']}})
        result = {'candidate_id': sub['candidate_id']}
        progress['candidate_id'] = sub['candidate_id']
        if sub['status'] == 'RESOLVED':  # the name is already an approved alias: a merge, not a new food
            food_id = (sub.get('resolution') or {}).get('food_id')
            self._set_term(term, {'state': 'MERGED', 'candidate_id': sub['candidate_id'], 'alias_of_food_id': food_id, 'merged_into': food_id},
                           now, '이미 승인된 별칭과 같음')
            return dict(result, food_id=food_id, merged=True)
        if sub['status'] != 'NEEDS_REVIEW':
            raise ValueError('CORE_CANDIDATE_' + sub['status'])
        # a model alias that is already another food's name is refused by the core: drop it (recorded) rather than fail the
        # approval; an admin's own alias is passed on, so a clash there fails visibly (E2E 2026-12-08). The food this candidate
        # already became (an attempt that crashed after the review) is not "another" food: its names replay unchanged.
        with self.store.tx() as t:
            own = t.scalar('SELECT resolved_food_id FROM food_candidates WHERE candidate_id=:b_c', {'b_c': sub['candidate_id']})
        known = CoreView(self.store).known
        dropped = [a for a in model if known.get(flat(a)) not in (None, own)]
        aliases = list(dict.fromkeys([a for a in model if a not in dropped] + manual))[:10]
        approved = self.foods.trend_command('trend-review', {
            'request_key': 'trend-review:' + d['decision_id'], 'candidate_id': sub['candidate_id'], 'expected_revision': sub['revision'],
            'canonical_name': canonical[:60], 'entity_kind': kind, 'aliases': aliases,
            'method': 'AUTO_APPROVAL' if d['outcome'] == 'APPROVE' else 'HUMAN_APPROVAL', 'actor_ref': d['actor_ref'][:100],
            'reason': d['reason'][:1000]})
        food_id = approved['resolution']['food_id']
        progress['food_id'] = food_id
        result.update(food_id=food_id, canonical_name=canonical, aliases=aliases)
        if dropped:
            result['dropped_aliases'] = dropped
        result['tracking'] = self._track(d, food_id, sub['candidate_id'])
        if result['tracking'].get('target_id'):
            result['target_id'] = result['tracking']['target_id']
        s = self.settings.load()
        with self.store.tx() as t:
            result['backfill_jobs'] = queue_backfill(t, self.store, {'canonical_name': canonical}, now, s, food_id=food_id)
        self._set_term(term, {'state': 'TRACKING', 'food_id': food_id, 'candidate_id': sub['candidate_id']}, now,
                       '자동 승인 실행' if d['outcome'] == 'APPROVE' else '관리자 승인 실행')
        return result

    def _track(self, d, food_id, candidate_id):
        s = self.settings.load()['auto_track_on_approval']
        if not s.get('instagram_graph'):
            return {'status': 'NOT_REQUESTED'}
        accounts = [a for a in self.tracking.accounts.values() if a.source_id == 'instagram_graph' and getattr(a, 'mode', '') == 'live']
        if not accounts:
            return {'status': 'NO_LIVE_ACCOUNT'}
        with self.store.tx() as t:
            active = t.scalar("SELECT count(*) n FROM tracking_targets WHERE source_id='instagram_graph' AND status='ACTIVE'")
        made_room = None
        if active > IG_SOFT_LIMIT - int(s.get('min_free_hashtags', 6)):
            made_room = self._make_room(d, food_id)
            if made_room is None:
                return {'status': 'DEFERRED_HASHTAG_BUDGET', 'active_targets': active, 'reserve': s.get('min_free_hashtags')}
        meta = {'actor_ref': d['actor_ref'][:100], 'reason': '유행 탐지 승인과 함께 Instagram 추적 시작'}
        target = self.tracking.command('register', dict(meta, request_key='trend-track:%s:register' % d['decision_id'], food_id=food_id,
                                                        source_id='instagram_graph', account_scope=accounts[0].account_scope,
                                                        candidate_id=candidate_id))
        if target.get('status') == 'PENDING':
            target = self.tracking.command('activate', dict(meta, request_key='trend-track:%s:activate' % d['decision_id'],
                                                            target_id=target['target_id'], expected_revision=target['revision'], approved=True))
        out = {'status': target.get('status'), 'target_id': target.get('target_id')}
        if made_room:
            out['made_room'] = made_room
        return out

    def _make_room(self, d, food_id):
        """trend-v2.3 (owner request §5: when the collection budget is short, re-prioritize): the active Instagram targets are at
        the budget, so the approved food with the least current interest gives its search up for the new subject -- one that
        trend_v2 rates DORMANT, else COOLING, and that is in neither public list, lowest popularity first. Its target is
        stopped, never deleted: the food, its aliases and its whole history stay, and an admin can track it again. None when
        no such food exists (the new subject's tracking is deferred, as before)."""
        with self.store.tx() as t:
            rows = [dict(r) for r in t.rows(
                "SELECT t.target_id, t.revision, t.food_id, s.lifecycle FROM tracking_targets t JOIN tr_food_state s ON s.food_id=t.food_id "
                "WHERE t.source_id='instagram_graph' AND t.status='ACTIVE' AND s.lifecycle IN ('DORMANT','COOLING') "
                "AND s.public_status NOT IN ('RISING','SUSTAINED') AND t.food_id<>:b_f", {'b_f': food_id})]
            for r in rows:
                r['p'] = t.scalar("SELECT popularity FROM tr_food_days WHERE food_id=:b_f AND popularity IS NOT NULL "
                                  "ORDER BY day_key DESC" + t.limit(1), {'b_f': r['food_id']})
        if not rows:
            return None
        rows.sort(key=lambda r: (0 if r['lifecycle'] == 'DORMANT' else 1, r['p'] if r['p'] is not None else -1, r['food_id']))
        victim = rows[0]
        self.tracking.command('stop', {'request_key': 'trend-room:%s:%s' % (d['decision_id'], victim['target_id']),
                                       'target_id': victim['target_id'], 'expected_revision': victim['revision'],
                                       'actor_ref': d['actor_ref'][:100],
                                       'reason': '해시태그 예산이 차서 관심도가 낮은 추적(%s)을 새 승인 대상에 양보' % victim['lifecycle']})
        return {'stopped_target_id': victim['target_id'], 'food_id': victim['food_id'], 'lifecycle': victim['lifecycle'], 'popularity': victim['p']}

    def _revoke(self, d, now):
        term, _ = self._term(d['term_id'])
        result = {'food_id': term['food_id'], 'stopped': []}
        if term['food_id']:
            with self.store.tx() as t:
                targets = t.rows("SELECT target_id, revision, status FROM tracking_targets WHERE food_id=:b_f AND status IN ('ACTIVE','PENDING','PAUSED','BLOCKED')",
                                 {'b_f': term['food_id']})
            for tg in targets:
                self.tracking.command('stop', {'request_key': 'trend-revoke:%s:%s' % (d['decision_id'], tg['target_id']),
                                               'target_id': tg['target_id'], 'expected_revision': tg['revision'],
                                               'actor_ref': d['actor_ref'][:100], 'reason': d['reason'][:1000]})
                result['stopped'].append(tg['target_id'])
        self._set_term(term, {'state': 'REJECTED', 'override_json': dict(term['override_json'] or {}, revoked=True, revoked_at=now.isoformat(),
                                                                          by=d['actor_ref'])}, now, '승인 취소')
        result['note'] = '음식 개체는 삭제하지 않음(비파괴). 유행 순위에서 제외.'
        return result
