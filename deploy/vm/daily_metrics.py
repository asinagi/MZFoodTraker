"""OPS-METRICS-1: daily operating metrics of MZ_APP, read only, from the tables the runtime already writes.

Runs inside the app container (deploy/vm/metrics.sh). Every day is a Korean calendar day (Asia/Seoul). Nothing is written to
the database; NAVER answers are never stored (the schema forbids it), so NAVER appears only as request counts.

Kinds of numbers (kept apart in the output, see DEFINITIONS):
  provider_*      what the provider returned or what was sent to it (raw records, HTTP requests)
  db_*            internal rows the pipeline stored (after validation, deduplication and linking)
  derived_*       arithmetic over the two (rates, duplicates), never an estimate
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TZ = 'Asia/Seoul'

DEFINITIONS = {
    'requests': 'provider_requests: HTTP requests sent to Instagram/YouTube/NAVER (execution_calls) and to Google Trends RSS (one per rss_runs row), by status',
    'jobs': 'collection jobs finished that day by status; derived_success_rate = (SUCCEEDED+LIMITED+PARTIAL)/finished (LIMITED = stopped at the page or budget cap, data kept)',
    'raw': 'provider_returned: records the provider returned; db_accepted: records the pipeline accepted (execution_runs; RSS: rss_runs item_count/new_count)',
    'cleaning': 'ingest_runs: provider_returned -> db_staged (valid, kept) and db_rejected (failed validation); quality_results: rule outcomes per checked record',
    'dedup': 'provider_occurrences: sum of run_items.multiplicity (every appearance of an item in a run); db_new_unique_items: source_items first seen that day; derived_duplicates = occurrences - new unique',
    'candidates': 'food_candidates created that day (source, current status)',
    'reviews': 'food_events that day by subject and action (approvals, rejections, alias changes)',
    'linking': 'food_mentions created that day (an item linked to an approved food through an exact alias); aliases created that day and how many were normalized (normalized_form differs from the surface form)',
    'observations': 'metric_observations per food and source that day (count rows, sum of count values); NAVER and YouTube statistics are never stored by policy',
}


def day(col):
    return "TO_CHAR(%s AT TIME ZONE '%s', 'YYYY-MM-DD')" % (col, TZ)


QUERIES = {
    'requests': "SELECT {d} d, j.source_id src, c.status k, COUNT(*) n FROM execution_calls c JOIN execution_jobs j ON j.job_id=c.job_id "
                "GROUP BY {d}, j.source_id, c.status".format(d=day('c.started_at')),
    'rss_requests': "SELECT {d} d, 'google_trends_rss' src, CASE WHEN success=1 THEN 'SUCCEEDED' WHEN success=0 THEN 'FAILED' ELSE 'UNKNOWN' END k, "
                    "COUNT(*) n FROM rss_runs WHERE origin='live_api' GROUP BY {d}, CASE WHEN success=1 THEN 'SUCCEEDED' WHEN success=0 THEN 'FAILED' "
                    "ELSE 'UNKNOWN' END".format(d=day('started_at')),
    'jobs': "SELECT {d} d, source_id src, status k, COUNT(*) n FROM execution_jobs WHERE finished_at IS NOT NULL AND exec_mode='live' "
            "GROUP BY {d}, source_id, status".format(d=day('finished_at')),
    'raw': "SELECT {d} d, source_code src, SUM(returned_count) returned, SUM(accepted_count) accepted, COUNT(*) runs FROM execution_runs "
           "WHERE origin='live_api' GROUP BY {d}, source_code".format(d=day('observed_at')),
    'rss_raw': "SELECT {d} d, SUM(item_count) returned, SUM(new_count) new_items, SUM(NVL(food_count,0)) food, SUM(NVL(review_count,0)) review, "
               "COUNT(*) runs FROM rss_runs WHERE origin='live_api' GROUP BY {d}".format(d=day('started_at')),
    'cleaning': "SELECT {d} d, source_code src, SUM(NVL(returned_count,0)) returned, SUM(staged_items) staged, SUM(rejected_items) rejected, "
                "COUNT(*) runs FROM ingest_runs WHERE origin='live_api' GROUP BY {d}, source_code".format(d=day('observed_at')),
    'quality': "SELECT {d} d, outcome k, COUNT(*) n FROM quality_results GROUP BY {d}, outcome".format(d=day('checked_at')),
    'occurrences': "SELECT {d} d, i.source_code src, SUM(r.multiplicity) occ, COUNT(*) distinct_in_runs FROM run_items r "
                   "JOIN source_items i ON i.item_key=r.item_key WHERE r.origin='live_api' GROUP BY {d}, i.source_code".format(d=day('r.observed_at')),
    'new_items': "SELECT {d} d, source_code src, COUNT(*) n FROM source_items GROUP BY {d}, source_code".format(d=day('first_seen')),
    'candidates': "SELECT {d} d, source_code src, status k, COUNT(*) n FROM food_candidates GROUP BY {d}, source_code, status".format(d=day('created_at')),
    'reviews': "SELECT {d} d, subject_type src, action k, COUNT(*) n FROM food_events GROUP BY {d}, subject_type, action".format(d=day('occurred_at')),
    'mentions': "SELECT {d} d, source_code src, verification_status k, COUNT(*) n FROM food_mentions GROUP BY {d}, source_code, verification_status"
                .format(d=day('created_at')),
    'aliases': "SELECT {d} d, status k, COUNT(*) n, SUM(CASE WHEN normalized_form<>surface_form THEN 1 ELSE 0 END) normalized FROM food_aliases "
               "GROUP BY {d}, status".format(d=day('created_at')),
    'observations': "SELECT {d} d, f.canonical_name food, m.source_code src, COUNT(*) n, SUM(NVL(m.count_value,0)) total FROM metric_observations m "
                    "JOIN food_entities f ON f.food_id=m.food_id WHERE m.subject_kind='FOOD' AND m.origin='live_api' "
                    "GROUP BY {d}, f.canonical_name, m.source_code".format(d=day('m.observed_at')),
}


def put(days, d, *path, value):
    node = days.setdefault(d, {})
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = node.get(path[-1], 0) + (int(value) if value is not None else 0)


def collect(cur):
    days = {}
    run = lambda q: cur.rows(QUERIES[q])  # noqa: E731
    for q in ('requests', 'rss_requests'):
        for r in run(q):
            put(days, r['d'], 'provider_requests', r['src'], r['k'], value=r['n'])
    for r in run('jobs'):
        put(days, r['d'], 'jobs', r['src'], r['k'], value=r['n'])
    for r in run('raw'):
        put(days, r['d'], 'raw', r['src'], 'provider_returned', value=r['returned'])
        put(days, r['d'], 'raw', r['src'], 'db_accepted', value=r['accepted'])
        put(days, r['d'], 'raw', r['src'], 'runs', value=r['runs'])
    for r in run('rss_raw'):
        for key, col in (('provider_returned', 'returned'), ('db_new_items', 'new_items'), ('classified_food', 'food'),
                         ('classified_review', 'review'), ('runs', 'runs')):
            put(days, r['d'], 'raw', 'google_trends_rss', key, value=r[col])
    for r in run('cleaning'):
        for key, col in (('provider_returned', 'returned'), ('db_staged', 'staged'), ('db_rejected', 'rejected'), ('runs', 'runs')):
            put(days, r['d'], 'cleaning', r['src'], key, value=r[col])
    for r in run('quality'):
        put(days, r['d'], 'quality_outcomes', r['k'], value=r['n'])
    for r in run('occurrences'):
        put(days, r['d'], 'dedup', r['src'], 'provider_occurrences', value=r['occ'])
        put(days, r['d'], 'dedup', r['src'], 'distinct_per_run', value=r['distinct_in_runs'])
    for r in run('new_items'):
        put(days, r['d'], 'dedup', r['src'], 'db_new_unique_items', value=r['n'])
    for r in run('candidates'):
        put(days, r['d'], 'candidates', r['src'], r['k'], value=r['n'])
    for r in run('reviews'):
        put(days, r['d'], 'reviews', r['src'], r['k'], value=r['n'])
    for r in run('mentions'):
        put(days, r['d'], 'linking', 'food_mentions', r['src'], value=r['n'])
    for r in run('aliases'):
        put(days, r['d'], 'linking', 'aliases_created', r['k'], value=r['n'])
        put(days, r['d'], 'linking', 'aliases_normalized', value=r['normalized'])
    for r in run('observations'):
        put(days, r['d'], 'observations', r['food'], r['src'], 'rows', value=r['n'])
        put(days, r['d'], 'observations', r['food'], r['src'], 'count_total', value=r['total'])
    for d, node in days.items():  # derived numbers, arithmetic only
        for src, v in node.get('dedup', {}).items():
            occ, new = v.get('provider_occurrences', 0), v.get('db_new_unique_items', 0)
            if occ:
                v['derived_duplicates'] = max(occ - new, 0)
                v['derived_duplicate_rate'] = round(v['derived_duplicates'] / occ, 4)
        for src, statuses in node.get('jobs', {}).items():
            finished = sum(statuses.values())
            ok = sum(statuses.get(k, 0) for k in ('SUCCEEDED', 'LIMITED', 'PARTIAL'))
            if finished:
                statuses['derived_success_rate'] = round(ok / finished, 4)
    return dict(sorted(days.items()))


def snapshot(cur):
    tables = {}
    for r in cur.rows("SELECT table_name FROM user_tables WHERE table_name NOT LIKE 'BIN$%' ORDER BY table_name"):
        tables[r['table_name']] = int(cur.scalar('SELECT COUNT(*) FROM "%s"' % r['table_name']))
    segments = {}
    for r in cur.rows("""SELECT NVL(l.table_name, NVL(i.table_name, s.segment_name)) t, SUM(s.bytes) b FROM user_segments s
                         LEFT JOIN user_lobs l ON l.segment_name=s.segment_name OR l.index_name=s.segment_name
                         LEFT JOIN user_indexes i ON i.index_name=s.segment_name GROUP BY NVL(l.table_name, NVL(i.table_name, s.segment_name))"""):
        segments[r['t']] = int(r['b'])
    targets = [dict(r) for r in cur.rows("""SELECT f.canonical_name food, t.source_id source, t.status FROM tracking_targets t
                                            JOIN food_entities f ON f.food_id=t.food_id ORDER BY 1, 2""")]
    foods = [dict(r) for r in cur.rows("SELECT canonical_name, entity_kind, status FROM food_entities ORDER BY canonical_name")]
    return {'tables_rows': tables, 'rows_total': sum(tables.values()), 'segment_bytes': segments,
            'schema_bytes': sum(segments.values()), 'tracking_targets': targets, 'foods': foods}


def files_snapshot(data_dir):
    """Daily ledgers (they keep only today's count) and the last retention run, from the app volume."""
    out = {'ledgers': {}, 'retention_last': None}
    run = Path(data_dir) / 'run'
    for path in sorted(run.glob('*.json')):
        if path.name in ('production-approval.json', 'registry.json'):
            continue
        try:
            out['ledgers'][path.stem] = json.loads(path.read_text(encoding='utf-8'))
        except ValueError:
            pass
    log = Path(data_dir) / 'logs' / 'retention.jsonl'
    if log.exists():
        lines = [l for l in log.read_text(encoding='utf-8').splitlines() if l.strip()]
        if lines:
            out['retention_last'] = json.loads(lines[-1])
            out['retention_runs'] = len(lines)
    by_food = Path(data_dir) / 'foodsafety' / 'by_food'
    out['foodsafety_records'] = len(list(by_food.glob('*.json'))) if by_food.exists() else 0
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--data-dir', default='/data')
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    import os
    from food_trends.runtime_storage import select
    repo = select('oracle-production', os.environ)
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            result = {'generated_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat(), 'timezone': TZ,
                      'definitions': DEFINITIONS, 'days': collect(cur), 'db_snapshot': snapshot(cur)}
    finally:
        repo.db.close()
    result['files_snapshot'] = files_snapshot(args.data_dir)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'days': len(result['days']), 'rows_total': result['db_snapshot']['rows_total'],
                      'schema_bytes': result['db_snapshot']['schema_bytes']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
