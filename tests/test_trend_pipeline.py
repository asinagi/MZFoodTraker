"""TREND-UPGRADE-2: the candidate pipeline end to end on the SQLite stand-in with a fake NIM wire (no request leaves the
process). Request 2 §15 scenarios: discovery -> LLM -> provisional -> gates -> shadow / automatic approval through the
existing review and tracking commands; non-food exclusion; alias merge only when grounded; re-evaluation on new evidence
only; API failure, fallback, 429, budget, invalid JSON and invented evidence ids; revoke; restart recovery; data policy
(nothing from Instagram, no headline or URL in a request) and no credential anywhere in the records."""
import json
import unittest
from datetime import timedelta

from trend_support import NOW, FakeNim, World, approve, doc, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

DJ = verdict('두쫀쿠', canonical_name='두바이 쫀득 쿠키', aliases=['두바이쫀득쿠키', '버터'])


def headlines(w, base=NOW):
    doc(w.store, 'press_kfoodtimes', "두쫀쿠 품절 행렬… '두바이 쫀득 쿠키' 열풍", base - timedelta(days=2))
    doc(w.store, 'press_thinkfood', '편의점 업계, 두쫀쿠 디저트 잇따라 선보여', base - timedelta(days=1))
    doc(w.store, 'press_kfoodtimes', '두쫀쿠 인기에 디저트 카페 매출 증가', base - timedelta(hours=10))


def second_day(w):
    w.clock.advance(hours=30)
    doc(w.store, 'press_thinkfood', '두쫀쿠 열풍 지속, 버터떡도 품절', w.clock() - timedelta(hours=3))
    return w.pipeline.run(w.clock())


def tracking_service(w):
    from food_trends.oracle_tracking import OracleTrackingService
    from food_trends.tracking_access import Account
    live = Account('instagram_graph', 'ig-test', configured=True, permission_verified=True, policy_allowed=True, mode='live')
    return OracleTrackingService(w.backend.execution, accounts=[live])


def bridge(w):
    from food_trends.trend_bridge import TrendBridge
    return TrendBridge(w.store, w.backend.foods, tracking_service(w), clock=w.clock)


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Pipeline(unittest.TestCase):
    def setUp(self):
        self.w = World(verdicts={'두쫀쿠': DJ, '버터떡': verdict('버터떡', food_confidence=70, decision='WATCHLIST')})
        approve(self.w.backend.foods, '두바이 초콜릿')
        press_runs(self.w.store, NOW)
        headlines(self.w)

    def tearDown(self):
        self.w.close()

    def test_shadow_mode_records_would_approve_and_changes_nothing_in_the_core(self):
        w = self.w
        first = w.pipeline.run(NOW)
        self.assertEqual(first['llm']['calls'], 1)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        self.assertEqual(term['canonical_name'], '두바이 쫀득 쿠키')         # grounded: it came out of the same headline
        jobs = self._jobs(term['term_id'])
        self.assertEqual(sorted(j['job_kind'] for j in jobs), ['RELATED', 'TS_90D'])   # provisional backfill set, waiting
        self.assertTrue(all(j['status'] == 'WAITING_PROVIDER' for j in jobs))
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PENDING_APPROVAL', term['gates_json'])
        self.assertEqual(term['gates_json']['failed'], [])
        self.assertGreaterEqual(term['gates_json']['metrics']['evidence_days'], 2)   # recorded for the shadow comparison only
        (d,) = w.decisions(term['term_id'])
        self.assertEqual((d['outcome'], d['status'], d['stage']), ('WOULD_APPROVE', 'RECORDED', 'SHADOW'))
        self.assertEqual([f['canonical_name'] for f in w.backend.foods.foods()], ['두바이 초콜릿'])   # nothing approved
        self.assertEqual(bridge(w).run(), {'executed': 0, 'failed': 0})

    def test_growth_below_the_gate_keeps_the_term_provisional(self):
        # follow-up 2026-12-07: steady everyday foods reached Discovery Score >= 75 on volume alone; growth decides
        from food_trends.trend_settings import TrendSettings
        w = self.w
        TrendSettings(w.store).update('auto_approval_gates', {'min_growth': 99}, 'test', '성장 관문 시험')
        w.pipeline.run(NOW)
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        self.assertEqual(term['gates_json']['failed'], ['growth'])          # everything else passed, as in the shadow test
        growth = term['gates_json']['checks']['growth']['value']
        self.assertGreaterEqual(growth, 65)                                  # so the default gate (65) lets it through
        self.assertEqual(w.decisions(term['term_id']), [])

    def test_a_fallback_judgement_never_passes_the_gates(self):
        class PrimaryDown(FakeNim):
            def __call__(self, url, body, headers, timeout):
                if body['model'] == 'z-ai/glm-5.3-flash':
                    self.requests.append({'url': url, 'model': body['model'], 'candidates': [], 'body': body})
                    return 503, '{"error":"x"}', {}
                return super().__call__(url, body, headers, timeout)
        w = World(transport=PrimaryDown({'두쫀쿠': DJ}))
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW)
        headlines(w)
        w.pipeline.run(NOW)
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        self.assertEqual(term['gates_json']['failed'], ['llm_primary_model'])
        self.assertEqual(term['gates_json']['checks']['llm_primary_model']['value'], 'nvidia/nemotron-3.5-lightning-30b-a3b')
        self.assertEqual(w.decisions(term['term_id']), [])

    def test_automatic_approval_reuses_review_and_tracking_and_is_idempotent(self):
        from food_trends.trend_settings import TrendSettings
        w = self.w
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '자동 승인 시험')
        w.pipeline.run(NOW)
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'AUTO_APPROVED')
        b = bridge(w)
        self.assertEqual(b.run(), {'executed': 1, 'failed': 0})
        self.assertEqual(b.run(), {'executed': 0, 'failed': 0})
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'TRACKING')
        food = w.backend.foods.food(term['food_id'])
        self.assertEqual(food['canonical_name'], '두바이 쫀득 쿠키')
        aliases = sorted(a['surface_form'] for a in food['approved_aliases'])
        self.assertEqual(aliases, ['두바이 쫀득 쿠키', '두바이쫀득쿠키', '두쫀쿠'])   # 버터 (a part of 버터떡, ungrounded) is not an alias
        cand = w.backend.foods.candidate(term['candidate_id'])
        self.assertEqual((cand['status'], cand['source_code']), ('RESOLVED', 'trend_discovery'))
        with w.store.tx() as t:
            method = t.scalar('SELECT resolution_method FROM food_candidates WHERE candidate_id=:b_c', {'b_c': term['candidate_id']})
            targets = t.rows('SELECT status, registration_method FROM tracking_targets WHERE food_id=:b_f', {'b_f': term['food_id']})
        self.assertEqual(method, 'AUTO_APPROVAL')
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]['registration_method'], 'DISCOVERY')
        (d,) = [x for x in w.decisions(term['term_id']) if x['outcome'] == 'APPROVE']
        self.assertEqual(d['status'], 'EXECUTED')
        self.assertEqual(sorted(j['job_kind'] for j in self._jobs(term['food_id'])), ['REGION', 'RELATED', 'TS_12M', 'TS_5Y', 'TS_90D'])
        # a later cycle does not decide again
        w.clock.advance(hours=7)
        w.pipeline.run(w.clock())
        self.assertEqual(len([x for x in w.decisions(term['term_id']) if x['outcome'] == 'APPROVE']), 1)

    def test_restart_between_steps_replays_instead_of_duplicating(self):
        from food_trends.trend_settings import TrendSettings
        w = self.w
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '시험')
        w.pipeline.run(NOW)
        second_day(w)

        class Crash(BaseException):
            pass
        first = bridge(w)
        original = first.tracking.command

        def die(*a, **k):
            raise Crash()
        first.tracking.command = die
        with self.assertRaises(Crash):       # the process died after the food was approved, before tracking
            first.run()
        self.assertEqual(self._decision()['status'], 'PENDING_EXECUTION')
        first.tracking.command = original
        report = bridge(w).run()              # a new bridge, as after a restart: the same request keys replay
        self.assertEqual(report, {'executed': 1, 'failed': 0})
        self.assertEqual(sorted(f['canonical_name'] for f in w.backend.foods.foods()), ['두바이 쫀득 쿠키', '두바이 초콜릿'])
        with w.store.tx() as t:
            self.assertEqual(t.scalar("SELECT count(*) n FROM food_candidates WHERE source_code='trend_discovery'"), 1)
            self.assertEqual(t.scalar('SELECT count(*) n FROM tracking_targets'), 1)

    def _decision(self):
        (d,) = [x for x in self.w.decisions() if x['outcome'] == 'APPROVE']
        return d

    def test_llm_is_never_called_twice_on_the_same_input(self):
        w = self.w
        w.pipeline.run(NOW)
        w.clock.advance(hours=30)
        w.pipeline.run(w.clock())
        self.assertEqual(len(w.nim.requests), 1)

    def test_revoke_stops_tracking_and_keeps_the_food(self):
        from food_trends.trend_settings import TrendSettings
        from food_trends import trend_admin
        w = self.w
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '시험')
        w.pipeline.run(NOW)
        second_day(w)
        b = bridge(w)
        b.run()
        term = w.term('두쫀쿠')
        admin = trend_admin.TrendAdmin(w.store, clock=w.clock, environ=w.env)
        admin.act('revoke', {'term_id': term['term_id'], 'actor_ref': 'reviewer', 'reason': '잘못된 자동 승인'})
        b.run()
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'REJECTED')
        self.assertTrue(term['override_json']['revoked'])
        with w.store.tx() as t:
            statuses = [r['status'] for r in t.rows('SELECT status FROM tracking_targets WHERE food_id=:b_f', {'b_f': term['food_id']})]
        self.assertEqual(statuses, ['STOPPED'])
        self.assertIn(term['food_id'], [f['food_id'] for f in w.backend.foods.foods()])   # not deleted

    def test_an_alias_that_names_another_food_holds_the_term_for_a_person(self):
        # E2E 2026-12-08 with the real GLM: "not the same food" (existing_food_id null) yet an alias copied from the offered food,
        # grounded because offered names count; the core refused it and the approval failed after the decision was taken
        from food_trends.trend_settings import TrendSettings
        from food_trends import trend_admin
        w = self.w
        doc(w.store, 'press_thinkfood', '두쫀쿠·두바이 초콜릿 디저트 나란히 인기', NOW - timedelta(hours=5))   # grounds the other name
        w.nim.verdicts['두쫀쿠'] = dict(DJ, aliases=['두바이쫀득쿠키', '두바이 초콜릿'])
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '시험')
        w.pipeline.run(NOW)
        second_day(w)
        term = w.term('두쫀쿠')
        self.assertEqual(term['gates_json']['failed'], ['not_existing_food'])
        self.assertEqual(term['gates_json']['checks']['not_existing_food']['value'], ['두바이 초콜릿'])
        self.assertEqual(term['state'], 'PROVISIONAL_TRACKING')
        self.assertEqual(w.decisions(term['term_id']), [])                   # no automatic decision
        admin = trend_admin.TrendAdmin(w.store, clock=w.clock, environ=w.env)
        admin.act('approve', {'term_id': term['term_id'], 'actor_ref': 'reviewer', 'reason': '다른 음식으로 확인'})
        self.assertEqual(bridge(w).run(), {'executed': 1, 'failed': 0})
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'TRACKING')
        aliases = sorted(a['surface_form'] for a in w.backend.foods.food(term['food_id'])['approved_aliases'])
        self.assertEqual(aliases, ['두바이 쫀득 쿠키', '두바이쫀득쿠키', '두쫀쿠'])
        (d,) = [x for x in w.decisions(term['term_id']) if x['outcome'] == 'MANUAL_APPROVE']
        self.assertEqual(d['result_json']['dropped_aliases'], ['두바이 초콜릿'])

    def test_a_failed_approval_returns_to_a_person_and_is_never_retried_automatically(self):
        from food_trends.trend_settings import TrendSettings
        from food_trends import trend_admin
        w = self.w
        w.env['AUTO_APPROVAL_ENABLED'] = 'true'
        TrendSettings(w.store).update('auto_approval', {'mode': 'ON'}, 'test', '시험')
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        admin = trend_admin.TrendAdmin(w.store, clock=w.clock, environ=w.env)
        # an admin alias that is already another food's name is passed on, so the core refuses it visibly
        admin.act('approve', {'term_id': term['term_id'], 'actor_ref': 'reviewer', 'reason': '승인', 'aliases': ['두바이 초콜릿']})
        self.assertEqual(bridge(w).run(), {'executed': 0, 'failed': 1})
        term = w.term('두쫀쿠')
        self.assertEqual((term['state'], term['food_id']), ('PENDING_APPROVAL', None))   # not left looking approved
        (d,) = [x for x in w.decisions(term['term_id']) if x['outcome'] == 'MANUAL_APPROVE']
        self.assertEqual(d['status'], 'FAILED')
        self.assertIn('별칭', d['error'])
        second_day(w)                                                        # ON mode, a later cycle
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'PENDING_APPROVAL')                  # stays in the admin's queue
        self.assertIn('previous_execution_failed', term['gates_json']['failed'])
        self.assertEqual([x for x in w.decisions(term['term_id']) if x['outcome'] == 'APPROVE'], [])
        admin.act('approve', {'term_id': term['term_id'], 'actor_ref': 'reviewer', 'reason': '별칭 정정', 'aliases': []})
        self.assertEqual(bridge(w).run(), {'executed': 1, 'failed': 0})       # a second approval of the same term goes through
        term = w.term('두쫀쿠')
        self.assertEqual(term['state'], 'TRACKING')
        with w.store.tx() as t:
            self.assertEqual(t.scalar("SELECT count(*) n FROM food_candidates WHERE source_code='trend_discovery'"), 1)

    def test_requests_carry_no_headline_url_or_credential(self):
        w = self.w
        w.pipeline.run(NOW)
        sent = json.dumps(w.nim.requests[0]['body'], ensure_ascii=False)
        for forbidden in ('품절 행렬', 'example.invalid', 'nvapi-test-not-a-key', '매출 증가'):
            self.assertNotIn(forbidden, sent)
        # the reference date the trend-context rule needs: as_of (KST) and days_ago per evidence item
        user = json.loads(w.nim.requests[0]['body']['messages'][1]['content'])
        self.assertEqual(user['as_of'], (NOW + timedelta(hours=9)).date().isoformat())
        self.assertTrue(all(isinstance(e['days_ago'], int) and e['days_ago'] >= 0 for c in user['candidates'] for e in c['evidence']))
        with w.store.tx() as t:
            stored = json.dumps([t.rows('SELECT * FROM tr_llm_calls'), t.rows('SELECT * FROM tr_llm_judgements')], ensure_ascii=False, default=str)
        self.assertNotIn('nvapi-test-not-a-key', stored)

    def _jobs(self, subject_id):
        with self.w.store.tx() as t:
            return t.rows('SELECT * FROM tr_jobs WHERE subject_id=:b_s', {'b_s': subject_id}, 'tr_jobs')


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Judgements(unittest.TestCase):
    def world(self, verdicts=None, transport=None, environ=None):
        w = World(verdicts=verdicts, transport=transport, environ=environ)
        self.addCleanup(w.close)
        press_runs(w.store, NOW)
        return w

    def test_non_food_is_excluded(self):
        # a brand outside any food category (trend-v2.2: a food brand, with a food category, is watched instead)
        w = self.world({'두쫀쿠': verdict('두쫀쿠', entity_type='BRAND', is_food=False, food_confidence=10, decision='REJECT', category='OTHER')})
        headlines(w)
        w.pipeline.run(NOW)
        self.assertEqual(w.term('두쫀쿠')['state'], 'REJECTED')

    def test_merge_needs_grounding(self):
        w = self.world({'두쫀쿠': verdict('두쫀쿠', decision='MERGE_EXISTING', existing_food_id='@first')})
        approve(w.backend.foods, '두바이 초콜릿')
        headlines(w)
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertNotEqual(term['state'], 'MERGED')          # 두바이 초콜릿 never appeared with it: a different food
        self.assertIsNone(term['alias_of_food_id'])

    def test_grounded_merge_links_to_the_existing_food(self):
        w = self.world({'두쫀쿠': verdict('두쫀쿠', decision='MERGE_EXISTING', existing_food_id='@first')})
        food_id = approve(w.backend.foods, '두바이 쫀득 쿠키')
        headlines(w)
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertEqual((term['state'], term['alias_of_food_id']), ('MERGED', food_id))

    def test_appearing_together_is_not_a_merge(self):
        # 마라샹궈 and 마라탕 share headlines; neither is an abbreviation of the other and no title equates them
        w = self.world({'마라샹궈': verdict('마라샹궈', category='MEAL', decision='MERGE_EXISTING', existing_food_id='@first')})
        approve(w.backend.foods, '마라탕')
        doc(w.store, 'press_kfoodtimes', '마라탕에 이어 마라샹궈도 인기', NOW - timedelta(days=2))
        doc(w.store, 'press_thinkfood', '마라샹궈 출시… 마라탕과 다른 맛으로 승부', NOW - timedelta(days=1))
        doc(w.store, 'press_kfoodtimes', '마라샹궈 열풍, 마라탕 뒤이어 판매 증가', NOW - timedelta(hours=10))
        w.pipeline.run(NOW)
        term = w.term('마라샹궈')
        self.assertNotEqual(term['state'], 'MERGED')
        self.assertIsNone(term['alias_of_food_id'])

    def test_a_title_that_equates_the_names_grounds_the_merge(self):
        # 크로플 is not a letter subsequence of 크루아상 와플, but the headline writes it as X(Y)
        w = self.world({'크로플': verdict('크로플', decision='MERGE_EXISTING', existing_food_id='@first')})
        food_id = approve(w.backend.foods, '크루아상 와플')
        doc(w.store, 'press_kfoodtimes', "'크로플'(크루아상 와플) 인기에 관련 메뉴 잇따라 출시", NOW - timedelta(days=2))
        doc(w.store, 'press_thinkfood', '크로플 열풍 지속, 카페 매출 증가', NOW - timedelta(days=1))
        doc(w.store, 'press_kfoodtimes', '편의점 업계, 크로플 디저트 잇따라 선보여', NOW - timedelta(hours=10))
        w.pipeline.run(NOW)
        term = w.term('크로플')
        self.assertEqual((term['state'], term['alias_of_food_id']), ('MERGED', food_id))
        self.assertNotIn('크루아상 와플)', json.dumps(w.nim.requests, ensure_ascii=False))   # the title itself is never sent

    def test_invalid_json_and_invented_evidence_ids_approve_nothing(self):
        w = self.world(transport=FakeNim(broken='not_json'))
        headlines(w)
        w.pipeline.run(NOW)
        term = w.term('두쫀쿠')
        self.assertEqual((term['state'], term['llm_judgement_id']), ('LLM_PENDING', None))
        with w.store.tx() as t:
            calls = t.rows('SELECT model, status, fallback_of FROM tr_llm_calls ORDER BY started_at')
        self.assertEqual([c['status'] for c in calls], ['INVALID_RESPONSE', 'INVALID_RESPONSE'])   # primary, then fallback once
        w2 = self.world({'두쫀쿠': verdict('두쫀쿠', evidence_ids=['E99'])})
        headlines(w2)
        w2.pipeline.run(NOW)
        term = w2.term('두쫀쿠')
        self.assertEqual(term['state'], 'LLM_PENDING')
        self.assertEqual(term['llm_attempts'], 1)
        with w2.store.tx() as t:
            j = t.one('SELECT valid, errors_json FROM tr_llm_judgements', table='tr_llm_judgements')
        self.assertEqual((j['valid'], j['errors_json']), (0, ['UNKNOWN_EVIDENCE_ID']))

    def test_rate_limit_budget_and_circuit(self):
        w = self.world(transport=FakeNim(status=429))
        headlines(w)
        r = w.pipeline.run(NOW)
        self.assertEqual(r['llm'].get('unavailable:RATE_LIMITED'), 1)
        self.assertEqual(len(w.nim.requests), 1)                    # no fallback during a provider cooldown
        self.assertEqual(w.term('두쫀쿠')['state'], 'LLM_PENDING')   # kept queued
        w3 = self.world({'두쫀쿠': DJ}, environ={'LLM_DAILY_REQUEST_LIMIT': '1'})
        headlines(w3)
        with w3.store.tx() as t:
            t.insert('tr_llm_calls', dict(call_id='C0', purpose='PIPELINE', provider='nvidia', model='m', started_at=NOW - timedelta(hours=1),
                                          finished_at=NOW, latency_ms=1, status='SUCCEEDED', http_status=200, prompt_tokens=1,
                                          completion_tokens=1, reasoning_tokens=0, candidates=1, valid_items=1, error_kind=None,
                                          fallback_of=None, prompt_version='x'))
        r = w3.pipeline.run(NOW)
        self.assertEqual(r['llm'].get('unavailable:BUDGET'), 1)
        self.assertEqual(len(w3.nim.requests), 0)

    def test_instagram_only_terms_are_not_sent(self):
        from food_trends.trend_store import digest
        w = self.world({'흑당밀크티': verdict('흑당밀크티')})
        with w.store.tx() as t:
            t.insert('tr_terms', dict(term_id='T_IG', normalized_form='흑당밀크티', surface_form='흑당밀크티', first_seen_at=NOW, last_seen_at=NOW,
                                      term_class='FOOD', food_confidence=70.0, class_reasons_json=[], state='LLM_PENDING', state_changed_at=NOW,
                                      classifier_version='x', revision=1, updated_at=NOW, llm_attempts=0))
            for i in range(3):
                t.insert('tr_evidence', dict(evidence_id=digest('ig', i), term_id='T_IG', source_code='instagram_cotag', evidence_kind='HASHTAG',
                                             doc_id=None, cluster_id=None, signal_key='ig:%d' % i, observed_at=NOW - timedelta(hours=i),
                                             collected_at=NOW, outlet=None, context_json={}, extractor='x', status='ACTIVE', expires_at=None))
        s = w.pipeline.settings.load()
        r = w.pipeline.step_llm(NOW, s)
        self.assertEqual(r.get('not_sendable'), 1)
        self.assertEqual(len(w.nim.requests), 0)
        self.assertEqual(w.term('흑당밀크티')['state'], 'WATCHLIST')


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class Extraction(unittest.TestCase):
    def test_headline_words_and_split_affixes(self):
        from food_trends.term_extract import Extractor
        e = Extractor([], use_kiwi=True)
        top = lambda title: [x['surface'] for x in e.extract(title) if x['part_of'] is None]
        self.assertEqual(top('주말 나들이 메뉴로 호떡 추천'), ['주말 나들이', '호떡'])          # 추천 ends the name
        self.assertEqual(top('딸기 생크림 케이크 인기 계속'), ['딸기 생크림 케이크'])          # 생+크림 is one word
        self.assertEqual(top('[광고] 흑당 밀크티 신메뉴 출시'), ['흑당 밀크티'])               # 흑+당, and 광고 is not a name
        self.assertEqual(top('신메뉴 출시'), [])
        self.assertEqual(top('과일들 판매 증가'), ['과일'])                                  # plural suffix stays off


class Offline(unittest.TestCase):
    def test_disabled_llm_keeps_everything_reviewable_without_requests(self):
        w = World(environ={'LLM_ENABLED': 'false'}, use_kiwi=KIWI)
        self.addCleanup(w.close)
        press_runs(w.store, NOW)
        headlines(w)
        r = w.pipeline.run(NOW)
        self.assertEqual(r['llm'], {'skipped': 'LLM_DISABLED'})
        self.assertEqual(len(w.nim.requests), 0)

    def test_settings_refuse_unknown_mode_and_bad_weights(self):
        from food_trends.trend_settings import SettingsError, TrendSettings
        w = World(use_kiwi=False)
        self.addCleanup(w.close)
        s = TrendSettings(w.store)
        with self.assertRaises(SettingsError):
            s.update('auto_approval', {'mode': 'YES'}, 'a', 'b')
        with self.assertRaises(SettingsError):
            s.update('trend_weights', {'growth': 0.9}, 'a', 'b')
        self.assertEqual(s.load()['auto_approval']['mode'], 'SHADOW')

    def test_mode_needs_both_switches(self):
        from food_trends.trend_pipeline import mode
        s = {'auto_approval': {'mode': 'ON'}}
        test = {'TREND_ENVIRONMENT': 'isolated-test'}
        self.assertEqual(mode(s, test)[0], 'SHADOW')
        self.assertEqual(mode(s, dict(test, AUTO_APPROVAL_ENABLED='true'))[0], 'SHADOW')
        self.assertEqual(mode(s, dict(test, AUTO_APPROVAL_ENABLED='true', LLM_ENABLED='true'))[0], 'ON')

    def test_public_automatic_approval_waits_for_terms_that_permit_it(self):
        """NVIDIA API Trial ToS §1.4: internal testing and evaluation only, not production. In a production deployment
        LIMITED/ON stays a shadow record on the trial key (or an unreviewed provider) until the owner records otherwise."""
        from food_trends.trend_pipeline import mode
        on = {'AUTO_APPROVAL_ENABLED': 'true', 'LLM_ENABLED': 'true'}
        for wanted in ('LIMITED', 'ON'):
            s = {'auto_approval': {'mode': wanted}}
            effective, note = mode(s, on)                                   # nothing set = production
            self.assertEqual(effective, 'SHADOW')
            self.assertIn('EVALUATION_ONLY', note)
            self.assertEqual(mode(s, dict(on, TREND_ENVIRONMENT='production'))[0], 'SHADOW')
            self.assertEqual(mode(s, dict(on, TREND_ENVIRONMENT='isolated-test'))[0], wanted)
            self.assertEqual(mode(s, dict(on, LLM_PROVIDER='cloudflare'))[0], 'SHADOW')     # UNREVIEWED is not permission
            self.assertEqual(mode(s, dict(on, LLM_PUBLIC_USE_CONFIRMED='groq'))[0], 'SHADOW')   # another provider's confirmation
            self.assertEqual(mode(s, dict(on, LLM_PUBLIC_USE_CONFIRMED='nvidia'))[0], wanted)   # e.g. after a subscription
        self.assertEqual(mode({'auto_approval': {'mode': 'SHADOW'}}, on), ('SHADOW', ''))

    def test_the_worker_takes_the_deployment_from_its_store(self):
        from food_trends.trend_worker import worker_env
        self.assertEqual(worker_env('oracle-production', environ={'TREND_ENVIRONMENT': 'isolated-test'})['TREND_ENVIRONMENT'], 'production')
        self.assertEqual(worker_env('oracle-test', environ={})['TREND_ENVIRONMENT'], 'isolated-test')
        self.assertEqual(worker_env('oracle-production', True, {})['TREND_COLLECT_ENABLED'], 'false')

    def test_providers_are_configuration(self):
        from food_trends.llm_client import LlmClient, LlmConfig
        account = 'ab' * 16
        cf = LlmConfig({'LLM_ENABLED': 'true', 'LLM_PROVIDER': 'cloudflare', 'CLOUDFLARE_ACCOUNT_ID': account, 'CLOUDFLARE_API_TOKEN': 'cf-SECRET',
                        'LLM_PRIMARY_MODEL': '@cf/zai-org/glm-4.7-flash'})
        self.assertEqual(cf.problems(), [])
        self.assertEqual(cf.daily_limit, 120)
        self.assertEqual(cf.terms()['scope'], 'UNREVIEWED')
        public = json.dumps(cf.public())
        self.assertNotIn(account, public)
        self.assertNotIn('cf-SECRET', public)
        self.assertEqual(LlmConfig({'LLM_PROVIDER': 'cloudflare', 'CLOUDFLARE_API_TOKEN': 'x'}).problems(), ['ACCOUNT_MISSING', 'MODEL_MISSING'])
        self.assertEqual(LlmConfig({'LLM_PROVIDER': 'groq', 'GROQ_API_KEY': 'g'}).problems(), ['MODEL_MISSING'])
        self.assertEqual(LlmConfig({'LLM_PROVIDER': 'other'}).problems(), ['PROVIDER_NOT_SUPPORTED'])
        nv = LlmConfig({'NVIDIA_API_KEY': 'k'})
        self.assertEqual((nv.provider, nv.primary, nv.daily_limit, nv.terms()['scope']), ('nvidia', 'z-ai/glm-5.3-flash', 200, 'EVALUATION_ONLY'))
        sent = []
        w = World(use_kiwi=False)
        self.addCleanup(w.close)

        def transport(url, body, headers, timeout):
            sent.append((url, body, headers))
            reply = {'choices': [{'message': {'content': '{"results": []}'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 10}}
            return 200, json.dumps(reply), {}
        for cfg in (cf, LlmConfig(dict(w.env))):
            LlmClient(w.store, cfg, transport=transport, sleep=lambda s: None, clock=w.clock).complete(
                [{'role': 'user', 'content': '{}'}], {'type': 'object'}, purpose='EVALUATION', prompt_version='test')
        (cf_url, cf_body, cf_headers), (nv_url, nv_body, _) = sent
        self.assertEqual(cf_url, 'https://api.cloudflare.com/client/v4/accounts/%s/ai/v1/chat/completions' % account)
        self.assertEqual(cf_headers['Authorization'], 'Bearer cf-SECRET')
        self.assertEqual(cf_body['chat_template_kwargs'], {'enable_thinking': False})
        self.assertNotIn('nvext', cf_body)
        self.assertEqual(nv_url, 'https://integrate.api.nvidia.com/v1/chat/completions')
        self.assertEqual(nv_body['nvext'], {'max_thinking_tokens': 0})
        self.assertNotIn('chat_template_kwargs', nv_body)
        with w.store.tx() as t:
            self.assertEqual(sorted(r['provider'] for r in t.rows('SELECT provider FROM tr_llm_calls')), ['cloudflare', 'nvidia'])

    def test_client_refuses_other_hosts(self):
        from food_trends.llm_client import LlmConfig
        cfg = LlmConfig({'LLM_ENABLED': 'true', 'NVIDIA_API_KEY': 'nvapi-SECRETVALUE', 'LLM_BASE_URL': 'https://partner.example.com/v1'})
        self.assertIn('BASE_URL_NOT_ALLOWED', cfg.problems())
        self.assertNotIn('SECRETVALUE', json.dumps(cfg.public()))
        self.assertNotIn('SECRETVALUE', repr(cfg.__dict__.get('public')))


if __name__ == '__main__':
    unittest.main()
