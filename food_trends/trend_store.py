"""TREND-UPGRADE-1: storage of the trend tables (trend_schema) on the B6 target (Oracle, or its SQLite stand-in).

Only the trend worker writes these tables, through this class; it never writes a core table (food identity, tracking and
candidates stay with the core runtime, see trend_bridge). Values are converted with target_db.convert, so the SQLite
stand-in refuses what Oracle would refuse. Timestamps are UTC instants (TSTZ in Oracle, ISO text in SQLite), JSON is
canonical, reads return aware datetimes and parsed JSON.
"""
import hashlib
import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from .target_db import ConversionError, IntegrityViolation, canonical_json, convert, iso, utc
from .trend_schema import BY_NAME, MIGRATIONS_TABLE, TABLES, TREND_SCHEMA_VERSION, checksum, ddl
from .target_schema import add_column

TERM_BATCH = 500   # tr_terms rows a term walk holds at once (TrendStore.term_batches); under Oracle's 1,000-item IN list


def new_id(prefix):
    return '%s_%s' % (prefix, uuid.uuid4().hex)


def digest(*parts):
    return hashlib.sha256('\x1f'.join('' if p is None else str(p) for p in parts).encode('utf-8')).hexdigest()


def aware(value):
    if value is None or not isinstance(value, datetime):
        return value
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class Tx:
    """One transaction: named binds, dialect-correct values, dict rows with aware datetimes and parsed JSON."""

    def __init__(self, cur, dialect):
        self.cur, self.dialect = cur, dialect
        self.oracle = dialect == 'oracle'

    def _binds(self, binds):
        out, ts = {}, []
        for k, v in (binds or {}).items():
            if isinstance(v, datetime):
                if self.oracle:
                    out[k] = utc(aware(v))
                    ts.append(k)
                else:
                    out[k] = iso(aware(v))
            else:
                out[k] = v
        return out, tuple(ts)

    def execute(self, sql, binds=None):
        values, ts = self._binds(binds)
        return self.cur.execute(sql, values, ts_binds=ts) if ts else self.cur.execute(sql, values)

    def rows(self, sql, binds=None, table=None):
        values, ts = self._binds(binds)
        if ts:
            cursor = self.cur.execute(sql, values, ts_binds=ts)
            if self.dialect == 'sqlite':
                raw = [dict(r) for r in cursor.fetchall()]
            else:
                names = [d[0].lower() for d in cursor.description]
                raw = [dict(zip(names, r)) for r in cursor.fetchall()]
        else:
            raw = self.cur.rows(sql, values)
        return [self._read(r, table) for r in raw]

    def one(self, sql, binds=None, table=None):
        found = self.rows(sql, binds, table)
        return found[0] if found else None

    def scalar(self, sql, binds=None):
        found = self.rows(sql, binds)
        return next(iter(found[0].values())) if found else None

    def _read(self, row, table):
        spec = BY_NAME.get(table) if table else None
        out = {}
        for k, v in row.items():
            if hasattr(v, 'read'):
                v = v.read()
            column = next((c for c in spec.columns if c.name == k), None) if spec else None
            kind = column.kind if column else None
            if v is not None and kind == 'ts':
                v = aware(v) if isinstance(v, datetime) else utc(v)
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

    def _run(self, sql, values):
        ts = tuple(k for k, v in values.items() if self.oracle and isinstance(v, datetime))
        return self.cur.execute(sql, values, ts_binds=ts) if ts else self.cur.execute(sql, values)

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

    def insert_ignore(self, table, row):
        """Insert unless the primary key or a unique key already exists. Returns True when inserted."""
        from .target_db import UniqueViolation
        try:
            if self.oracle:
                self.execute('SAVEPOINT tr_ins')
            self.insert(table, row)
            return True
        except Exception as exc:  # the driver error is mapped by the transaction; here only a duplicate is expected
            if _is_unique(exc):
                if self.oracle:
                    self.execute('ROLLBACK TO SAVEPOINT tr_ins')
                return False
            raise

    def limit(self, n):
        return ' FETCH FIRST %d ROWS ONLY' % int(n) if self.oracle else ' LIMIT %d' % int(n)


def _is_unique(exc):
    text = str(exc)
    return 'UNIQUE' in text or 'ORA-00001' in text or 'unique' in text.lower() and 'constraint' in text.lower()


class TrendStore:
    def __init__(self, db, clock=None):
        self.db = db
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def now(self):
        return aware(self.clock())

    @property
    def dialect(self):
        return self.db.dialect

    @contextmanager
    def tx(self):
        with self.db.transaction() as cur:
            yield Tx(cur, self.db.dialect)

    def term_batches(self, where=None, binds=None, size=None):
        """tr_terms rows (parsed, `SELECT *`) in term_id order, `size` at a time, each batch read in its own transaction that
        is closed before the batch is yielded (the caller may write in between).

        For the steps that walk every term: one full read holds the whole table as Python objects, about 21 KB a term with
        the parsed discovery_parts_json (read-only profile 2026-12-08: 15,326 terms, +321 MiB), and tr_terms only grows, so
        the trend worker's peak grew with it. A batch keeps that bounded. `where` (with its `binds`) is checked again on
        every batch, so a row that left the condition after the id list was read is skipped."""
        size = size or TERM_BATCH
        cond = ' WHERE ' + where if where else ''
        with self.tx() as t:
            ids = [r['term_id'] for r in t.rows('SELECT term_id FROM tr_terms' + cond + ' ORDER BY term_id', binds)]
        for start in range(0, len(ids), size):
            marks = {'b_tb%d' % n: v for n, v in enumerate(ids[start:start + size])}
            sql = 'SELECT * FROM tr_terms WHERE term_id IN (%s)' % ','.join(':' + k for k in marks)
            with self.tx() as t:
                rows = t.rows(sql + (' AND (%s)' % where if where else '') + ' ORDER BY term_id', dict(binds or {}, **marks), 'tr_terms')
            yield rows

    # schema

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
            if current > TREND_SCHEMA_VERSION:
                raise IntegrityViolation('trend_schema_newer_than_application')
            if current == TREND_SCHEMA_VERSION:
                recorded = t.scalar('SELECT checksum c FROM %s WHERE version=:b_v' % MIGRATIONS_TABLE, {'b_v': current})
                if recorded != checksum(self.db.dialect):
                    raise IntegrityViolation('trend_schema_checksum_mismatch')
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
                      {'b_v': TREND_SCHEMA_VERSION, 'b_c': checksum(self.db.dialect), 'b_t': self.now()})
        return {'version': TREND_SCHEMA_VERSION, 'created_objects': created, 'applied': list(range(current + 1, TREND_SCHEMA_VERSION + 1))}

    def ready(self):
        try:
            return self.schema_version() == TREND_SCHEMA_VERSION
        except Exception:
            return False

    # events and settings

    def event(self, t, subject_kind, subject_id, action, actor, reason, from_state=None, to_state=None, details=None):
        t.insert('tr_events', dict(event_id=new_id('TREV'), subject_kind=subject_kind, subject_id=subject_id, action=action,
                                   from_state=from_state, to_state=to_state, actor_ref=actor[:1000], reason=reason[:1000],
                                   occurred_at=self.now(), details_json=details or {}))
