"""2026-12-09 semantic refinement round (food_trends.semantic_refine, rule-only, the public path): document roles,
specificity, the KEEP / GENERIC / MERGE / EXCLUDE / UNCERTAIN decision with its fields, the new-discovery list entry and
its place in the engine. Titles are read on this server only and never stored in the record."""
import copy
import json
import unittest
from datetime import timedelta

from trend_support import NOW, World, approve, doc, press_runs

from food_trends import semantic_refine as sr

try:
    import kiwipiepy  # noqa: F401
    KIWI = True
except ImportError:
    KIWI = False


def settings(**simple):
    from food_trends.trend_settings import DEFAULTS
    s = copy.deepcopy(DEFAULTS)
    s['simple'].update(simple)
    return s


class Docs:
    """A small document index: add(doc key, title, [(term id, form, ctx)], source, hours ago)."""

    def __init__(self, classes=None, lexicon=None):
        self.index, self.forms, self.rows = sr.DocIndex(), {}, {}
        self.classes, self.lexicon = classes or {}, lexicon or {}

    def add(self, key, title, members, source='press_kfoodtimes', hours=10, cues=None):
        for tid, form, ctx in members:
            self.forms[tid] = form
            row = {'term_id': tid, 'source_code': source, 'evidence_kind': 'TITLE_MENTION', 'doc_id': key, 'signal_key': 'doc:' + key,
                   'cluster_id': key, 'observed_at': NOW - timedelta(hours=hours), 'context': ctx or {}, 'promo': 0}
            self.index.add(row, title=title, cues=cues)
            self.rows.setdefault(tid, []).append(sr.agg_row(row))
        return self

    def refine(self, tid, relevance, verdict=None, **kw):
        names = sr.Names(self.forms, self.classes, self.lexicon)
        term = {'term_id': tid, 'normalized_form': self.forms[tid], 'surface_form': self.forms[tid]}
        return sr.refine(term, verdict or {'term_class': 'FOOD', 'food_confidence': 80, 'generic': False}, relevance,
                         self.rows.get(tid, []), self.index, names, NOW, **kw)


FOOD = {'relevant': True, 'type': 'DISH', 'reason': 'RULE_CLASS_FOOD'}
UNKNOWN = {'relevant': None, 'type': 'UNKNOWN', 'reason': 'NO_FOOD_SIGNAL'}


class Roles(unittest.TestCase):
    def test_a_homonym_in_sport_news_is_excluded_by_its_context(self):
        d = Docs()
        for n in range(3):
            d.add('k%d' % n, '커리 3점슛 %d개 폭발, 워리어스 경기 승리' % (n + 5), [('T1', '커리', None)], source='google_trends_rss')
        rec = d.refine('T1', {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'},
                       {'term_class': 'FOOD', 'food_confidence': 80, 'generic': True})
        self.assertEqual((rec['decision'], rec['reason']), ('EXCLUDE', 'CONTEXT_NOT_FOOD'))
        self.assertEqual(rec['context_relevance']['unrelated'], 3)

    def test_the_same_word_in_food_news_stays_food(self):
        d = Docs()
        for n in range(3):
            d.add('k%d' % n, '일본식 커리 맛집 신메뉴 출시 %d' % n, [('T1', '커리', None)])
        rec = d.refine('T1', {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'},
                       {'term_class': 'FOOD', 'food_confidence': 80, 'generic': True})
        self.assertEqual(rec['decision'], 'GENERIC')   # an everyday dish: observed, not a new discovery
        self.assertEqual(rec['context_relevance']['core'], 3)

    def test_a_word_inside_a_longer_food_name_is_a_component(self):
        d = Docs()
        for n in range(3):
            d.add('k%d' % n, '초코설기 인기 %d' % n, [('T1', '초코', None), ('T2', '초코설기', None)], source='instagram_cotag')
        rec = d.refine('T1', {'relevant': True, 'type': 'INGREDIENT', 'reason': 'RULE_CLASS_INGREDIENT'},
                       {'term_class': 'INGREDIENT', 'food_confidence': 80, 'generic': False})
        self.assertEqual((rec['decision'], rec['parent_entity']), ('GENERIC', '초코설기'))
        self.assertEqual(rec['context_relevance']['own_7d'], 0)    # a broad word's part-of mentions are not its own
        whole = d.refine('T2', FOOD)
        self.assertEqual((whole['decision'], whole['specificity']), ('KEEP', 'SPECIFIC'))
        self.assertEqual(whole['context_relevance']['own_7d'], 3)

    def test_a_longer_name_that_only_adds_a_place_or_an_event_is_not_more_specific(self):
        self.assertFalse(sr.is_longer_food_name('라면', '라면문화유산'))
        self.assertFalse(sr.is_longer_food_name('두쫀쿠', '두쫀쿠맛집'))
        self.assertTrue(sr.is_longer_food_name('초코', '초코설기'))

    def test_a_brand_beside_its_product_is_related_not_the_subject(self):
        d = Docs()
        for n in range(3):
            d.add('k%d' % n, '농심 삼계탕라면 출시 %d' % n, [('B', '농심', {'brands': ['농심']}), ('P', '삼계탕라면', {'brands': ['농심']})])
        brand = d.refine('B', {'relevant': True, 'type': 'BRAND', 'reason': 'FOOD_BRAND'}, {'term_class': 'BRAND', 'food_confidence': 70})
        product = d.refine('P', FOOD)
        self.assertEqual(brand['context_relevance']['brand_context'], 3)
        self.assertEqual((brand['decision'], brand['entity_type']), ('GENERIC', 'BRAND'))
        self.assertEqual((product['decision'], product['related_brand']), ('KEEP', '농심'))

    def test_the_end_of_a_quoted_product_name_in_a_launch_title_is_its_product_line(self):
        d = Docs()
        d.add('k1', '[오늘의 새상품] 농심 ‘매콤마요 볶음너구리’', [('P', '볶음너구리', {'part_of': '매콤마요볶음너구리'}),
                                                         ('Q', '매콤마요볶음너구리', {'quoted': True, 'product_cue': True})])
        rec = d.refine('P', UNKNOWN, {'term_class': 'UNCERTAIN', 'food_confidence': 20})
        self.assertEqual((rec['decision'], rec['entity_type'], rec['reason']), ('KEEP', 'FOOD_PRODUCT', 'QUOTED_IN_PRODUCT_LAUNCH'))

    def test_a_food_word_and_a_short_head_is_food_even_below_the_rule_bar(self):
        d = Docs().add('k1', '머랭롤 후기', [('T', '머랭롤', None)], source='instagram_cotag')
        rec = d.refine('T', UNKNOWN, {'term_class': 'FOOD', 'food_confidence': 35})
        self.assertEqual((rec['decision'], rec['reason']), ('KEEP', 'FOOD_WORD_PLUS_SHORT_HEAD'))

    def test_an_unknown_name_without_a_signal_stays_uncertain(self):
        d = Docs().add('k1', '#쀍쀍', [('T', '쀍쀍이야', None)], source='instagram_cotag')
        rec = d.refine('T', UNKNOWN, {'term_class': 'UNCERTAIN', 'food_confidence': 0})
        self.assertEqual(rec['decision'], 'UNCERTAIN')

    def test_an_unknown_name_whose_readable_documents_are_never_about_food_is_excluded(self):
        d = Docs()
        for n in range(3):
            d.add('k%d' % n, '기후변화 대응 보고서 발표 %d' % n, [('T', '기후변화', None)])
        rec = d.refine('T', UNKNOWN, {'term_class': 'UNCERTAIN', 'food_confidence': 0})
        self.assertEqual((rec['decision'], rec['reason']), ('EXCLUDE', 'NO_FOOD_CONTEXT'))


class Decisions(unittest.TestCase):
    def test_everyday_and_lexicon_names_are_generic_and_types_are_metadata(self):
        d = Docs(lexicon={'우유': 'GENERAL_FOOD'})
        d.add('k1', '우유 가격 인상', [('M', '우유', None)]).add('k2', '마라탕 맛집', [('R', '마라탕', None)])
        milk = d.refine('M', {'relevant': True, 'type': 'FOOD_RELATED', 'reason': 'LEXICON_FOOD'}, lexicon_category='GENERAL_FOOD')
        mala = d.refine('R', {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'},
                        {'term_class': 'FOOD', 'food_confidence': 80, 'generic': True})
        self.assertEqual((milk['decision'], milk['specificity']), ('GENERIC', 'BROAD'))
        self.assertEqual((mala['decision'], mala['reason']), ('GENERIC', 'EVERYDAY_DISH'))

    def test_an_uncommon_dish_kiwi_does_not_know_is_specific(self):
        d = Docs().add('k1', '파블로바 디저트', [('P', '파블로바', None)])
        rec = d.refine('P', {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'},
                       {'term_class': 'FOOD', 'food_confidence': 80, 'generic': True}, rare=True)
        self.assertEqual((rec['decision'], rec['reason']), ('KEEP', 'UNCOMMON_DISH'))

    def test_another_name_of_the_same_dish_merges_into_the_one_that_exists(self):
        d = Docs().add('k1', '과일모찌 과일찹쌀떡', [('A', '과일모찌', None), ('B', '과일찹쌀떡', None)])
        rec = d.refine('A', FOOD)
        self.assertEqual((rec['decision'], rec['canonical_name'], rec['aliases']), ('MERGE', '과일찹쌀떡', ['과일모찌']))
        self.assertEqual(d.refine('B', FOOD)['decision'], 'KEEP')

    def test_the_canonical_name_counts_the_mentions_of_its_aliases(self):
        d = Docs()
        d.add('k1', '과일찹쌀떡 출시', [('B', '과일찹쌀떡', None)])
        for n in range(3):
            d.add('m%d' % n, '#과일모찌', [('A', '과일모찌', None)], source='instagram_cotag')
        names = sr.Names(d.forms, {}, {})
        self.assertEqual(list(names.aliases_of('B')), ['A'])
        term = {'term_id': 'B', 'normalized_form': '과일찹쌀떡', 'surface_form': '과일찹쌀떡'}
        rec = sr.refine(term, {'term_class': 'FOOD', 'food_confidence': 80, 'generic': False}, FOOD, d.rows['B'], d.index, names, NOW,
                        alias_rows={'A': d.rows['A']})
        self.assertEqual((rec['decision'], rec['context_relevance']['own_7d'], rec['aliases']), ('KEEP', 4, ['과일모찌']))

    def test_an_approved_name_merges_into_the_approved_food(self):
        d = Docs().add('k1', '두바이쫀득쿠키 인기', [('A', '두바이쫀득쿠키', None)])
        rec = d.refine('A', {'relevant': True, 'type': 'APPROVED_FOOD', 'reason': 'ALIAS_OF_APPROVED'}, approved_name='두쫀쿠')
        self.assertEqual((rec['decision'], rec['canonical_name']), ('MERGE', '두쫀쿠'))

    def test_stores_and_rule_exclusions_are_excluded_with_their_type(self):
        d = Docs().add('k1', '#가나역카페', [('S', '가나역카페', None)], source='instagram_cotag')
        rec = d.refine('S', {'relevant': True, 'type': 'STORE', 'reason': 'FOOD_STORE'})
        self.assertEqual((rec['decision'], rec['entity_type']), ('EXCLUDE', 'STORE'))
        rec = d.refine('S', {'relevant': False, 'type': 'PERSON', 'reason': 'RULE_CLASS_PERSON'})
        self.assertEqual((rec['decision'], rec['entity_type']), ('EXCLUDE', 'PERSON'))

    def test_the_record_has_every_field_of_the_request(self):
        rec = Docs().add('k1', '단호박설기 출시', [('T', '단호박설기', None)]).refine('T', FOOD)
        for k in ('canonical_name', 'entity_type', 'parent_entity', 'aliases', 'related_brand', 'specificity', 'context_relevance',
                  'evidence_ids', 'decision', 'reason'):
            self.assertIn(k, rec)
        self.assertNotIn('출시', json.dumps(rec, ensure_ascii=False))   # no title text in the record


class Entry(unittest.TestCase):
    def parts(self, decision='KEEP', own=3, score=60.0, tier='OBSERVE'):
        return {'simple': {'version': 'simple-v1', 'tier': tier, 'score': score, 'type': 'DISH'},
                'semantic': {'version': sr.VERSION, 'decision': decision, 'context_relevance': {'own_7d': own}}}

    def test_new_discovery_is_a_specific_name_with_its_own_mentions_and_no_momentum_floor(self):
        from food_trends.simple_trend import public_entry
        on = settings(semantic_public=True)
        self.assertIsNotNone(public_entry(self.parts(), s=on))                     # OBSERVE (momentum <= 50) too
        self.assertIsNone(public_entry(self.parts(decision='GENERIC', tier='RANK'), s=on))
        self.assertIsNone(public_entry(self.parts(own=2), s=on))
        self.assertIsNone(public_entry(self.parts(score=None), s=on))

    def test_without_a_semantic_record_or_with_the_public_switch_off_the_rank_rule_applies(self):
        from food_trends.simple_trend import public_entry
        rank = {'simple': {'version': 'simple-v1', 'tier': 'RANK', 'score': 70.0, 'type': 'DISH'}}
        self.assertIsNotNone(public_entry(rank, s=settings(semantic_public=True)))
        self.assertIsNotNone(public_entry(dict(self.parts(decision='GENERIC', tier='RANK')), s=settings()))   # default: off
        self.assertIsNone(public_entry(self.parts(), s=settings()))                        # OBSERVE: not RANK

    def test_rising_needs_an_increase_and_popular_keeps_a_falling_food(self):
        from food_trends.trend_ranking import _entries

        def food(fid, growth):
            return {'subject_kind': 'FOOD', 'subject_id': fid, 'subject_name': fid, 'confidence': 'HIGH', 'lifecycle': 'SUSTAINED',
                    'components': {'popularity': 60.0, 'growth': growth}, 'info': {'growth': {'bound': 'EXACT'}}}
        lists = _entries([food('UP', 70.0), food('DOWN', 30.0), food('FLAT', 50.0)], [], settings(), {}, set())
        self.assertEqual(sorted(r['subject_id'] for r, _ in lists['popular']), ['DOWN', 'FLAT', 'UP'])
        self.assertEqual([r['subject_id'] for r, _ in lists['rising']], ['UP'])


class Engine(unittest.TestCase):
    def world(self):
        w = World()
        self.addCleanup(w.close)
        approve(w.backend.foods, '두바이 초콜릿')
        press_runs(w.store, NOW, days=20)
        return w

    def test_every_name_gets_a_semantic_record_and_titles_stay_out_of_it(self):
        w = self.world()
        for h in (10, 30, 50):
            doc(w.store, 'press_kfoodtimes', '머랭롤 디저트 인기 %d' % h, NOW - timedelta(hours=h))
        report = w.engine.run(NOW)
        parts = w.term('머랭롤')['discovery_parts_json']
        self.assertEqual(parts['semantic']['version'], sr.VERSION)
        self.assertIn(parts['semantic']['decision'], sr.DECISIONS)
        self.assertNotIn('디저트 인기', json.dumps(parts['semantic'], ensure_ascii=False))
        self.assertEqual(report['semantic']['version'], sr.VERSION)

    def test_the_switch_turns_the_record_off(self):
        from food_trends.trend_settings import TrendSettings
        w = self.world()
        TrendSettings(w.store).update('simple', dict(settings()['simple'], semantic=False), 'test', 'rollback switch')
        doc(w.store, 'press_kfoodtimes', '머랭롤 디저트 인기', NOW - timedelta(hours=10))
        report = w.engine.run(NOW)
        self.assertNotIn('semantic', w.term('머랭롤')['discovery_parts_json'])
        self.assertNotIn('semantic', report)


if __name__ == '__main__':
    unittest.main()
