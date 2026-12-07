"""GT-PIPELINE-1: storage of the Google Trends Explore tables (gt_schema) on the B6 target (Oracle, or its SQLite stand-in).

What it guarantees:
  - one batch per payload_hash: loading the same content again (another CSV import of the same file, an adapter answer
    identical to a CSV) records a DUPLICATE load and adds no row; loading the same origin (one GTX import, one adapter
    response id) twice is a no-op;
  - raw values only in gt_points / gt_regions / gt_related; estimates only in gt_stitch_runs / gt_stitched_points;
  - a deleted CSV import withdraws its load; a batch with no active load left is WITHDRAWN (kept, not shown);
  - the readers return only batches whose acquisition method is ACTIVE in source_policy unless asked otherwise.

    python -m food_trends.gt_store --store oracle-production --migrate          # create gt_* (additive, explicit)
    python -m food_trends.gt_store --store oracle-production --sync-csv         # load the admin's CSV imports (no request)
    python -m food_trends.gt_store --store oracle-production --status           # counts, no values
"""
import argparse
import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from . import gt_model
from .gt_schema import BY_NAME, GT_SCHEMA_VERSION, MIGRATIONS_TABLE, TABLES, checksum, ddl
from .target_db import IntegrityViolation, canonical_json, convert
from .target_schema import add_column
from .trend_store import Tx, aware

# acquisition method -> its source_policy entry (the method is usable only while that entry is ACTIVE)
METHOD_POLICY = {'MANUAL_CSV': 'trends_explore_manual', 'OFFICIAL_API': 'trends_api_official',
                 'TRENDSPYG_HTTP': 'trends_explore_trendspyg', 'DIRECT_HTTP': 'trends_explore_direct_http',
                 'BROWSER': 'trends_explore_browser'}


def new_id(prefix):
    return '%s_%s' % (prefix, uuid.uuid4().hex)


def label_key(text):
    return hashlib.sha256(''.join(gt_model.nfc(text).split()).casefold().encode('utf-8')).hexdigest()


def active_methods(environ=None):
    from . import source_policy
    out = []
    for method, source in METHOD_POLICY.items():
        try:
            if source_policy.status(source, environ) == 'ACTIVE':
                out.append(method)
        except KeyError:
            continue
    return tuple(out)


class GtTx(Tx):
    """trend_store.Tx over the gt_* table specifications."""

    def _read(self, row, table):
        spec = BY_NAME.get(table) if table else None
        out = {}
        for k, v in row.items():
            if hasattr(v, 'read'):
                v = v.read()
            column = next((c for c in spec.columns if c.name == k), None) if spec else None
            kind = column.kind if column else None
            if v is not None and kind == 'ts':
                v = aware(v) if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            elif v is not None and kind == 'json':
                v = json.loads(v) if isinstance(v, str) else v
            elif v is not None and kind == 'real':
                v = float(v)
            elif v is not None and kind == 'int':
                v = int(v)
            elif isinstance(v, datetime):
                v = aware(v)
            out[k] = v
        return out

    def _values(self, table, row, names):
        spec = BY_NAME[table]
        out = {}
        for name in names:
            c = spec.column(name)
            value = row.get(name)
            if c.kind == 'json' and value is not None and not isinstance(value, str):
                value = canonical_json(value)
            if c.kind == 'ts' and isinstance(value, datetime):
                value = aware(value)
            out['b_' + name] = convert(c, value, self.dialect)
        return out

    def insert(self, table, row):
        names = [c.name for c in BY_NAME[table].columns]
        values = self._values(table, row, names)
        self._run('INSERT INTO %s (%s) VALUES (%s)' % (table, ','.join(names), ','.join(':b_' + n for n in names)), values)

    def update(self, table, keys, changes):
        spec = BY_NAME[table]
        bad = [k for k in changes if k not in spec.mutable]
        if bad:
            raise IntegrityViolation('immutable_column:%s.%s' % (table, bad[0]))
        values = self._values(table, dict(changes), list(changes))
        where = self._values(table, keys, list(keys))
        values.update({'k' + k: v for k, v in where.items()})
        sql = 'UPDATE %s SET %s WHERE %s' % (table, ','.join('%s=:b_%s' % (k, k) for k in changes),
                                             ' AND '.join('%s=:kb_%s' % (k, k) for k in keys))
        return self._run(sql, values).rowcount

    def many(self, table, rows):
        for row in rows:
            self.insert(table, row)


def _in_list(prefix, values):
    """(':p0,:p1', {'p0': v0, ...}) for an IN list of named binds."""
    names = ['%s%d' % (prefix, i) for i in range(len(values))]
    return ','.join(':' + n for n in names), dict(zip(names, values))


class GtStore:
    def __init__(self, db, clock=None, environ=None):
        self.db = db
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.environ = environ

    def now(self):
        return aware(self.clock())

    @contextmanager
    def tx(self):
        with self.db.transaction() as cur:
            yield GtTx(cur, self.db.dialect)

    # schema ------------------------------------------------------------------------------------------------------

    def _exists(self, t, name):
        if self.db.dialect == 'oracle':
            return bool(t.scalar('SELECT count(*) n FROM user_objects WHERE object_name=UPPER(:b_name)', {'b_name': name}))
        return bool(t.scalar('SELECT count(*) n FROM sqlite_master WHERE lower(name)=lower(:b_name)', {'b_name': name}))

    def _columns(self, t, table):
        if self.db.dialect == 'oracle':
            return {r['column_name'].upper() for r in t.rows('SELECT column_name FROM user_tab_columns WHERE table_name=UPPER(:b_t)', {'b_t': table})}
        return {r['name'].upper() for r in t.rows('PRAGMA table_info(%s)' % table)}

    def schema_version(self):
        with self.tx() as t:
            if not self._exists(t, MIGRATIONS_TABLE):
                return 0
            return t.scalar('SELECT max(version) v FROM %s' % MIGRATIONS_TABLE) or 0

    def ready(self):
        try:
            return self.schema_version() == GT_SCHEMA_VERSION
        except Exception:
            return False

    def migrate(self):
        """Additive and resumable: creates missing tables/indexes, adds missing columns, records the version. Never drops."""
        oracle = self.db.dialect == 'oracle'
        created = 0
        with self.tx() as t:
            if not self._exists(t, MIGRATIONS_TABLE):
                t.execute('CREATE TABLE %s (version %s PRIMARY KEY, checksum %s NOT NULL, applied_at %s NOT NULL)'
                          % ((MIGRATIONS_TABLE,) + (('NUMBER(10)', 'VARCHAR2(64 CHAR)', 'TIMESTAMP(6) WITH TIME ZONE') if oracle
                                                    else ('INTEGER', 'TEXT', 'TEXT'))))
                created += 1
            current = t.scalar('SELECT max(version) v FROM %s' % MIGRATIONS_TABLE) or 0
            if current > GT_SCHEMA_VERSION:
                raise IntegrityViolation('gt_schema_newer_than_application')
            if current == GT_SCHEMA_VERSION:
                recorded = t.scalar('SELECT checksum c FROM %s WHERE version=:b_v' % MIGRATIONS_TABLE, {'b_v': current})
                if recorded != checksum(self.db.dialect):
                    raise IntegrityViolation('gt_schema_checksum_mismatch')
                return {'version': current, 'created_objects': 0, 'applied': []}
            for statement in ddl(self.db.dialect):
                words = statement.split()
                name = words[2] if words[1] in ('TABLE', 'INDEX') else words[3]
                if not self._exists(t, name):
                    t.execute(statement)
                    created += 1
            for spec in TABLES:
                present = self._columns(t, spec.name)
                for column in spec.columns:
                    if column.name.upper() not in present:
                        t.execute(add_column(self.db.dialect, spec.name, column))
                        created += 1
            t.execute('INSERT INTO %s VALUES (:b_v,:b_c,:b_t)' % MIGRATIONS_TABLE,
                      {'b_v': GT_SCHEMA_VERSION, 'b_c': checksum(self.db.dialect), 'b_t': self.now()})
        return {'version': GT_SCHEMA_VERSION, 'created_objects': created, 'applied': list(range(current + 1, GT_SCHEMA_VERSION + 1))}

    # writes ------------------------------------------------------------------------------------------------------

    def event(self, t, scope, action, subject=None, adapter=None, detail=None):
        t.insert('gt_events', dict(event_id=new_id('GTEV'), occurred_at=self.now(), scope=scope, subject=(subject or '')[:1000] or None,
                                   action=action, adapter=adapter, detail_json=detail or {}))

    @staticmethod
    def _subjects(batch):
        """(subject_kind, subject_id, term_no) links of a batch: term_foods when known, else every food on -1."""
        out = []
        if batch.get('term_foods'):
            for term_no, foods in enumerate(batch['term_foods']):
                out += [('FOOD', f, term_no) for f in foods]
        else:
            out += [('FOOD', f, -1) for f in batch.get('food_ids') or []]
        out += [tuple(s) for s in batch.get('extra_subjects') or []]  # (kind, id, term_no), e.g. a TERM from a job
        return list(dict.fromkeys(out))

    def load(self, batch, details=None):
        """Store one finished batch (gt_model.finish). Returns {'outcome': NEW|DUPLICATE|ALREADY_LOADED, 'batch_id'}."""
        method, origin = batch['acquisition_method'], batch.get('origin_ref') or batch['payload_hash']
        now = self.now()
        with self.tx() as t:
            seen = t.one('SELECT load_id, batch_id FROM gt_loads WHERE acquisition_method=:b_m AND origin_ref=:b_o',
                         {'b_m': method, 'b_o': origin}, 'gt_loads')
            if seen:
                return {'outcome': 'ALREADY_LOADED', 'batch_id': seen['batch_id']}
            existing = t.one('SELECT batch_id, status, food_ids_json FROM gt_batches WHERE payload_hash=:b_h',
                             {'b_h': batch['payload_hash']}, 'gt_batches')
            if existing:
                batch_id = existing['batch_id']
                foods = list(dict.fromkeys(list(existing['food_ids_json'] or []) + list(batch.get('food_ids') or [])))
                changes = {'updated_at': now}
                if foods != list(existing['food_ids_json'] or []):
                    changes['food_ids_json'] = foods
                if existing['status'] != 'STORED':
                    changes['status'] = 'STORED'
                t.update('gt_batches', {'batch_id': batch_id}, changes)
                outcome = 'DUPLICATE'
            else:
                batch_id = new_id('GTB')
                t.insert('gt_batches', self._batch_row(batch, batch_id, now))
                t.many('gt_points', [dict(batch_id=batch_id, term_no=p['term_no'], obs_date=p['date'],
                                          obs_end=gt_model.point_end(batch['resolution'], p['date']) if batch['resolution'] != 'HOUR' else p['date'],
                                          relative_value=p['value'], value_text=p['value_text'], value_state=p['state'],
                                          is_partial=int(bool(p['partial']))) for p in batch['points']])
                t.many('gt_regions', [dict(batch_id=batch_id, term_no=r['term_no'], region_key=r['region_key'][:64],
                                           region_name=r['region_name'][:1000], relative_value=r['value'], value_text=r['value_text'],
                                           value_state=r['state']) for r in batch['regions']])
                t.many('gt_related', [dict(batch_id=batch_id, term_no=r['term_no'], section=r['section'], rank_no=r['rank'],
                                           label=r['label'][:1000], label_key=label_key(r['label']), topic_mid=r.get('topic_mid'),
                                           topic_type=r.get('topic_type'), relative_value=r['value'], value_text=r['value_text'],
                                           breakout=int(bool(r.get('breakout')))) for r in batch['related']])
                outcome = 'NEW'
            have = {(r['subject_kind'], r['subject_id'], r['term_no']) for r in t.rows(
                'SELECT subject_kind, subject_id, term_no FROM gt_batch_subjects WHERE batch_id=:b_b', {'b_b': batch_id}, 'gt_batch_subjects')}
            for kind, sid, term_no in self._subjects(batch):
                if (kind, sid, term_no) not in have:
                    t.insert('gt_batch_subjects', dict(batch_id=batch_id, subject_kind=kind, subject_id=sid, term_no=term_no))
            t.insert('gt_loads', dict(load_id=new_id('GTL'), batch_id=batch_id, payload_hash=batch['payload_hash'],
                                      acquisition_method=method, origin_ref=origin[:512], outcome=outcome, status='ACTIVE', loaded_at=now,
                                      withdrawn_at=None, details_json=dict(details or {}, provenance=batch.get('provenance') or {})))
            self.event(t, 'IMPORT', 'LOADED_' + outcome, subject=batch_id, adapter=method,
                       detail={'origin_ref': origin, 'kind': batch['kind'], 'quality': batch['quality']['state']})
        return {'outcome': outcome, 'batch_id': batch_id}

    @staticmethod
    def _batch_row(batch, batch_id, now):
        rows = len(batch['points']) + len(batch['regions']) + len(batch['related'])
        return dict(batch_id=batch_id, payload_hash=batch['payload_hash'], kind=batch['kind'], provider=batch['provider'],
                    acquisition_method=batch['acquisition_method'], adapter_version=batch['adapter_version'],
                    source_schema_version=batch['source_schema_version'], keywords_json=batch['keywords'],
                    keyword_group=batch['keyword_group'][:1000], term_foods_json=batch.get('term_foods'),
                    food_ids_json=list(batch.get('food_ids') or []), geo=batch['geo'], category=batch.get('category'),
                    search_property=batch['search_property'], period_code=batch['period_code'], period_label=batch.get('period_label'),
                    period_start=batch.get('period_start'), period_end=batch.get('period_end'), period_basis=batch.get('period_basis'),
                    resolution=batch.get('resolution'), collected_on=batch['collected_on'], collected_at=batch.get('collected_at'),
                    normalization=batch['normalization'], normalization_group=batch['normalization_group'],
                    quality_state=batch['quality']['state'], quality_json=batch['quality'], is_empty=int(bool(batch['is_empty'])),
                    row_count=rows, provenance_json=batch.get('provenance') or {}, origin_ref=(batch.get('origin_ref') or '')[:512] or None,
                    status='STORED', loaded_at=now, updated_at=now)

    def withdraw(self, method, origin_ref, actor='admin'):
        """A source removed (a deleted CSV import): its load is withdrawn; the batch too when no active load is left."""
        now = self.now()
        with self.tx() as t:
            load = t.one("SELECT load_id, batch_id FROM gt_loads WHERE acquisition_method=:b_m AND origin_ref=:b_o AND status='ACTIVE'",
                         {'b_m': method, 'b_o': origin_ref}, 'gt_loads')
            if not load:
                return False
            t.update('gt_loads', {'load_id': load['load_id']}, {'status': 'WITHDRAWN', 'withdrawn_at': now})
            left = t.scalar("SELECT count(*) n FROM gt_loads WHERE batch_id=:b_b AND status='ACTIVE'", {'b_b': load['batch_id']})
            if not left:
                t.update('gt_batches', {'batch_id': load['batch_id']}, {'status': 'WITHDRAWN', 'updated_at': now})
            self.event(t, 'IMPORT', 'WITHDRAWN', subject=load['batch_id'], adapter=method, detail={'origin_ref': origin_ref, 'by': actor})
        return True

    def sync_csv(self, records, food_names=None):
        """Load every admin CSV import record (trends_explore, record v1) and withdraw loads whose file is gone.
        Repeated runs change nothing. Returns counts and the rejected imports with their reason."""
        report = {'records': 0, 'NEW': 0, 'DUPLICATE': 0, 'ALREADY_LOADED': 0, 'rejected': [], 'withdrawn': 0}
        present = set()
        for record in records:
            report['records'] += 1
            present.add(record['import_id'])
            try:
                batch = gt_model.from_csv_record(record, food_names=food_names)
            except (gt_model.BatchRejected, KeyError, TypeError, ValueError) as exc:
                report['rejected'].append({'import_id': record.get('import_id'), 'reason': getattr(exc, 'reason', type(exc).__name__)})
                continue
            result = self.load(batch, details={'source': 'trends_explore_csv'})
            report[result['outcome']] += 1
        if not report['records']:  # an empty or unmounted import folder withdraws nothing (a delete withdraws its own load)
            return report
        with self.tx() as t:
            active = [r['origin_ref'] for r in t.rows("SELECT origin_ref FROM gt_loads WHERE acquisition_method='MANUAL_CSV' AND status='ACTIVE'",
                                                       table='gt_loads')]
        for origin in active:
            if origin.startswith('GTX_') and origin not in present and self.withdraw('MANUAL_CSV', origin, actor='csv-sync'):
                report['withdrawn'] += 1
        return report

    # reads -------------------------------------------------------------------------------------------------------

    def _methods(self, methods):
        return tuple(methods) if methods is not None else active_methods(self.environ)

    def batches(self, subject_kind=None, subject_id=None, kinds=None, methods=None, batch_ids=None):
        """Batch rows (no values), newest collection first; only STORED batches of the given (default: ACTIVE) methods."""
        methods = self._methods(methods)
        if not methods:
            return []
        m_sql, binds = _in_list('m', list(methods))
        sql = "SELECT b.* FROM gt_batches b WHERE b.status='STORED' AND b.acquisition_method IN (%s)" % m_sql
        if kinds:
            k_sql, k_binds = _in_list('k', list(kinds))
            sql += ' AND b.kind IN (%s)' % k_sql
            binds.update(k_binds)
        if subject_id is not None:
            sql += (' AND EXISTS (SELECT 1 FROM gt_batch_subjects s WHERE s.batch_id=b.batch_id AND s.subject_kind=:sk AND s.subject_id=:si)')
            binds.update(sk=subject_kind or 'FOOD', si=subject_id)
        if batch_ids is not None:
            if not batch_ids:
                return []
            i_sql, i_binds = _in_list('i', list(batch_ids))
            sql += ' AND b.batch_id IN (%s)' % i_sql
            binds.update(i_binds)
        sql += ' ORDER BY b.collected_on DESC, b.loaded_at DESC'
        with self.tx() as t:
            rows = t.rows(sql, binds, 'gt_batches')
            if rows:
                ids = [r['batch_id'] for r in rows]
                subjects = {}
                for chunk in range(0, len(ids), 200):
                    s_sql, s_binds = _in_list('s', ids[chunk:chunk + 200])
                    for s in t.rows('SELECT * FROM gt_batch_subjects WHERE batch_id IN (%s)' % s_sql, s_binds, 'gt_batch_subjects'):
                        subjects.setdefault(s['batch_id'], []).append(s)
                for r in rows:
                    r['subjects'] = sorted(subjects.get(r['batch_id'], []), key=lambda s: (s['term_no'], s['subject_kind'], s['subject_id']))
        return rows

    def values(self, batch):
        """The raw rows of one batch row: {'points'|'regions'|'related': [...]}, in term and date / rank order."""
        with self.tx() as t:
            if batch['kind'] == 'TIME_SERIES':
                return {'points': t.rows('SELECT * FROM gt_points WHERE batch_id=:b_b ORDER BY term_no, obs_date', {'b_b': batch['batch_id']}, 'gt_points')}
            if batch['kind'] == 'GEO':
                return {'regions': t.rows('SELECT * FROM gt_regions WHERE batch_id=:b_b ORDER BY term_no, region_key', {'b_b': batch['batch_id']}, 'gt_regions')}
            return {'related': t.rows('SELECT * FROM gt_related WHERE batch_id=:b_b ORDER BY term_no, section, rank_no', {'b_b': batch['batch_id']}, 'gt_related')}

    def related(self, since, sections=('TOP', 'RISING'), kinds=('QUERY', 'TOPIC'), methods=None):
        """Related queries / topics of batches collected on or after `since` (YYYY-MM-DD), for the trend discovery (mz-6b).
        One row per item: batch, method, subject, seed term, text, section, value (int for TOP, raw text for RISING),
        value_text, rank, period and collection, normalization_group."""
        wanted = [k for k, code in (('RELATED_QUERIES', 'QUERY'), ('RELATED_TOPICS', 'TOPIC')) if code in kinds]
        out = []
        for b in self.batches(kinds=wanted, methods=methods):
            if b['collected_on'] < str(since)[:10]:
                continue
            subject = next((s for s in b['subjects'] if s['term_no'] in (0, -1)), None)
            for r in self.values(b)['related']:
                if r['section'] not in sections:
                    continue
                out.append({'batch_id': b['batch_id'], 'method': b['acquisition_method'], 'kind': 'TOPIC' if b['kind'] == 'RELATED_TOPICS' else 'QUERY',
                            'subject_kind': subject['subject_kind'] if subject else None, 'subject_id': subject['subject_id'] if subject else None,
                            'seed_term': b['keywords_json'][r['term_no']], 'text': r['label'], 'section': r['section'], 'rank': r['rank_no'],
                            'value': r['relative_value'] if r['section'] == 'TOP' else r['value_text'], 'value_text': r['value_text'],
                            'breakout': bool(r['breakout']), 'topic_type': r['topic_type'], 'period_start': b['period_start'],
                            'period_end': b['period_end'], 'period_basis': b['period_basis'], 'collected_on': b['collected_on'],
                            'collected_at': b['collected_at'], 'normalization_group': b['normalization_group']})
        return out

    def scorer_batches(self, subject_kind, subject_id, methods=None):
        """TIME_SERIES batches of one subject with that subject's points only, for growth computed inside one batch."""
        out = []
        for b in self.batches(subject_kind, subject_id, kinds=('TIME_SERIES',), methods=methods):
            terms = sorted({s['term_no'] for s in b['subjects'] if s['subject_kind'] == subject_kind and s['subject_id'] == subject_id})
            if terms == [-1] and len(b['keywords_json']) == 1:
                terms = [0]
            if len(terms) != 1 or terms[0] < 0:
                continue  # the subject's term in this batch is not known: no growth from it
            pts = [p for p in self.values(b)['points'] if p['term_no'] == terms[0]]
            out.append({'batch_id': b['batch_id'], 'method': b['acquisition_method'], 'keyword': b['keywords_json'][terms[0]],
                        'keywords': b['keywords_json'], 'resolution': b['resolution'], 'normalization': b['normalization'],
                        'normalization_group': b['normalization_group'], 'period_code': b['period_code'], 'period_start': b['period_start'],
                        'period_end': b['period_end'], 'collected_on': b['collected_on'], 'collected_at': b['collected_at'],
                        'geo': b['geo'], 'quality_state': b['quality_state'], 'solo': len(b['keywords_json']) == 1,
                        'term_quality': next((q for q in (b['quality_json'] or {}).get('terms', []) if q.get('term_no') == terms[0]), None),
                        'points': [{'date': p['obs_date'], 'state': p['value_state'], 'value': p['relative_value'],
                                    'value_text': p['value_text'], 'partial': bool(p['is_partial'])} for p in pts]})
        return out

    def load_summary(self, limit=50):
        with self.tx() as t:
            counts = t.rows('SELECT acquisition_method, outcome, status, count(*) n FROM gt_loads GROUP BY acquisition_method, outcome, status')
            recent = t.rows('SELECT * FROM gt_loads ORDER BY loaded_at DESC' + t.limit(limit), table='gt_loads')
        return {'counts': [{k: (int(v) if k == 'n' else v) for k, v in r.items()} for r in counts],
                'recent': [{k: r[k] for k in ('load_id', 'batch_id', 'acquisition_method', 'origin_ref', 'outcome', 'status', 'loaded_at', 'withdrawn_at')}
                           for r in recent]}

    def events(self, limit=100, scopes=None):
        with self.tx() as t:
            if scopes:
                s_sql, binds = _in_list('s', list(scopes))
                return t.rows('SELECT * FROM gt_events WHERE scope IN (%s) ORDER BY occurred_at DESC' % s_sql + t.limit(limit), binds, 'gt_events')
            return t.rows('SELECT * FROM gt_events ORDER BY occurred_at DESC' + t.limit(limit), table='gt_events')

    def counts(self):
        out = {}
        with self.tx() as t:
            for spec in TABLES:
                out[spec.name] = int(t.scalar('SELECT count(*) n FROM %s' % spec.name) or 0)
        return out

    # stitching ---------------------------------------------------------------------------------------------------

    def save_stitch(self, food_id, keyword, geo, chunk_ids, reference_id, result, period=(None, None)):
        """Store one stitch attempt (success or failure) once per exact input; returns the stitch_id."""
        from .gt_stitch import METHOD
        input_hash = hashlib.sha256(canonical_json({'food': food_id, 'keyword': keyword, 'geo': geo, 'chunks': sorted(chunk_ids),
                                                    'reference': reference_id, 'method': METHOD}).encode('utf-8')).hexdigest()
        with self.tx() as t:
            prior = t.one('SELECT stitch_id FROM gt_stitch_runs WHERE input_hash=:b_h', {'b_h': input_hash}, 'gt_stitch_runs')
            if prior:
                return prior['stitch_id'], False
            stitch_id = new_id('GTS')
            t.insert('gt_stitch_runs', dict(stitch_id=stitch_id, input_hash=input_hash, food_id=food_id, keyword=keyword[:1000], geo=geo,
                                            period_start=period[0], period_end=period[1], method=METHOD, status=result['status'],
                                            failure_reason=result['reason'], chunk_batch_ids_json=list(chunk_ids),
                                            reference_batch_id=reference_id, metrics_json=result['metrics'], created_at=self.now()))
            t.many('gt_stitched_points', [dict(stitch_id=stitch_id, obs_date=p['date'], estimated_value=p['value'],
                                               value_state=p['state'], windows=p['windows']) for p in result['points']])
            self.event(t, 'STITCH', 'STITCH_' + result['status'], subject=food_id, detail={'stitch_id': stitch_id, 'reason': result['reason']})
        return stitch_id, True

    def stitches(self, food_id):
        with self.tx() as t:
            runs = t.rows('SELECT * FROM gt_stitch_runs WHERE food_id=:b_f ORDER BY created_at DESC', {'b_f': food_id}, 'gt_stitch_runs')
            for r in runs:
                if r['status'] == 'SUCCEEDED':
                    r['points'] = t.rows('SELECT obs_date, estimated_value, value_state, windows FROM gt_stitched_points WHERE stitch_id=:b_s '
                                         'ORDER BY obs_date', {'b_s': r['stitch_id']}, 'gt_stitched_points')
        return runs

    # adapters ----------------------------------------------------------------------------------------------------

    def adapter_state(self, adapter):
        with self.tx() as t:
            return t.one('SELECT * FROM gt_adapter_state WHERE adapter=:b_a', {'b_a': adapter}, 'gt_adapter_state')

    def adapter_states(self):
        with self.tx() as t:
            return t.rows('SELECT * FROM gt_adapter_state ORDER BY adapter', table='gt_adapter_state')

    def set_circuit(self, adapter, circuit, reason, actor):
        now = self.now()
        with self.tx() as t:
            row = t.one('SELECT adapter FROM gt_adapter_state WHERE adapter=:b_a', {'b_a': adapter}, 'gt_adapter_state')
            changes = dict(circuit=circuit, opened_at=now if circuit == 'OPEN' else None, reason=reason[:1000], updated_at=now,
                           updated_by=actor[:1000])
            if row:
                t.update('gt_adapter_state', {'adapter': adapter}, changes)
            else:
                t.insert('gt_adapter_state', dict(changes, adapter=adapter, last_request_at=None, request_day=now.date().isoformat(),
                                                  requests_today=0))
            self.event(t, 'CIRCUIT', 'CIRCUIT_' + circuit, subject=adapter, adapter=adapter, detail={'reason': reason, 'by': actor})

    def count_request(self, adapter, now):
        """One request about to be sent by an adapter: counted per UTC day before it leaves (budget check in gt_adapters)."""
        day = now.date().isoformat()
        with self.tx() as t:
            row = t.one('SELECT * FROM gt_adapter_state WHERE adapter=:b_a', {'b_a': adapter}, 'gt_adapter_state')
            if row:
                used = row['requests_today'] + 1 if row['request_day'] == day else 1
                t.update('gt_adapter_state', {'adapter': adapter}, dict(request_day=day, requests_today=used, last_request_at=now, updated_at=now))
            else:
                t.insert('gt_adapter_state', dict(adapter=adapter, circuit='CLOSED', opened_at=None, reason=None, last_request_at=now,
                                                  request_day=day, requests_today=1, updated_at=now, updated_by='gt_jobs'))

    # suggestions -------------------------------------------------------------------------------------------------

    def suggest(self, items):
        """Upsert related labels that name no known food. items: [{'label','source_keyword','source_food_id','section','batch_id',
        'collected_on'}]. A DISMISSED or SUBMITTED suggestion keeps its status."""
        now, made = self.now(), 0
        with self.tx() as t:
            for it in items:
                key = label_key(it['label'])
                row = t.one('SELECT * FROM gt_suggestions WHERE suggestion_key=:b_k', {'b_k': key}, 'gt_suggestions')
                if row is None:
                    t.insert('gt_suggestions', dict(suggestion_key=key, label=it['label'][:1000], source_keyword=it['source_keyword'][:1000],
                                                    source_food_id=it.get('source_food_id'), section=it['section'], first_batch_id=it['batch_id'],
                                                    last_batch_id=it['batch_id'], times_seen=1, first_seen_on=it['collected_on'],
                                                    last_seen_on=it['collected_on'], status='SUGGESTED', candidate_ref=None, updated_at=now,
                                                    updated_by=None))
                    made += 1
                elif row['last_batch_id'] != it['batch_id'] and it['collected_on'] >= row['last_seen_on']:
                    t.update('gt_suggestions', {'suggestion_key': key}, dict(last_batch_id=it['batch_id'], times_seen=row['times_seen'] + 1,
                                                                            last_seen_on=it['collected_on'], updated_at=now,
                                                                            section='RISING' if 'RISING' in (row['section'], it['section']) else 'TOP'))
        return made

    def suggestions(self, status='SUGGESTED', limit=100):
        with self.tx() as t:
            return t.rows('SELECT * FROM gt_suggestions WHERE status=:b_s ORDER BY last_seen_on DESC, times_seen DESC' + t.limit(limit),
                          {'b_s': status}, 'gt_suggestions')

    def mark_suggestion(self, key, status, actor, candidate_ref=None):
        with self.tx() as t:
            row = t.one('SELECT status FROM gt_suggestions WHERE suggestion_key=:b_k', {'b_k': key}, 'gt_suggestions')
            if row is None:
                return False
            t.update('gt_suggestions', {'suggestion_key': key}, dict(status=status, candidate_ref=candidate_ref, updated_at=self.now(),
                                                                    updated_by=actor[:1000]))
            self.event(t, 'SUGGESTION', status, subject=key, detail={'candidate_ref': candidate_ref, 'by': actor})
        return True


# ---------------------------------------------------------------- CLI

def food_names(foods_rows):
    """{food_id: [canonical name, aliases...]}: rows of FoodAnalytics.foods() (ACTIVE, 'aliases' texts) or of the admin food
    service (status, approved_aliases)."""
    out = {}
    for f in foods_rows:
        if f.get('status', 'ACTIVE') != 'ACTIVE':
            continue
        aliases = f.get('aliases') if f.get('aliases') is not None else [a.get('surface_form') for a in f.get('approved_aliases') or []]
        out[f['food_id']] = [f['canonical_name']] + [a for a in aliases or [] if a]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description='GT-PIPELINE gt_* tables: migrate, load the admin CSV imports, status (no request to Google)')
    parser.add_argument('--store', choices=('oracle-production', 'oracle-test'), required=True)
    parser.add_argument('--migrate', action='store_true')
    parser.add_argument('--sync-csv', action='store_true', help='load data/google_trends/explore/GTX_*.json into gt_* (idempotent)')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--csv-dir', default=None)
    args = parser.parse_args(argv)
    from .runtime_storage import select
    env = dict(os.environ)
    repo = select(args.store, env)
    store = GtStore(repo.db, environ=env)
    out = {}
    try:
        if args.migrate:
            out['migrate'] = store.migrate()
        if args.sync_csv:
            from .trends_explore import RECORD_DIR, FileTrendsExploreStore
            if not store.ready():
                raise SystemExit('gt schema missing: run --migrate first')
            try:
                names = foods_from_repo(repo)
            except Exception:  # names only check the term -> food alignment; a plan's order still applies
                names = {}
            out['sync_csv'] = store.sync_csv(FileTrendsExploreStore(args.csv_dir or env.get('TRENDS_EXPLORE_IMPORT_DIR') or RECORD_DIR).all(), names)
        if args.status or not (args.migrate or args.sync_csv):
            out['schema_version'] = store.schema_version()
            out['counts'] = store.counts() if store.ready() else None
            out['active_methods'] = list(active_methods(env))
    finally:
        repo.db.close()
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


def foods_from_repo(repo):
    """ACTIVE foods with approved aliases, read through the B8 analytics reader (read only)."""
    from .analytics_reader import TargetAnalyticsStore
    from .analytics_service import FoodAnalytics
    return food_names(FoodAnalytics(TargetAnalyticsStore(repo)).foods())


if __name__ == '__main__':
    raise SystemExit(main())
