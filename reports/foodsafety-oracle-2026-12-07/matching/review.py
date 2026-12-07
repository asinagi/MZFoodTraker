"""Matching metrics with their exact definitions, and the human-review sheet of the 150 held-out products (FS-ORACLE-2).

Run from the repository root:
    python -X utf8 reports/foodsafety-oracle-2026-12-07/matching/review.py <fs-export.json>
<fs-export.json> is the read-only export of the production fs_* tables (gcp/fs16_export.py); it supplies each product's
maker, food type and raw materials, and the population of every sampling stratum (food x v1 class over the 1,637
products). Writes metrics.json, review_holdout.csv (UTF-8 with BOM, for a spreadsheet) and review_holdout.html.

Labels are one labeller's (Claude's). They are not independent ground truth: every figure here is agreement with that
labeller until the 사람 판정 column of the sheet is filled in and re-scored (--human <filled csv>).
"""
import collections
import csv
import html
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from evaluate import V1_NOUNS, V1_SUFFIX_START, V2_BRACKET_NOUNS, V2_DERIVED_TYPES, V2_EXTRA_NOUNS, normalize, v1, v2  # noqa: E402

LABEL_KO = {'S': '동일 음식(S)', 'R': '파생·응용 제품(R)', 'U': '무관(U)'}
KIND_KO = {'core': '핵심(core)', 'derived': '파생(derived)', 'other': '기타(other)'}


def wilson(k, n, z=1.96):
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def ratio(k, n):
    return round(k / n, 3) if n else None


def binary(rows, rule):
    """Positive = 'the product is the food itself' (label S); the rule predicts positive when it says core."""
    tp = sum(1 for r in rows if r[rule] == 'core' and r['label'] == 'S')
    fp = sum(1 for r in rows if r[rule] == 'core' and r['label'] != 'S')
    fn = sum(1 for r in rows if r[rule] != 'core' and r['label'] == 'S')
    tn = sum(1 for r in rows if r[rule] != 'core' and r['label'] != 'S')
    p, rc = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = round(2 * p * rc / (p + rc), 3) if p and rc else None
    linked = sum(1 for r in rows if r[rule] in ('core', 'derived'))
    return {'n': len(rows), 'TP': tp, 'FP': fp, 'FN': fn, 'TN': tn,
            'precision': p, 'precision_95ci': wilson(tp, tp + fp), 'recall': rc, 'recall_95ci': wilson(tp, tp + fn), 'F1': f1,
            'accuracy': ratio(tp + tn, len(rows)),
            'derived_precision': ratio(sum(1 for r in rows if r[rule] == 'derived' and r['label'] == 'R'),
                                       sum(1 for r in rows if r[rule] == 'derived')),
            'unrelated_linked': sum(1 for r in rows if r[rule] in ('core', 'derived') and r['label'] == 'U'),
            'link_precision': ratio(sum(1 for r in rows if r[rule] in ('core', 'derived') and r['label'] != 'U'), linked),
            'cells': {'%s/%s' % k: v for k, v in sorted(collections.Counter((r[rule], r['label']) for r in rows).items())}}


def weighted(rows, rule, population):
    """Stratified estimate over the strata the held-out sample covers: each sampled product stands for N_h / n_h products
    of its stratum (food x v1 class). Strata with no held-out product are listed, never extrapolated into."""
    n_h = collections.Counter((r['food'], r['v1']) for r in rows)
    w = {h: population[h] / n for h, n in n_h.items()}
    tp = sum(w[(r['food'], r['v1'])] for r in rows if r[rule] == 'core' and r['label'] == 'S')
    pred = sum(w[(r['food'], r['v1'])] for r in rows if r[rule] == 'core')
    pos = sum(w[(r['food'], r['v1'])] for r in rows if r['label'] == 'S')
    p, rc = (tp / pred if pred else None), (tp / pos if pos else None)
    return {'covered_strata': {'%s/%s' % h: {'population': population[h], 'sampled': n} for h, n in sorted(n_h.items())},
            'covered_products': sum(population[h] for h in n_h),
            'not_covered_strata': {'%s/%s' % h: n for h, n in sorted(population.items()) if h not in n_h and n},
            'precision': round(p, 3) if p is not None else None, 'recall': round(rc, 3) if rc is not None else None,
            'F1': round(2 * p * rc / (p + rc), 3) if p and rc else None}


def reason(name, food, food_type):
    """The rule's evidence for v2, in words (the same steps as evaluate.v2)."""
    n, a = normalize(name), normalize(food)
    i = n.find(a)
    nouns = V1_NOUNS + V2_EXTRA_NOUNS
    if i >= 0:
        suffix = n[i + len(a):]
        if suffix.startswith(V1_SUFFIX_START):
            return "검색어 '%s' 바로 뒤가 '%s'(맛·향·스타일 등 수식어) → 파생" % (food, next(s for s in V1_SUFFIX_START if suffix.startswith(s)))
        hit = [x for x in nouns if x in suffix]
        if hit:
            return "검색어 '%s' 뒤에 다른 제품 형태 '%s' → 파생" % (food, max(hit, key=len))
        if food_type in V2_DERIVED_TYPES:
            return "제품명은 '%s' 자체이나 식품유형 '%s'(향료·소스·세트 등) → 파생" % (food, food_type)
        return "제품명에 검색어 '%s'가 있고 뒤에 다른 제품 형태 없음 → 핵심" % food
    raw = ''.join(ch for ch in name.casefold() if not ch.isspace())
    if a in raw:
        if food_type in V2_DERIVED_TYPES or any(x in n for x in nouns + V2_BRACKET_NOUNS):
            return "검색어 '%s'가 괄호 안에만 있음 + 다른 제품 형태/식품유형 → 파생" % food
        return "검색어 '%s'가 괄호 안에만 있음, 다른 제품 형태 없음 → 핵심" % food
    return '제품명에 검색어 없음 → 기타'


def review_group(r):
    if r['v2'] == 'core' and r['label'] != 'S' or r['v2'] != 'core' and r['label'] == 'S' or r['label'] == 'U':
        return '오분류 의심'
    if r['v1'] != r['v2'] or '괄호' in r['reason'] or '식품유형' in r['reason']:
        return '애매'
    return '일반'


def main():
    export = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    names = {f['food_id']: f['canonical_name'] for f in export['food_entities']}
    types = {t['food_type_id']: t['type_name'] for t in export['fs_food_types']}
    products = {p['report_no']: p for p in export['fs_products']}
    population = collections.Counter()
    for link in export['fs_food_links']:
        p = products[link['report_no']]
        population[(names[link['food_id']], v1(p['product_name'], [names[link['food_id']]]))] += 1
    rows = list(csv.DictReader((HERE / 'holdout_labels.tsv').open(encoding='utf-8'), delimiter='\t'))
    for r in rows:
        p = products[r['report_no']]
        r.update(v1=v1(r['product_name'], [r['food']], r['food_type']), v2=v2(r['product_name'], [r['food']], r['food_type']),
                 maker=p.get('maker_name') or '', raw=p.get('raw_materials_text') or '', type_now=types.get(p.get('food_type_id'), ''))
        assert r['v1'] == r['rule_v1'], r
        r['reason'] = reason(r['product_name'], r['food'], r['food_type'])
        r['group'] = review_group(r)
    design = list(csv.DictReader((HERE / 'design_sample_labels.tsv').open(encoding='utf-8'), delimiter='\t'))
    for r in design:
        r.update(v1=v1(r['product_name'], [r['food']], r['food_type']), v2=v2(r['product_name'], [r['food']], r['food_type']))
    metrics = {
        'definition': {'positive': "label S (the product is the food itself or a variant of it, e.g. 찹쌀약과)",
                       'predicted_positive': "rule output 'core'",
                       'precision': 'TP/(TP+FP)', 'recall': 'TP/(TP+FN)', 'F1': '2PR/(P+R)',
                       'core_precision_0.883_to_0.955': 'held-out: v1 106/(106+11 R+3 U)=106/120=0.883; v2 106/(106+3 R+2 U)=106/111=0.955',
                       'labeller': 'one labeller (Claude), no second annotator: agreement with that labeller, not accuracy'},
        'population_by_stratum': {'%s/%s' % h: n for h, n in sorted(population.items())},
        'holdout': {rule: binary(rows, rule) for rule in ('v1', 'v2')},
        'holdout_weighted': {rule: weighted(rows, rule, population) for rule in ('v1', 'v2')},
        'holdout_by_food': {food: {rule: binary([r for r in rows if r['food'] == food], rule) for rule in ('v1', 'v2')}
                            for food in sorted({r['food'] for r in rows})},
        'design_sample_tuned_on': {rule: binary(design, rule) for rule in ('v1', 'v2')},
        'review_groups': dict(collections.Counter(r['group'] for r in rows)),
        'food_type_changed_since_labelling': sum(1 for r in rows if r['type_now'] and r['type_now'] != r['food_type']),
    }
    if len(sys.argv) > 3 and sys.argv[2] == '--human':
        human = {r['품목제조보고번호']: r['사람 판정(S/R/U)'].strip().upper() for r in csv.DictReader(open(sys.argv[3], encoding='utf-8-sig'))}
        judged = [dict(r, label=human[r['report_no']]) for r in rows if human.get(r['report_no']) in ('S', 'R', 'U')]
        metrics['human'] = {'judged': len(judged), **{rule: binary(judged, rule) for rule in ('v1', 'v2')},
                            'claude_agreement': ratio(sum(1 for r in judged if r['label'] == next(x for x in rows if x['report_no'] == r['report_no'])['label']), len(judged))}
    (HERE / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding='utf-8')

    order = {'오분류 의심': 0, '애매': 1, '일반': 2}
    rows.sort(key=lambda r: (order[r['group']], r['food'], int(r['id'])))
    cols = ['검토 구분', '표본 번호', '음식명', '제품명', '식품 유형', '제조업체', '품목제조보고번호', '원재료', '기존 매칭 결과(v1)',
            '개선된 매칭 결과(v2)', '매칭 근거', '매칭 점수', 'Claude 판정', '사람 판정(S/R/U)', '사람 메모']
    out = [[r['group'], r['id'], r['food'], r['product_name'], r['food_type'], r['maker'], r['report_no'], r['raw'], KIND_KO[r['v1']],
            KIND_KO[r['v2']], r['reason'], '해당 없음(규칙 기반, 점수 없음)', LABEL_KO[r['label']], '', ''] for r in rows]
    with (HERE / 'review_holdout.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(out)
    sections = []
    for group in order:
        part = [o for o in out if o[0] == group]
        body = ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % html.escape(str(v)) for v in o[1:]) for o in part)
        sections.append('<h2>%s (%d건)</h2><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>'
                        % (group, len(part), ''.join('<th>%s</th>' % c for c in cols[1:]), body))
    (HERE / 'review_holdout.html').write_text(
        '<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><title>식품안전나라 매칭 검토 — held-out 150</title>'
        '<style>body{font:14px/1.45 system-ui,sans-serif;margin:24px}table{border-collapse:collapse;width:100%;margin-bottom:28px}'
        'td,th{border:1px solid #ccc;padding:4px 6px;vertical-align:top}th{background:#f3f3f3;position:sticky;top:0}'
        'td:nth-child(7){max-width:360px;font-size:12px;color:#444}td:nth-child(13){min-width:90px}</style>'
        '<h1>식품안전나라 제품 ↔ 음식 매칭 검토 (held-out 150건)</h1>'
        '<p>Claude 판정은 한 명의 판정자(Claude) 결과이며 정답이 아닙니다. 사람 판정 열은 CSV(review_holdout.csv)에 입력해 주세요: '
        'S = 그 음식 자체(변형 포함), R = 그 음식의 맛·형태를 딴 다른 제품, U = 이름에 글자만 들어간 무관 제품. '
        '매칭은 규칙 기반이라 점수가 없습니다. 식품 유형은 표본 추출 당시 값입니다.</p>'
        '<p>검토 구분 — <b>오분류 의심</b>: 개선된 결과(v2)가 Claude 판정과 다름(핵심인데 S가 아님, 핵심이 아닌데 S, 또는 무관 U인데 연결됨). '
        '<b>애매</b>: 규칙 변경(v1→v2)으로 결과가 바뀌었거나, 괄호 안에만 음식명이 있거나, 식품유형으로 판정한 제품. '
        '<b>일반</b>: 그 밖의 제품(두 규칙과 Claude 판정이 같음).</p>' + ''.join(sections), encoding='utf-8')
    print(json.dumps({k: metrics[k] for k in ('holdout', 'holdout_weighted', 'review_groups', 'food_type_changed_since_labelling')},
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
