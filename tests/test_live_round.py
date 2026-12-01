"""scripts/ops/live_round.run_round on the live assembly with the fake provider wire (no request leaves the process).

Three kinds of food in one round: already approved and tracked, waiting as a candidate, and new. Runs on the SQLite
stand-in and, when the disposable Oracle test schema is configured, on MZ_TEST.
"""
import json
import sys
import threading
import unittest
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'ops'))
import live_round  # noqa: E402
from food_trends.__main__ import oracle_admin_server  # noqa: E402
from oracle_support import ORACLE_READY, SKIP_REASON, oracle_target, reset_target_schema  # noqa: E402
import test_oracle_live  # noqa: E402

TOKEN = 'round-test-token-' + '0' * 32
OPENER = build_opener(ProxyHandler({}))


class LiveRoundStandInTests(test_oracle_live.OracleLiveStandInTests):
    # The fixture's own cases run in test_oracle_live; here only the round is tested.
    locals().update({name: None for name in dir(test_oracle_live.OracleLiveStandInTests) if name.startswith('test_')})

    def admin(self, backend):
        server, backend = oracle_admin_server(self.repo, 0, TOKEN, backend=backend)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = 'http://127.0.0.1:%d' % server.server_address[1]

        def ok(method, path, body=None):
            data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
            headers = {'X-MZ-Admin-Token': TOKEN, **({'Content-Type': 'application/json'} if data is not None else {})}
            try:
                with OPENER.open(Request(base + path, data=data, headers=headers, method=method), timeout=120) as response:
                    return response.status, json.loads(response.read() or b'null')
            except HTTPError as error:
                return error.code, json.loads(error.read() or b'null')
        return ok

    def test_round_takes_approved_pending_and_new_foods(self):
        self.transfer_all()
        backend = self.live()
        known = self.food(backend, '두쫀쿠')
        self.activate(backend, known['food_id'], 'instagram_graph')
        pending = backend.foods.command('submit', dict(request_key=uuid.uuid4().hex, name='버터떡', aliases=[]))
        self.assertEqual(pending['status'], 'NEEDS_REVIEW')
        accounts = {a.source_id: a.account_scope for a in backend.tracking.accounts.values() if a.mode == 'live'}
        ok = self.admin(backend)
        steps = live_round.run_round(ok, ['두쫀쿠', '버터떡', '약과'], ['instagram_graph'], 'test-owner', accounts)
        self.assertEqual({n: f['how'] for n, f in steps['foods'].items()},
                         {'두쫀쿠': 'already_approved', '버터떡': 'approved_pending_candidate', '약과': 'submitted_and_approved'})
        self.assertEqual(steps['foods']['두쫀쿠']['food_id'], known['food_id'])
        self.assertEqual(len({f['food_id'] for f in steps['foods'].values()}), 3)
        self.assertTrue(all(t == {'instagram_graph': 'ACTIVE'} for t in steps['tracking'].values()), steps['tracking'])
        self.assertTrue(steps['rss']['success'])
        results = steps['job_results']
        self.assertEqual(sum(results.values()), 3, results)                       # one Instagram job per food
        self.assertTrue(all(k.startswith('instagram_graph:') and k.split(':')[1] in ('SUCCEEDED', 'LIMITED') for k in results), results)
        instagram = [c for c in self.wire.calls if c in ('ig_hashtag_search', 'recent_media', 'recently_searched_hashtags')]
        self.assertLessEqual(len(instagram), live_round.caps(3, 3)['instagram_graph'])
        self.assertEqual(self.wire.calls.count('ig_hashtag_search'), 3)              # one unique hashtag per food
        self.assertFalse([c for c in self.wire.calls if c in ('search', 'videos', 'datalab')])   # only the chosen source was tracked
        sent = len(self.wire.calls)
        again = live_round.run_round(ok, ['두쫀쿠', '버터떡', '약과'], ['instagram_graph'], 'test-owner', accounts)
        self.assertEqual({f['how'] for f in again['foods'].values()}, {'already_approved'})
        self.assertEqual(self.wire.calls.count('ig_hashtag_search'), 3)              # a repeat spends no new hashtag search
        self.assertLessEqual(len(self.wire.calls) - sent, 1 + 0)                     # at most the RSS feed again: nothing is due yet

    def test_operator_can_pause_and_resume_automatic_collection(self):
        import os
        import time
        from unittest.mock import patch
        from food_trends.food_service import FoodError
        self.transfer_all()
        with patch.dict(os.environ, {'B3_AUTOMATIC_ENABLED': 'true'}):
            backend = self.live()
        controller = backend.controller
        controller.tick_seconds = 1                              # the production loop waits 60 s between passes
        with self.assertRaises(FoodError):                       # nothing to pause before the loop runs
            controller.pause(True)
        controller.start()
        self.addCleanup(lambda: (controller.stop_event.set(), controller.thread.join(timeout=60)))  # the loop must let go of its connection before the pool closes
        self.assertEqual(controller.pause(True)['paused'], True)
        time.sleep(1)                                            # let a tick that had already begun finish
        food = self.food(backend, '두쫀쿠')
        self.activate(backend, food['food_id'], 'instagram_graph')
        before = len(self.wire.calls)
        time.sleep(4)                                            # several loop passes: still nothing sent while paused
        self.assertEqual(len(self.wire.calls), before)
        self.assertTrue(controller.status()['automatic']['paused'])
        self.assertEqual(controller.pause(False)['paused'], False)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and 'recent_media' not in self.wire.calls:
            time.sleep(0.5)
        self.assertIn('recent_media', self.wire.calls)           # the due target is collected after the resume, by the loop
        self.assertTrue(controller.status()['automatic']['last_tick_at'])

    def test_a_restart_waits_for_the_rss_interval_instead_of_fetching_again(self):
        from datetime import timedelta
        self.transfer_all()
        backend = self.live()
        self.assertEqual(backend.rss.first_wait(), 0)                             # no run yet: due now
        backend.rss.collect()
        self.assertEqual(backend.rss.first_wait(), backend.rss.interval)           # just ran: wait a whole interval
        self.now = self.now + timedelta(seconds=1000)
        self.assertEqual(backend.rss.first_wait(), backend.rss.interval - 1000)
        self.now = self.now + timedelta(hours=2)
        self.assertEqual(backend.rss.first_wait(), 0)

    def test_caps_scale_with_foods_and_pages(self):
        self.assertEqual(live_round.caps(4, 3), {'google_trends_rss': 1, 'instagram_graph': 20, 'youtube': 8, 'naver_datalab': 4})
        self.assertEqual(live_round.round_env(4, 3)['B3_AUTOMATIC_ENABLED'], 'false')


@unittest.skipUnless(ORACLE_READY, SKIP_REASON)
class LiveRoundOracleTests(LiveRoundStandInTests):
    def make_target(self):
        db = oracle_target()
        self.addCleanup(db.close)
        reset_target_schema(db)
        return db


if __name__ == '__main__':
    unittest.main()
