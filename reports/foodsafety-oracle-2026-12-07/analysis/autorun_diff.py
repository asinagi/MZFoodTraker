"""What the automatic run of the new KST day changed in Oracle, from two read-only exports of the fs_* tables (FS-ORACLE-2 §2).

    python -X utf8 reports/foodsafety-oracle-2026-12-07/analysis/autorun_diff.py <before.json> <after.json>

Counts rows, not the run's own report: new / changed / unchanged source rows by service, rows moved to the history table,
new products and links, links whose kind or status changed, ingredient labels, and every collection run after the first
export with its trigger, status, requests and per-food details. Prints JSON.
"""
import collections
import json
import sys
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def keyed(rows, *cols):
    if len(cols) == 1:
        return {r[cols[0]]: r for r in rows}
    return {tuple(r[c] for c in cols): r for r in rows}


def main():
    before, after = load(sys.argv[1]), load(sys.argv[2])
    src_b, src_a = keyed(before['fs_source_rows'], 'service', 'report_no'), keyed(after['fs_source_rows'], 'service', 'report_no')
    source = collections.defaultdict(collections.Counter)
    for k, r in src_a.items():
        old = src_b.get(k)
        state = 'new' if old is None else 'changed' if old['payload_hash'] != r['payload_hash'] else \
            'seen_again' if old['last_seen_at'] != r['last_seen_at'] else 'untouched'
        source[k[0]][state] += 1
    gone = [k for k in src_b if k not in src_a]
    links_b, links_a = keyed(before['fs_food_links'], 'food_id', 'report_no'), keyed(after['fs_food_links'], 'food_id', 'report_no')
    names = {f['food_id']: f['canonical_name'] for f in after['food_entities']}
    link_changes = collections.Counter()
    for k, r in links_a.items():
        old = links_b.get(k)
        if old is None:
            link_changes['%s new %s' % (names.get(k[0], k[0]), r['match_kind'])] += 1
        elif (old['match_kind'], old['status']) != (r['match_kind'], r['status']):
            link_changes['%s %s/%s -> %s/%s' % (names.get(k[0], k[0]), old['match_kind'], old['status'], r['match_kind'], r['status'])] += 1
    ing_b, ing_a = keyed(before['fs_ingredients'], 'ingredient_id'), keyed(after['fs_ingredients'], 'ingredient_id')
    sync_b, sync_a = keyed(before['fs_food_sync'], 'food_id'), keyed(after['fs_food_sync'], 'food_id')
    first_runs = {r['run_id'] for r in before['fs_collection_runs']}
    runs = [{k: r[k] for k in ('run_id', 'run_kind', 'trigger_kind', 'started_at', 'finished_at', 'status', 'requests', 'rows_fetched',
                               'products_new', 'products_changed', 'products_unchanged', 'error_kind', 'details_json')}
            for r in sorted(after['fs_collection_runs'], key=lambda r: r['started_at']) if r['run_id'] not in first_runs]
    out = {
        'before_as_of': before['as_of'], 'after_as_of': after['as_of'],
        'row_counts': {t: [len(before.get(t, [])), len(after.get(t, []))] for t in after if isinstance(after[t], list)},
        'source_rows_by_service': {s: dict(c) for s, c in sorted(source.items())},
        'source_rows_gone': len(gone),
        'history_rows_added': len(after['fs_source_row_history']) - len(before['fs_source_row_history']),
        'products_new': sorted(set(keyed(after['fs_products'], 'report_no')) - set(keyed(before['fs_products'], 'report_no'))),
        'products_changed': sum(1 for k, p in keyed(after['fs_products'], 'report_no').items()
                                if k in keyed(before['fs_products'], 'report_no') and keyed(before['fs_products'], 'report_no')[k]['content_hash'] != p['content_hash']),
        'link_changes': dict(link_changes),
        'ingredients_new': len(set(ing_a) - set(ing_b)),
        'ingredient_labels_changed': [{'name': r['normalized_name'], 'from': [ing_b[k]['kind'], ing_b[k]['rule_group']], 'to': [r['kind'], r['rule_group']]}
                                      for k, r in ing_a.items() if k in ing_b and (ing_b[k]['kind'], ing_b[k]['rule_group']) != (r['kind'], r['rule_group'])],
        'ingredient_rule_versions': dict(collections.Counter(r['rule_version'] for r in ing_a.values())),
        'food_sync': {names.get(k, k): {'searched_names': r['searched_names_json'], 'last_mode': [sync_b.get(k, {}).get('last_mode'), r['last_mode']],
                                        'last_success_at': [sync_b.get(k, {}).get('last_success_at'), r['last_success_at']],
                                        'last_full_success_at': [sync_b.get(k, {}).get('last_full_success_at'), r['last_full_success_at']],
                                        'last_error_kind': r['last_error_kind'], 'source_totals': r['source_totals_json'],
                                        'record_computed_at': [sync_b.get(k, {}).get('record_computed_at'), r['record_computed_at']],
                                        'record_market_equal': (sync_b.get(k, {}).get('record_json') or {}).get('market') == (r['record_json'] or {}).get('market'),
                                        'record_counts': [(sync_b.get(k, {}).get('record_json') or {}).get('counts'), (r['record_json'] or {}).get('counts')]}
                      for k, r in sorted(sync_a.items())},
        'runs_after_first_export': runs,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
