"""FS-ORACLE-2 audits computed off the server from the read-only export of the production fs_* tables (gcp/fs16_export.py).

    python -X utf8 reports/foodsafety-oracle-2026-12-07/analysis/audit2.py <fs-export.json>

Writes analysis/scope.json (section 3: what the 1,637 products are), analysis/timeseries.json (section 6: date columns,
monthly/cumulative/maker/type/ingredient series and their limits) and analysis/ingredients.json (section 7: normalization
checks). Every figure is a count of registry rows; none is a sales volume, a launch date or an ingredient amount.
"""
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from food_trends import public_data as pd  # noqa: E402

YEAR_FROM = 2015          # yearly tables show every year; the monthly ones start here (older months are sparse)


def digits(v):
    return re.sub(r'\D', '', str(v or ''))


def ymd(v):
    s = digits(v)
    return '%s-%s-%s' % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else None


def date_profile(values):
    days = [ymd(v) for v in values]
    present = sorted(d for d in days if d)
    return {'rows': len(values), 'missing': len(values) - len(present),
            'missing_rate': round((len(values) - len(present)) / len(values), 4) if values else None,
            'oldest': present[0] if present else None, 'newest': present[-1] if present else None,
            'by_year': dict(sorted(collections.Counter(d[:4] for d in present).items())),
            'raw_formats': dict(collections.Counter(re.sub(r'\d', '9', str(v)) for v in values if v).most_common(4))}


def main():
    export = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    foods = {f['food_id']: f for f in export['food_entities']}
    sync = {s['food_id']: s for s in export['fs_food_sync']}
    products = {p['report_no']: p for p in export['fs_products']}
    types = {t['food_type_id']: t['type_name'] for t in export['fs_food_types']}
    source = collections.defaultdict(dict)
    for r in export['fs_source_rows']:
        source[r['service']][r['report_no']] = r
    links = collections.defaultdict(list)
    for link in export['fs_food_links']:
        links[link['food_id']].append(link)
    ingredients = {i['ingredient_id']: i for i in export['fs_ingredients']}
    product_ingredients = collections.defaultdict(list)
    for pi in export['fs_product_ingredients']:
        product_ingredients[pi['report_no']].append(pi)
    for rows in product_ingredients.values():
        rows.sort(key=lambda r: int(r['position']))

    # ------------------------------------------------------------ section 3: scope
    per_food = {}
    for food_id, s in sorted(sync.items(), key=lambda kv: foods[kv[0]]['canonical_name']):
        names = s['searched_names_json'] or []
        totals = s['source_totals_json'] or {}
        stored = {}
        for name in names:
            stored[name] = {svc: sum(1 for r in source[svc].values() if name in str(r['payload_json'].get('PRDLST_NM') or ''))
                            for svc in ('I1250', 'C002')}
        linked = links.get(food_id, [])
        active = [l for l in linked if l['status'] == 'ACTIVE']
        nos = {l['report_no'] for l in active}
        per_food[foods[food_id]['canonical_name']] = {
            'food_id': food_id, 'status': foods[food_id]['status'], 'searched_names': names,
            'provider_totals': totals,
            'stored_rows_containing_name': stored,
            'pages_complete': {n: all(stored[n][svc] >= int((totals.get(n) or {}).get(svc) or 0) for svc in ('I1250', 'C002'))
                               for n in names},
            'last_mode': s['last_mode'], 'last_success_at': s['last_success_at'], 'last_full_success_at': s['last_full_success_at'],
            'last_error_kind': s['last_error_kind'],
            'links': dict(collections.Counter('%s/%s' % (l['match_kind'], l['status']) for l in linked)),
            'linked_products': len(nos),
            'with_i1250_and_c002': sum(1 for n in nos if products[n]['has_i1250'] and products[n]['has_c002']),
            'with_raw_materials': sum(1 for n in nos if products[n]['raw_materials_text']),
            'with_parsed_ingredients': sum(1 for n in nos if product_ingredients.get(n)),
            'source_status': dict(collections.Counter(products[n]['source_status'] for n in nos)),
        }
    by_product = collections.defaultdict(set)
    for link in export['fs_food_links']:
        if link['status'] == 'ACTIVE':
            by_product[link['report_no']].add(foods[link['food_id']]['canonical_name'])
    shared = {no: sorted(f) for no, f in by_product.items() if len(f) > 1}
    composite_kinds = {i['ingredient_id'] for i in ingredients.values() if i['kind'] == 'COMPOSITE_LABEL'}
    order_mismatch, unclosed, no_order = [], [], 0
    for no, p in products.items():
        parsed = pd.parse_ingredients(p['raw_materials_text'], p['raw_materials_order'])
        orders = [o.strip() for o in str(p['raw_materials_order'] or '').split(',') if o.strip()]
        if not orders:
            no_order += 1
        elif len(orders) != len(parsed):
            order_mismatch.append(no)
        if (p['raw_materials_text'] or '').count('(') != (p['raw_materials_text'] or '').count(')'):
            unclosed.append(no)
    scope = {
        'as_of': export['as_of'],
        'source_scale_measured_2026_12_07': {'I1250': 1091148, 'C002': 1091032, 'note': 'provider total_count with no filter (FS-ORACLE-1 profile)'},
        'approved_foods_active': sorted(f['canonical_name'] for f in foods.values() if f['status'] == 'ACTIVE'),
        'foods_synced': len(sync),
        'per_food': per_food,
        'distinct_products': len(products),
        'distinct_linked_products': len(by_product),
        'link_rows_active': sum(1 for l in export['fs_food_links'] if l['status'] == 'ACTIVE'),
        'products_linked_to_several_foods': shared,
        'source_rows': {svc: len(rows) for svc, rows in source.items()},
        'source_row_history': dict(collections.Counter(h['service'] for h in export['fs_source_row_history'])),
        'products_with_both': sum(1 for p in products.values() if p['has_i1250'] and p['has_c002']),
        'products_i1250_only': sum(1 for p in products.values() if p['has_i1250'] and not p['has_c002']),
        'products_c002_only': sum(1 for p in products.values() if p['has_c002'] and not p['has_i1250']),
        'product_ingredient_rows': len(export['fs_product_ingredients']),
        'ingredients': len(ingredients),
        'completeness': {
            'c002_without_raw_text': sum(1 for p in products.values() if p['has_c002'] and not p['raw_materials_text']),
            'products_without_parsed_segments': sum(1 for no in products if not product_ingredients.get(no)),
            'raw_order_missing': no_order, 'raw_order_count_differs_from_segments': len(order_mismatch),
            'unbalanced_brackets': len(unclosed), 'unbalanced_examples': unclosed[:5],
            'products_with_a_composite_label_segment': sum(1 for no, rows in product_ingredients.items()
                                                           if any(r['ingredient_id'] in composite_kinds for r in rows)),
            'segments_with_bracket_detail': sum(1 for r in export['fs_product_ingredients'] if '(' in r['raw_segment']),
            'segments_per_product': {'min': min(map(len, product_ingredients.values())), 'max': max(map(len, product_ingredients.values())),
                                     'median': sorted(map(len, product_ingredients.values()))[len(product_ingredients) // 2]},
        },
        'runs': [{k: r[k] for k in ('run_id', 'run_kind', 'trigger_kind', 'started_at', 'finished_at', 'status', 'requests', 'rows_fetched',
                                    'products_new', 'products_changed', 'products_unchanged', 'error_kind')}
                 for r in sorted(export['fs_collection_runs'], key=lambda r: r['started_at'])],
    }

    # ------------------------------------------------------------ section 6: time series
    i1250, c002 = source['I1250'].values(), source['C002'].values()
    dates = {
        'I1250.PRMS_DT': date_profile([r['payload_json'].get('PRMS_DT') for r in i1250]),
        'I1250.LAST_UPDT_DTM': date_profile([r['payload_json'].get('LAST_UPDT_DTM') for r in i1250]),
        'C002.PRMS_DT': date_profile([r['payload_json'].get('PRMS_DT') for r in c002]),
        'C002.CHNG_DT': date_profile([r['payload_json'].get('CHNG_DT') for r in c002]),
        'fs_products.first_seen_at': date_profile([p['first_seen_at'] for p in products.values()]),
        'fs_products.last_seen_at': date_profile([p['last_seen_at'] for p in products.values()]),
    }
    same_prms = sum(1 for no, r in source['I1250'].items() if no in source['C002']
                    and digits(r['payload_json'].get('PRMS_DT')) == digits(source['C002'][no]['payload_json'].get('PRMS_DT')))
    last_after_report = sum(1 for p in products.values() if p['reported_on'] and p['last_updated_on'] and p['last_updated_on'] > p['reported_on'])
    keys_i1250 = collections.Counter(k for r in i1250 for k in r['payload_json'])
    keys_c002 = collections.Counter(k for r in c002 for k in r['payload_json'])
    series = {}
    for food_id in sync:
        name = foods[food_id]['canonical_name']
        core = [products[l['report_no']] for l in links.get(food_id, []) if l['status'] == 'ACTIVE' and l['match_kind'] == 'core']
        related = [products[l['report_no']] for l in links.get(food_id, []) if l['status'] == 'ACTIVE']
        months = collections.Counter(p['reported_month'] for p in core if p['reported_month'])
        cumulative, running = {}, 0
        for m in sorted(months):
            running += months[m]
            cumulative[m] = running
        first_month = {}
        for p in sorted(core, key=lambda p: p['reported_on'] or '9'):
            if p['license_no'] and p['reported_month'] and p['license_no'] not in first_month:
                first_month[p['license_no']] = p['reported_month']
        new_makers_by_year = collections.Counter(m[:4] for m in first_month.values())
        type_by_year = collections.defaultdict(collections.Counter)
        for p in core:
            if p['reported_on']:
                type_by_year[p['reported_on'][:4]][types.get(p['food_type_id'], '(없음)')] += 1
        ing_products = collections.Counter()
        ing_by_year = collections.defaultdict(collections.Counter)
        for p in core:
            seen = set()
            for r in product_ingredients.get(p['report_no'], []):
                i = ingredients[r['ingredient_id']]
                if i['kind'] != 'INGREDIENT':
                    continue
                key = i['rule_group'] or i['base_name']
                if key in seen:
                    continue
                seen.add(key)
                ing_products[key] += 1
                if p['reported_on']:
                    ing_by_year[key][p['reported_on'][:4]] += 1
        top_ing = [k for k, _ in ing_products.most_common(10)]
        maker_counts = collections.Counter(p['maker_name'] for p in core if p['maker_name'])
        years = collections.Counter(p['reported_on'][:4] for p in core if p['reported_on'])
        series[name] = {
            'core_products': len(core), 'related_products': len(related),
            'core_without_report_date': sum(1 for p in core if not p['reported_on']),
            'by_year': dict(sorted(years.items())),
            'monthly_since_%d' % YEAR_FROM: {m: n for m, n in sorted(months.items()) if m >= str(YEAR_FROM)},
            'cumulative_distinct_products_by_year_end': {y: max(v for m, v in cumulative.items() if m[:4] <= y)
                                                        for y in sorted({m[:4] for m in cumulative})},
            'makers': len(first_month), 'new_makers_by_year': dict(sorted(new_makers_by_year.items())),
            'food_types_by_year': {y: dict(c.most_common()) for y, c in sorted(type_by_year.items()) if y >= str(YEAR_FROM)},
            'products_per_ingredient_top10': {k: ing_products[k] for k in top_ing},
            'ingredient_by_report_year_top5': {k: dict(sorted(ing_by_year[k].items())) for k in top_ing[:5]},
            'top_makers': dict(maker_counts.most_common(5)),
            'production_ended': dict(collections.Counter(str(p['production_ended']) for p in core)),
        }
    legacy_vs_now = collections.Counter()
    for no, r in source.get('LEGACY', {}).items():
        old = (r['payload_json'].get('raw_materials') or '').strip()
        now = (source['C002'].get(no, {}).get('payload_json') or {}).get('RAWMTRL_NM')
        if no not in source['C002']:
            legacy_vs_now['no_c002_now'] += 1
        elif not old:
            legacy_vs_now['legacy_without_raw'] += 1
        elif pd.normalize_segment(old) == pd.normalize_segment(now):
            legacy_vs_now['same_composition'] += 1
        else:
            legacy_vs_now['composition_text_differs'] += 1
    timeseries = {
        'as_of': export['as_of'], 'date_columns': dates,
        'prms_dt_same_in_i1250_and_c002': '%d/%d' % (same_prms, len(source['C002'])),
        'last_update_after_report': '%d/%d' % (last_after_report, len(products)),
        'i1250_last_updt_equals_c002_chng_dt': '%d/%d' % (sum(
            1 for no, r in source['I1250'].items() if no in source['C002']
            and digits(r['payload_json'].get('LAST_UPDT_DTM'))[:8] == digits(source['C002'][no]['payload_json'].get('CHNG_DT'))[:8]), len(source['C002'])),
        'updated_in_a_later_year_than_reported': sum(1 for p in products.values() if p['reported_on'] and p['last_updated_on']
                                                     and p['last_updated_on'][:4] > p['reported_on'][:4]),
        'i1250_production_field': dict(collections.Counter(str(r['payload_json'].get('PRODUCTION')) for r in i1250)),
        'i1250_fields': sorted(keys_i1250), 'c002_fields': sorted(keys_c002),
        'per_food': series,
        'composition_history': {'legacy_snapshot_vs_current_c002': dict(legacy_vs_now),
                                'history_rows_by_service': scope['source_row_history']},
    }

    # ------------------------------------------------------------ section 7: ingredient normalization
    raw_kept = sum(1 for no, p in products.items() if p['has_c002']
                   and p['raw_materials_text'] == source['C002'][no]['payload_json'].get('RAWMTRL_NM'))
    segments_ok, norm_ok, class_ok, position_ok, order_ok = 0, 0, 0, 0, 0
    variants = collections.defaultdict(set)
    for no, rows in product_ingredients.items():
        parsed = pd.parse_ingredients(products[no]['raw_materials_text'], products[no]['raw_materials_order'])
        if [r['raw_segment'] for r in rows] == [p['raw_segment'] for p in parsed]:
            segments_ok += 1
        if [int(r['position']) for r in rows] == list(range(1, len(rows) + 1)):
            position_ok += 1
        if [r['order_no'] for r in rows] == [p['order_no'] for p in parsed]:
            order_ok += 1
        for r in rows:
            i = ingredients[r['ingredient_id']]
            variants[i['normalized_name']].add(r['raw_segment'])
            if pd.normalize_segment(r['raw_segment']) == i['normalized_name']:
                norm_ok += 1
    for i in ingredients.values():
        if pd.classify_ingredient(i['normalized_name']) == (i['kind'], i['rule_group']):
            class_ok += 1
    merged = {k: sorted(v) for k, v in variants.items() if len(v) > 1}
    only_whitespace = all(len({unicodedata.normalize('NFC', re.sub(r'\s+', '', s)) for s in v}) == 1 for v in merged.values())
    groups = collections.defaultdict(list)
    for i in ingredients.values():
        if i['rule_group']:
            groups[i['rule_group']].append(i['normalized_name'])
    product_counts = collections.Counter()
    for no, rows in product_ingredients.items():
        for iid in {r['ingredient_id'] for r in rows}:
            product_counts[iid] += 1
    repeated_in_one_label = sum(1 for rows in product_ingredients.values() if len({r['ingredient_id'] for r in rows}) < len(rows))
    ingredients_audit = {
        'as_of': export['as_of'],
        'raw_text_identical_to_c002': '%d/%d' % (raw_kept, sum(1 for p in products.values() if p['has_c002'])),
        'segments_identical_to_a_reparse': '%d/%d' % (segments_ok, len(product_ingredients)),
        'positions_1_to_n': '%d/%d' % (position_ok, len(product_ingredients)),
        'order_no_identical_to_a_reparse': '%d/%d' % (order_ok, len(product_ingredients)),
        'normalized_name_is_nfc_without_whitespace': '%d/%d' % (norm_ok, len(export['fs_product_ingredients'])),
        'kind_and_rule_group_recomputed_equal': '%d/%d' % (class_ok, len(ingredients)),
        'distinct': {'raw_segments_exact': len({r['raw_segment'] for r in export['fs_product_ingredients']}),
                     'normalized_names': len(ingredients),
                     'base_names': len({i['base_name'] for i in ingredients.values()}),
                     'rule_groups': len(groups),
                     'kinds': dict(collections.Counter(i['kind'] for i in ingredients.values()))},
        'normalized_names_with_several_raw_spellings': len(merged),
        'those_differ_only_in_whitespace': only_whitespace,
        'examples_whitespace_merges': dict(list(sorted(merged.items(), key=lambda kv: -len(kv[1])))[:5]),
        'rule_groups_with_several_names_top': {g: sorted(n)[:8] for g, n in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:12]},
        'composite_labels': sorted(i['normalized_name'] for i in ingredients.values() if i['kind'] == 'COMPOSITE_LABEL'),
        'water': sorted(i['normalized_name'] for i in ingredients.values() if i['kind'] == 'WATER'),
        'additive_examples': sorted(i['normalized_name'] for i in ingredients.values() if i['kind'] == 'ADDITIVE')[:15],
        'products_with_one_ingredient_twice_on_the_label': repeated_in_one_label,
        'top_ingredients_by_products': {ingredients[i]['normalized_name']: n for i, n in product_counts.most_common(15)},
        'rule_version': sorted({i['rule_version'] for i in ingredients.values()}),
    }
    for name, data in (('scope', scope), ('timeseries', timeseries), ('ingredients', ingredients_audit)):
        (HERE / ('%s.json' % name)).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('written', [str(HERE / ('%s.json' % n)) for n in ('scope', 'timeseries', 'ingredients')])


if __name__ == '__main__':
    main()
