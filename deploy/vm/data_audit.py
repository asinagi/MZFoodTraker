"""FINAL-AUDIT-1: read-only audit of collection, cleaning, normalization, linking and discovery in MZ_APP (one JSON out).

For the final report (reports/final-audit-2026-12-03). Runs where daily_metrics.py runs (inside the app image, with the
production environment), or against any MZ_APP copy:

    python -B deploy/vm/data_audit.py --output data_audit.json [--data-dir /data] [--retention-log /data/.../retention.jsonl]

Everything runs in one SET TRANSACTION READ ONLY transaction, SELECT only; nothing is written to the database.
What is NOT output: provider text written by third parties (Instagram captions, YouTube titles/channels/descriptions, RSS
news snippets) and any credential. Payloads are described by their field names and value types only. Output text is limited
to codes, counts, timestamps, public Google Trends keywords, approved food names/aliases and discovery candidates (hashtags).
Numbers are cumulative over what the database still holds (expired rows are counted where they are kept as EXPIRED);
nothing is estimated or reconstructed.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = 12

QUERIES = {
    # 1. collection and staging
    'ingest_runs': "SELECT source_code, origin, coverage, COUNT(*) runs, SUM(NVL(returned_count,0)) returned, SUM(NVL(accepted_count,0)) accepted, "
                   "SUM(staged_items) staged, SUM(rejected_items) rejected, MIN(observed_at) first_at, MAX(observed_at) last_at "
                   "FROM ingest_runs GROUP BY source_code, origin, coverage ORDER BY source_code, origin, coverage",
    'execution_runs': "SELECT source_code, origin, execution_status, COUNT(*) runs, SUM(NVL(returned_count,0)) returned, SUM(NVL(accepted_count,0)) accepted, "
                      "MIN(observed_at) first_at, MAX(observed_at) last_at FROM execution_runs GROUP BY source_code, origin, execution_status ORDER BY 1, 2, 3",
    'execution_calls': "SELECT j.source_id, c.status, c.http_status, COUNT(*) calls, SUM(NVL(c.returned_count,0)) returned FROM execution_calls c "
                       "JOIN execution_jobs j ON j.job_id = c.job_id GROUP BY j.source_id, c.status, c.http_status ORDER BY 1, 2, 3",
    'rss_runs': "SELECT origin, success, COUNT(*) runs, SUM(NVL(item_count,0)) items, SUM(NVL(new_count,0)) new_items, SUM(NVL(food_count,0)) food, "
                "SUM(NVL(review_count,0)) review, SUM(NVL(new_food_count,0)) new_food, MIN(started_at) first_at, MAX(started_at) last_at "
                "FROM rss_runs GROUP BY origin, success ORDER BY 1, 2",
    'run_items': "SELECT i.source_code, r.origin, r.quality_status, COUNT(*) appearances, SUM(r.multiplicity) occurrences, COUNT(DISTINCT r.item_key) distinct_items "
                 "FROM run_items r JOIN source_items i ON i.item_key = r.item_key GROUP BY i.source_code, r.origin, r.quality_status ORDER BY 1, 2, 3",
    'source_items': "SELECT source_code, first_origin, availability, key_kind, COUNT(*) items, MIN(first_seen) first_seen, MAX(last_seen) last_seen "
                    "FROM source_items GROUP BY source_code, first_origin, availability, key_kind ORDER BY 1, 2, 3, 4",
    'item_snapshots': "SELECT i.source_code, COUNT(*) snapshots, SUM(CASE WHEN s.purged_at IS NOT NULL THEN 1 ELSE 0 END) purged "
                      "FROM item_snapshots s JOIN source_items i ON i.item_key = s.item_key GROUP BY i.source_code ORDER BY 1",
    'source_contents': "SELECT source_code, origin, COUNT(*) contents, SUM(CASE WHEN field_purged_at IS NOT NULL THEN 1 ELSE 0 END) fields_purged, "
                       "MIN(captured_at) first_at, MAX(refreshed_at) last_refresh FROM source_contents GROUP BY source_code, origin ORDER BY 1, 2",
    # 2. validation rules
    'quality': "SELECT rule_code, rule_version, severity, outcome, COUNT(*) n FROM quality_results GROUP BY rule_code, rule_version, severity, outcome ORDER BY 1, 2, 3, 4",
    'quality_by_source': "SELECT r.source_code, q.outcome, COUNT(*) n FROM quality_results q JOIN ingest_runs r ON r.ingest_run_id = q.ingest_run_id "
                         "GROUP BY r.source_code, q.outcome ORDER BY 1, 2",
    # 3. RSS classification (non-food removal)
    'rss_classes': "SELECT classification, entity_type, classifier_version, COUNT(*) n FROM rss_classifications GROUP BY classification, entity_type, classifier_version ORDER BY 1, 2, 3",
    'rss_history': "SELECT COUNT(*) n, COUNT(DISTINCT item_key) items FROM rss_classification_history",
    'rss_observations': "SELECT COUNT(*) n, COUNT(DISTINCT item_key) items, COUNT(DISTINCT run_id) runs, MIN(observed_at) first_at, MAX(observed_at) last_at FROM rss_observations",
    # 4. search evidence and confirmed links
    'query_matches': "SELECT verification_status, origin, status, COUNT(*) n, COUNT(DISTINCT item_key) items FROM item_query_matches GROUP BY verification_status, origin, status ORDER BY 1, 2, 3",
    'mentions': "SELECT m.source_code, m.verification_status, m.field_code, m.status, m.resolution_version, COUNT(*) n, COUNT(DISTINCT m.item_key) items "
                "FROM food_mentions m GROUP BY m.source_code, m.verification_status, m.field_code, m.status, m.resolution_version ORDER BY 1, 2, 3, 4",
    'mentions_by_food': "SELECT f.canonical_name food, m.source_code, m.status, COUNT(*) n, COUNT(DISTINCT m.item_key) items FROM food_mentions m "
                        "JOIN food_entities f ON f.food_id = m.food_id GROUP BY f.canonical_name, m.source_code, m.status ORDER BY 1, 2, 3",
    'mentions_by_alias': "SELECT f.canonical_name food, a.surface_form alias, a.normalized_form normalized, COUNT(*) n FROM food_mentions m "
                         "JOIN food_aliases a ON a.alias_id = m.alias_id JOIN food_entities f ON f.food_id = m.food_id "
                         "GROUP BY f.canonical_name, a.surface_form, a.normalized_form ORDER BY 1, 2",
    # 5. food registry
    'foods': "SELECT food_id, canonical_name, entity_kind, status, revision, default_scope, merged_into, created_at FROM food_entities ORDER BY created_at",
    'aliases': "SELECT f.canonical_name food, a.surface_form, a.normalized_form, a.scope, a.normalization_version, a.status, a.created_at "
               "FROM food_aliases a JOIN food_entities f ON f.food_id = a.food_id ORDER BY f.canonical_name, a.created_at",
    'relations': "SELECT relation_type, status, COUNT(*) n FROM food_relations GROUP BY relation_type, status",
    # 6. discovery and review
    'candidates': "SELECT source_code, origin, proposed_kind, status, resolution_method, COUNT(*) n FROM food_candidates "
                  "GROUP BY source_code, origin, proposed_kind, status, resolution_method ORDER BY 1, 2, 3, 4",
    'candidate_examples': "SELECT source_code, surface_form, normalized_form, proposed_kind, status, resolution_method, created_at FROM food_candidates "
                          "ORDER BY created_at DESC FETCH FIRST 60 ROWS ONLY",
    'events': "SELECT subject_type, action, COUNT(*) n, MIN(occurred_at) first_at, MAX(occurred_at) last_at FROM food_events GROUP BY subject_type, action ORDER BY 1, 2",
    'change_effects': "SELECT change_kind, COUNT(*) n, SUM(invalidated_mentions) invalidated, SUM(created_mentions) created, SUM(not_reprocessable_items) not_reprocessable "
                      "FROM entity_change_effects GROUP BY change_kind ORDER BY 1",
    # 7. tracking and time series
    'targets': "SELECT f.canonical_name food, t.source_id, t.status, t.registration_method, t.interval_seconds, t.created_at, t.last_success_at, t.next_due_at "
               "FROM tracking_targets t JOIN food_entities f ON f.food_id = t.food_id ORDER BY f.canonical_name, t.source_id",
    'tracking_events': "SELECT action, COUNT(*) n, MIN(occurred_at) first_at, MAX(occurred_at) last_at FROM tracking_events GROUP BY action ORDER BY 1",
    'observations': "SELECT source_code, metric_code, unit, subject_kind, value_state, coverage, status, COUNT(*) n, SUM(NVL(count_value,0)) total, "
                    "MIN(period_start) first_period, MAX(period_end) last_period FROM metric_observations "
                    "GROUP BY source_code, metric_code, unit, subject_kind, value_state, coverage, status ORDER BY 1, 2, 4, 5, 6, 7",
    'observations_by_food': "SELECT f.canonical_name food, m.source_code, COUNT(*) n, SUM(NVL(m.count_value,0)) total, MIN(m.period_start) first_period, "
                            "MAX(m.period_end) last_period FROM metric_observations m JOIN food_entities f ON f.food_id = m.food_id "
                            "WHERE m.subject_kind = 'FOOD' GROUP BY f.canonical_name, m.source_code ORDER BY 1, 2",
    # 8. legacy migration (SQLite -> Oracle, 2026-11-07)
    'migration': "SELECT table_name, status, SUM(loaded_rows) loaded, SUM(excluded_rows) excluded, SUM(rejected_rows) rejected FROM migration_batches "
                 "GROUP BY table_name, status ORDER BY 1",
    # 9. referential structure for the ERD
    'foreign_keys': "SELECT c.table_name child, cc.column_name child_column, p.table_name parent FROM user_constraints c "
                    "JOIN user_cons_columns cc ON cc.constraint_name = c.constraint_name JOIN user_constraints p ON p.constraint_name = c.r_constraint_name "
                    "WHERE c.constraint_type = 'R' ORDER BY 1, 2",
    'tables': "SELECT table_name FROM user_tables WHERE table_name NOT LIKE 'BIN$%' ORDER BY table_name",
}

# public Google Trends keywords per classification (newest first); provider snippets are not selected, person names are left out
RSS_EXAMPLES = ("SELECT classification, normalized_name, entity_type, rule_score, classified_at FROM ("
                "SELECT c.*, ROW_NUMBER() OVER (PARTITION BY classification ORDER BY classified_at DESC) rn FROM rss_classifications c "
                "WHERE NVL(entity_type, 'UNKNOWN') <> 'PERSON') "
                "WHERE rn <= %d ORDER BY classification, classified_at DESC" % EXAMPLES)
RSS_REASONS = "SELECT classification, reasons_json FROM rss_classifications"
CONTENT_SAMPLE = ("SELECT source_code, content_json FROM (SELECT s.*, ROW_NUMBER() OVER (PARTITION BY source_code ORDER BY captured_at DESC) rn "
                  "FROM source_contents s) WHERE rn <= 3")
FIELD_STATES = ("SELECT i.source_code, s.field_states_json FROM (SELECT x.*, ROW_NUMBER() OVER (PARTITION BY x.item_key ORDER BY x.captured_at DESC) rn "
                "FROM item_snapshots x) s JOIN source_items i ON i.item_key = s.item_key WHERE s.rn = 1")
QUALITY_DETAIL_KEYS = ("SELECT rule_code, outcome, details_json FROM (SELECT q.*, ROW_NUMBER() OVER (PARTITION BY rule_code, outcome ORDER BY checked_at DESC) rn "
                       "FROM quality_results q) WHERE rn <= 3")


def shape(value, depth=0):
    """Field names and value types only (no values): {'caption': 'str', 'like_count': 'int|null', ...}."""
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in sorted(value.items())} if depth < 3 else 'object'
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value and depth < 3 else 'list'
    return {bool: 'bool', int: 'int', float: 'float', str: 'str', type(None): 'null'}.get(type(value), type(value).__name__)


def merge(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: merge(a.get(k), b.get(k)) if k in a and k in b else a.get(k, b.get(k)) for k in sorted(set(a) | set(b))}
    if a == b or b is None:
        return a
    if a is None:
        return b
    if isinstance(a, str) and isinstance(b, str):
        return '|'.join(sorted(set(a.split('|')) | set(b.split('|'))))
    return a


def parse(v):
    """A JSON column as Python: the driver may hand back a LOB, a string, or an already parsed value."""
    v = v.read() if hasattr(v, 'read') else v
    return v if isinstance(v, (dict, list)) or v is None else json.loads(v)


def rows(cur, sql):
    return [{k.lower(): (str(v) if isinstance(v, datetime) else v) for k, v in dict(r).items()} for r in cur.rows(sql)]


def collect(cur):
    out, errors = {}, {}
    for name, sql in QUERIES.items():
        try:
            out[name] = rows(cur, sql)
        except Exception as e:  # a table missing on an older schema is reported, not fatal
            errors[name] = str(e).splitlines()[0][:200]
    try:
        out['rss_examples'] = rows(cur, RSS_EXAMPLES)
    except Exception as e:
        errors['rss_examples'] = str(e).splitlines()[0][:200]
    try:  # reason codes per class (codes only)
        counts = {}
        for r in cur.rows(RSS_REASONS):
            try:
                reasons = parse(r['reasons_json']) or []
            except ValueError:
                reasons = []
            for code in (reasons if isinstance(reasons, list) else list(reasons)):
                code = code if isinstance(code, str) else json.dumps(code, ensure_ascii=False)[:80]
                key = '%s|%s' % (r['classification'], code[:80])
                counts[key] = counts.get(key, 0) + 1
        out['rss_reason_codes'] = [{'classification': k.split('|', 1)[0], 'reason': k.split('|', 1)[1], 'n': v}
                                   for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:60]]
    except Exception as e:
        errors['rss_reason_codes'] = str(e).splitlines()[0][:200]
    for name, sql, column in (('payload_fields', CONTENT_SAMPLE, 'content_json'), ('field_states', FIELD_STATES, 'field_states_json'),
                              ('quality_detail_fields', QUALITY_DETAIL_KEYS, 'details_json')):
        try:
            shapes = {}
            for r in cur.rows(sql):
                key = r.get('rule_code') and '%s/%s' % (r['rule_code'], r['outcome']) or r['source_code']
                try:
                    parsed = parse(r[column])
                except ValueError:
                    parsed = 'unparsable'
                if name == 'field_states' and isinstance(parsed, dict):  # states are codes, kept: {'caption': 'PRESENT', ...}
                    seen = shapes.setdefault(key, {})
                    for field, state in parsed.items():
                        tag = state if isinstance(state, str) else json.dumps(state, sort_keys=True)[:40]
                        seen.setdefault(field, {})
                        seen[field][tag] = seen[field].get(tag, 0) + 1
                else:
                    shapes[key] = merge(shapes.get(key), shape(parsed))
            out[name] = shapes
        except Exception as e:
            errors[name] = str(e).splitlines()[0][:200]
    out['errors'] = errors
    return out


def retention(path):
    p = Path(path) if path else None
    if not p or not p.exists():
        return {'available': False}
    runs, totals, first, last = 0, {}, None, None
    for line in p.read_text(encoding='utf-8').splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        runs += 1
        first, last = first or r.get('at'), r.get('at')
        for section in ('staging', 'links', 'execution'):
            for k, v in (r.get(section) or {}).items():
                if isinstance(v, int):
                    totals['%s.%s' % (section, k)] = totals.get('%s.%s' % (section, k), 0) + v
        totals['entity_changes_reprocessed'] = totals.get('entity_changes_reprocessed', 0) + int(r.get('entity_changes_reprocessed') or 0)
    return {'available': True, 'runs': runs, 'first': first, 'last': last, 'totals': totals}


def files(data_dir):
    by_food = Path(data_dir) / 'foodsafety' / 'by_food'
    out = {'foodsafety_records': [], 'available': by_food.exists()}
    for f in sorted(by_food.glob('*.json')) if by_food.exists() else []:
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            out['foodsafety_records'].append({'file': f.name, 'unreadable': True})
            continue
        c = d.get('counts') or {}
        out['foodsafety_records'].append({'food_id': f.stem, 'fetched_at': d.get('fetched_at'), 'searched_names': d.get('searched_names'),
                                          'counts': c, 'first_permitted_on': d.get('first_permitted_on'), 'latest_permitted_on': d.get('latest_permitted_on'),
                                          'fields': sorted(d)})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--data-dir', default='/data')
    parser.add_argument('--retention-log', default=os.environ.get('MZ_RETENTION_LOG'))
    parser.add_argument('--env-file', help='KEY=VALUE file for the connection (default: the process environment)')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from food_trends.runtime_storage import select
    env = dict(os.environ)
    if args.env_file:
        sys.path.insert(0, str(ROOT / 'scripts' / 'ops'))
        from integrity_snapshot import load_env
        env = load_env(args.env_file)
    repo = select('oracle-production', env)
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            schema = cur.rows("SELECT SYS_CONTEXT('USERENV','CURRENT_SCHEMA') s, TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') t FROM dual")[0]
            result = {'generated_at': schema['t'], 'schema': schema['s'], 'read_only': True, 'database': collect(cur)}
    finally:
        repo.db.close()
    result['retention_log'] = retention(args.retention_log)
    result['files'] = files(args.data_dir)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'schema': result['schema'], 'generated_at': result['generated_at'], 'sections': len(result['database']) - 1,
                      'errors': result['database']['errors']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
