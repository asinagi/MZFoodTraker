"""Method B of the semantic refinement round (food_trends.semantic_llm, scripts/llm_eval/semantic_llm_eval.py): the
production payload under the semantic prompt, its validator and grounding, evaluation-only use, the transfer policy (no
title, nothing from Instagram), a fake transport (no network)."""
import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'llm_eval'))
sys.path.insert(0, str(ROOT / 'tests'))

import semantic_llm_eval as runner  # noqa: E402
from trend_support import LLM_ENV, NOW  # noqa: E402

from food_trends import semantic_llm as sl  # noqa: E402
from food_trends.llm_judge import CandidateInput, inputs_from_rows  # noqa: E402
from food_trends.trend_settings import DEFAULTS  # noqa: E402

TITLE = '농심 ‘매콤마요 볶음너구리’ 출시 열풍'


def answer(name, label, **kw):
    base = {'candidate_id': label, 'candidate_name': name, 'semantic_decision': 'KEEP', 'canonical_name': name, 'entity_type': 'FOOD_PRODUCT',
            'parent_entity': None, 'aliases': [], 'related_brand': None, 'specificity': 'SPECIFIC', 'context_relevance': 'CORE',
            'evidence_ids': [], 'reason': '근거 문서의 주제'}
    base.update(kw)
    return base


class SemanticNim:
    """Answers with canned semantic records by candidate name; records the requests (never the key)."""

    def __init__(self, answers):
        self.answers, self.requests = answers, []

    def __call__(self, url, body, headers, timeout):
        payload = json.loads(body['messages'][1]['content'])
        self.requests.append({'system': body['messages'][0]['content'], 'user': body['messages'][1]['content'], 'candidates': payload['candidates']})
        results = [dict(self.answers.get(c['candidate_name']) or answer(c['candidate_name'], c['candidate_id'], semantic_decision='UNCERTAIN',
                                                                         specificity='UNKNOWN', context_relevance='UNKNOWN'),
                        candidate_id=c['candidate_id']) for c in payload['candidates']]
        reply = {'choices': [{'message': {'content': json.dumps({'results': results}, ensure_ascii=False)}, 'finish_reason': 'stop'}],
                 'usage': {'prompt_tokens': 900, 'completion_tokens': 300, 'completion_tokens_details': {'reasoning_tokens': 0}}}
        return 200, json.dumps(reply, ensure_ascii=False), {}


def rows(term_id, source, doc_id, ctx, feed='all', title=TITLE):
    return {'term_id': term_id, 'source_code': source, 'evidence_kind': 'TITLE_MENTION', 'doc_id': doc_id, 'signal_key': 'doc:' + str(doc_id),
            'observed_at': NOW - timedelta(hours=5), 'outlet': 'x', 'context_json': ctx, 'feed_code': feed, 'title': title, 'promo': 0,
            'doc_status': 'ACTIVE'}


VIEW = SimpleNamespace(known={}, names={}, lexicon={})


class Payload(unittest.TestCase):
    def test_press_sends_features_and_names_never_the_title_and_instagram_sends_nothing(self):
        terms = [{'term_id': 'P', 'surface_form': '볶음너구리'}, {'term_id': 'I', 'surface_form': '요아정'}]
        by_term = {'P': [rows('P', 'press_thinkfood', 'd1', {'brands': ['농심'], 'product_cue': True, 'trend_words': ['열풍']})],
                   'I': [rows('I', 'instagram_cotag', None, {}, feed=None, title=None)]}
        built = inputs_from_rows(VIEW, terms, by_term, {'d1': {'볶음너구리', '매콤마요 볶음너구리', '농심'}}, DEFAULTS, {})
        (ci, _), (none, reason) = built
        self.assertIsNone(none)
        self.assertEqual(reason, 'NO_TRANSFERABLE_EVIDENCE')
        msgs = sl.messages([ci], NOW)
        sent = msgs[1]['content']
        self.assertNotIn('출시 열풍', sent)                 # the title never leaves the server
        self.assertIn('매콤마요 볶음너구리', sent)            # a name extracted from it does
        self.assertIn('의미를 정제', sent)
        self.assertEqual(msgs[0]['content'], sl.SYSTEM_PROMPT)


class Validation(unittest.TestCase):
    def ci(self, name='볶음너구리', names=('매콤마요 볶음너구리', '농심')):
        items = [{'evidence_id': 'E1', '_signal': 'SIG', 'source_type': 'PRESS_HEADLINE_FEATURES', 'same_document_names': list(names)}]
        return CandidateInput({'term_id': 'T', 'surface_form': name}, items, [], False, 'c1')

    def test_a_valid_record_is_interpreted_with_grounded_fields_only(self):
        c = self.ci()
        item = answer('볶음너구리', 'c1', related_brand='농심', parent_entity='없는이름', evidence_ids=['E1'])
        checked = sl.validate({'results': [item]}, [c])
        got, errors = checked['c1']
        self.assertEqual(errors, [])
        rec = sl.interpret(got, c)
        self.assertEqual((rec['decision'], rec['related_brand'], rec['parent_entity'], rec['evidence_ids']), ('KEEP', '농심', None, ['SIG']))

    def test_a_merge_must_name_another_name_from_the_input(self):
        c = self.ci('과일모찌', ('과일찹쌀떡',))
        ok = sl.validate({'results': [answer('과일모찌', 'c1', semantic_decision='MERGE', canonical_name='과일찹쌀떡')]}, [c])['c1']
        bad = sl.validate({'results': [answer('과일모찌', 'c1', semantic_decision='MERGE', canonical_name='지어낸이름')]}, [c])['c1']
        self.assertEqual(ok[1], [])
        self.assertIn('INCONSISTENT:merge_target', bad[1])

    def test_keep_of_a_non_food_type_and_unknown_ids_are_invalid(self):
        c = self.ci()
        self.assertIn('INCONSISTENT:keep_not_food', sl.validate({'results': [answer('볶음너구리', 'c1', entity_type='PERSON')]}, [c])['c1'][1])
        self.assertIn('UNKNOWN_EVIDENCE_ID', sl.validate({'results': [answer('볶음너구리', 'c1', evidence_ids=['E9'])]}, [c])['c1'][1])
        self.assertEqual(sl.validate({'results': [{'candidate_id': 'c1'}]}, [c])['c1'][0], None)

    def test_only_evaluation_may_call_it(self):
        with self.assertRaises(ValueError):
            sl.refine_batch(None, [self.ci()], NOW, purpose='PIPELINE')


class Runner(unittest.TestCase):
    def test_cases_run_in_batches_and_the_key_is_never_written(self):
        nim = SemanticNim({'카다이프': answer('카다이프', 'x', entity_type='INGREDIENT')})
        items = [{'evidence_id': 'E1', '_signal': 'SIG', 'source_type': 'PRESS_HEADLINE_FEATURES', 'same_document_names': []}]
        cases = [{'case_id': 'S%03d' % i, 'term_id': 'T%d' % i, 'name': n, 'items': items, 'existing': [], 'lexicon_match': False}
                 for i, n in enumerate(['카다이프', '우유', '커리', '마라탕', '초코', '두쫀쿠'])]
        with tempfile.TemporaryDirectory() as d:
            cp, op = Path(d) / 'cases.json', Path(d) / 'out.json'
            cp.write_text(json.dumps(cases, ensure_ascii=False), encoding='utf-8')
            out = runner.run(str(cp), str(op), environ=dict(LLM_ENV), transport=nim, sleep=lambda s: None)
            text = op.read_text(encoding='utf-8')
        self.assertEqual([len(r['candidates']) for r in nim.requests], [5, 1])
        self.assertEqual(out['results']['S000']['record']['decision'], 'KEEP')
        self.assertEqual(out['results']['S001']['record']['decision'], 'UNCERTAIN')
        self.assertEqual(out['prompt_version'], sl.PROMPT_VERSION)
        self.assertNotIn(LLM_ENV['NVIDIA_API_KEY'], text)
        self.assertTrue(all(c['status'] for c in out['calls']))


if __name__ == '__main__':
    unittest.main()
