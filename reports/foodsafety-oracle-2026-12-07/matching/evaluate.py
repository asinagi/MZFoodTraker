"""Precision of the food ↔ product matcher on the two hand-labelled samples (FS-ORACLE-1).

Run from the repository root:  python -X utf8 reports/foodsafety-oracle-2026-12-07/matching/evaluate.py
Labels: S = the food itself or a variant of it, R = a different product of that food's flavour/style or made from it
(derived), U = unrelated (the name only contains the letters). One labeller (Claude), no second annotator.
Samples (disjoint): design 237 = random.Random(20261207) stratified by food and v1 class over the 1,637 products of the
five approved foods; held-out 150 = random.Random(424242) with 약과 core 40 + derived 30, 탕후루/버터떡 core 30, 피자설기 core 20
(두쫀쿠's 42 products were all in the design sample). v2 was designed on the design sample only; the held-out sample is
the estimate. Both rules are frozen copies here; the last line checks that foodsafety.match_kind is v2.
"""
import collections
import csv
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from food_trends import foodsafety as fs  # noqa: E402

V1_SUFFIX_START = ('맛', '향', '스타일', '만들기', '만드는', '풍')
V1_NOUNS = ('케익', '케이크', '도넛', '도너츠', '스프레드', '잼', '키트', '마시멜로', '찰떡', '떡', '라떼', '음료', '아이스크림', '빙수', '소스',
            '시럽', '파우더', '크림', '쿠키', '빵', '바', '초콜릿', '젤리', '캔디', '타르트', '마카롱', '머핀', '와플', '푸딩', '우유')
V2_EXTRA_NOUNS = ('파운드', '휘낭시에', '피낭시에', '분말', '믹스', '시즈닝', '베이스')
V2_DERIVED_TYPES = frozenset({'향료', '향료제제', '천연향료', '합성향료', '혼합제제', '간편조리세트', '리큐르', '복합조미식품', '소스'})
V2_BRACKET_NOUNS = ('세트', '생지')


def normalize(text):
    text = unicodedata.normalize('NFC', str(text or '')).casefold()
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', '', text)
    return re.sub(r'[\s_\-·.,]+', '', text)


def v1(name, aliases, food_type=None):
    n = normalize(name)
    found = False
    for alias in sorted({normalize(a) for a in aliases if normalize(a)}, key=len, reverse=True):
        i = n.find(alias)
        if i < 0:
            continue
        found = True
        suffix = n[i + len(alias):]
        if suffix.startswith(V1_SUFFIX_START) or any(x in suffix for x in V1_NOUNS):
            continue
        return 'core'
    return 'derived' if found else 'other'


def v2(name, aliases, food_type=None):
    n = normalize(name)
    norm = sorted({normalize(a) for a in aliases if normalize(a)}, key=len, reverse=True)
    nouns = V1_NOUNS + V2_EXTRA_NOUNS
    found = False
    for alias in norm:
        i = n.find(alias)
        if i < 0:
            continue
        found = True
        suffix = n[i + len(alias):]
        if suffix.startswith(V1_SUFFIX_START) or any(x in suffix for x in nouns):
            continue
        return 'derived' if food_type in V2_DERIVED_TYPES else 'core'
    if found:
        return 'derived'
    raw = re.sub(r'[\s_\-·.,]+', '', unicodedata.normalize('NFC', str(name or '')).casefold())
    if any(a in raw for a in norm):
        return 'derived' if food_type in V2_DERIVED_TYPES or any(x in n for x in nouns + V2_BRACKET_NOUNS) else 'core'
    return 'other'


def score(rows, rule):
    cells = collections.Counter((rule(r['product_name'], [r['food']], r['food_type']), r['label']) for r in rows)
    core = sum(v for (k, _), v in cells.items() if k == 'core')
    derived = sum(v for (k, _), v in cells.items() if k == 'derived')
    same = sum(1 for r in rows if r['label'] == 'S')
    return {'n': len(rows), 'cells': {'%s/%s' % k: v for k, v in sorted(cells.items())},
            'core_precision': round(cells[('core', 'S')] / core, 3) if core else None,
            'derived_precision': round(cells[('derived', 'R')] / derived, 3) if derived else None,
            'S_as_core': '%d/%d' % (cells[('core', 'S')], same),
            'unrelated_linked': sum(v for (k, label), v in cells.items() if label == 'U' and k != 'other')}


if __name__ == '__main__':
    samples = {name: list(csv.DictReader((HERE / name).open(encoding='utf-8'), delimiter='\t'))
               for name in ('design_sample_labels.tsv', 'holdout_labels.tsv')}
    for name, rows in samples.items():
        assert all(v1(r['product_name'], [r['food']]) == r['rule_v1'] for r in rows), 'frozen v1 differs from the labelled rule_v1'
        for rule in (v1, v2):
            print(name, rule.__name__, score(rows, rule))
    every = [r for rows in samples.values() for r in rows]
    same = sum(fs.match_kind(r['product_name'], [r['food']], r['food_type']) == v2(r['product_name'], [r['food']], r['food_type']) for r in every)
    print('foodsafety.match_kind equals frozen v2 on %d/%d labelled products' % (same, len(every)))
