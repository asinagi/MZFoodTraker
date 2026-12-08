"""The isolated LLM evaluation runner (scripts/llm_eval/empirical_llm_isolated.py): production prompt and validator, a
throw-away store, the key never written, a fake transport here (no network)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'llm_eval'))
sys.path.insert(0, str(ROOT / 'tests'))

import empirical_llm_isolated as runner  # noqa: E402
from trend_support import LLM_ENV, FakeNim, verdict  # noqa: E402


class IsolatedLlmRunnerTest(unittest.TestCase):
    def run_cases(self, cases, nim):
        with tempfile.TemporaryDirectory() as d:
            cp, op = Path(d) / 'cases.json', Path(d) / 'out.json'
            cp.write_text(json.dumps(cases, ensure_ascii=False), encoding='utf-8')
            runner.main(str(cp), str(op), environ=dict(LLM_ENV), transport=nim, sleep=lambda s: None)
            text = op.read_text(encoding='utf-8')
        return json.loads(text), text

    def test_name_only_and_production_input_batches(self):
        nim = FakeNim({'과일찹쌀떡': verdict('과일찹쌀떡', trend_context='UNKNOWN', trend_context_confidence=20),
                       '흑백요리사': verdict('흑백요리사', decision='REJECT', entity_type='NON_FOOD', is_food=False, food_confidence=5)})
        items = [{'evidence_id': 'e1', 'source': 'press', 'same_document_names': [], 'published_date': '2026-12-07', '_signal': 'SIG_1'}]
        cases = [{'case_id': 'a', 'name': '과일찹쌀떡', 'condition': 'name_only'},
                 {'case_id': 'b', 'name': '흑백요리사', 'condition': 'name_only'},
                 {'case_id': 'c', 'name': '과일찹쌀떡', 'condition': 'production_input', 'items': items}]
        out, text = self.run_cases(cases, nim)
        self.assertEqual(len(nim.requests), 2)                        # conditions never share a batch
        self.assertEqual([len(r['candidates']) for r in nim.requests], [2, 1])
        self.assertEqual(nim.requests[0]['candidates'][0]['evidence'], [])
        self.assertEqual(out['results']['a']['is_food'], True)
        self.assertEqual(out['results']['b']['is_food'], False)
        self.assertEqual(out['results']['c']['evidence_sent'], 1)
        self.assertEqual(len(out['calls']), 2)
        self.assertNotIn(LLM_ENV['NVIDIA_API_KEY'], text)             # the key never reaches the output
        self.assertTrue(out['llm']['key_configured'])

    def test_invalid_answer_is_recorded_not_guessed(self):
        nim = FakeNim({'떡': verdict('떡', evidence_ids=['made-up'])})
        out, _ = self.run_cases([{'case_id': 'x', 'name': '떡', 'condition': 'name_only'}], nim)
        self.assertFalse(out['results']['x']['valid'])
        self.assertIn('UNKNOWN_EVIDENCE_ID', out['results']['x']['errors'])

    def test_missing_key_makes_no_call(self):
        nim = FakeNim({})
        with tempfile.TemporaryDirectory() as d:
            cp, op = Path(d) / 'cases.json', Path(d) / 'out.json'
            cp.write_text('[{"case_id": "a", "name": "떡", "condition": "name_only"}]', encoding='utf-8')
            out = runner.main(str(cp), str(op), environ=dict(LLM_ENV, NVIDIA_API_KEY=''), transport=nim, sleep=lambda s: None)
        self.assertEqual(nim.requests, [])
        self.assertTrue(out['errors'][0].startswith('CONFIG:'))


if __name__ == '__main__':
    unittest.main()
