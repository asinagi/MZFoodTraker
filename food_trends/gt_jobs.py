"""GT-PIPELINE-1: the Explore job queue (gt_jobs): planning, fulfilment by imports, guarded execution, stitching, suggestions.

gt_jobs is the single executor of food-level Explore acquisitions (trend_pipeline's tr_jobs rows are history; mz-6b's
queue_backfill calls enqueue() here). Job types:
  NEW_FOOD_BACKFILL  a food with no batch yet: 30d, 90d (daily), 12m (weekly), 5y, related queries/topics, regions
  INCREMENTAL        the food's 90-day daily series once per ISO week
  LONG_TERM          the 12-month and 5-year weekly references once a month; with GT_LONG_TERM_CHUNKS=true also the daily
                     90-day windows (30-day overlap) of the last 365 days that gt_stitch joins
  COMPARISON         up to 5 foods in one request (12 months and 5 years), once a month; the only shared scale
  RELATED            related queries and topics (90 days) once a month
  REGION             regions (12 months) once a month
  CANDIDATE_CHECK    a trend candidate (TERM) queued by the trend pipeline: 90 days daily + related; capped per day
A job is QUEUED only when an automated adapter passes gt_adapters.authorize; otherwise it is WAITING_PROVIDER and its
params carry the Explore URL an operator can download by hand. A stored batch matching the job (subject, kind, period,
fresh enough) fulfils it whatever brought the batch in, so a CSV import and an adapter never both collect the same thing.

Execution (run_due) asks each due job's adapter for one request at a time, at most GT_MAX_CONCURRENT leases, counts the
request, and stops the whole run at the first 429 / CAPTCHA / 403 / sign-in page: the adapter's circuit opens and no job
of that adapter runs again until an admin closes it. Other errors back off exponentially up to max_attempts (FAILED).
"""
import hashlib
import json
import logging
import os
import unicodedata
from datetime import date, datetime, timedelta, timezone

from . import gt_adapters, gt_model, gt_stitch
from .gt_store import GtStore, active_methods, food_names, new_id

log = logging.getLogger(__name__)
ENQUEUE_KINDS = {'TS_30D': (('TIME_SERIES', '30d'),), 'TS_90D': (('TIME_SERIES', '90d'),), 'TS_12M': (('TIME_SERIES', '12m'),),
                 'TS_5Y': (('TIME_SERIES', '5y'),), 'RELATED': (('RELATED_QUERIES', '90d'), ('RELATED_TOPICS', '90d')),
                 'REGION': (('GEO', '12m'),)}
EXPLORE_DATE = {'30d': 'today 1-m', '90d': 'today 3-m', '12m': 'today 12-m', '5y': 'today 5-y'}
TERMINAL = ('SUCCEEDED', 'FAILED', 'CANCELLED')
LEASE = timedelta(minutes=10)


def _truthy(value):
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'on')


def enabled(environ=None):
    env = os.environ if environ is None else environ
    return _truthy(env.get('GT_JOBS_ENABLED'))


def _key(*parts):
    return hashlib.sha256('\x1f'.join('' if p is None else str(p) for p in parts).encode('utf-8')).hexdigest()


def _term(names):
    """One Explore term: the names OR'ed (trends_explore.term_for), at most 4 names, '+' and ',' never inside a name."""
    out, seen = [], set()
    for name in names:
        flat = unicodedata.normalize('NFC', name or '').replace(' ', '').casefold()
        if name and flat not in seen and '+' not in name and ',' not in name:
            seen.add(flat)
            out.append(unicodedata.normalize('NFC', name).strip())
    return ' + '.join(out[:4])


def explore_url(terms, period_code, geo='KR', window=None):
    """The Explore page for an operator (nothing is fetched here)."""
    from urllib.parse import quote
    when = '%s %s' % window if window else EXPLORE_DATE[period_code]
    return 'https://trends.google.com/trends/explore?date=%s&geo=%s&q=%s&hl=ko' % (quote(when), quote(geo), ','.join(quote(t, safe='') for t in terms))


def _first_usable(store, environ):
    usable = gt_adapters.usable_automated(store, environ)
    return usable[0] if usable else None


def _job_row(now, job_type, kind, subject_kind, subject_id, food_ids, keywords, geo, period_code, provider, priority, refresh,
             window=None, reason=''):
    key = _key('gt-job', job_type, kind, subject_kind, subject_id, geo, period_code, window and window[0], window and window[1], refresh)
    params = {'explore_url': explore_url(keywords, period_code, geo, window), 'refresh': refresh, 'reason': reason[:300]}
    return dict(job_id=new_id('GTJ'), job_key=key, job_type=job_type, kind=kind, subject_kind=subject_kind, subject_id=subject_id,
                food_ids_json=list(food_ids), keywords_json=list(keywords), geo=geo, period_code=period_code,
                window_start=window[0] if window else None, window_end=window[1] if window else None, params_json=params,
                status='QUEUED' if provider else 'WAITING_PROVIDER', provider=provider, priority=priority, attempts=0, max_attempts=5,
                next_attempt_at=now if provider else None, last_error=None if provider else 'NO_AUTHORIZED_ADAPTER', lease_owner=None,
                lease_until=None, last_success_at=None, result_batch_id=None, created_at=now, updated_at=now, finished_at=None)


def _insert(store, rows):
    made = 0
    with store.tx() as t:
        known = {r['job_key'] for r in t.rows('SELECT job_key FROM gt_jobs', table='gt_jobs')}
        for row in rows:
            if row['job_key'] in known:
                continue
            known.add(row['job_key'])
            if t.insert_ignore('gt_jobs', row):
                made += 1
                store.event(t, 'JOB', 'PLANNED', subject=row['job_id'], adapter=row['provider'],
                            detail={'type': row['job_type'], 'kind': row['kind'], 'period': row['period_code'], 'subject': row['subject_id']})
    return made


def _food_has_batch(store, food_id):
    """A one-term time series exists for the food (a comparison file alone does not show the food on its own scale)."""
    return any(len(b['keywords_json']) == 1 for b in store.batches('FOOD', food_id, kinds=('TIME_SERIES',), methods=gt_store_methods()))


def gt_store_methods():
    from .gt_model import METHODS
    return METHODS


def plan(store, foods, now, environ=None, geo='KR'):
    """Jobs for ACTIVE foods ([{'food_id','canonical_name','aliases'}]), idempotent by job_key. Returns {'planned': n}."""
    env = os.environ if environ is None else environ
    provider = _first_usable(store, env)
    week = '%d-W%02d' % now.date().isocalendar()[:2]
    month = now.strftime('%Y-%m')
    rows = []
    foods = sorted(foods, key=lambda f: (f['canonical_name'], f['food_id']))
    for f in foods:
        term = _term([f['canonical_name']] + list(f.get('aliases') or []))
        fid = f['food_id']
        if not _food_has_batch(store, fid):
            for kinds in ENQUEUE_KINDS.values():
                for kind, period in kinds:
                    rows.append(_job_row(now, 'NEW_FOOD_BACKFILL', kind, 'FOOD', fid, [fid], [term], geo, period, provider, 2, 'once'))
        rows.append(_job_row(now, 'INCREMENTAL', 'TIME_SERIES', 'FOOD', fid, [fid], [term], geo, '90d', provider, 4, week))
        for period in ('12m', '5y'):
            rows.append(_job_row(now, 'LONG_TERM', 'TIME_SERIES', 'FOOD', fid, [fid], [term], geo, period, provider, 5, month))
        if _truthy(env.get('GT_LONG_TERM_CHUNKS')):
            end = now.date().replace(day=1) - timedelta(days=1)  # windows end on the last full month: stable for a month
            for window in gt_stitch.plan_chunks(end - timedelta(days=364), end):
                rows.append(_job_row(now, 'LONG_TERM', 'TIME_SERIES', 'FOOD', fid, [fid], [term], geo, 'custom', provider, 6, month, window))
        for kind in ('RELATED_QUERIES', 'RELATED_TOPICS'):
            rows.append(_job_row(now, 'RELATED', kind, 'FOOD', fid, [fid], [term], geo, '90d', provider, 6, month))
        rows.append(_job_row(now, 'REGION', 'GEO', 'FOOD', fid, [fid], [term], geo, '12m', provider, 7, month))
    if len(foods) >= 2:
        groups = -(-len(foods) // 5)
        for chunk in (foods[i::groups] for i in range(groups)):
            ids = [f['food_id'] for f in chunk]
            terms = [_term([f['canonical_name']] + list(f.get('aliases') or [])) for f in chunk]
            gid = 'GRP_' + _key(*sorted(ids))[:32]
            for period in ('12m', '5y'):
                rows.append(_job_row(now, 'COMPARISON', 'TIME_SERIES', 'GROUP', gid, ids, terms, geo, period, provider, 5, month))
    limit = int(env.get('GT_PLAN_MAX_NEW') or 2000)
    return {'planned': _insert(store, rows[:limit]), 'considered': len(rows), 'provider': provider}


def enqueue(store, subject_kind, subject_id, names, kinds, priority=5, reason='', now=None, environ=None, geo='KR'):
    """Entry for the trend pipeline (mz-6b): queue Explore work for a FOOD or a TERM. Idempotent per subject, kind and period.
    Returns the number of new jobs; 0 and no write while GT_JOBS_ENABLED is off or the gt schema is missing."""
    env = os.environ if environ is None else environ
    if not enabled(env) or subject_kind not in ('FOOD', 'TERM') or not subject_id or not names:
        return 0
    if not store.ready():
        return 0
    now = now or store.now()
    term = _term(names)
    if not term:
        return 0
    job_type = 'CANDIDATE_CHECK' if subject_kind == 'TERM' else 'NEW_FOOD_BACKFILL'
    if subject_kind == 'TERM':
        cap = int(env.get('GT_TERM_JOBS_PER_DAY') or 20)
        start = datetime.combine(now.date(), datetime.min.time(), tzinfo=timezone.utc)
        with store.tx() as t:
            today = t.scalar("SELECT count(*) n FROM gt_jobs WHERE job_type='CANDIDATE_CHECK' AND created_at>=:b_d", {'b_d': start}) or 0
        if today >= cap:
            return 0
        priority = max(priority, 8)
    provider = _first_usable(store, env)
    rows = []
    for name in kinds:
        for kind, period in ENQUEUE_KINDS.get(name, ()):
            rows.append(_job_row(now, job_type, kind, subject_kind, subject_id, [subject_id] if subject_kind == 'FOOD' else [], [term],
                                 geo, period, provider, priority, 'once', reason=reason))
    return _insert(store, rows)


def _fresh_from(job):
    """The first collection day that fulfils a job: any for a one-off, else the start of its refresh period."""
    refresh = (job['params_json'] or {}).get('refresh', 'once')
    if refresh == 'once':
        return '0000-00-00'
    if '-W' in refresh:
        year, week = refresh.split('-W')
        return date.fromisocalendar(int(year), int(week), 1).isoformat()
    return refresh + '-01'


def _matches(job, batch):
    if batch['kind'] != job['kind'] or batch['geo'] != job['geo'] or batch['collected_on'] < _fresh_from(job):
        return False
    if job['window_start']:
        if batch['resolution'] != 'DAY' or batch['period_start'] != job['window_start'] or len(batch['keywords_json']) != 1:
            return False
        end = (date.fromisoformat(job['window_end']) + timedelta(days=1)).isoformat()
        if batch['period_end'] != end:
            return False
    elif batch['period_code'] != job['period_code']:
        return False
    if job['subject_kind'] == 'GROUP':
        linked = {s['subject_id'] for s in batch['subjects'] if s['subject_kind'] == 'FOOD' and s['term_no'] >= 0}
        return len(batch['keywords_json']) == len(job['food_ids_json']) and set(job['food_ids_json']) <= linked
    terms = {s['term_no'] for s in batch['subjects'] if s['subject_kind'] == job['subject_kind'] and s['subject_id'] == job['subject_id']}
    return len(batch['keywords_json']) == 1 and bool(terms)  # a one-term request for the subject (its own scale)


def fulfil(store, now):
    """Mark open jobs SUCCEEDED when a stored batch already answers them (CSV import or adapter). Returns the count."""
    done = 0
    with store.tx() as t:
        jobs = t.rows("SELECT * FROM gt_jobs WHERE status IN ('QUEUED','WAITING_PROVIDER','BLOCKED','FAILED') ORDER BY priority, created_at",
                      table='gt_jobs')
    cache = {}
    for job in jobs:
        subject = ('FOOD', job['food_ids_json'][0]) if job['subject_kind'] == 'GROUP' and job['food_ids_json'] else (job['subject_kind'], job['subject_id'])
        if subject not in cache:
            cache[subject] = store.batches(subject[0], subject[1], methods=gt_store_methods())
        match = next((b for b in cache[subject] if _matches(job, b)), None)
        if match is None:
            continue
        with store.tx() as t:
            t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='SUCCEEDED', provider=match['acquisition_method'],
                                                               result_batch_id=match['batch_id'], last_success_at=match['loaded_at'],
                                                               finished_at=now, updated_at=now, last_error=None, lease_owner=None, lease_until=None))
            store.event(t, 'JOB', 'FULFILLED', subject=job['job_id'], adapter=match['acquisition_method'],
                        detail={'batch_id': match['batch_id'], 'type': job['job_type']})
        done += 1
    return done


def _release_expired(store, now):
    with store.tx() as t:
        stale = t.rows("SELECT job_id, attempts, max_attempts FROM gt_jobs WHERE status='RUNNING' AND lease_until<:b_n", {'b_n': now}, 'gt_jobs')
        for j in stale:
            failed = j['attempts'] >= j['max_attempts']
            t.update('gt_jobs', {'job_id': j['job_id']}, dict(status='FAILED' if failed else 'QUEUED', lease_owner=None, lease_until=None,
                                                             next_attempt_at=now, updated_at=now, last_error='LEASE_EXPIRED',
                                                             finished_at=now if failed else None))
    return len(stale)


def run_due(store, now, environ=None, fetchers=None, robots=None, owner='trend-worker'):
    """Execute due QUEUED jobs through authorized adapters. fetchers: {adapter: callable(job) -> (outcome, batch_or_info)};
    without an authorized adapter and a fetcher nothing runs (the production state today)."""
    env = os.environ if environ is None else environ
    report = {'released': _release_expired(store, now), 'ran': 0, 'succeeded': 0, 'retry': 0, 'failed': 0, 'stopped': None}
    usable = gt_adapters.usable_automated(store, env, robots=robots, now=now)
    report['usable_adapters'] = usable
    fetchers = {k: v for k, v in (fetchers or {}).items() if k in usable}
    if not fetchers:
        return report
    limit = max(1, int(env.get('GT_MAX_CONCURRENT') or 1))
    per_run = int(env.get('GT_MAX_JOBS_PER_RUN') or 10)
    with store.tx() as t:
        due = t.rows("SELECT * FROM gt_jobs WHERE status='QUEUED' AND next_attempt_at<=:b_n ORDER BY priority, created_at" + t.limit(per_run),
                     {'b_n': now}, 'gt_jobs')
        running = t.scalar("SELECT count(*) n FROM gt_jobs WHERE status='RUNNING'") or 0
    for job in due:
        adapter = next((a for a, e in gt_adapters.ADAPTERS.items() if e['method'] == job['provider'] or a == job['provider']), None)
        if adapter not in fetchers or running >= limit:
            continue
        try:
            host = gt_adapters.ADAPTERS[adapter]['host']  # a host adapter without this run's robots.txt is refused (None), never assumed allowed
            gt_adapters.authorize(store, adapter, env, robots_text=(robots or {}).get(host) if host else '', now=now)
        except gt_adapters.AdapterRefused as exc:
            with store.tx() as t:
                t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='WAITING_PROVIDER' if exc.code.startswith('POLICY') else 'BLOCKED',
                                                                   last_error=exc.code, updated_at=now))
                store.event(t, 'ADAPTER', 'REFUSED_' + exc.code, subject=job['job_id'], adapter=adapter, detail={'message': exc.message})
            if exc.code in ('CIRCUIT_OPEN', 'BUDGET'):
                report['stopped'] = exc.code
                break
            continue
        with store.tx() as t:
            t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='RUNNING', lease_owner=owner[:64], lease_until=now + LEASE,
                                                               attempts=job['attempts'] + 1, updated_at=now))
        store.count_request(adapter, now)
        report['ran'] += 1
        try:
            outcome, payload = fetchers[adapter](job)
        except Exception as exc:  # an adapter bug is an ERROR of this job, never a silent success
            outcome, payload = 'ERROR', {'error': type(exc).__name__}
        if outcome in gt_adapters.BLOCK_OUTCOMES:
            store.set_circuit(adapter, 'OPEN', outcome, owner)
            with store.tx() as t:
                t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='QUEUED', lease_owner=None, lease_until=None, next_attempt_at=now,
                                                                   last_error=outcome, updated_at=now))
                store.event(t, 'ADAPTER', outcome, subject=job['job_id'], adapter=adapter, detail={'info': payload if isinstance(payload, dict) else None})
            report['stopped'] = outcome
            break
        if outcome == 'OK':
            batch = payload
            if job['subject_kind'] == 'TERM':
                batch['extra_subjects'] = [('TERM', job['subject_id'], 0)]
            result = store.load(batch, details={'job_id': job['job_id'], 'adapter': adapter})
            with store.tx() as t:
                t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='SUCCEEDED', result_batch_id=result['batch_id'], last_success_at=now,
                                                                   finished_at=now, lease_owner=None, lease_until=None, last_error=None, updated_at=now))
            report['succeeded'] += 1
            continue
        attempts = job['attempts'] + 1
        failed = attempts >= job['max_attempts']
        with store.tx() as t:
            t.update('gt_jobs', {'job_id': job['job_id']}, dict(status='FAILED' if failed else 'QUEUED', lease_owner=None, lease_until=None,
                                                               next_attempt_at=None if failed else now + timedelta(minutes=30 * 2 ** attempts),
                                                               last_error=str((payload or {}).get('error') if isinstance(payload, dict) else outcome)[:1000],
                                                               finished_at=now if failed else None, updated_at=now))
            store.event(t, 'JOB', 'FAILED' if failed else 'RETRY', subject=job['job_id'], adapter=adapter, detail={'attempts': attempts})
        report['failed' if failed else 'retry'] += 1
    return report


def stitch_due(store, now):
    """Join each food's daily one-term windows (period 'custom', DAY) with the newest weekly one-term reference that covers
    them. Every distinct input is attempted once (gt_stitch_runs.input_hash); failures are stored with their reason."""
    report = {'attempted': 0, 'succeeded': 0, 'failed': 0}
    with store.tx() as t:
        foods = [r['subject_id'] for r in t.rows("SELECT DISTINCT s.subject_id FROM gt_batch_subjects s JOIN gt_batches b ON b.batch_id=s.batch_id "
                                                 "WHERE s.subject_kind='FOOD' AND b.kind='TIME_SERIES' AND b.resolution='DAY' "
                                                 "AND b.period_code='custom' AND b.status='STORED'")]
    for fid in foods:
        rows = store.batches('FOOD', fid, kinds=('TIME_SERIES',))
        solo = [b for b in rows if len(b['keywords_json']) == 1]
        chunks = {}
        for b in solo:
            if b['resolution'] == 'DAY' and b['period_code'] == 'custom':
                key = (gt_model.keyword_group(b['keywords_json']), b['geo'])
                chunks.setdefault(key, {}).setdefault((b['period_start'], b['period_end']), b)  # newest first per window
        for (group, geo), windows in chunks.items():
            picked = [windows[w] for w in sorted(windows)]
            if len(picked) < 2:
                continue
            start, end = picked[0]['period_start'], picked[-1]['period_end']
            refs = [b for b in solo if b['resolution'] == 'WEEK' and b['geo'] == geo and gt_model.keyword_group(b['keywords_json']) == group
                    and b['period_start'] <= start and b['period_end'] >= end]
            ref = refs[0] if refs else None
            chunk_input = [{'batch_id': b['batch_id'], 'points': {p['obs_date']: {'value': p['relative_value'], 'state': p['value_state']}
                                                                  for p in store.values(b)['points'] if not p['is_partial']}} for b in picked]
            reference = None if ref is None else {'batch_id': ref['batch_id'], 'points': {
                p['obs_date']: {'value': p['relative_value'], 'state': p['value_state']} for p in store.values(ref)['points'] if not p['is_partial']}}
            result = gt_stitch.stitch(chunk_input, reference)
            _, new = store.save_stitch(fid, picked[0]['keywords_json'][0], geo, [b['batch_id'] for b in picked],
                                       ref['batch_id'] if ref else None, result, (start, end))
            if new:
                report['attempted'] += 1
                report['succeeded' if result['status'] == 'SUCCEEDED' else 'failed'] += 1
    return report


def _flat(text):
    return ''.join(unicodedata.normalize('NFC', text or '').split()).casefold()


def suggest_due(store, foods, now, days=90):
    """Related labels naming no known food become admin suggestions (never candidates by themselves). A label that contains
    the seed term (a variant query such as '<food> 만들기') is skipped."""
    known = {}
    for f in foods:
        for n in [f['canonical_name']] + list(f.get('aliases') or []):
            known[_flat(n)] = f['food_id']
    since = (now.date() - timedelta(days=days)).isoformat()
    items = []
    for r in store.related(since):
        label = _flat(r['text'])
        if not label or label in known:
            continue
        seeds = gt_model.term_names(r['seed_term'])
        if any(s and s in label for s in seeds) or any(k in label for k in known if len(k) >= 2):
            continue
        items.append({'label': r['text'], 'source_keyword': r['seed_term'], 'source_food_id': r['subject_id'] if r['subject_kind'] == 'FOOD' else None,
                      'section': r['section'], 'batch_id': r['batch_id'], 'collected_on': r['collected_on']})
    return store.suggest(items)


def coverage(store, foods):
    """Per food: what is stored per kind and period (newest batch, method, resolution, points, quality), counts of points by
    resolution, last success, open job states and what is missing. No values."""
    out = []
    with store.tx() as t:
        jobs = t.rows('SELECT subject_kind, subject_id, food_ids_json, job_type, status, last_error, updated_at FROM gt_jobs', table='gt_jobs')
    for f in sorted(foods, key=lambda x: (x['canonical_name'], x['food_id'])):
        fid = f['food_id']
        rows = store.batches('FOOD', fid, methods=gt_store_methods())
        slots = {}
        by_resolution = {'DAY': 0, 'WEEK': 0, 'MONTH': 0, 'HOUR': 0}
        for b in rows:
            term_known = any(s['subject_id'] == fid and s['term_no'] >= 0 for s in b['subjects'])
            scope = 'SOLO' if len(b['keywords_json']) == 1 else 'GROUP'
            slot = '%s:%s:%s' % (b['kind'], b['period_code'], scope)
            if b['kind'] == 'TIME_SERIES' and b['resolution'] in by_resolution and (term_known or scope == 'SOLO'):
                by_resolution[b['resolution']] += max(0, b['row_count'] // max(1, len(b['keywords_json'])))
            if slot not in slots:
                slots[slot] = {'kind': b['kind'], 'period_code': b['period_code'], 'scope': scope, 'batch_id': b['batch_id'],
                               'collected_on': b['collected_on'], 'method': b['acquisition_method'], 'resolution': b['resolution'],
                               'quality_state': b['quality_state'], 'term_known': term_known, 'period': [b['period_start'], b['period_end']],
                               'batches': 0}
            slots[slot]['batches'] += 1
        mine = [j for j in jobs if (j['subject_kind'] == 'FOOD' and j['subject_id'] == fid) or (j['subject_kind'] == 'GROUP' and fid in (j['food_ids_json'] or []))]
        states = {}
        for j in mine:
            states[j['status']] = states.get(j['status'], 0) + 1
        wanted = ['TIME_SERIES:30d:SOLO', 'TIME_SERIES:90d:SOLO', 'TIME_SERIES:12m:SOLO', 'TIME_SERIES:5y:SOLO', 'RELATED_QUERIES:90d:SOLO',
                  'RELATED_TOPICS:90d:SOLO', 'GEO:12m:SOLO']
        insufficient = [s for s in wanted if s not in slots] + [k for k, v in slots.items() if v['quality_state'] != 'OK']
        out.append({'food_id': fid, 'canonical_name': f['canonical_name'], 'slots': sorted(slots.values(), key=lambda s: (s['kind'], s['period_code'], s['scope'])),
                    'points_by_resolution': by_resolution, 'last_success_on': max((b['collected_on'] for b in rows), default=None),
                    'last_loaded_at': max((b['loaded_at'] for b in rows), default=None), 'jobs': states, 'insufficient': insufficient,
                    'stitches': [{k: s[k] for k in ('stitch_id', 'status', 'failure_reason', 'period_start', 'period_end', 'created_at')}
                                 for s in store.stitches(fid)][:5]})
    return out


def explore_step(db, environ, analytics, now, csv_dir=None):
    """The trend worker's 'explore' step. A no-op (no read, no write) while GT_JOBS_ENABLED is off; never migrates."""
    env = os.environ if environ is None else environ
    if not enabled(env):
        return {'enabled': False}
    store = GtStore(db, environ=env)
    if not store.ready():
        return {'enabled': True, 'schema_ready': False, 'hint': 'python -m food_trends.gt_store --migrate'}
    from .trends_explore import RECORD_DIR, FileTrendsExploreStore
    foods = analytics.foods() if analytics is not None else []
    report = {'enabled': True, 'schema_ready': True, 'active_methods': list(active_methods(env))}
    report['sync_csv'] = store.sync_csv(FileTrendsExploreStore(csv_dir or RECORD_DIR).all(), food_names(foods))
    report['plan'] = plan(store, foods, now, env)
    report['fulfilled'] = fulfil(store, now)
    report['run'] = run_due(store, now, env)
    report['stitch'] = stitch_due(store, now)
    report['suggested'] = suggest_due(store, foods, now)
    log.info('explore step %s', json.dumps(report, ensure_ascii=False, default=str)[:2000])
    return report
