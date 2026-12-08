"""2026-12-09 trend worker memory: the term walks read tr_terms a batch at a time (TrendStore.term_batches) instead of holding
the whole table, and the 6-hour candidate rows keep only the rows a list or the score history reads
(trend_scoring.term_row_used). Neither may change a result. SQLite stand-in, fake NIM."""
import copy
import unittest
from datetime import timedelta
from unittest import mock

from trend_support import NOW, World, approve, doc, press_runs, verdict

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False

SRC = 'press_kfoodtimes'


@unittest.skipUnless(KIWI, 'kiwipiepy is not installed')
class BoundedTermWalks(unittest.TestCase):
    def world(self, **verdicts):
        w = World(verdicts=verdicts)
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=20)
        for h, src in ((10, SRC), (30, 'press_thinkfood'), (50, SRC)):
            doc(w.store, src, '머랭롤 디저트 인기 %d' % h, NOW - timedelta(hours=h))
            doc(w.store, src, '스타벅스, 겨울 시즌 %d' % h, NOW - timedelta(hours=h + 1))
        for d in range(1, 12):
            doc(w.store, SRC, '흑임자 쿠키 출시 %d' % d, NOW - timedelta(days=d, hours=3))
        doc(w.store, 'press_thinkfood', '국회 예산안 처리 지연', NOW - timedelta(hours=5))
        return w

    def ids(self, w, where='', binds=None):
        with w.store.tx() as t:
            return [r['term_id'] for r in t.rows('SELECT term_id FROM tr_terms%s ORDER BY term_id' % where, binds)]

    def test_batches_read_every_term_once_in_id_order_parsed_like_a_full_read(self):
        w = self.world()
        w.engine.run(NOW)
        ids = self.ids(w)
        self.assertGreater(len(ids), 5)
        batches = list(w.store.term_batches(size=2))
        self.assertEqual([len(b) for b in batches[:-1]], [2] * (len(batches) - 1))
        self.assertEqual([r['term_id'] for b in batches for r in b], ids)
        with w.store.tx() as t:
            full = {r['term_id']: r for r in t.rows('SELECT * FROM tr_terms', table='tr_terms')}
        self.assertEqual({r['term_id']: r for b in batches for r in b}, full)

    def test_the_condition_is_checked_again_on_every_batch(self):
        w = self.world()
        w.engine.run(NOW)
        state = w.term('머랭롤')['state']
        ids = self.ids(w, ' WHERE state=:b_s', {'b_s': state})
        self.assertGreater(len(ids), 2)
        walk = w.store.term_batches('state=:b_s', {'b_s': state}, size=1)
        self.assertEqual([r['term_id'] for r in next(walk)], ids[:1])
        with w.store.tx() as t:                       # a later row leaves the condition while the walk is under way
            t.update('tr_terms', {'term_id': ids[-1]}, {'state': 'DORMANT'})
        self.assertEqual([r['term_id'] for b in walk for r in b], ids[1:-1])

    def test_the_engine_result_does_not_depend_on_the_batch_size(self):
        def outcome(size):
            w = self.world()
            with mock.patch('food_trends.trend_store.TERM_BATCH', size):
                report = w.engine.run(NOW)
                w.engine.run(NOW + timedelta(minutes=30), ingest=False)
            with w.store.tx() as t:
                rows = t.rows('SELECT * FROM tr_terms', table='tr_terms')
            return report['terms'], {r['normalized_form']: (r['state'], r['term_class'], r['food_confidence'], r['discovery_score'],
                                                            r['discovery_parts_json'], r['revision']) for r in rows}
        small, default = outcome(2), outcome(500)
        self.assertGreater(small[0], 2)               # more than one batch was walked
        self.assertEqual(small, default)

    def test_candidate_rows_keep_everything_a_list_or_the_score_history_reads(self):
        from food_trends import trend_scoring
        from food_trends.trend_ranking import _entries
        from food_trends.trend_settings import TrendSettings
        w = self.world(머랭롤=verdict('머랭롤', food_confidence=85, decision='WATCHLIST'))
        w.pipeline.run(NOW)
        w.engine.run(NOW + timedelta(minutes=30), ingest=False)
        now = NOW + timedelta(minutes=30)
        # The common production row (13,150 of 15,326 terms on 2026-12-08 were NLP_FILTERED): an extracted name with neither
        # score and no RANK tier. Here every name has 20 days of coverage and so a long-term score; one is set back to that.
        bare = w.term('국회 예산안 처리 지연')['term_id']
        with w.store.tx() as t:
            t.update('tr_terms', {'term_id': bare}, {'discovery_score': None, 'discovery_parts_json': {'simple': {'tier': 'EXCLUDED'}}})
        kept = trend_scoring.term_rows(w.store, now, {})
        with mock.patch.object(trend_scoring, 'term_row_used', return_value=True), mock.patch.object(trend_scoring, 'LIST_PARTS', None):
            every = trend_scoring.term_rows(w.store, now, {})     # the rows as before: every row, with every part
        self.assertEqual({r['subject_id'] for r in every} - {r['subject_id'] for r in kept}, {bare})   # only that row is not built
        s = TrendSettings(w.store).load()
        legacy = copy.deepcopy(s)
        legacy['simple']['public_lists'] = False

        def lists(rows, settings):
            return {k: sorted((r['subject_id'], v) for r, v in items) for k, items in _entries([], rows, settings, {}, set()).items()}
        for settings in (s, legacy):
            self.assertEqual(lists(kept, settings), lists(every, settings))
        self.assertTrue(lists(kept, s)['new_candidates'] and lists(kept, s)['early_candidates'])   # the comparison is not empty

        def history(rows):   # what save_scores writes for terms: the same rows with the same info, parts included
            return sorted((r['subject_id'], repr(r['info']), repr(r['components'])) for r in rows
                          if r['info']['state'] in trend_scoring.TERM_SCORE_HISTORY_STATES)
        self.assertEqual(history(kept), history(every))
        self.assertTrue(history(kept))
        slim = [r for r in kept if r['info']['state'] not in trend_scoring.TERM_SCORE_HISTORY_STATES]
        self.assertTrue(slim)
        self.assertTrue(all(set(r['info']['discovery_parts']) <= set(trend_scoring.LIST_PARTS) for r in slim))
        full = {r['subject_id']: r for r in every}
        self.assertTrue(any(set(full[r['subject_id']]['info']['discovery_parts']) - set(trend_scoring.LIST_PARTS) for r in slim))
        self.assertEqual({r['subject_id']: r['components'] for r in slim}, {r['subject_id']: full[r['subject_id']]['components'] for r in slim})

    def test_a_term_nothing_reads_is_left_out_and_one_a_list_reads_stays(self):
        from food_trends.trend_scoring import term_row_used
        bare = {'state': 'NLP_FILTERED', 'discovery_score': None}
        self.assertFalse(term_row_used(bare, {}))
        self.assertFalse(term_row_used(bare, {'simple': {'tier': 'OBSERVE'}, 'early_discovery_score': None}))
        self.assertTrue(term_row_used(bare, {'simple': {'tier': 'RANK'}}))
        self.assertTrue(term_row_used(bare, {'simple': {'tier': 'UNKNOWN', 'internal': {'tier': 'RANK'}}}))
        self.assertTrue(term_row_used(bare, {'early_discovery_score': 12.0}))
        self.assertTrue(term_row_used(dict(bare, discovery_score=40.0), {}))
        self.assertTrue(term_row_used(dict(bare, state='WATCHLIST'), {}))


if __name__ == '__main__':
    unittest.main()
