"""Read-only memory profile of the trend worker's large reads (2026-12-09, follow-up item 7: why the worker peaked near 900 MiB).

Runs in a one-off app container like candidate_status_prod.py (approval file, ONE `SET TRANSACTION READ ONLY` transaction,
SELECT only). Nothing is written, nothing is sent anywhere and no LLM is called. The output holds counts and sizes only,
no names, so it may be summarised in git.

It repeats, in this process, the reads of the worker's cycles and measures the process memory (VmRSS, VmHWM) after each:
  1. the term walk of DiscoveryEngine.run (every 30 minutes) a batch at a time, as the worker does since 2026-12-09
     (TrendStore.term_batches; a local copy of it when the deployed code predates it);
  2. DiscoveryEngine.aggregate: 31 days of ACTIVE tr_evidence with context_json, folded per term;
  3. trend_scoring.term_rows (every 6 hours) as deployed;
  4. the old full read, SELECT * FROM tr_terms held at once (what the worker held before 2026-12-09), and how many candidate
     rows term_row_used keeps of it.
The batch stages run first because VmHWM only rises. Then everything is freed and measured again (what the allocator keeps).
It also counts what grows with time: terms by first-seen day and evidence rows by day, so the growth can be projected.
"""
import gc
import json
import os
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

sys.path.insert(0, '/app')

from food_trends import trend_scoring  # noqa: E402
from food_trends.discovery_engine import DiscoveryEngine  # noqa: E402
from food_trends.runtime_storage import select  # noqa: E402
from food_trends.trend_store import Tx, TrendStore  # noqa: E402

TERM_ROWS_WHERE = ("state IN ('NLP_FILTERED','LLM_PENDING','PROVISIONAL_TRACKING','WATCHLIST','PENDING_APPROVAL','REACTIVATED','REJECTED',"
                   "'MERGED') AND (term_class IN ('FOOD','FOOD_PRODUCT','INGREDIENT','UNCERTAIN') OR (state='REJECTED' AND "
                   "term_class IN ('BRAND','RESTAURANT')))")


def mem():
    out = {}
    with open('/proc/self/status') as fh:
        for line in fh:
            if line.startswith(('VmRSS:', 'VmHWM:')):
                key, value = line.split(':')
                out[key] = round(int(value.split()[0]) / 1024, 1)
    return out


def _local_term_batches(self, where=None, binds=None, size=500):
    """TrendStore.term_batches for a deployed version that predates it (the same SQL)."""
    cond = ' WHERE ' + where if where else ''
    with self.tx() as t:
        ids = [r['term_id'] for r in t.rows('SELECT term_id FROM tr_terms' + cond + ' ORDER BY term_id', binds)]
    for start in range(0, len(ids), size):
        marks = {'b_tb%d' % n: v for n, v in enumerate(ids[start:start + size])}
        sql = 'SELECT * FROM tr_terms WHERE term_id IN (%s)' % ','.join(':' + k for k in marks)
        with self.tx() as t:
            rows = t.rows(sql + (' AND (%s)' % where if where else '') + ' ORDER BY term_id', dict(binds or {}, **marks), 'tr_terms')
        yield rows


def _local_term_row_used(term, parts):
    simple = parts.get('simple') or {}
    return (term['state'] in trend_scoring.TERM_SCORE_HISTORY_STATES or term['discovery_score'] is not None
            or parts.get('early_discovery_score') is not None
            or 'RANK' in (simple.get('tier'), (simple.get('internal') or {}).get('tier')))


class Shim:
    """The store the engine and scoring helpers see: the one read-only transaction of this run."""
    term_batches = getattr(TrendStore, 'term_batches', _local_term_batches)

    def __init__(self, t):
        self._t = t
        self.store = self

    @contextmanager
    def tx(self):
        yield self._t


def day_counts(t, sql, binds=None):
    return {str(r['d'])[:10]: int(r['n']) for r in t.rows(sql, binds)}


def run(t, now):
    out = {'generated_at': now.isoformat(), 'deployed_has_term_batches': hasattr(TrendStore, 'term_batches'),
           'deployed_has_term_row_used': hasattr(trend_scoring, 'term_row_used'), 'stages': []}
    shim = Shim(t)
    used = getattr(trend_scoring, 'term_row_used', _local_term_row_used)
    start = time.time()

    def stage(name, **extra):
        gc.collect()
        out['stages'].append(dict(name=name, mib=mem(), seconds=round(time.time() - start, 1), **extra))

    stage('imports')
    walked = parts_chars = 0
    for batch in shim.term_batches():
        walked += len(batch)
        parts_chars += sum(len(json.dumps(r['discovery_parts_json'], ensure_ascii=False)) for r in batch if r['discovery_parts_json'])
    stage('term walk, batches of 500', rows=walked, parts_json_mib=round(parts_chars / 2 ** 20, 1))
    horizon = {'b_h': now - timedelta(days=31)}
    ev = t.scalar("SELECT count(*) n FROM tr_evidence WHERE status='ACTIVE' AND observed_at>=:b_h", horizon)
    aggregates = DiscoveryEngine.aggregate(shim, now)
    stage('aggregate 31 d', evidence_rows=int(ev), terms_with_evidence=len(aggregates),
          events=sum(len(a['events']) for a in aggregates.values()))
    rows = trend_scoring.term_rows(shim, now, {})
    stage('term_rows as deployed', rows=len(rows))
    terms = t.rows('SELECT * FROM tr_terms', table='tr_terms')
    stage('old full read of tr_terms', rows=len(terms), by_state=dict(Counter(r['state'] for r in terms)))
    candidates = [r for batch in _local_term_batches(shim, TERM_ROWS_WHERE) for r in batch]
    out['term_rows_used'] = {'candidate_rows': len(candidates),
                             'used': sum(1 for r in candidates if used(r, r['discovery_parts_json'] or {}))}
    del terms, aggregates, rows, candidates
    stage('freed')
    out['terms_by_first_seen_day'] = day_counts(t, "SELECT TRUNC(first_seen_at) d, count(*) n FROM tr_terms "
                                                   "GROUP BY TRUNC(first_seen_at) ORDER BY 1")
    out['evidence_by_day_31d'] = day_counts(t, "SELECT TRUNC(observed_at) d, count(*) n FROM tr_evidence WHERE status='ACTIVE' "
                                               "AND observed_at>=:b_h GROUP BY TRUNC(observed_at) ORDER BY 1", horizon)
    out['evidence_by_source_31d'] = {r['source_code']: int(r['n']) for r in t.rows(
        "SELECT source_code, count(*) n FROM tr_evidence WHERE status='ACTIVE' AND observed_at>=:b_h GROUP BY source_code", horizon)}
    out['totals'] = {'tr_terms': int(t.scalar('SELECT count(*) n FROM tr_terms')),
                     'tr_evidence': int(t.scalar('SELECT count(*) n FROM tr_evidence')),
                     'tr_documents': int(t.scalar('SELECT count(*) n FROM tr_documents'))}
    return out


def main():
    out_path = sys.argv[1]
    repo = select('oracle-production', dict(os.environ))
    with repo.db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        out = run(Tx(cur, 'oracle'), datetime.now(timezone.utc))
    repo.db.close()
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: out[k] for k in ('deployed_has_term_batches', 'stages', 'term_rows_used', 'totals')}, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
