"""Public food lexicon loader (request §8): file data only, categories kept apart, additive and idempotent, and an auxiliary
signal in the rule judge (a brand match never rejects; absence never removes; an everyday dish is not new)."""
import tempfile
import unittest
import zipfile
from pathlib import Path

from trend_support import NOW, World

FOOD_CSV = ('식품코드,식품명,식품대분류명,대표식품명,식품중분류명,식품소분류명,업체명\n'
            'D1,피자_리치킨 BBQ 피자 (M),빵 및 과자류,피자,해당없음,해당없음,뽕뜨락피자\n'
            'D2,소금빵,빵 및 과자류,소금빵,해당없음,해당없음,해당없음\n'
            'D3,요거트아이스크림_요아정 시그니처,유제품류 및 빙과류,요거트아이스크림,해당없음,해당없음,요아정\n')
RAW_CSV = ('식품코드,식품명,식품대분류명,대표식품명,식품중분류명,식품소분류명\n'
           'R1,넙치(광어)_육_생것,어패류,넙치,해당없음,해당없음\n'
           'R2,방어_육_생것,어패류,방어,해당없음,해당없음\n')
KF_CSV = '구분,음식명,영문,음식설명\n떡,약과,Yakgwa,설명\n'


def xlsx(path, rows):
    shared = sorted({c for r in rows for c in r})
    idx = {v: i for i, v in enumerate(shared)}
    sst = ''.join('<si><t>%s</t></si>' % v for v in shared)
    body = ''.join('<row r="%d">%s</row>' % (n + 1, ''.join('<c r="%s%d" t="s"><v>%d</v></c>' % (chr(65 + i), n + 1, idx[v])
                                                         for i, v in enumerate(r))) for n, r in enumerate(rows))
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/sharedStrings.xml', '<sst xmlns="%s">%s</sst>' % (ns, sst))
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (ns, body))


class Loader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / 'food_std_15100070.csv').write_text(FOOD_CSV, encoding='utf-8-sig')
        (d / 'raw_rda_15100065.csv').write_text(RAW_CSV, encoding='utf-8-sig')
        (d / 'kf_food_en_15044203.csv').write_text(KF_CSV, encoding='cp949')
        xlsx(d / 'hansik800_15129784.xlsx', [['1', '2', '3', '4'], ['요리번호', '800선 카테고리', '요리명', '라틴어 발음'],
                                             ['1', '구이', '도루묵구이', 'Dorumukgui']])
        self.dir = d

    def test_categories_are_kept_apart(self):
        from food_trends.lexicon_loader import collect
        entries, files = collect(self.dir)
        self.assertEqual(len(files), 4)
        got = {(r['normalized_form'], r['category']) for r in entries}
        for expected in (('피자', 'GENERAL_FOOD'), ('리치킨bbq피자', 'BRAND_PRODUCT'), ('뽕뜨락피자', 'BRAND'), ('빵및과자류', 'FOOD_TYPE'),
                         ('넙치', 'INGREDIENT'), ('광어', 'ALIAS_INGREDIENT'), ('방어', 'INGREDIENT'), ('약과', 'GENERAL_FOOD'),
                         ('도루묵구이', 'GENERAL_FOOD'), ('dorumukgui', 'ALIAS_FOOD'), ('요아정', 'BRAND')):
            self.assertIn(expected, got)
        self.assertFalse(any('(' in r['surface_form'] for r in entries))

    def test_writes_are_additive_and_idempotent(self):
        from food_trends.lexicon_loader import collect, write
        w = World()
        self.addCleanup(w.close)
        entries, _ = collect(self.dir)
        first = write(w.store, entries, NOW)
        self.assertEqual((first['inserted'], first['present']), (len(entries), 0))
        self.assertEqual(write(w.store, entries, NOW)['inserted'], 0)

    def test_the_judge_uses_it_as_an_auxiliary_signal(self):
        from food_trends import food_judge
        lexicon = {'크랜베리': 'INGREDIENT', '요아정': 'BRAND', '빵및과자류': 'FOOD_TYPE', '소금빵': 'GENERAL_FOOD'}
        base = {'docs': 1, 'clusters': 1, 'sources': ['press_thinkfood'], 'contexts': {}}
        fish = food_judge.judge(dict(base, normalized='크랜베리', surface='크랜베리'), {}, (), lexicon)
        self.assertEqual(fish['term_class'], 'INGREDIENT')
        brand = food_judge.judge(dict(base, normalized='요아정', surface='요아정'), {}, (), lexicon)
        self.assertEqual(brand['term_class'], 'UNCERTAIN')                  # never rejected as a brand; the LLM decides
        self.assertTrue(any('업체·브랜드명' in r for r in brand['reasons']))
        kind = food_judge.judge(dict(base, normalized='빵및과자류', surface='빵 및 과자류'), {}, (), lexicon)
        self.assertTrue(kind['generic'])                                     # a category word is not a dish
        unknown = food_judge.judge(dict(base, normalized='버터떡', surface='버터떡'), {}, (), lexicon)
        self.assertEqual(unknown['term_class'], 'FOOD')                     # absence removes nothing


if __name__ == '__main__':
    unittest.main()
