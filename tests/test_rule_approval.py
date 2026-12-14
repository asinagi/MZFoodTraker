"""trend-v2.3 rule-based automatic approval (rule_approval.py): a probed name with the A volume on its own search, kept by the
rule-only semantic refinement, is approved without any LLM output, once, within the daily cap; an approved name, a weak or
old observation, or a non-specific name is not."""
import tempfile
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from food_trends import rule_approval
from food_trends.trend_settings import DEFAULTS
from food_trends.trend_store import TrendStore

NOW = datetime(2026, 12, 15, 0, tzinfo=timezone.utc)      # 09:00 KST 12-15
S = deepcopy(DEFAULTS)


def stats(posts, last=date(2026, 12, 14)):
    days = [(last - timedelta(days=len(posts) - 1 - i)).isoformat() for i in range(len(posts))]
    return {'posts_by_day': dict(zip(days, posts)), 'complete_days': days}


def term_row(term_id, name, decision='KEEP', entity_type='FOOD'):
    return {'subject_kind': 'TERM', 'subject_id': term_id, 'subject_name': name,
            'info': {'discovery_parts': {'semantic': {'decision': decision, 'entity_type': entity_type, 'own': {'mentions_7d': 4}},
                                         'simple': {'mentions_7d': 4}}}}


class EvidenceTest(unittest.TestCase):
    def test_volume_on_consecutive_recent_complete_days(self):
        today = date(2026, 12, 15)
        ok, d = rule_approval.evidence(stats([8, 12, 15]), S['v2'], today, 2)
        self.assertTrue(ok, d)
        self.assertEqual(d['posts_sum'], 35)
        self.assertEqual(rule_approval.evidence(stats([3, 4, 5]), S['v2'], today, 2)[1]['reason'], 'BELOW_VOLUME')
        self.assertEqual(rule_approval.evidence(stats([0, 0, 40]), S['v2'], today, 2)[1]['reason'], 'BELOW_VOLUME')   # one day only
        self.assertEqual(rule_approval.evidence(stats([20, 20]), S['v2'], today, 2)[1]['reason'], 'NOT_ENOUGH_COMPLETE_DAYS')
        old = stats([20, 20, 20], last=date(2026, 12, 10))
        self.assertEqual(rule_approval.evidence(old, S['v2'], today, 2)[1]['reason'], 'OLD_OBSERVATION')
        gap = {'posts_by_day': {'2026-12-11': 20, '2026-12-13': 20, '2026-12-14': 20}, 'complete_days': ['2026-12-11', '2026-12-13', '2026-12-14']}
        self.assertEqual(rule_approval.evidence(gap, S['v2'], today, 2)[1]['reason'], 'NOT_CONSECUTIVE')

    def test_rule_type_never_an_llm_type(self):
        self.assertEqual(rule_approval.entity_type(term_row('T', 'x', entity_type='BRAND'), {'term_class': 'FOOD'}), 'BRAND')
        self.assertEqual(rule_approval.entity_type(term_row('T', 'x', entity_type='UNKNOWN'), {'term_class': 'RESTAURANT',
                                                                                              'llm_entity_type': 'BRAND'}), 'STORE')
        self.assertEqual(rule_approval.entity_type(term_row('T', 'x', entity_type=None), {'term_class': 'UNCERTAIN'}), 'FOOD')


class RunTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        from tests.trend_support import target
        self.store = TrendStore(target(d.name), lambda: NOW)
        self.store.migrate()

    def add(self, term_id, name, posts, state='PROVISIONAL_TRACKING'):
        with self.store.tx() as t:
            t.insert('tr_terms', dict(term_id=term_id, normalized_form=name, surface_form=name, first_seen_at=NOW - timedelta(days=5),
                                      last_seen_at=NOW, term_class='FOOD', food_confidence=60.0, class_reasons_json=[], state=state,
                                      state_changed_at=NOW - timedelta(days=5), classifier_version='t', revision=1, updated_at=NOW,
                                      llm_attempts=0))
            t.insert('tr_probes', dict(probe_id='PROBE_' + term_id, term_id=term_id, tag=name, status='ACTIVE', selected_at=NOW - timedelta(days=4),
                                       released_at=None, release_reason=None, found_path='APPROVED_FOOD_INSTAGRAM', reason_json={},
                                       stats_json=stats(posts), observed_at=NOW, revision=1, updated_at=NOW))

    def test_approves_once_within_the_cap_without_llm(self):
        self.add('TERM_A', '시험과자', [10, 12, 15])
        self.add('TERM_B', '약한후보', [1, 2, 1])
        self.add('TERM_C', '두번째', [20, 20, 20])
        self.add('TERM_D', '세번째', [20, 20, 20])
        rows = [term_row('TERM_A', '시험과자'), term_row('TERM_B', '약한후보'), term_row('TERM_C', '두번째'), term_row('TERM_D', '세번째')]
        s = deepcopy(S)
        s['rule_auto_approval']['max_per_day'] = 2
        out = rule_approval.run(self.store, rows, NOW, s)
        self.assertEqual(len(out['approved']), 2)
        self.assertEqual(out['held'].get('BELOW_VOLUME'), 1)
        self.assertEqual(out['held'].get('DAILY_CAP'), 1)
        with self.store.tx() as t:
            decisions = t.rows("SELECT * FROM tr_decisions", table='tr_decisions')
            a = t.one("SELECT state FROM tr_terms WHERE term_id='TERM_A'", table='tr_terms')
        self.assertEqual({(d['outcome'], d['stage'], d['status'], d['actor_ref']) for d in decisions},
                         {('APPROVE', 'ON', 'PENDING_EXECUTION', 'rule-auto-approval')})
        self.assertTrue(all(d['gates_json']['llm_used'] is False for d in decisions))
        self.assertEqual(a['state'], 'AUTO_APPROVED')
        again = rule_approval.run(self.store, rows, NOW, s)     # never twice, and the cap holds over 24 hours
        self.assertEqual(again['approved'], [])

    def test_not_specific_or_off(self):
        self.add('TERM_A', '디저트', [30, 30, 30])
        self.assertEqual(rule_approval.run(self.store, [term_row('TERM_A', '디저트', decision='GENERIC')], NOW, S)['approved'], [])
        s = deepcopy(S)
        s['rule_auto_approval']['enabled'] = False
        self.assertEqual(rule_approval.run(self.store, [term_row('TERM_A', '디저트')], NOW, s), {'mode': 'OFF'})


if __name__ == '__main__':
    unittest.main()
