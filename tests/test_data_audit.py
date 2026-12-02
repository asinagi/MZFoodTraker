"""FINAL-AUDIT-1 audit script: SELECT only, no provider text, payloads described by field names and types only."""
import re
import unittest

from deploy.vm import data_audit


class AuditScript(unittest.TestCase):
    def test_every_query_is_a_select(self):
        for name, sql in {**data_audit.QUERIES, 'rss_examples': data_audit.RSS_EXAMPLES, 'rss_reasons': data_audit.RSS_REASONS,
                          'content': data_audit.CONTENT_SAMPLE, 'states': data_audit.FIELD_STATES, 'quality': data_audit.QUALITY_DETAIL_KEYS}.items():
            self.assertTrue(sql.lstrip().upper().startswith('SELECT'), name)
            self.assertIsNone(re.search(r'(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|GRANT)', sql.upper()), name)

    def test_third_party_text_is_never_selected_as_a_value(self):
        plain = ' '.join(data_audit.QUERIES.values()).lower()
        for column in ('content_json', 'payload_text', 'evidence_news_json', 'caption', 'description', 'before_json', 'after_json', 'details_json'):
            self.assertNotIn(column, plain, column)
        self.assertIn("<> 'PERSON'", data_audit.RSS_EXAMPLES)

    def test_payloads_become_field_names_and_types(self):
        shape = data_audit.shape({'caption': '#두쫀쿠 맛있다', 'like_count': None, 'caption_tags': ['두쫀쿠'], 'n': 3})
        self.assertEqual(shape, {'caption': 'str', 'caption_tags': ['str'], 'like_count': 'null', 'n': 'int'})
        self.assertEqual(data_audit.merge({'a': 'str'}, {'a': 'null', 'b': 'int'}), {'a': 'null|str', 'b': 'int'})
        self.assertEqual(data_audit.parse('["x"]'), ['x'])
        self.assertEqual(data_audit.parse(['x']), ['x'])


if __name__ == '__main__':
    unittest.main()
