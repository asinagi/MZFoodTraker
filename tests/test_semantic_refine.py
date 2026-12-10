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

    def test_documents_about_another_domain_are_no_mention_on_the_public_path(self):
        d = Docs()
        for n in range(3):
            d.add('s%d' % n, '커리 3점슛 %d개 폭발, 워리어스 경기 승리' % (n + 5), [('T1', '커리', None)], source='google_trends_rss')
        d.add('f1', '일본식 커리 맛집 신메뉴 출시', [('T1', '커리', None)])
        d.add('f2', '커리 경기 직관 후 먹은 맛집', [('T1', '커리', None)])            # food words in it: about eating too
        names = sr.Names(d.forms, {}, {})
        self.assertEqual(sr.unrelated_signals('T1', d.rows['T1'], d.index, names), {'s0', 's1', 's2'})

    def test_a_food_as_goods_price_supply_or_safety_is_never_another_domain(self):
        # round 4 (owner decision 3): basketball 커리 and an entertainment 우유 are out; food news, a food's price under a
        # politics word, or a food safety case under a police word stay evidence of the food
        d = Docs()
        d.add('s1', '커리 3점슛 9개 폭발, 워리어스 경기 승리', [('T1', '커리', None)], source='google_trends_rss')
        d.add('f1', '커리 경기 직관 후 먹은 맛집', [('T1', '커리', None)])
        d.add('e1', '배우 최씨, 우유 광고 출연 화제', [('T2', '우유', None)])
        d.add('m1', '우유 가격 또 오른다, 정부 물가 대책 발표', [('T2', '우유', None)])
        d.add('m2', '경찰, 식중독 의심 우유 납품업체 수사', [('T2', '우유', None)])
        d.add('m3', '초코 과자 이물질 검출, 식약처 회수 조치에 주가 하락', [('T3', '초코', None)])
        names = sr.Names(d.forms, {}, {})
        self.assertEqual(sr.unrelated_signals('T1', d.rows['T1'], d.index, names), {'s1'})
        self.assertEqual(sr.unrelated_signals('T2', d.rows['T2'], d.index, names), {'e1'})
        self.assertEqual(sr.unrelated_signals('T3', d.rows['T3'], d.index, names), set())
        self.assertEqual(sr.title_cues('우유 가격 또 오른다, 정부 물가 대책 발표')['food'], False)   # the food cue is unchanged
        # a trending query: its news decide, and one food-market title among them keeps the query
        cues = sr.keyword_cues('우유', ['국회 예산안 통과', '우유 가격 인상 예고'])
        self.assertTrue(cues['nonfood'] and cues['market'])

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

    def test_a_dish_named_by_a_food_material_word_is_built_like_one_named_by_an_ingredient(self):
        # 과일모찌 (a case of the final spec, 2026-12-10): '과일' was no modifier, so the name sat 10 points below a fruit + 모찌
        # name and under the rule's food bar on production (55 < 60, UNCERTAIN) while those were kept
        from food_trends import food_judge
        from food_trends.term_extract import flat
        judge = lambda t: food_judge.judge({'normalized': flat(t), 'surface': t})  # noqa: E731
        for named, like in (('과일모찌', '유자모찌'), ('해산물파스타', '명란파스타')):
            self.assertEqual(judge(named)['food_confidence'], judge(like)['food_confidence'])
            self.assertIn('재료·맛 수식어 + 음식 머리말', judge(named)['reasons'])
        d = Docs().add('k1', '과일 가격', [('F', '과일', None)])
        fruit = d.refine('F', {'relevant': True, 'type': 'INGREDIENT', 'reason': 'RULE_CLASS_INGREDIENT'}, judge('과일'))
        self.assertEqual((judge('과일')['term_class'], fruit['decision']), ('INGREDIENT', 'GENERIC'))   # alone: never a new food
        self.assertEqual(judge('과일가게')['term_class'], judge('유자가게')['term_class'])                 # no dish head: unchanged

    def test_an_uncommon_dish_kiwi_does_not_know_is_specific(self):
        d = Docs().add('k1', '파블로바 디저트', [('P', '파블로바', None)])
        rec = d.refine('P', {'relevant': True, 'type': 'GENERIC_DISH', 'reason': 'RULE_CLASS_FOOD'},
                       {'term_class': 'FOOD', 'food_confidence': 80, 'generic': True}, rare=True)
        self.assertEqual((rec['decision'], rec['reason']), ('KEEP', 'UNCOMMON_DISH'))

    def test_a_spelling_variant_is_one_entity_led_by_the_name_with_more_mentions(self):
        d = Docs()
        d.add('k1', '가나다케익 출시', [('A', '가나다케익', None)])
        for n in range(2):
            d.add('m%d' % n, '가나다케이크 인기 %d' % n, [('B', '가나다케이크', None)])
        names = sr.Names(d.forms, {}, {})
        groups = sr.entity_groups(d.rows, names)
        self.assertEqual((groups['A']['rep'], groups['B']['rep']), ('B', 'B'))
        self.assertEqual(groups['A']['links'][0]['why'], 'SPELLING')
        alias = d.refine('A', FOOD, entity=groups['A'])
        self.assertEqual((alias['decision'], alias['reason'], alias['canonical_name']), ('MERGE', 'SAME_ENTITY:SPELLING', '가나다케이크'))

    def test_a_head_synonym_is_one_entity_only_when_documents_name_it_both_ways(self):
        d = Docs()
        d.add('k1', '과일모찌 과일찹쌀떡 인기', [('A', '과일모찌', None), ('B', '과일찹쌀떡', None)])
        for n in range(3):
            d.add('m%d' % n, '#과일모찌 %d' % n, [('A', '과일모찌', None)], source='instagram_cotag')
        d.add('s1', '가나다모찌 후기', [('C', '가나다모찌', None)]).add('s2', '가나다찹쌀떡 맛집', [('D', '가나다찹쌀떡', None)])
        groups = sr.entity_groups(d.rows, sr.Names(d.forms, {}, {}))
        self.assertEqual(groups['B']['rep'], 'A')                          # the name with more mentions leads
        self.assertEqual(groups['A']['links'][0]['why'], 'CO_NAMED')
        self.assertNotIn('C', groups)                                     # never named both ways: two entities
        self.assertNotIn('D', groups)
        self.assertEqual(d.refine('C', FOOD)['decision'], 'KEEP')
        self.assertEqual(d.refine('D', FOOD)['decision'], 'KEEP')

    def test_a_domestic_region_before_a_food_name_is_the_same_food(self):
        # final spec F02 (2026-12-10): city + dessert hashtags were listed as new foods beside the dessert itself
        d = Docs(lexicon={'춘천닭갈비': 'GENERAL_FOOD', '우유': 'GENERAL_FOOD'})
        for n in range(3):
            d.add('m%d' % n, '#가나다롤 %d' % n, [('A', '가나다롤', None)], source='instagram_cotag')
        for n in range(4):   # more mentions than the plain name: still never the representative
            d.add('s%d' % n, '#서울가나다롤 %d' % n, [('B', '서울가나다롤', None)], source='instagram_cotag')
        d.add('b1', '부산가나다롤 맛집', [('C', '부산가나다롤', None)])
        d.add('t1', '#남원가나다롤', [('T', '남원가나다롤', None)], source='instagram_cotag')     # a smaller city
        d.add('w1', '사천가나다롤 출시', [('W', '사천가나다롤', None)])   # 사천 is also Sichuan (a style): not a region prefix
        d.add('r1', '춘천닭갈비 맛집', [('R', '춘천닭갈비', None)]).add('r2', '닭갈비 가격', [('G', '닭갈비', None)])
        d.add('f1', '뉴욕가나다롤 출시', [('N', '뉴욕가나다롤', None)])
        d.add('x1', '서울시장 발표', [('X', '서울시장', None)]).add('x2', '시장 동향', [('Y', '시장', None)])
        d.add('u1', '서울우유 신제품', [('U', '서울우유', None)]).add('u2', '우유 가격', [('M', '우유', None)])
        groups = sr.entity_groups(d.rows, sr.Names(d.forms, {}, d.lexicon))
        self.assertEqual({t: groups[t]['rep'] for t in 'ABCT'}, {'A': 'A', 'B': 'A', 'C': 'A', 'T': 'A'})
        self.assertEqual({l['why'] for l in groups['A']['links']}, {'PLACE_PREFIX'})
        self.assertNotIn('R', groups)   # a regional dish of the public lexicon stays itself
        self.assertNotIn('N', groups)   # a foreign place names a style
        self.assertNotIn('W', groups)
        self.assertNotIn('X', groups)   # the rest is no food name
        self.assertNotIn('U', groups)   # a brand named after a place is the brand, not milk in that city
        alias = d.refine('B', FOOD, entity=groups['B'])
        self.assertEqual((alias['decision'], alias['reason'], alias['canonical_name']), ('MERGE', 'SAME_ENTITY:PLACE_PREFIX', '가나다롤'))

    def test_an_admin_decision_keeps_a_name_out_of_any_group(self):
        d = Docs().add('k1', '과일모찌 과일찹쌀떡', [('A', '과일모찌', None), ('B', '과일찹쌀떡', None)])
        self.assertEqual(sr.entity_groups(d.rows, sr.Names(d.forms, {}, {}), blocked={'B'}), {})

    def test_the_representative_counts_the_own_mentions_of_every_name_of_the_entity(self):
        d = Docs()
        d.add('k1', '과일찹쌀떡 과일모찌 출시', [('B', '과일찹쌀떡', None), ('A', '과일모찌', None)])
        for n in range(3):
            d.add('m%d' % n, '#과일모찌', [('A', '과일모찌', None)], source='instagram_cotag', hours=10 + n)
        names = sr.Names(d.forms, {}, {})
        group = sr.entity_groups(d.rows, names)['A']
        term = {'term_id': 'A', 'normalized_form': '과일모찌', 'surface_form': '과일모찌'}
        rec = sr.refine(term, {'term_class': 'FOOD', 'food_confidence': 80, 'generic': False}, FOOD, d.rows['A'], d.index, names, NOW,
                        members={'B': d.rows['B']}, entity=group)
        self.assertEqual((rec['decision'], rec['aliases'], rec['entity']['representative']), ('KEEP', ['과일찹쌀떡'], '과일모찌'))
        self.assertEqual(rec['context_relevance']['own_7d'], 4)      # one shared document counted once
        self.assertEqual(len(rec['_own']), 4)

    def test_a_brand_is_related_only_where_a_document_states_a_relation(self):
        d = Docs()
        d.add('k1', '농심 삼계탕라면 출시', [('P', '삼계탕라면', {'brands': ['농심']})])
        d.add('k2', '농심 주가 삼계탕라면', [('Q', '파블로바라면', {'brands': ['농심']})])
        self.assertEqual(d.refine('P', FOOD)['related_brand'], '농심')
        self.assertIsNone(d.refine('Q', FOOD)['related_brand'])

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

    def test_a_brand_new_name_without_momentum_is_listed_by_its_own_popularity(self):
        # 2026-12-10 (final service spec F04): no momentum yet (its earlier window was never read) is an early name, not a
        # hidden one; with a momentum its own score ranks it again
        from food_trends.simple_trend import entry_value, public_entry, semantic_entry
        new = {'simple': {'version': 'simple-v1', 'tier': 'UNKNOWN', 'score': None, 'type': 'UNKNOWN'},
               'semantic': {'version': sr.VERSION, 'decision': 'KEEP', 'own': {'mentions_7d': 40, 'popularity': 80.0, 'momentum': None, 'score': None}}}
        self.assertTrue(semantic_entry(new, settings()))
        self.assertIsNotNone(public_entry(new, s=settings()))
        self.assertEqual(entry_value(new['semantic']['own']), 80.0)
        self.assertEqual(entry_value({'popularity': 80.0, 'momentum': 70.0, 'score': 75.0}), 75.0)
        self.assertIsNone(public_entry(new, s=settings(semantic_public=False)))            # the RANK rule: not ranked
        few = dict(new, semantic=dict(new['semantic'], own={'mentions_7d': 2, 'popularity': 23.8, 'momentum': None, 'score': None}))
        self.assertFalse(semantic_entry(few, settings()))
        from food_trends.trend_ranking import _entries
        row = {'subject_kind': 'TERM', 'subject_id': 'T1', 'subject_name': '머랭롤', 'components': {}, 'lifecycle': 'NEW',
               'confidence': 'LOW', 'info': {'discovery_parts': new}}
        self.assertEqual([(r['subject_id'], v) for r, v in _entries([], [row], settings(), {}, set())['new_candidates']], [('T1', 80.0)])

    def test_without_a_semantic_record_or_with_the_public_switch_off_the_rank_rule_applies(self):
        from food_trends.simple_trend import public_entry
        rank = {'simple': {'version': 'simple-v1', 'tier': 'RANK', 'score': 70.0, 'type': 'DISH'}}
        self.assertIsNotNone(public_entry(rank, s=settings(semantic_public=True)))
        off = settings(semantic_public=False)   # the switch off (on by default since 2026-12-10)
        self.assertIsNotNone(public_entry(dict(self.parts(decision='GENERIC', tier='RANK')), s=off))
        self.assertIsNone(public_entry(self.parts(), s=off))                        # OBSERVE: not RANK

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

    def test_an_entity_split_over_two_names_is_found_now_not_days_later(self):
        # the 과일모찌 case of the semantic round: its mentions were split between 과일모찌 and 과일찹쌀떡, neither name alone
        # reached rank_min_docs, and the dessert reached the list about 90 hours after the first article naming it both ways
        from food_trends.simple_trend import public_entry
        from food_trends.trend_settings import TrendSettings
        w = self.world()
        doc(w.store, 'press_kfoodtimes', "'과일모찌' '과일찹쌀떡' 신메뉴 출시", NOW - timedelta(hours=40))
        doc(w.store, 'press_thinkfood', "'과일모찌' 디저트 인기", NOW - timedelta(hours=20))
        doc(w.store, 'press_kfoodtimes', "'과일찹쌀떡' 디저트 맛집", NOW - timedelta(hours=10))
        TrendSettings(w.store).update('simple', dict(settings()['simple'], entity_merge=False), 'test', 'the split names')
        w.engine.run(NOW)
        split = {n: w.term(n)['discovery_parts_json'] for n in ('과일모찌', '과일찹쌀떡')}
        self.assertEqual([p['simple']['mentions_7d'] for p in split.values()], [2, 2])
        # the RANK rule (semantic_public off): neither name alone is ranked
        self.assertEqual([public_entry(p, s=settings(semantic_public=False)) for p in split.values()], [None, None])
        TrendSettings(w.store).update('simple', settings()['simple'], 'test', 'one entity')
        w.engine.run(NOW, ingest=False)
        rep, alias = (w.term(n)['discovery_parts_json'] for n in ('과일모찌', '과일찹쌀떡'))
        self.assertEqual((rep['simple']['mentions_7d'], rep['simple']['tier']), (3, 'RANK'))
        self.assertIsNotNone(public_entry(rep, s=settings()))
        self.assertEqual(alias['simple']['merged_into'], '과일모찌')
        self.assertIsNone(public_entry(alias, s=settings()))
        self.assertEqual((alias['semantic']['decision'], alias['semantic']['canonical_name']), ('MERGE', '과일모찌'))
        self.assertEqual(rep['semantic']['aliases'], ['과일찹쌀떡'])
        self.assertNotIn('_own', rep['semantic'])
        self.assertEqual(rep['semantic']['own']['mentions_7d'], 3)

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
