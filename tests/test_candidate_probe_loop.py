"""Round 4 (2026-12-09): limited active tracking of new candidates, end to end. The core plans one target-less PROBE search
per active probe (at most three) on its own budget line that keeps the approved foods' reserve, makes a job only when there
is room, and links the posts to no approved food; the trend side reads the probe's searches into its observation and the
co-hashtags into evidence found by the probe, the next cycle can pick such a name as the next probe, and the release rules
end probes without giving the 7-day hashtag budget back. Disposable SQLite stand-ins and mock transports only."""
import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlsplit

import test_execution as fixtures
from food_trends.execution_mock import MockResponse, MockTransport, mock_controller
from food_trends.food_observations import FoodObservationService
from food_trends.quota import PROBE_RESERVE_TAGS
from food_trends.tracking_service import stamp
from trend_support import NOW, World, approve, doc, verdict


def probe(tag, n=1):
    return {'probe_id': 'PROBE_%d' % n, 'term_id': 'TERM_%d' % n, 'tag': tag}


def tags_used(n, now):
    """A fake legacy view of n other hashtags searched inside the 7-day window."""
    end = stamp(now + timedelta(days=6))
    return n, {'other%d' % i: end for i in range(n)}


class CoreProbe(unittest.TestCase):
    """The core runtime (SQLite): planning, budget, scheduling and the food-mention boundary of a probe's search."""
    create_food = fixtures.ExecutionTests.create_food
    cmd = fixtures.ExecutionTests.cmd
    register = fixtures.ExecutionTests.register
    active = fixtures.ExecutionTests.active
    tearDown = fixtures.ExecutionTests.tearDown

    def setUp(self):
        fixtures.ExecutionTests.setUp(self)
        self.probes = []
        self.planner.probe_source = lambda: list(self.probes)

    def probe_plans(self, plans=None):
        plans = self.planner.preview()['plans'] if plans is None else plans
        return [p for p in plans if p['query_kind'] == 'PROBE']

    def q(self, sql, *args):
        with self.storage.reader() as db:
            return [tuple(r) for r in db.execute(sql, args)]

    def test_one_target_less_plan_per_probe_and_never_more_than_five(self):
        # PROBE_MAX: 3 in round 4, 5 since 2026-12-10 (final service spec F03, with rotation)
        self.probes = [probe('머랭롤', 1), probe('딸기크림떡', 2), probe('#Pistachio_Cream', 3), probe('과일모찌', 4), probe('파블로바', 5),
                       probe('흑임자롤', 6)]
        plans = self.probe_plans()
        self.assertEqual(sorted(p['canonical_query']['parameters']['q'] for p in plans),
                         ['pistachio_cream', '과일모찌', '딸기크림떡', '머랭롤', '파블로바'])
        for p in plans:
            self.assertEqual((p['source_id'], p['targets'], p['decision']), ('instagram_graph', [], 'READY_FOR_B3_RECHECK'))
            self.assertEqual(p['canonical_query']['endpoint'], 'ig_hashtag_search_then_recent_media')
            self.assertEqual(int(p['due_slot'][11:13]) % 3, 0)        # one search per three hours
        # a name that is no hashtag is refused before any plan, with the reason
        self.probes = [probe('딸', 1), probe('2026', 2)]
        preview = self.planner.preview()
        self.assertEqual(self.probe_plans(preview['plans']), [])
        self.assertEqual([r['reasons'] for r in preview['rejections'] if r.get('probe_id')], [['HASHTAG_INVALID']] * 2)
        # food extraction or discovery previews never carry a probe
        self.probes = [probe('머랭롤')]
        self.assertEqual(self.probe_plans(self.planner.preview(options={'operation': 'discovery'})['plans']), [])

    def test_the_probe_line_keeps_the_approved_foods_reserve_and_waits_for_room(self):
        self.probes = [probe('머랭롤')]
        self.active('instagram_graph')                       # the approved food's own searches (두쫀쿠, 두바이쫀득쿠키)
        plans = self.planner.preview()['plans']
        line = lambda p: next(x for x in p['budget']['lines'] if x['resource'] == 'instagram.unique_tags')  # noqa: E731
        self.assertEqual(line(self.probe_plans(plans)[0])['local_limit'], 28 - PROBE_RESERVE_TAGS)
        self.assertEqual({line(p)['local_limit'] for p in plans if p['query_kind'] != 'PROBE'}, {28})
        # 22 other tags inside the 7-day window: the probe waits, the approved food's searches still fit in their reserve
        with patch.object(self.planner.quota, '_observed', lambda db, plan, resource, now:
                          tags_used(22, now) if resource == 'instagram.unique_tags' else (0, {})):
            plans = self.planner.preview()['plans']
            self.assertEqual(self.probe_plans(plans)[0]['decision'], 'DEFERRED_BUDGET')
            self.assertEqual({p['decision'] for p in plans if p['query_kind'] != 'PROBE'}, {'READY_FOR_B3_RECHECK'})
            jobs = self.execution.schedule()
        kinds = self.q('SELECT q.query_kind FROM execution_jobs j JOIN planner_queries q USING(query_id)')
        self.assertEqual(len(jobs), 2)
        self.assertNotIn(('PROBE',), kinds)                 # a waiting probe is never a job

    def test_a_probe_search_runs_once_per_slot_and_its_posts_are_no_food_mention(self):
        self.probes = [probe('디저트')]                    # the mock post carries '#두쫀쿠 #디저트'; 두쫀쿠 is an approved food
        transport = MockTransport()
        controller = mock_controller(self.storage, self.planner, transport)
        jobs = controller.execution.schedule()
        self.assertEqual(len(jobs), 1)
        result = controller.run_once(jobs[0]['job_id'])
        self.assertEqual(result['status'], 'SUCCEEDED', result)
        self.assertEqual(transport.calls.count('/v26.0/ig_hashtag_search'), 1)
        self.assertEqual(self.q('SELECT count(*) FROM instagram_media'), [(1,)])
        self.assertEqual(self.q('SELECT count(*) FROM food_mentions'), [(0,)])
        with self.storage.reader() as db:
            self.assertEqual(FoodObservationService._mentionable_items(db), set())
        # the same three-hour slot: the same job, no new request
        again = controller.execution.schedule()
        self.assertEqual([j['job_id'] for j in again], [jobs[0]['job_id']])
        self.assertIsNone(controller.worker.run_once(mode='mock'))
        self.assertEqual(len(transport.calls), 2)
        # the next slot searches again; the tag is already inside its 7-day window, so it costs no new unique hashtag
        self.now += timedelta(hours=3)
        plan = self.probe_plans()[0]
        self.assertEqual(next(x for x in plan['budget']['lines'] if x['resource'] == 'instagram.unique_tags')['cost'], 0)
        nxt = controller.execution.schedule()
        self.assertNotEqual(nxt[0]['job_id'], jobs[0]['job_id'])
        # an approved food's own search that sees the same post makes the mention, as before round 4
        self.active('instagram_graph')
        for job in controller.execution.schedule():
            controller.run_once(job['job_id'])
        self.assertEqual(self.q("SELECT field_code FROM food_mentions WHERE status='ACTIVE'"), [('caption_hashtag',)])

    def test_a_released_probe_or_a_past_slot_cancels_the_job_without_a_request(self):
        self.probes = [probe('디저트')]
        transport = MockTransport()
        controller = mock_controller(self.storage, self.planner, transport)
        released = controller.execution.schedule()[0]
        self.probes = []                                   # the trend worker released it before the job ran
        self.assertEqual(controller.run_once(released['job_id'])['status'], 'CANCELLED')
        self.now += timedelta(hours=3)
        self.probes = [probe('디저트')]
        late = controller.execution.schedule()[0]
        self.now += timedelta(hours=3)                     # waited past its slot (budget, retries): the next slot searches
        self.assertEqual(controller.run_once(late['job_id'])['status'], 'CANCELLED')
        self.assertEqual(transport.calls, [])
        self.assertEqual(self.q('SELECT status, error_kind FROM execution_jobs ORDER BY created_at'),
                         [('CANCELLED', 'PROBE_NOT_ACTIVE'), ('CANCELLED', 'PROBE_SLOT_EXPIRED')])
        self.assertEqual(self.q("SELECT count(*) FROM quota_reservations"), [(0,)])


class CompleteDays(unittest.TestCase):
    """A probe's day counts as complete only over what its searches really read: a page-capped (LIMITED) search reads back
    to its oldest returned post, not the full 24 hours (found on production 2026-12-09: a busy tag's first search, three
    pages, did not reach the start of the KST day, and that partial day would have entered the day-over-day growth)."""

    NOW = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)   # KST 12-10 12:00; KST 12-09 = 12-08 15:00Z .. 12-09 15:00Z

    def at(self, day, hour, minute=0):
        return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)

    def job(self, n, at, limited=True):
        return {'job_id': 'J%d' % n, 'status': 'LIMITED' if limited else 'SUCCEEDED', 'observed_at': at, 'finished_at': at,
                'created_at': at, 'result_coverage': 'LIMITED' if limited else 'COMPLETE'}

    def stats(self, jobs, oldest, posts=None):
        from food_trends.discovery_engine import probe_stats
        from food_trends.candidate_probe import observation
        s = probe_stats(jobs, {}, posts or {}, self.at(9, 10, 40), self.NOW, oldest)
        return s, observation(s, self.NOW)

    def test_a_first_capped_search_that_missed_the_start_of_the_day_leaves_it_incomplete(self):
        jobs = [self.job(1, self.at(9, 10, 41)), self.job(2, self.at(9, 12, 1)), self.job(3, self.at(9, 15, 1))]
        oldest = {'J1': self.at(8, 20), 'J2': self.at(9, 9), 'J3': self.at(9, 11)}     # J1 read back to KST 05:00 only
        s, obs = self.stats(jobs, oldest)
        self.assertEqual(s['complete_days'], [])
        self.assertEqual((obs['complete_days'], obs['growth'], obs['lower_bound']), (0, None, True))

    def test_capped_searches_that_overlap_back_past_the_start_make_the_day_complete(self):
        jobs = [self.job(1, self.at(9, 10, 41)), self.job(2, self.at(9, 12, 1)), self.job(3, self.at(9, 15, 1))]
        oldest = {'J1': self.at(8, 14), 'J2': self.at(9, 9), 'J3': self.at(9, 11)}     # J1 reached KST 12-08 23:00
        self.assertEqual(self.stats(jobs, oldest)[0]['complete_days'], ['2026-12-09'])

    def test_full_reads_cover_the_24_hours_before_each_search(self):
        jobs = [self.job(1, self.at(9, 10, 41), limited=False), self.job(2, self.at(9, 15, 1), limited=False)]
        self.assertEqual(self.stats(jobs, {})[0]['complete_days'], ['2026-12-09'])

    def test_a_gap_between_capped_searches_or_an_unknown_reach_is_never_complete(self):
        jobs = [self.job(1, self.at(9, 10, 41)), self.job(2, self.at(9, 15, 1))]
        gap = {'J1': self.at(8, 14), 'J2': self.at(9, 12)}                              # J2 did not reach back to J1
        self.assertEqual(self.stats(jobs, gap)[0]['complete_days'], [])
        self.assertEqual(self.stats(jobs, {'J2': self.at(9, 9)})[0]['complete_days'], [])   # J1's reach unknown: none


class Posts(MockTransport):
    """Instagram mock: n recent posts an hour apart, each tagged with `caption`."""

    def __init__(self, at, caption, n=4, found=True):
        super().__init__()
        self.at, self.caption, self.n, self.found = at, caption, n, found

    def __call__(self, request, timeout=None):
        path = urlsplit(request.full_url).path
        if path.endswith('ig_hashtag_search') and not self.found:
            self.calls.append(path)
            return MockResponse(b'{"data": []}')
        if path.endswith('recent_media'):
            self.calls.append(path)
            data = [{'id': '91%04d' % i, 'timestamp': (self.at - timedelta(hours=i)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'media_type': 'IMAGE',
                     'caption': self.caption, 'permalink': 'https://www.instagram.com/p/mock%d/' % i} for i in range(self.n)]
            return MockResponse(json.dumps({'data': data}, ensure_ascii=False).encode())
        return super().__call__(request, timeout)


class TrendLoop(unittest.TestCase):
    """The whole loop on the Oracle stand-in: discovery -> probe -> real search (mock) -> posts and co-tags -> observation ->
    the next probe; release and the budget."""
    SRC = 'press_kfoodtimes'

    def setUp(self):
        self.w = World(verdicts={'머랭롤': verdict('머랭롤', entity_type='GENERAL_KEYWORD', is_food=False, food_confidence=5,
                                                     decision='REJECT')})
        self.addCleanup(self.w.close)
        approve(self.w.backend.foods, '두바이 초콜릿')
        for h, src in ((10, self.SRC), (30, 'press_thinkfood'), (50, self.SRC)):
            doc(self.w.store, src, '머랭롤 디저트 인기 %d' % h, NOW - timedelta(hours=h))

    def cycle(self, now, ingest=True):
        """One trend cycle as the worker runs it: pipeline, scores, snapshot (which manages the probes)."""
        from food_trends.trend_ranking import snapshot
        from food_trends.trend_scoring import term_rows
        from food_trends.trend_settings import TrendSettings
        w = self.w
        if ingest:
            report = w.engine.run(now)
        w.pipeline.run(now)
        w.engine.run(now, ingest=False)
        rows = list(term_rows(w.store, now, {}))
        out = snapshot(w.store, [], rows, now, TrendSettings(w.store).load(), {})
        return (report if ingest else None), out, {r['subject_name']: r for r in rows}

    def probes(self):
        with self.w.store.tx() as t:
            return t.rows('SELECT * FROM tr_probes ORDER BY selected_at, probe_id', table='tr_probes')

    def core(self, transport):
        from food_trends.runtime_storage import oracle_backend
        from food_trends.target_repository import TargetRepository
        from food_trends.tracking_access import Account
        accounts = [Account('instagram_graph', 'ig-test', configured=True, permission_verified=True, policy_allowed=True, mode='mock')]
        return oracle_backend(TargetRepository(self.w.db), accounts, clock=self.w.clock, transport=transport).controller

    def q(self, sql):
        with self.w.store.tx() as t:
            return t.rows(sql)

    def test_a_new_candidate_is_searched_observed_and_its_cotag_becomes_the_next_probe(self):
        from food_trends.trend_public import TrendPublic
        w = self.w
        _, out, rows = self.cycle(NOW, ingest=False)
        first = self.probes()
        self.assertEqual([(p['tag'], p['status'], p['found_path']) for p in first], [('머랭롤', 'ACTIVE', 'INDEPENDENT')])
        self.assertEqual(out['probes']['budget']['room'], 28 - PROBE_RESERVE_TAGS)
        # the core's next tick plans and runs the probe's own search (no admin step)
        transport = Posts(NOW, '#머랭롤 #딸기크림떡 #두바이초콜릿 오늘')
        tick = self.core(transport).tick()
        self.assertEqual([r['status'] for r in tick['results']], ['SUCCEEDED'])
        self.assertEqual(self.q("SELECT endpoint, status, returned_count FROM execution_calls ORDER BY endpoint"),
                         [{'endpoint': 'hashtag_lookup', 'status': 'SUCCEEDED', 'returned_count': 1},
                          {'endpoint': 'recent_media', 'status': 'SUCCEEDED', 'returned_count': 4}])
        self.assertEqual(self.q('SELECT count(*) n FROM source_contents'), [{'n': 4}])
        self.assertEqual(self.q('SELECT count(*) n FROM food_mentions'), [{'n': 0}])   # 두바이초콜릿's series is untouched
        # the next trend cycle: the probe's observation, and its co-tags as evidence found by the probe
        w.clock.advance(minutes=10)
        report, out, rows = self.cycle(w.clock())
        self.assertEqual(report['probes'], {'probes': 1, 'evidence': 8, 'new_terms': 2, 'posts': 4, 'searches': 1})
        stats = self.probes()[0]['stats_json']
        self.assertEqual((stats['runs_ok'], stats['hashtag_found'], stats['posts_24h'], stats['posts_total']), (1, True, 4, 4))
        with w.store.tx() as t:
            ev = t.rows("SELECT m.normalized_form, e.context_json FROM tr_evidence e JOIN tr_terms m ON m.term_id=e.term_id "
                        "WHERE e.source_code='instagram_cotag'", table='tr_evidence')
        self.assertEqual({e['normalized_form'] for e in ev}, {'딸기크림떡', '두바이초콜릿'})  # never the probe's own tag
        self.assertTrue(all(e['context_json']['found_by_probes'] == [first[0]['term_id']] for e in ev))
        # the co-tag found only by the probe is a specific food name: the loop picks it as the next probe (path PROBE_COTAG)
        now = self.probes()
        self.assertEqual([(p['tag'], p['found_path']) for p in now], [('머랭롤', 'INDEPENDENT'), ('딸기크림떡', 'PROBE_COTAG')])
        self.assertEqual(out['probes']['budget']['used_tags_7d'], 1)
        self.assertNotIn('두바이초콜릿', [p['tag'] for p in now])    # an approved food is tracked by its own target
        # public API: the tracked list and the item's own observation, kept apart from the press mentions
        public = TrendPublic(w.store.db).lists('candidate_tracked', 10)
        self.assertEqual(public['algorithm_version'], 'probe-v1')
        item = {i['name']: i for i in public['items']}['머랭롤']
        tracking = item['active_tracking']
        self.assertEqual((tracking['status'], tracking['found_path'], tracking['source']), ('ACTIVE', 'INDEPENDENT', 'instagram_hashtag_recent_media'))
        self.assertEqual((tracking['observation']['posts_24h'], tracking['observation']['sufficiency'], tracking['observation']['growth']),
                         (4, 'INSUFFICIENT', None))
        self.assertEqual(item['score'], 23.3)                        # 100 * log1p(4) / log1p(1000)

    def test_what_a_candidate_search_finds_never_lifts_a_level_or_a_rise(self):
        # 2026-12-11 (final spec F04 re-check): the co-tags of a probe's own search are evidence (a discovery, the next probe),
        # but a search that starts shows more of a name at once; the lists' level and rise compare the collection that ran
        # alike before and after, and the detail keeps those posts in a series of their own
        from food_trends.trend_public import TrendPublic
        w = self.w
        self.cycle(NOW, ingest=False)
        self.core(Posts(NOW, '#머랭롤 #딸기크림떡 #두바이초콜릿 오늘')).tick()
        w.clock.advance(minutes=10)
        _, _, rows = self.cycle(w.clock())
        own = rows['딸기크림떡']['info']['discovery_parts']['semantic']['own']
        self.assertEqual((own['mentions_7d'], own['base']['mentions_7d']), (4, 0))
        self.assertEqual(own['rise']['status'], 'UNKNOWN')
        detail = TrendPublic(w.store.db).candidate(rows['딸기크림떡']['subject_id'], w.clock())
        series = {x['source']: x for x in detail['series']}
        self.assertNotIn('instagram_cotag', series)
        self.assertEqual((sum(d['count'] for d in series['instagram_probe']['daily']), series['instagram_probe']['complete']), (4, False))
        self.assertEqual(detail['interest']['rise']['status'], 'UNKNOWN')
        self.assertEqual((detail['interest']['mentions_7d'], detail['interest']['momentum']), (0, None), 'level from the constant scope')

    def full_slots(self):
        """Five ACTIVE probes of fake names (four with six consecutive complete days, one with two) and the term rows."""
        from food_trends.trend_settings import TrendSettings
        w = self.w
        settings = TrendSettings(w.store)
        settings.update('candidate_probe', {'enabled': False}, 'test', 'build the term rows without a probe')
        _, _, rows = self.cycle(NOW, ingest=False)
        settings.update('candidate_probe', {'enabled': True}, 'test', 'the loop on')
        since = NOW - timedelta(days=8)
        days = ['2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05']
        with w.store.tx() as t:
            for n, tag in enumerate(('가나다떡', '라마바떡', '사아자떡', '차카타떡', '파하가떡')):
                stats = {'first_run_at': since.isoformat(), 'posts_72h': 40, 'observed_hours': 190, 'hashtag_found': True,
                         'complete_days': days if n < 4 else days[-2:], 'posts_by_day': {d: 10 for d in days}}
                t.insert('tr_probes', dict(probe_id='PROBE_T%d' % n, term_id='TERM_T%d' % n, tag=tag, status='ACTIVE',
                                           selected_at=since + timedelta(minutes=n), released_at=None, release_reason=None,
                                           found_path='INDEPENDENT', reason_json={}, stats_json=stats, observed_at=None, revision=1,
                                           updated_at=since))
        return settings, rows

    def test_a_full_set_of_slots_rotates_the_longest_searched_sufficient_probe(self):
        # 2026-12-10 (final service spec F03): five slots taken, a name waiting -> the longest-searched probe with a sufficient
        # observation gives its slot up (ROTATED), one per cycle; a probe without one keeps its slot. Sufficient since
        # 2026-12-11: six consecutive complete days, the two 3-day periods its rise compares in its own scope
        from food_trends.trend_ranking import snapshot
        w = self.w
        settings, rows = self.full_slots()
        out = snapshot(w.store, [], list(rows.values()), NOW, settings.load(), {})   # the scores step (the posts were read before)
        state = {p['tag']: (p['status'], p['release_reason']) for p in self.probes()}
        self.assertEqual(state['가나다떡'], ('RELEASED', 'ROTATED'))
        self.assertEqual(state['머랭롤'], ('ACTIVE', None))
        self.assertEqual(sum(1 for v in state.values() if v[0] == 'ACTIVE'), 5)
        self.assertEqual(out['probes']['released'], [{'probe_id': 'PROBE_T0', 'reason': 'ROTATED'}])
        # no other name waits: nothing more rotates, and the switch turns rotation off
        out = snapshot(w.store, [], list(rows.values()), NOW + timedelta(hours=6), settings.load(), {})
        self.assertEqual(out['probes']['released'], [])
        from food_trends import candidate_probe as cp
        self.assertFalse(cp.settings_of({'candidate_probe': {'rotate': False}})['rotate'])
        # three complete days are no longer sufficient (they released a search before it could compare two periods)
        self.assertEqual(cp.observation({'complete_days': ['2026-12-04', '2026-12-05', '2026-12-06'], 'observed_hours': 80}, NOW)['sufficiency'],
                         'PARTIAL')
        self.assertEqual(cp.observation({'complete_days': ['2026-11-30', '2026-12-01', '2026-12-02', '2026-12-04', '2026-12-05', '2026-12-06'],
                                         'observed_hours': 190}, NOW)['sufficiency'], 'PARTIAL', 'six days with a gap')

    def test_a_rising_name_keeps_its_slot(self):
        # 2026-12-11: a confirmed rise is not dropped the cycle it appears -- the next sufficient probe gives its slot up
        from food_trends.trend_ranking import snapshot
        w = self.w
        settings, rows = self.full_slots()
        rising = copy.deepcopy(rows['머랭롤'])
        rising.update(subject_id='TERM_T0', subject_name='가나다떡')
        rising['info']['discovery_parts']['semantic']['own']['rise'] = {'status': 'RISING', 'scope': 'TRACKING'}
        out = snapshot(w.store, [], list(rows.values()) + [rising], NOW, settings.load(), {})
        state = {p['tag']: (p['status'], p['release_reason']) for p in self.probes()}
        self.assertEqual((state['가나다떡'], state['라마바떡']), (('ACTIVE', None), ('RELEASED', 'ROTATED')))
        self.assertEqual(out['probes']['released'], [{'probe_id': 'PROBE_T1', 'reason': 'ROTATED'}])

    def test_a_tracked_names_rise_compares_two_whole_periods_of_its_own_search(self):
        # 2026-12-11 (scope check after the final spec): what a search adds when it starts is never compared, what it observes
        # after that is -- once the name's own search has read six consecutive whole KST days, its rise compares the last
        # three with the three before (scope TRACKING); with fewer it stays on its own mentions. The public list and the
        # detail say which scope and which days.
        from food_trends.discovery_engine import DiscoveryEngine
        from food_trends.trend_public import TrendPublic
        w = self.w
        # trend-v2.3: on these counts the rule-based approval would approve the name (tests/test_rule_approval.py); this test is
        # about the candidate's own rise scope, so the name stays a candidate here
        self.enterContext(patch('food_trends.rule_approval.run', lambda *a, **k: {'mode': 'OFF'}))
        self.cycle(NOW, ingest=False)                                    # 머랭롤 gets its probe
        # the stats below stand for its searches (each cycle would read them again from the core's search records)
        self.enterContext(patch.object(DiscoveryEngine, 'ingest_probes', lambda engine, view, now: {'skipped': 'test'}))
        p = {p['tag']: p for p in self.probes()}['머랭롤']
        days = ['2026-12-0%d' % d for d in range(1, 7)]                  # KST 12-01 .. 12-06; the search started 11-30 (a part day)
        stats = {'complete_days': days[1:], 'posts_by_day': {'2026-11-30': 300, **dict(zip(days, (10, 11, 9, 20, 18, 22)))},
                 'hashtag_found': True, 'observed_hours': 170}
        with w.store.tx() as t:
            t.update('tr_probes', {'probe_id': p['probe_id']}, {'stats_json': stats})
        w.clock.advance(minutes=10)
        _, _, rows = self.cycle(w.clock(), ingest=False)
        rise = rows['머랭롤']['info']['discovery_parts']['semantic']['own']['rise']
        self.assertEqual((rise['scope'], rise['periods']), ('OWN_MENTIONS', None))      # five whole days: not two periods yet
        with w.store.tx() as t:
            t.update('tr_probes', {'probe_id': p['probe_id']}, {'stats_json': dict(stats, complete_days=days)})
        w.clock.advance(minutes=10)
        _, _, rows = self.cycle(w.clock(), ingest=False)
        rise = rows['머랭롤']['info']['discovery_parts']['semantic']['own']['rise']
        self.assertEqual((rise['status'], rise['scope'], rise['recent'], rise['previous'], rise['change_pct']), ('RISING', 'TRACKING', 60, 30, 100.0))
        public = TrendPublic(w.store.db)
        item = {i['name']: i for i in public.lists('candidate_rising', 10)['items']}['머랭롤']
        self.assertEqual((item['rise']['scope'], item['rise']['periods']),
                         ('TRACKING', {'previous_from': '2026-12-01', 'previous_to': '2026-12-03', 'recent_from': '2026-12-04', 'recent_to': '2026-12-06'}))
        detail = public.candidate(p['term_id'], w.clock())
        self.assertEqual((detail['interest']['rise']['scope'], detail['active_tracking']['observation']['sufficiency']), ('TRACKING', 'SUFFICIENT'))
        # the search stops: its days are no longer the present, the name's own mentions decide again
        with w.store.tx() as t:
            t.update('tr_probes', {'probe_id': p['probe_id']}, {'status': 'RELEASED', 'released_at': w.clock(), 'release_reason': 'MAX_DURATION'})
        w.clock.advance(minutes=10)
        _, _, rows = self.cycle(w.clock(), ingest=False)
        self.assertEqual(rows['머랭롤']['info']['discovery_parts']['semantic']['own']['rise']['scope'], 'OWN_MENTIONS')

    def test_a_candidate_has_a_timeline_and_a_detail_of_its_own_daily_mentions(self):
        from food_trends.analytics_service import stamp as utc_stamp
        from food_trends.trend_public import CandidateNotFound, TrendPublic
        w = self.w
        _, _, rows = self.cycle(NOW, ingest=False)
        tid = rows['머랭롤']['subject_id']
        public = TrendPublic(w.store.db)
        item = {i['name']: i for i in public.lists('candidate_tracked', 10)['items']}['머랭롤']
        self.assertEqual(item['candidate_id'], tid)
        line = item['timeline']
        self.assertEqual((line['first_observed_at'], line['last_observed_at']),
                         (utc_stamp(NOW - timedelta(hours=50)), utc_stamp(NOW - timedelta(hours=10))))
        self.assertEqual((line['tracking_started_at'], line['age_days']), (utc_stamp(NOW), 2))
        self.assertIsNotNone(line['discovered_at'])
        detail = public.candidate(tid, NOW)
        self.assertEqual((detail['candidate_id'], detail['name'], detail['approved']), (tid, '머랭롤', False))
        self.assertEqual(detail['timeline']['first_observed_at'], line['first_observed_at'])
        press = {x['source']: x for x in detail['series']}['press']
        self.assertEqual(sum(d['count'] for d in press['daily']), 3)
        self.assertIn('candidate_tracked', [m['type'] for m in detail['lists']])
        self.assertIn(detail['interest']['sufficiency'], ('INSUFFICIENT', 'PARTIAL', 'SUFFICIENT'))
        with self.assertRaises(CandidateNotFound):
            public.candidate('TERM_never_listed', NOW)

    def test_release_rules_end_a_probe_and_the_hashtag_budget_is_not_given_back(self):
        from food_trends import candidate_probe as cp
        w = self.w
        self.cycle(NOW, ingest=False)
        self.core(Posts(NOW, '#머랭롤 오늘', n=1)).tick()
        w.clock.advance(minutes=10)
        self.cycle(w.clock())
        used = cp.budget(w.store, w.clock(), cp.settings_of({}))
        # 73 hours later one post in 72 hours: LOW_ACTIVITY; the tag stays inside its 7-day window after the release
        w.clock.advance(hours=73)
        _, out, rows = self.cycle(w.clock())
        released = self.probes()[0]
        self.assertEqual((released['status'], released['release_reason']), ('RELEASED', 'LOW_ACTIVITY'))
        self.assertEqual(out['probes']['released'][0]['reason'], 'LOW_ACTIVITY')
        after = cp.budget(w.store, w.clock(), cp.settings_of({}))
        self.assertEqual((after['used'], after['room']), (used['used'], used['room']))
        # cooldown: the released name is not picked again for seven days, though it stays eligible
        self.assertEqual(cp.eligibility(rows['머랭롤']), (True, None))
        self.assertEqual([p['status'] for p in self.probes()], ['RELEASED'])
        with w.store.tx() as t:
            events = [e['action'] for e in t.rows("SELECT action FROM tr_events WHERE action LIKE 'PROBE%' ORDER BY occurred_at",
                                                  table='tr_events')]
        self.assertEqual(events, ['PROBE_SELECTED', 'PROBE_RELEASED'])

    def test_the_stop_rules(self):
        from food_trends import candidate_probe as cp
        cfg = cp.settings_of({})
        base = {'selected_at': NOW, 'stats_json': {}}
        stop = lambda stats=None, row=None, now=NOW, c=cfg, **p: cp.stop_reason(dict(base, stats_json=stats or {}, **p), row, now, c)  # noqa: E731
        self.assertIsNone(stop())
        self.assertEqual(stop(c=dict(cfg, enabled=False)), 'DISABLED')
        self.assertEqual(stop({'not_found_runs': 2, 'hashtag_found': False}), 'HASHTAG_NOT_FOUND')
        self.assertIsNone(stop({'not_found_runs': 1, 'hashtag_found': False}))
        first = (NOW - timedelta(hours=72)).isoformat()
        self.assertEqual(stop({'first_run_at': first, 'posts_72h': 2}), 'LOW_ACTIVITY')
        self.assertIsNone(stop({'first_run_at': first, 'posts_72h': 3}))
        self.assertEqual(stop(selected_at=NOW - timedelta(days=14)), 'MAX_DURATION')
        row = lambda **sem: {'subject_kind': 'TERM', 'subject_name': '머랭롤', 'info': {'discovery_parts': {'semantic': sem}}}  # noqa: E731
        self.assertEqual(stop(row=row(decision='EXCLUDE')), 'NOT_FOOD')
        self.assertEqual(stop(row=dict(row(decision='KEEP'), info={'state': 'MERGED'})), 'TERM_RESOLVED')

    def test_on_the_target_a_job_of_a_released_probe_is_cancelled_before_any_request(self):
        w = self.w
        self.cycle(NOW, ingest=False)
        transport = Posts(NOW, '#머랭롤')
        core = self.core(transport)
        job = core.execution.schedule()[0]
        with w.store.tx() as t:
            p = t.one("SELECT probe_id FROM tr_probes", table='tr_probes')
            t.update('tr_probes', {'probe_id': p['probe_id']}, {'status': 'RELEASED', 'released_at': NOW, 'release_reason': 'LOW_ACTIVITY'})
        self.assertEqual(core.run_once(job['job_id'])['status'], 'CANCELLED')
        self.assertEqual(transport.calls, [])
        self.assertEqual(self.q('SELECT status, error_kind FROM execution_jobs'), [{'status': 'CANCELLED', 'error_kind': 'PROBE_NOT_ACTIVE'}])
        self.assertEqual(self.q('SELECT count(*) n FROM execution_calls'), [{'n': 0}])
        self.assertEqual(core.execution.schedule(), [])        # no active probe: nothing planned

    def test_a_hashtag_instagram_does_not_know_ends_after_two_searches(self):
        from food_trends import candidate_probe as cp
        w = self.w
        self.cycle(NOW, ingest=False)
        core = self.core(Posts(NOW, '', found=False))
        core.tick()
        w.clock.advance(hours=3)
        core.tick()
        w.clock.advance(minutes=10)
        _, out, _ = self.cycle(w.clock())
        p = self.probes()[0]
        self.assertEqual((p['status'], p['release_reason']), ('RELEASED', 'HASHTAG_NOT_FOUND'))
        self.assertEqual(p['stats_json']['not_found_runs'], 2)
        self.assertEqual(self.q('SELECT count(*) n FROM source_contents'), [{'n': 0}])
        self.assertIsNotNone(cp.budget(w.store, w.clock(), cp.settings_of({})))


if __name__ == '__main__':
    unittest.main()
