"""The empirical evaluation's metrics (scripts/llm_eval/eval_metrics.py) against hand-computed values."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'llm_eval'))

import eval_metrics as m  # noqa: E402


class ClassificationTest(unittest.TestCase):
    def test_counts_and_rates(self):
        pairs = [(True, True)] * 3 + [(True, False)] + [(False, True)] * 2 + [(False, False)] * 4
        c = m.classification(pairs)
        self.assertEqual((c['tp'], c['fn'], c['fp'], c['tn']), (3, 1, 2, 4))
        self.assertAlmostEqual(c['precision'], 3 / 5)
        self.assertAlmostEqual(c['recall'], 3 / 4)
        self.assertAlmostEqual(c['specificity'], 4 / 6)
        self.assertAlmostEqual(c['fpr'], 2 / 6)
        self.assertAlmostEqual(c['fnr'], 1 / 4)
        self.assertAlmostEqual(c['accuracy'], 7 / 10)
        self.assertAlmostEqual(c['f1'], 2 * 0.6 * 0.75 / 1.35)

    def test_undefined_rates_are_none_not_zero(self):
        c = m.classification([(False, False), (False, False)])
        self.assertIsNone(c['precision'])
        self.assertIsNone(c['recall'])
        self.assertIsNone(c['f1'])
        self.assertEqual(c['specificity'], 1.0)

    def test_wilson_interval(self):
        lo, hi = m.wilson(12, 12)
        self.assertEqual(hi, 1.0)
        self.assertAlmostEqual(lo, 0.7575, places=3)   # 12/12 is far from proof of 100 %
        self.assertIsNone(m.wilson(0, 0))


class RankingTest(unittest.TestCase):
    def test_auc_with_ties(self):
        self.assertEqual(m.roc_auc([3, 4], [1, 2]), 1.0)
        self.assertEqual(m.roc_auc([1], [1]), 0.5)
        self.assertAlmostEqual(m.roc_auc([2, 1], [1, 0]), (1 + 1 + 0.5 + 1) / 4)
        self.assertIsNone(m.roc_auc([], [1]))

    def test_average_precision(self):
        self.assertEqual(m.average_precision([(3, True), (2, True), (1, False)]), 1.0)
        self.assertAlmostEqual(m.average_precision([(3, False), (2, True), (1, True)]), (1 / 2 + 2 / 3) / 2)
        # a constant score earns no credit: negatives first inside a tie
        self.assertAlmostEqual(m.average_precision([(1, True), (1, False)]), 0.5)
        self.assertIsNone(m.average_precision([(1, True)]))

    def test_precision_recall_ndcg_at_k(self):
        rel = [1, 0, None, 1, 0]
        p = m.precision_at(rel, 4)
        self.assertEqual(p['lower'], 0.5)
        self.assertAlmostEqual(p['labelled_only'], 2 / 3)
        self.assertEqual(m.recall_at(['a', 'b', 'c'], {'a', 'z'}, 2), 0.5)
        self.assertEqual(m.ndcg_at([1, 1, 0], 3), 1.0)
        self.assertAlmostEqual(m.ndcg_at([0, 1], 2), (1 / 1.5849625007211562) / 1.0)
        self.assertIsNone(m.ndcg_at([0, 0], 2))

    def test_rank_correlations(self):
        self.assertAlmostEqual(m.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(m.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertAlmostEqual(m.kendall_tau_b([1, 2, 3], [1, 3, 2]), 1 / 3)
        self.assertIsNone(m.spearman([1, 2], [1, 2]))

    def test_summary_quantiles_only_with_enough_values(self):
        s = m.summary([1, 2, 3, None])
        self.assertEqual((s['n'], s['median'], s['max']), (3, 2, 3))
        self.assertNotIn('p90', s)
        s = m.summary(list(range(1, 21)))
        self.assertEqual((s['p90'], s['p95'], s['median']), (18, 19, 10.5))


if __name__ == '__main__':
    unittest.main()


class PolicySafeSummaryTest(unittest.TestCase):
    """The summary that goes to git keeps external labels and aggregates and drops every production candidate name."""

    def test_scrubs_candidate_and_audit_names(self):
        import empirical_metrics as em

        def label(name, split, **kw):
            return dict({'name': name, 'canonical': name, 'variants': [], 'entity': 'DISH', 'is_food': True, 'type': 'NEW_TREND',
                         'trending': 'YES', 'trend_state': None, 'first_public_evidence': None, 'confidence': 'HIGH',
                         'group': {'DEV': 'SAMPLE18', 'HOLDOUT': 'HOLDOUT', 'AUDIT': 'AUDIT'}[split], 'split': split,
                         'evidence': [{'url': 'https://example.org/a', 'publisher': 'P', 'date': '2026-12-01', 'kind': 'news',
                                       'independent': True, 'verified': True},
                                      {'url': 'https://example.org/unverified', 'verified': False}]}, **kw)
        labels = [label('머랭롤', 'DEV'), label('감자탕집', 'AUDIT', trending='NO'), label('홍길동', 'HOLDOUT', entity='PERSON')]
        exp = {'terms': [{'norm': '머랭롤', 'surface': '머랭롤'}, {'norm': '감자탕집', 'surface': '감자탕집'},
                         {'norm': '비밀후보', 'surface': '비밀 후보'}]}
        res = {'funnel': {'x': {'names': [{'name': '머랭롤'}, {'name': '감자탕집', 'detail': 'n'},
                                          {'name': '머랭롤', 'detail': 'longer names: 비밀후보,감자탕집'}],
                                'reasons': {'LLM_BUDGET': 1}}},
               'ranking': {'M2': {'top': ['비밀 후보', '머랭롤'], 'p_at_10': 0.1}},
               'competitor': [{'ranking': 'R', 'items': [{'name': '머랭롤'}, {'name': '어느 연예인 비빔밥'}]}],
               'isolated_llm': {'conditions': {'name_only': {'n': 2}}}}
        out, dropped = em.policy_safe_summary(res, labels, exp)
        text = repr(out)
        for leaked in ('감자탕집', '비밀', '홍길동', '연예인', 'unverified'):
            self.assertNotIn(leaked, text)
        self.assertEqual([L['name'] for L in out['external_labels']], ['머랭롤'])
        self.assertEqual(out['metrics']['ranking']['M2'], {'top': ['머랭롤'], 'p_at_10': 0.1})
        self.assertEqual(out['metrics']['funnel']['x']['reasons'], {'LLM_BUDGET': 1})
        self.assertEqual(out['metrics']['competitor'][0]['items'], [{'name': '머랭롤'}])
        self.assertEqual(out['metrics']['competitor'][0]['items_total'], 2)
        self.assertIn('비밀 후보', dropped)
