"""FS-ORACLE-1: 식품안전나라 I1250(품목제조보고)·C002(원재료) in Oracle, the system of record for the app's public data.

Pipeline: 식품안전나라 OpenAPI -> ProviderClient (paged, CHNG_DT incremental, retries, daily budget) -> PublicDataStore
(fs_* tables of public_data_schema: raw rows with history, normalized products/makers/food types/ingredients, FOOD_ID
links) -> the app API (read-only transactions) -> the frontend. Users never cause a provider call: only the automatic
loop on the server (sync_due) and an operator's explicit command (python -m food_trends.public_data --sync) fetch.

Scope is the approved foods: each food's canonical name and active aliases are searched by product name (PRDLST_NM)
in both services, every page, and the two results are joined on 품목제조보고번호 (PRDLST_REPORT_NO, kept as text). The
provider's full datasets (about 1.09 million rows each on 2026-12-07) are NOT mirrored; fs_food_sync keeps the provider's
total for every searched name so coverage is always stated against it.

Idempotence: a source row is identified by (service, report_no) and compared by the SHA-256 of its canonical JSON; an
unchanged row is only marked seen, a changed row moves its previous version to fs_source_row_history. A product is
rebuilt only when its content hash changes. Running the same sync twice writes no new product, ingredient or link.
"""
import argparse
import hashlib
import inspect
import json
import os
import re
import sys
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

from . import foodsafety
from .public_data_schema import BY_NAME, MIGRATIONS_TABLE, PUBLIC_DATA_SCHEMA_VERSION, TABLES, checksum, ddl
from .target_db import IntegrityViolation, TargetError, UniqueViolation, canonical_json, convert, utc

KST = timezone(timedelta(hours=9))
I1250, C002, LEGACY = foodsafety.SERVICE_PRODUCTS, foodsafety.SERVICE_MATERIALS, 'LEGACY'
PARSE_VERSION = 'fs-parse-v1'
RULE_VERSION = 'fs-ingredient-rules-v2'   # foodsafety.canonical_ingredient + INGREDIENT_STOPWORDS of this commit
# v2 (2026-12-07): nested brackets removed whole, '…알칼리제' is an additive, '메밀…' is 메밀 (not 밀가루); rebuild relabels
MATCH_VERSION = 'fs-match-v2'             # foodsafety.match_kind of this commit (name, aliases, food type)
FULL_EVERY = timedelta(days=7)            # a full re-search per food at least weekly (renames, removals, totals)
MAX_INCREMENTAL_DAYS = 6                  # the provider refuses a CHNG_DT window over 7 days (ERROR-303)
INTERRUPTED_AFTER = timedelta(hours=6)    # a RUNNING run this old was cut off (the longest budget run is far shorter)
PROVIDER_LIMIT_CODES = ('INFO-300', 'ERROR-503', 'INFO-320')
TRANSIENT_CODES = ('ERROR-500',)
CHUNK = 500
WATER = {'정제수', '물', '정제수(물)', '먹는물', '해양심층수'}
COMPOSITE_LABELS = {'과자', '과자류', '곡류가공품', '기타가공품', '당류가공품', '기타농산가공품', '전분가공품', '식용유지류',
                    '식용유지가공품', '기타식용유지', '고형차', '빵류', '떡류', '캔디류', '초콜릿가공품', '준초콜릿', '잼류',
                    '복합조미식품', '기타수산물가공품', '기타식육가공품', '과.채가공품', '땅콩또는견과류가공품', '소스', '소스류'}


class ProviderError(Exception):
    """식품안전나라 refused or failed a request; .kind is a code (no key, no URL)."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


class BudgetExhausted(ProviderError):
    def __init__(self):
        super().__init__('daily_budget_exhausted')


# ---------------------------------------------------------------- normalization

def _blank(value):
    text = '' if value is None else str(value).strip()
    return text or None


def ymd(value):
    s = re.sub(r'\D', '', str(value or ''))
    return '%s-%s-%s' % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else None


def production_flag(value):
    ended = foodsafety_production_ended(value)
    return None if ended is None else ('Y' if ended else 'N')


def foodsafety_production_ended(value):
    """I1250 PRODUCTION(생산종료여부): '예' -> True (production ended), '아니오' -> False, anything else -> None."""
    text = str(value or '').strip().upper()
    if text in ('예', 'Y', 'YES'):
        return True
    if text in ('아니오', '아니요', 'N', 'NO'):
        return False
    return None


def payload_hash(row):
    return hashlib.sha256(canonical_json(row).encode('utf-8')).hexdigest()


def _outer(segment):
    """('base without any bracket', 'contents of top-level brackets joined by ;') with nesting respected."""
    base, details, depth, buf = [], [], 0, ''
    for ch in segment:
        if ch in '([':
            if depth == 0:
                buf = ''
            else:
                buf += ch
            depth += 1
        elif ch in ')]' and depth:
            depth -= 1
            if depth == 0:
                details.append(buf)
            else:
                buf += ch
        elif depth:
            buf += ch
        else:
            base.append(ch)
    if depth and buf:
        details.append(buf)  # an unclosed bracket keeps its text as detail
    return ''.join(base), ';'.join(d for d in details if d)


def normalize_segment(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFC', str(text or '')))


def classify_ingredient(segment):
    """(kind, rule_group) for one normalized label segment, by the rules of foodsafety.canonical_ingredient."""
    base, _ = _outer(segment)
    if not base:
        return 'INGREDIENT', None
    if base in WATER:
        return 'WATER', None
    if base in COMPOSITE_LABELS:
        return 'COMPOSITE_LABEL', None
    group = foodsafety.canonical_ingredient(segment)
    if group is None:
        return 'ADDITIVE', None
    return 'INGREDIENT', group


def parse_ingredients(raw, order=None):
    """Label text -> [{position, raw_segment, normalized, base, detail, order_no}] in label order.

    Commas inside brackets do not split ('콩기름(대두유), 물엿' -> 2 segments). RAWMTRL_ORDNO is a comma list aligned
    with the segments; order_no is set only when the two counts agree (they did for all 1,637 rows profiled)."""
    segments = foodsafety.split_ingredients(raw)
    orders = [o.strip() for o in str(order or '').split(',') if o.strip()]
    aligned = len(orders) == len(segments) and all(o.isdigit() for o in orders)
    out = []
    for i, seg in enumerate(segments, 1):
        norm = normalize_segment(seg)
        if not norm:
            continue
        base, detail = _outer(norm)
        out.append({'position': len(out) + 1, 'raw_segment': seg.strip(), 'normalized': norm, 'base': base or norm,
                    'detail': detail or None, 'order_no': int(orders[i - 1]) if aligned else None})
    return out


def product_from_rows(report_no, i1250=None, c002=None, legacy=None, api_origin='live_api'):
    """One fs_products row from the provider rows (I1250 wins for product fields, C002 for raw materials) or, when
    neither exists yet, from the earlier file cache's projection (origin legacy_cache)."""
    i, c, l = i1250 or {}, c002 or {}, legacy or {}
    api = bool(i1250 or c002)
    first = lambda *values: next((v for v in (_blank(x) for x in values) if v), None)  # noqa: E731
    reported = ymd(first(i.get('PRMS_DT'), c.get('PRMS_DT'), None if api else l.get('permitted_on')))
    raw = first(c.get('RAWMTRL_NM'), None if c002 else l.get('raw_materials'))
    product = {
        'report_no': report_no,
        'product_name': first(i.get('PRDLST_NM'), c.get('PRDLST_NM'), None if api else l.get('name')),
        'maker_name': first(i.get('BSSH_NM'), c.get('BSSH_NM'), None if api else l.get('maker')),
        'license_no': first(i.get('LCNS_NO'), c.get('LCNS_NO')),
        'food_type_name': first(i.get('PRDLST_DCNM'), c.get('PRDLST_DCNM'), None if api else l.get('food_type')),
        'reported_on': reported, 'reported_month': reported[:7] if reported else None,
        'last_updated_on': ymd(first(i.get('LAST_UPDT_DTM'), c.get('CHNG_DT'))),
        'production_ended': production_flag(i.get('PRODUCTION')),
        'industry': first(i.get('INDUTY_CD_NM')), 'shelf_life': first(i.get('POG_DAYCNT')),
        'quality_keep_days': first(i.get('QLITY_MNTNC_TMLMT_DAYCNT')),
        'usage_text': first(i.get('USAGE'), None if api else l.get('usage')), 'purpose_text': first(i.get('PRPOS')),
        'product_form': first(i.get('DISPOS')), 'packaging': first(i.get('FRMLC_MTRQLT')),
        'high_cal_low_nutrition': first(i.get('HIENG_LNTRT_DVS_NM')), 'child_certified': first(i.get('CHILD_CRTFC_YN')),
        'domestic_export': first(i.get('ETQTY_XPORT_PRDLST_YN'), c.get('ETQTY_XPORT_PRDLST_YN')),
        'raw_materials_text': raw, 'raw_materials_order': first(c.get('RAWMTRL_ORDNO')),
        'has_i1250': int(bool(i1250)), 'has_c002': int(bool(c002)), 'origin': api_origin if api else 'legacy_cache',
    }
    product['content_hash'] = payload_hash(product)
    return product


def pseudo_rows(legacy):
    """The earlier cache's product projection back to the I1250/C002 field names build_report reads (no new value)."""
    no = legacy['report_no']
    i = {'PRDLST_REPORT_NO': no, 'PRDLST_NM': legacy.get('name'), 'BSSH_NM': legacy.get('maker'),
         'PRDLST_DCNM': legacy.get('food_type'), 'PRMS_DT': legacy.get('permitted_on'), 'USAGE': legacy.get('usage')}
    c = dict(i, RAWMTRL_NM=legacy.get('raw_materials')) if legacy.get('raw_materials') else None
    c and c.pop('USAGE')
    return i, c


def _id(prefix, text):
    return prefix + hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]


# ---------------------------------------------------------------- provider

class ProviderClient:
    """식품안전나라 OpenAPI, paged by 1,000 rows. Every HTTP attempt is one request against the budget; transient failures
    (network, HTTP 5xx, ERROR-500) are retried twice with a pause; the provider's call limits stop the run."""

    def __init__(self, keys, fetch_json=None, sleep=time.sleep, timeout=30, retries=2, budget=None, pauses=(3, 10)):
        self.keys, self.fetch_json, self.sleep = keys, fetch_json or foodsafety._http_get_json, sleep
        self.timeout, self.retries, self.budget, self.pauses = timeout, retries, budget, pauses
        self.requests = 0
        self.log = []

    def _get(self, service, start, end, filters):
        key = self.keys.get(service)
        if not key:
            raise ProviderError('missing_key')
        url = '%s/%s/%s/json/%d/%d/%s' % (foodsafety.BASE_URL, quote(key, safe=''), service, start, end,
                                          '&'.join('%s=%s' % (k, quote(v, safe='')) for k, v in filters))
        last = None
        for attempt in range(self.retries + 1):
            if self.budget is not None:
                self.budget.take()
            self.requests += 1
            started = time.monotonic()
            try:
                data = self.fetch_json(url, self.timeout)
            except HTTPError as exc:
                last = 'http_%d' % exc.code
                if exc.code < 500:
                    raise ProviderError(last) from None
            except OSError:  # URLError, timeouts and resets
                last = 'connection'
            except ValueError:
                last = 'not_json'
            else:
                body = data.get(service) if isinstance(data, dict) else None
                code = ((body or {}).get('RESULT') or (data.get('RESULT') if isinstance(data, dict) else None) or {}).get('CODE')
                self.log.append({'service': service, 'start': start, 'code': code, 'ms': int((time.monotonic() - started) * 1000)})
                if code == foodsafety.CODE_NO_DATA:
                    return 0, []
                if code == foodsafety.CODE_OK and isinstance(body, dict):
                    return int(body.get('total_count') or 0), body.get('row') or []
                if code in PROVIDER_LIMIT_CODES:
                    raise ProviderError('provider_limit:' + code)
                if code not in TRANSIENT_CODES:
                    raise ProviderError('provider_code:%s' % code)
                last = 'provider_code:%s' % code
            if attempt < self.retries:
                self.sleep(self.pauses[min(attempt, len(self.pauses) - 1)])
        raise ProviderError(last or 'unknown')

    def search(self, service, name, since=None, max_rows=20000):
        """Every row whose product name contains `name` (changed on or after `since`, YYYYMMDD, when given)."""
        filters = [('PRDLST_NM', name)] + ([('CHNG_DT', since)] if since else [])
        rows, start, total = [], 1, None
        while True:
            end = start + foodsafety.PAGE_SIZE - 1 if total is None else min(start + foodsafety.PAGE_SIZE - 1, total)
            total, chunk = self._get(service, start, min(end, max_rows), filters)
            rows.extend(chunk)
            start = end + 1
            if not chunk or start > min(total, max_rows):
                return rows, total


class Budget:
    """The day's request budget shared with the other 식품안전나라 calls through the existing ledger file (day + count)."""

    def __init__(self, limit, used=0, on_take=None):
        self.limit, self.used, self.on_take = limit, used, on_take

    def take(self):
        if self.used >= self.limit:
            raise BudgetExhausted()
        self.used += 1
        if self.on_take is not None:  # counted before the request goes out: a process stopped mid-run cannot lose it
            self.on_take(self.used)

    @property
    def left(self):
        return max(0, self.limit - self.used)


def read_ledger(path, day):
    try:
        state = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return 0
    return int(state.get('requests', 0)) if state.get('day') == day else 0


def write_ledger(path, day, used):
    """Atomic rewrite that keeps the file's owner and mode: the collector (an unprivileged account) and the other
    식품안전나라 callers write the same file in place, so an operator's one-off run as root must not take it over."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps({'day': day, 'requests': used}), encoding='utf-8')
    try:
        st = p.stat() if p.exists() else p.parent.stat()
        os.chmod(tmp, (st.st_mode & 0o666) if p.exists() else 0o644)
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            os.chown(tmp, st.st_uid, st.st_gid)
    except OSError:
        pass
    tmp.replace(p)


def ledger_writer(path, day):
    """Budget.on_take for a ledger file: every request is written as it is taken (a failed write is retried at the next
    request and by the final write of the run)."""
    def write(used):
        try:
            write_ledger(path, day, used)
        except OSError:
            pass
    return write


# ---------------------------------------------------------------- store

class PublicDataStore:
    """The fs_* tables on one target (Oracle or the SQLite stand-in). Created only by migrate(), never by a constructor."""

    def __init__(self, db, clock=None, run_suffix=None, origin='live_api'):
        if origin not in ('live_api', 'mock'):
            raise ValueError('origin must be live_api or mock')
        self.db, self.origin = db, origin    # origin of the provider rows this store writes (mock only for the mock server)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.run_suffix = run_suffix or (lambda: uuid.uuid4().hex[:8])   # fixed only by the mock server (stable examples)

    @property
    def oracle(self):
        return self.db.dialect == 'oracle'

    def now(self):
        return utc(self.clock())

    # schema ---------------------------------------------------------

    def _exists(self, tx, name):
        if self.oracle:
            return bool(tx.scalar('SELECT count(*) FROM user_objects WHERE object_name=UPPER(:b_name)', {'b_name': name}))
        return bool(tx.scalar('SELECT count(*) FROM sqlite_master WHERE lower(name)=lower(:b_name)', {'b_name': name}))

    def migrate(self):
        """Create what is missing (resumable: Oracle DDL auto-commits), then record the version. Needs the core schema."""
        from .target_schema import add_column
        with self.db.transaction() as tx:
            if not self._exists(tx, 'food_entities'):
                raise TargetError('core_target_schema_missing')
            if not self._exists(tx, MIGRATIONS_TABLE):
                tx.execute('CREATE TABLE %s (version %s PRIMARY KEY, checksum %s NOT NULL, applied_at %s NOT NULL)' % (
                    (MIGRATIONS_TABLE,) + (('NUMBER(10)', 'VARCHAR2(64 CHAR)', 'TIMESTAMP(6) WITH TIME ZONE') if self.oracle
                                           else ('INTEGER', 'TEXT', 'TEXT'))))
            current = tx.scalar('SELECT max(version) FROM %s' % MIGRATIONS_TABLE) or 0
            if current > PUBLIC_DATA_SCHEMA_VERSION:
                raise IntegrityViolation('public_data_schema_newer_than_application')
            if current == PUBLIC_DATA_SCHEMA_VERSION:
                recorded = tx.scalar('SELECT checksum FROM %s WHERE version=:b_v' % MIGRATIONS_TABLE, {'b_v': current})
                if recorded != checksum(self.db.dialect):
                    raise IntegrityViolation('public_data_schema_checksum_mismatch')
                return {'version': current, 'applied': [], 'created_objects': 0}
            created = 0
            for statement in ddl(self.db.dialect):
                words = statement.split()
                name = words[2] if words[1] in ('TABLE', 'INDEX') else words[3]
                if not self._exists(tx, name):
                    tx.execute(statement)
                    created += 1
            for spec in TABLES:
                if self.oracle:
                    present = {r['column_name'] for r in tx.rows('SELECT column_name FROM user_tab_columns WHERE table_name=UPPER(:b_t)', {'b_t': spec.name})}
                else:
                    present = {r['name'].upper() for r in tx.rows('PRAGMA table_info(%s)' % spec.name)}
                for column in spec.columns:
                    if column.name.upper() not in present:
                        tx.execute(add_column(self.db.dialect, spec.name, column))
                        created += 1
            stamp = self.now() if self.oracle else self.now().isoformat(timespec='microseconds')
            tx.execute('INSERT INTO %s VALUES (:b_v,:b_c,:b_t)' % MIGRATIONS_TABLE,
                       {'b_v': PUBLIC_DATA_SCHEMA_VERSION, 'b_c': checksum(self.db.dialect), 'b_t': stamp},
                       ts_binds=('b_t',) if self.oracle else ())
        return {'version': PUBLIC_DATA_SCHEMA_VERSION, 'applied': list(range(current + 1, PUBLIC_DATA_SCHEMA_VERSION + 1)),
                'created_objects': created}

    def schema_version(self, tx=None):
        if tx is None:
            with self.db.transaction() as tx:
                return self.schema_version(tx)
        if not self._exists(tx, MIGRATIONS_TABLE):
            return 0
        return tx.scalar('SELECT max(version) FROM %s' % MIGRATIONS_TABLE) or 0

    def ready(self, tx=None):
        try:
            return self.schema_version(tx) == PUBLIC_DATA_SCHEMA_VERSION
        except TargetError:
            return False

    # generic rows ---------------------------------------------------

    def _binds(self, table, row, names=None):
        spec = BY_NAME[table]
        cols = [c for c in spec.columns if names is None or c.name in names]
        return {'b_' + c.name: convert(c, row.get(c.name), self.db.dialect) for c in cols}

    def _ts(self, table, names):
        spec = BY_NAME[table]
        return tuple('b_' + n for n in names if self.oracle and spec.column(n).kind == 'ts')

    def _insert(self, tx, table, row):
        cols = [c.name for c in BY_NAME[table].columns]
        tx.execute('INSERT INTO %s (%s) VALUES (%s)' % (table, ','.join(cols), ','.join(':b_' + c for c in cols)),
                   self._binds(table, row), ts_binds=self._ts(table, cols))

    def _update(self, tx, table, row, names):
        spec = BY_NAME[table]
        sql = 'UPDATE %s SET %s WHERE %s' % (table, ','.join('%s=:b_%s' % (n, n) for n in names),
                                            ' AND '.join('%s=:k_%s' % (k, k) for k in spec.pk))
        binds = self._binds(table, row, names)
        binds.update({'k_' + k: convert(spec.column(k), row[k], self.db.dialect) for k in spec.pk})
        return tx.execute(sql, binds, ts_binds=self._ts(table, names)).rowcount

    def _in_chunks(self, tx, sql, column, values, binds=None):
        """rows of `sql` (with {in} for 'column IN (...)') over values in chunks; portable and bounded."""
        out, values = [], list(values)
        for i in range(0, len(values), CHUNK):
            part = values[i:i + CHUNK]
            names = {'v%d' % n: v for n, v in enumerate(part)}
            clause = '%s IN (%s)' % (column, ','.join(':' + n for n in names))
            out += tx.rows(sql.format(**{'in': clause}), dict(binds or {}, **names))
        return out

    @staticmethod
    def _text(value):
        return value.read() if hasattr(value, 'read') else value

    # runs -----------------------------------------------------------

    def start_run(self, kind, trigger):
        run_id = 'FSRUN_%s_%s' % (self.now().strftime('%Y%m%dT%H%M%SZ'), self.run_suffix())
        with self.db.transaction() as tx:
            self._insert(tx, 'fs_collection_runs', {'run_id': run_id, 'run_kind': kind, 'trigger_kind': trigger, 'started_at': self.now(),
                                                    'status': 'RUNNING', 'requests': 0, 'rows_fetched': 0, 'products_new': 0,
                                                    'products_changed': 0, 'products_unchanged': 0, 'details_json': {}})
        return run_id

    def finish_run(self, run_id, status, counters, details, error_kind=None):
        row = {'run_id': run_id, 'finished_at': self.now(), 'status': status, 'error_kind': error_kind, 'details_json': details,
               **{k: int(counters.get(k, 0)) for k in ('requests', 'rows_fetched', 'products_new', 'products_changed', 'products_unchanged')}}
        with self.db.transaction() as tx:
            self._update(tx, 'fs_collection_runs', row, ['finished_at', 'status', 'error_kind', 'details_json', 'requests', 'rows_fetched',
                                                         'products_new', 'products_changed', 'products_unchanged'])

    def close_interrupted_runs(self, now=None):
        """A run still RUNNING INTERRUPTED_AFTER after it started was cut off (process stopped, server restarted): it is
        marked FAILED ('interrupted') so the history does not show it running forever. The foods it committed stay (one
        transaction per food); the others had no success that day and the next pass searches them again."""
        now = now or self.now()
        with self.db.transaction() as tx:
            cursor = tx.execute("SELECT run_id FROM fs_collection_runs WHERE status='RUNNING' AND started_at < :b_started_at",
                                self._binds('fs_collection_runs', {'started_at': now - INTERRUPTED_AFTER}, ['started_at']),
                                ts_binds=self._ts('fs_collection_runs', ['started_at']))
            ids = [r[0] for r in cursor.fetchall()]
            for run_id in ids:
                self._update(tx, 'fs_collection_runs', {'run_id': run_id, 'finished_at': now, 'status': 'FAILED', 'error_kind': 'interrupted'},
                             ['finished_at', 'status', 'error_kind'])
        return ids

    def relabel_ingredients(self, tx):
        """Every fs_ingredients label (kind, rule_group) recomputed by this RULE_VERSION. Only the labels change: the
        normalized name, the product segments and their order are the label text and stay as they are."""
        changed = []
        for r in tx.rows('SELECT ingredient_id,normalized_name,kind,rule_group,rule_version FROM fs_ingredients ORDER BY ingredient_id'):
            kind, group = classify_ingredient(r['normalized_name'])
            if (kind, group, RULE_VERSION) == (r['kind'], r['rule_group'], r['rule_version']):
                continue
            self._update(tx, 'fs_ingredients', {'ingredient_id': r['ingredient_id'], 'kind': kind, 'rule_group': group,
                                                'rule_version': RULE_VERSION}, ['kind', 'rule_group', 'rule_version'])
            if (kind, group) != (r['kind'], r['rule_group']):
                changed.append({'name': r['normalized_name'], 'from': [r['kind'], r['rule_group']], 'to': [kind, group]})
        return changed

    # apply ----------------------------------------------------------

    def _source_rows(self, tx, report_nos):
        stored = {}
        for r in self._in_chunks(tx, 'SELECT service,report_no,payload_json,payload_hash,origin,version_no,changed_at FROM fs_source_rows WHERE {in}',
                                 'report_no', report_nos):
            r['payload_json'] = _json(r['payload_json'])
            r['changed_at'] = _aware(r['changed_at'])
            stored[(r['service'], r['report_no'])] = r
        return stored

    def _put_source(self, tx, run_id, service, report_no, payload, origin, stored, now, seen):
        h = payload_hash(payload)
        old = stored.get((service, report_no))
        changed_on = re.sub(r'\D', '', str(payload.get('LAST_UPDT_DTM') or payload.get('CHNG_DT') or ''))[:8] or None
        if old is None:
            self._insert(tx, 'fs_source_rows', {'service': service, 'report_no': report_no, 'payload_json': payload, 'payload_hash': h,
                                                'origin': origin, 'source_changed_on': changed_on, 'version_no': 1, 'first_seen_at': now,
                                                'last_seen_at': now, 'changed_at': now, 'first_run_id': run_id, 'last_run_id': run_id})
            stored[(service, report_no)] = {'payload_json': payload, 'payload_hash': h, 'version_no': 1, 'origin': origin, 'changed_at': now}
            return 'new'
        if old['payload_hash'] == h:
            seen.append(report_no)
            return 'same'
        self._insert(tx, 'fs_source_row_history', {'service': service, 'report_no': report_no, 'version_no': int(old['version_no']),
                                                   'payload_json': old['payload_json'], 'payload_hash': old['payload_hash'],
                                                   'origin': old['origin'], 'valid_from': old['changed_at'], 'replaced_at': now,
                                                   'replaced_by_run': run_id})
        version = int(old['version_no']) + 1
        self._update(tx, 'fs_source_rows', {'service': service, 'report_no': report_no, 'payload_json': payload, 'payload_hash': h,
                                            'origin': origin, 'source_changed_on': changed_on, 'version_no': version, 'last_seen_at': now,
                                            'changed_at': now, 'last_run_id': run_id},
                     ['payload_json', 'payload_hash', 'origin', 'source_changed_on', 'version_no', 'last_seen_at', 'changed_at', 'last_run_id'])
        stored[(service, report_no)] = {'payload_json': payload, 'payload_hash': h, 'version_no': version, 'origin': origin, 'changed_at': now}
        return 'changed'

    def _mark_seen(self, tx, table, service, report_nos, run_id, now):
        for i in range(0, len(report_nos), CHUNK):
            part = report_nos[i:i + CHUNK]
            names = {'v%d' % n: v for n, v in enumerate(part)}
            where = ('service=:b_service AND ' if service else '') + 'report_no IN (%s)' % ','.join(':' + n for n in names)
            binds = dict(names, b_last_seen_at=convert(BY_NAME[table].column('last_seen_at'), now, self.db.dialect), b_last_run_id=run_id)
            if service:
                binds['b_service'] = service
            tx.execute('UPDATE %s SET last_seen_at=:b_last_seen_at,last_run_id=:b_last_run_id WHERE %s' % (table, where), binds,
                       ts_binds=('b_last_seen_at',) if self.oracle else ())

    def _lookup_caches(self, tx):
        makers = {r['license_no']: r for r in tx.rows('SELECT maker_id,license_no,maker_name,industry FROM fs_makers')}
        types = {r['type_name']: r['food_type_id'] for r in tx.rows('SELECT food_type_id,type_name FROM fs_food_types')}
        ingredients = {r['normalized_name']: r['ingredient_id'] for r in tx.rows('SELECT ingredient_id,normalized_name FROM fs_ingredients')}
        return makers, types, ingredients

    def _maker(self, tx, caches, license_no, name, industry, now):
        if not license_no:
            return None
        makers = caches[0]
        known = makers.get(license_no)
        if known is None:
            row = {'maker_id': 'LCNS_' + license_no, 'license_no': license_no, 'maker_name': name or license_no, 'industry': industry,
                   'first_seen_at': now, 'updated_at': now}
            self._insert(tx, 'fs_makers', row)
            makers[license_no] = row
            return row['maker_id']
        if (name and name != known['maker_name']) or (industry and industry != known.get('industry')):
            known.update(maker_name=name or known['maker_name'], industry=industry or known.get('industry'), updated_at=now)
            self._update(tx, 'fs_makers', known, ['maker_name', 'industry', 'updated_at'])
        return known['maker_id']

    def _food_type(self, tx, caches, name, now):
        if not name:
            return None
        types = caches[1]
        if name not in types:
            types[name] = _id('FT_', name)
            self._insert(tx, 'fs_food_types', {'food_type_id': types[name], 'type_name': name, 'first_seen_at': now})
        return types[name]

    def _ingredients(self, tx, caches, report_no, raw, order, now, replace):
        if replace:
            tx.execute('DELETE FROM fs_product_ingredients WHERE report_no=:b_r', {'b_r': report_no})
        known = caches[2]
        parsed = parse_ingredients(raw, order)
        for item in parsed:
            iid = known.get(item['normalized'])
            if iid is None:
                kind, group = classify_ingredient(item['normalized'])
                iid = _id('ING_', item['normalized'])
                self._insert(tx, 'fs_ingredients', {'ingredient_id': iid, 'normalized_name': item['normalized'], 'display_name': item['raw_segment'],
                                                    'base_name': item['base'], 'detail_text': item['detail'], 'kind': kind, 'rule_group': group,
                                                    'rule_version': RULE_VERSION, 'first_seen_at': now})
                known[item['normalized']] = iid
            self._insert(tx, 'fs_product_ingredients', {'report_no': report_no, 'position': item['position'], 'ingredient_id': iid,
                                                        'raw_segment': item['raw_segment'], 'order_no': item['order_no'],
                                                        'parse_version': PARSE_VERSION})
        return len(parsed)

    def apply(self, tx, run_id, food, names, i_rows, c_rows, *, mode, legacy=None, now=None):
        """Store one food's search result in the caller's transaction. Returns counters. mode FULL revokes this food's links
        to products the full search no longer returned; INCREMENTAL only adds and updates; LEGACY loads the old cache."""
        now = now or self.now()
        counters = {'source_new': 0, 'source_changed': 0, 'source_same': 0, 'products_new': 0, 'products_changed': 0,
                    'products_unchanged': 0, 'links_new': 0, 'links_revoked': 0, 'ingredient_rows': 0}
        fresh = {I1250: {}, C002: {}, LEGACY: {}}
        found_by = {}
        for service, rows in ((I1250, i_rows), (C002, c_rows)):
            for name, row in rows:
                no = _blank(row.get('PRDLST_REPORT_NO'))
                if not no:
                    counters.setdefault('rows_without_report_no', 0)
                    counters['rows_without_report_no'] += 1
                    continue
                fresh[service][no] = row
                found_by.setdefault(no, name)
        for name, product in legacy or ():
            fresh[LEGACY][product['report_no']] = product
            found_by.setdefault(product['report_no'], name)
        report_nos = sorted(found_by)
        stored = self._source_rows(tx, report_nos)
        seen = {I1250: [], C002: [], LEGACY: []}
        for service in (I1250, C002, LEGACY):
            origin = 'legacy_cache' if service == LEGACY else self.origin
            for no, payload in fresh[service].items():
                counters['source_' + self._put_source(tx, run_id, service, no, payload, origin, stored, now, seen[service])] += 1
        for service in (I1250, C002, LEGACY):
            self._mark_seen(tx, 'fs_source_rows', service, seen[service], run_id, now)
        existing = {r['report_no']: r for r in self._in_chunks(
            tx, 'SELECT report_no,content_hash,raw_materials_text FROM fs_products WHERE {in}', 'report_no', report_nos)}
        caches = self._lookup_caches(tx)
        unchanged = []
        for no in report_nos:
            get = lambda s: (stored.get((s, no)) or {}).get('payload_json')  # noqa: E731
            p = product_from_rows(no, get(I1250), get(C002), get(LEGACY), self.origin)
            old = existing.get(no)
            if old is not None and old['content_hash'] == p['content_hash']:
                unchanged.append(no)
                continue
            row = dict(p, maker_id=self._maker(tx, caches, p['license_no'], p['maker_name'], p['industry'], now),
                       food_type_id=self._food_type(tx, caches, p.pop('food_type_name'), now), source_status='ACTIVE',
                       first_seen_at=now, last_seen_at=now, updated_at=now, last_run_id=run_id)
            if old is None:
                self._insert(tx, 'fs_products', row)
                counters['products_new'] += 1
                counters['ingredient_rows'] += self._ingredients(tx, caches, no, p['raw_materials_text'], p['raw_materials_order'], now, False)
            else:
                names_ = [c for c in BY_NAME['fs_products'].mutable if c != 'first_seen_at']
                self._update(tx, 'fs_products', row, names_)
                counters['products_changed'] += 1
                if self._text(old['raw_materials_text']) != p['raw_materials_text'] or p['raw_materials_order']:
                    counters['ingredient_rows'] += self._ingredients(tx, caches, no, p['raw_materials_text'], p['raw_materials_order'], now, True)
        counters['products_unchanged'] = len(unchanged)
        self._mark_seen(tx, 'fs_products', None, unchanged, run_id, now)
        counters.update(self._link(tx, food, names, found_by, stored, mode, now))
        return counters

    def _link(self, tx, food, names, found_by, stored, mode, now):
        links = {r['report_no']: r for r in tx.rows('SELECT report_no,matched_name,match_kind,status FROM fs_food_links WHERE food_id=:b_f',
                                                     {'b_f': food['food_id']})}
        new = revoked = 0
        for no, name in found_by.items():
            payload = next((stored[(s, no)]['payload_json'] for s in (I1250, C002, LEGACY) if (s, no) in stored), {})
            product_name, food_type = payload.get('PRDLST_NM') or payload.get('name'), payload.get('PRDLST_DCNM') or payload.get('food_type')
            row = {'food_id': food['food_id'], 'report_no': no, 'matched_name': name,
                   'match_kind': foodsafety.match_kind(product_name, names, food_type),
                   'match_version': MATCH_VERSION, 'status': 'ACTIVE', 'first_linked_at': now, 'last_confirmed_at': now, 'revoked_at': None}
            old = links.get(no)
            if old is None:
                self._insert(tx, 'fs_food_links', row)
                new += 1
            else:
                self._update(tx, 'fs_food_links', row, ['matched_name', 'match_kind', 'match_version', 'status', 'last_confirmed_at', 'revoked_at'])
        if mode == 'FULL':
            for no, old in links.items():
                if no not in found_by and old['status'] == 'ACTIVE':
                    self._update(tx, 'fs_food_links', {'food_id': food['food_id'], 'report_no': no, 'status': 'REVOKED', 'revoked_at': now},
                                 ['status', 'revoked_at'])
                    revoked += 1
        return {'links_new': new, 'links_revoked': revoked}

    # records --------------------------------------------------------

    def build_record(self, tx, food, names, fetched_at, source_totals=None):
        """The app API record of one food from the rows in Oracle: the same build_report/record_from_report code that
        wrote the files before, fed with the stored provider rows (or the cache projection for a not yet refreshed row)."""
        from . import public_supply
        nos = [r['report_no'] for r in tx.rows("SELECT report_no FROM fs_food_links WHERE food_id=:b_f AND status='ACTIVE'",
                                               {'b_f': food['food_id']})]
        stored = self._source_rows(tx, nos)
        i_rows, c_rows = [], []
        # Rows go in by report number, highest first: build_report sorts by report date only (stable), so products of one day
        # are listed newest report number first instead of in the provider's arbitrary response order.
        for no in sorted(nos, key=lambda n: (len(n), n), reverse=True):
            i, c, legacy = (stored.get((s, no), {}).get('payload_json') for s in (I1250, C002, LEGACY))
            if legacy and not (i or c):
                i, c = pseudo_rows(legacy)
            if i:
                i_rows.append(i)
            if c:
                c_rows.append(c)
        stamp = utc(fetched_at).strftime('%Y-%m-%dT%H:%M:%SZ')
        aliases = [n for n in names if n != food['canonical_name']]
        extra = {'source_totals': source_totals} if 'source_totals' in inspect.signature(foodsafety.build_report).parameters else {}
        report = foodsafety.build_report(food['canonical_name'], aliases, i_rows, c_rows, fetched_at=stamp, **extra)
        return public_supply.record_from_report(food, report)

    def save_sync(self, tx, food, names, *, mode, run_id, success, error_kind=None, totals=None, record=None, now=None, fetched_at=None):
        now = now or self.now()
        old = tx.rows('SELECT food_id,last_success_at,last_full_success_at,source_totals_json FROM fs_food_sync WHERE food_id=:b_f',
                      {'b_f': food['food_id']})
        row = {'food_id': food['food_id'], 'canonical_name': food['canonical_name'], 'searched_names_json': list(names), 'last_mode': mode,
               'last_attempt_at': now, 'last_run_id': run_id, 'last_error_kind': error_kind}
        if success:
            row['last_success_at'] = fetched_at or now
            if mode == 'FULL':
                row['last_full_success_at'] = fetched_at or now
            if totals is not None:
                row['source_totals_json'] = totals
            if record is not None:
                row.update(record_json=record, record_version=record.get('record_version'), record_computed_at=now)
        if not old:
            base = {'last_success_at': None, 'last_full_success_at': None, 'source_totals_json': None, 'record_json': None,
                    'record_version': None, 'record_computed_at': None}
            self._insert(tx, 'fs_food_sync', dict(base, **row))
        else:
            self._update(tx, 'fs_food_sync', row, [k for k in row if k != 'food_id'])

    def sync_state(self, tx=None):
        if tx is None:
            with self.db.transaction() as tx:
                return self.sync_state(tx)
        out = {}
        for r in tx.rows('SELECT food_id,searched_names_json,last_mode,last_success_at,last_full_success_at,source_totals_json FROM fs_food_sync'):
            r['searched_names_json'] = _json(r['searched_names_json'])
            r['source_totals_json'] = _json(r['source_totals_json'])
            for k in ('last_success_at', 'last_full_success_at'):
                r[k] = _aware(r[k])
            out[r['food_id']] = r
        return out

    def record(self, tx, food_id):
        rows = tx.rows('SELECT record_json FROM fs_food_sync WHERE food_id=:b_f', {'b_f': food_id})
        return _json(rows[0]['record_json']) if rows else None


def _json(value):
    """A JSON column's value: SQLite text, an Oracle CLOB, or the value python-oracledb already parsed (IS JSON column)."""
    if hasattr(value, 'read'):
        value = value.read()
    if value is None or value == '':
        return None
    return json.loads(value) if isinstance(value, (str, bytes, bytearray)) else value


def _aware(value):
    if value is None:
        return None
    if isinstance(value, str):
        return utc(value)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- legacy import

def import_legacy(store, foods, cache_dir, *, trigger='MANUAL'):
    """Load the earlier file cache (data/foodsafety/<name>-<hash>.json, one per approved food) into Oracle first, so what
    was already collected is kept with its provenance and is not fetched again just to be stored. A cache file belongs
    to an approved food when its food name and searched names equal that food's canonical name and active aliases."""
    files = sorted(Path(cache_dir).glob('*.json'))
    run_id = store.start_run('LEGACY_IMPORT', trigger)
    details = {'files': [], 'unmatched_files': []}
    totals = {'requests': 0, 'rows_fetched': 0, 'products_new': 0, 'products_changed': 0, 'products_unchanged': 0}
    status = 'SUCCEEDED'
    for path in files:
        try:
            cache = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            details['unmatched_files'].append({'file': path.name, 'reason': 'unreadable'})
            continue
        if not isinstance(cache, dict) or 'products' not in cache or 'aliases_searched' not in cache:
            details['unmatched_files'].append({'file': path.name, 'reason': 'not_a_food_cache'})
            continue
        searched = list(cache['aliases_searched'])
        food = next((f for f in foods if f['canonical_name'] == cache.get('food')
                     and set(searched) == set([f['canonical_name']] + list(f.get('aliases') or []))), None)
        if food is None:
            details['unmatched_files'].append({'file': path.name, 'reason': 'no_matching_approved_food'})
            continue
        fetched_at = utc(cache['fetched_at'])
        products = [p for p in cache['products'] if _blank(p.get('report_no'))]
        try:
            with store.db.transaction() as tx:
                counters = store.apply(tx, run_id, food, searched, [], [], mode='LEGACY',
                                       legacy=[(cache['food'], p) for p in products], now=store.now())
                provider_totals = cache.get('source_totals') or None   # written by lookup() since record version 2; None before
                record = store.build_record(tx, food, searched, fetched_at, provider_totals)
                store.save_sync(tx, food, searched, mode='LEGACY', run_id=run_id, success=True, totals=provider_totals, record=record,
                                fetched_at=fetched_at)
        except TargetError as exc:
            status = 'PARTIAL'
            details['files'].append({'file': path.name, 'food_id': food['food_id'], 'error': exc.code})
            continue
        mismatched = sum(1 for p in products if p.get('match') and p['match'] != foodsafety.match_kind(p.get('name'), searched, p.get('food_type')))
        details['files'].append({'file': path.name, 'food_id': food['food_id'], 'fetched_at': cache['fetched_at'], 'cache_products': len(cache['products']),
                                 'loaded_products': len(products), 'match_differs_from_cache': mismatched, **counters})
        totals['rows_fetched'] += len(products)
        for k in ('products_new', 'products_changed', 'products_unchanged'):
            totals[k] += counters[k]
    store.finish_run(run_id, status if details['files'] else 'FAILED', totals, details,
                     None if details['files'] else 'no_cache_file_matched')
    return {'run_id': run_id, 'status': status, **totals, **details}


# ---------------------------------------------------------------- sync

def plan_mode(state, names, now):
    """('FULL', None) or ('INCREMENTAL', 'YYYYMMDD'): incremental needs a full search of the same names within FULL_EVERY and a
    last success recent enough for one CHNG_DT window (re-covering the last day: same-day changes appear after 19:00 KST)."""
    if not state or not state.get('last_full_success_at') or sorted(state.get('searched_names_json') or []) != sorted(names):
        return 'FULL', None
    if now - state['last_full_success_at'] >= FULL_EVERY or not state.get('last_success_at'):
        return 'FULL', None
    since = (state['last_success_at'].astimezone(KST) - timedelta(days=1)).date()
    if (now.astimezone(KST).date() - since).days > MAX_INCREMENTAL_DAYS:
        return 'FULL', None
    return 'INCREMENTAL', since.strftime('%Y%m%d')


def estimate_requests(mode, names, state):
    if mode == 'INCREMENTAL':
        return 2 * len(names)
    totals = (state or {}).get('source_totals_json') or {}
    pages = lambda n: max(1, -(-int(n or 0) // foodsafety.PAGE_SIZE))  # noqa: E731
    return sum(pages((totals.get(name) or {}).get(I1250)) + pages((totals.get(name) or {}).get(C002)) for name in names)


def sync(store, foods, client, *, now=None, trigger='MANUAL', force_full=False, food_ids=None):
    """Search, store and re-record every given approved food, oldest success first, within the client's budget.
    A food is applied only when all its searches succeeded (one transaction per food); a failed food keeps its rows."""
    now = now or store.now()
    state = store.sync_state()
    if food_ids:
        foods = [f for f in foods if f['food_id'] in set(food_ids)]
    order = sorted(foods, key=lambda f: ((state.get(f['food_id']) or {}).get('last_success_at') or datetime.min.replace(tzinfo=timezone.utc)))
    run_id = store.start_run('SYNC', trigger)
    report = {'run_id': run_id, 'foods': [], 'skipped_for_budget': [], 'failed': []}
    totals = {'rows_fetched': 0, 'products_new': 0, 'products_changed': 0, 'products_unchanged': 0}
    stop = None
    for food in order:
        names = list(dict.fromkeys([food['canonical_name']] + [a for a in food.get('aliases') or [] if a]))
        st = state.get(food['food_id'])
        mode, since = ('FULL', None) if force_full else plan_mode(st, names, now)
        if stop:
            report['skipped_for_budget' if stop == 'daily_budget_exhausted' else 'failed'].append(food['food_id'])
            continue
        if client.budget is not None and estimate_requests(mode, names, st) > client.budget.left:
            report['skipped_for_budget'].append(food['food_id'])
            continue
        before = client.requests
        try:
            i_rows, c_rows, food_totals = [], [], {}
            for name in names:
                rows, t1 = client.search(I1250, name, since)
                i_rows += [(name, r) for r in rows]
                rows, t2 = client.search(C002, name, since)
                c_rows += [(name, r) for r in rows]
                food_totals[name] = {I1250: t1, C002: t2}
        except ProviderError as exc:
            entry = {'food_id': food['food_id'], 'mode': mode, 'since': since, 'error': exc.kind, 'requests': client.requests - before}
            report['failed'].append(food['food_id'])
            report['foods'].append(entry)
            with store.db.transaction() as tx:
                store.save_sync(tx, food, names, mode=mode, run_id=run_id, success=False, error_kind=exc.kind[:64])
            if isinstance(exc, BudgetExhausted) or exc.kind.startswith('provider_limit'):
                stop = exc.kind
            continue
        totals_for_record = food_totals if mode == 'FULL' else (st or {}).get('source_totals_json')
        error = None
        for attempt in (1, 2):
            try:
                with store.db.transaction() as tx:
                    counters = store.apply(tx, run_id, food, names, i_rows, c_rows, mode=mode, now=now)
                    record = store.build_record(tx, food, names, now, totals_for_record)
                    store.save_sync(tx, food, names, mode=mode, run_id=run_id, success=True, totals=food_totals if mode == 'FULL' else None,
                                    record=record, now=now, fetched_at=now)
                error = None
                break
            except UniqueViolation as exc:  # a concurrent writer stored the same rows first: re-read and apply again
                error = exc.code
            except TargetError as exc:  # nothing of this food was committed; the run goes on with the next one
                error = exc.code
                break
        if error:
            report['failed'].append(food['food_id'])
            report['foods'].append({'food_id': food['food_id'], 'mode': mode, 'since': since, 'error': 'store:' + error,
                                    'requests': client.requests - before})
            try:
                with store.db.transaction() as tx:
                    store.save_sync(tx, food, names, mode=mode, run_id=run_id, success=False, error_kind=('store:' + error)[:64])
            except TargetError:
                pass
            continue
        report['foods'].append({'food_id': food['food_id'], 'mode': mode, 'since': since, 'requests': client.requests - before,
                                'rows': len(i_rows) + len(c_rows), 'provider_totals': food_totals, **counters})
        totals['rows_fetched'] += len(i_rows) + len(c_rows)
        for k in ('products_new', 'products_changed', 'products_unchanged'):
            totals[k] += counters[k]
    ok = [f for f in report['foods'] if 'error' not in f]
    status = 'SUCCEEDED' if not report['failed'] and not report['skipped_for_budget'] else ('PARTIAL' if ok else 'FAILED')
    if not order:
        status = 'SUCCEEDED'
    store.finish_run(run_id, status, dict(totals, requests=client.requests), {k: report[k] for k in ('foods', 'skipped_for_budget', 'failed')},
                     stop[:64] if stop else None)
    report.update(status=status, requests=client.requests, **totals)
    return report


def sync_due(store, foods, ledger_path, *, now=None, daily_limit=50, client=None, keys=None, trigger='AUTOMATIC'):
    """The automatic loop's daily step: every approved food synced once per Korean day (FULL weekly, INCREMENTAL otherwise)
    inside the shared daily budget of the ledger file. None when the key is missing (nothing is called)."""
    now = now or store.now()
    if client is None:
        keys = keys if keys is not None else foodsafety.load_keys()
        if not all(keys.values()):
            return None
    day = now.astimezone(KST).date().isoformat()
    interrupted = store.close_interrupted_runs(now)
    state = store.sync_state()
    due = [f for f in foods if not ((state.get(f['food_id']) or {}).get('last_success_at')
                                    and state[f['food_id']]['last_success_at'].astimezone(KST).date().isoformat() == day)]
    used = read_ledger(ledger_path, day)
    budget = Budget(daily_limit, used, on_take=ledger_writer(ledger_path, day))
    client = client or ProviderClient(keys)
    client.budget = budget
    if not due:
        return {'day': day, 'status': 'NOTHING_DUE', 'requests': 0, 'foods': [], 'skipped_for_budget': [], 'failed': [],
                'interrupted_runs_closed': interrupted}
    try:
        report = sync(store, due, client, now=now, trigger=trigger)
    finally:
        write_ledger(ledger_path, day, budget.used)
    report.update(day=day, interrupted_runs_closed=interrupted)
    return report


def mirror_records(store, files, food_ids):
    """Copy each food's record from the store to the record files (FilePublicSupply.put): the files stay a current copy
    for a rollback to the file-reading app and for any reader of by_food/*.json. No provider call; Oracle stays the source."""
    written = []
    with store.db.transaction() as tx:
        for food_id in food_ids:
            record = store.record(tx, food_id)
            if record is not None:
                files.put(record)
                written.append(food_id)
    return written


# ---------------------------------------------------------------- rebuild (no provider call)

def rebuild(store, foods, *, trigger='MANUAL'):
    """Recompute the ingredient labels (this RULE_VERSION), every synced food's link match kinds (this MATCH_VERSION) and
    its app record from the rows already in the store: no provider call. For a new rule, matcher or record version; sync
    times, totals and rows stay as they are."""
    run_id = store.start_run('REBUILD', trigger)
    details = {'foods': [], 'not_synced': [], 'ingredients_relabelled': []}
    status = 'SUCCEEDED'
    try:
        with store.db.transaction() as tx:
            details['ingredients_relabelled'] = store.relabel_ingredients(tx)
    except TargetError as exc:
        status = 'PARTIAL'
        details['ingredients_relabelled'] = {'error': exc.code}
    for food in foods:
        try:
            with store.db.transaction() as tx:
                state = store.sync_state(tx).get(food['food_id'])
                if not state or not state.get('last_success_at'):
                    details['not_synced'].append(food['food_id'])
                    continue
                names = state['searched_names_json']
                links = tx.rows("SELECT report_no,match_kind,match_version FROM fs_food_links WHERE food_id=:b_f AND status='ACTIVE'",
                                {'b_f': food['food_id']})
                stored = store._source_rows(tx, [r['report_no'] for r in links])
                changed = {}
                for link in links:
                    no = link['report_no']
                    payload = next((stored[(s, no)]['payload_json'] for s in (I1250, C002, LEGACY) if (s, no) in stored), {})
                    kind = foodsafety.match_kind(payload.get('PRDLST_NM') or payload.get('name'), names,
                                                 payload.get('PRDLST_DCNM') or payload.get('food_type'))
                    if kind != link['match_kind'] or link['match_version'] != MATCH_VERSION:
                        store._update(tx, 'fs_food_links', {'food_id': food['food_id'], 'report_no': no, 'match_kind': kind,
                                                            'match_version': MATCH_VERSION}, ['match_kind', 'match_version'])
                        if kind != link['match_kind']:
                            key = '%s->%s' % (link['match_kind'], kind)
                            changed[key] = changed.get(key, 0) + 1
                record = store.build_record(tx, food, names, state['last_success_at'], state.get('source_totals_json'))
                store._update(tx, 'fs_food_sync', {'food_id': food['food_id'], 'record_json': record, 'record_version': record.get('record_version'),
                                                   'record_computed_at': store.now()}, ['record_json', 'record_version', 'record_computed_at'])
        except TargetError as exc:
            status = 'PARTIAL'
            details['foods'].append({'food_id': food['food_id'], 'error': exc.code})
            continue
        details['foods'].append({'food_id': food['food_id'], 'links': len(links), 'match_changes': changed,
                                 'products': record['counts']['products'], 'core_products': record['counts'].get('core_products')})
    store.finish_run(run_id, status, {}, details)
    return {'run_id': run_id, 'status': status, 'match_version': MATCH_VERSION, 'rule_version': RULE_VERSION, **details}


# ---------------------------------------------------------------- reads (app API)

class OraclePublicSupply:
    """The app API's public-supply source: get(food_id) -> the food's record from fs_food_sync, read in a read-only
    transaction. Until the fs_* schema is migrated the earlier file records (`fallback`) are served unchanged; from then
    on the store is the system of record and a food without a record is NOT_COLLECTED."""

    def __init__(self, db, fallback=None):
        self.db, self.fallback = db, fallback
        self._ready = False

    def get(self, food_id):
        from .analytics_reader import AnalyticsUnavailable
        from . import public_supply
        from .public_supply import FOOD_ID, RecordUnreadable
        readable = getattr(public_supply, 'READABLE_VERSIONS', (public_supply.RECORD_VERSION,))
        if not FOOD_ID.fullmatch(food_id or ''):
            raise ValueError('invalid food_id')
        try:
            with self.db.transaction() as tx:
                if self.db.dialect == 'oracle':
                    tx.execute('SET TRANSACTION READ ONLY')
                if not self._ready:
                    self._ready = PublicDataStore(self.db).ready(tx)
                if not self._ready:
                    return self.fallback.get(food_id) if self.fallback else None
                rows = tx.rows('SELECT record_json FROM fs_food_sync WHERE food_id=:b_f', {'b_f': food_id})
                try:
                    record = _json(rows[0]['record_json']) if rows else None
                except ValueError:
                    raise RecordUnreadable('public_supply_record_unreadable') from None
        except TargetError:
            raise AnalyticsUnavailable('storage_unavailable') from None
        if record is None:
            return None
        if not isinstance(record, dict) or record.get('record_version') not in readable:
            raise RecordUnreadable('public_supply_record_version')
        if record.get('food_id') != food_id:
            raise RecordUnreadable('public_supply_record_food_mismatch')
        return record


def _like(text):
    return '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


class PublicDataReader:
    """Read-only queries over the fs_* tables for the app API. `tx` is a transaction the caller opened READ ONLY."""

    def __init__(self, tx, dialect):
        self.tx, self.oracle = tx, dialect == 'oracle'

    def _page(self, sql, binds, offset, limit):
        tail = ' OFFSET :p_o ROWS FETCH NEXT :p_l ROWS ONLY' if self.oracle else ' LIMIT :p_l OFFSET :p_o'
        return self.tx.rows(sql + tail, dict(binds, p_o=offset, p_l=limit))

    @staticmethod
    def _t(v):
        return v.read() if hasattr(v, 'read') else v

    def _product_filters(self, f):
        where, binds = ['1=1'], {}
        if f.get('q'):
            where.append("UPPER(p.product_name) LIKE UPPER(:b_q) ESCAPE '\\'")
            binds['b_q'] = _like(f['q'])
        if f.get('food_id'):
            where.append("EXISTS (SELECT 1 FROM fs_food_links l WHERE l.report_no=p.report_no AND l.food_id=:b_food AND l.status='ACTIVE'%s)"
                         % (' AND l.match_kind=:b_match' if f.get('match') else ''))
            binds['b_food'] = f['food_id']
            if f.get('match'):
                binds['b_match'] = f['match']
        if f.get('food_type_id'):
            where.append('p.food_type_id=:b_type')
            binds['b_type'] = f['food_type_id']
        if f.get('maker_id'):
            where.append('p.maker_id=:b_maker')
            binds['b_maker'] = f['maker_id']
        if f.get('ingredient_id'):
            where.append('EXISTS (SELECT 1 FROM fs_product_ingredients i WHERE i.report_no=p.report_no AND i.ingredient_id=:b_ing)')
            binds['b_ing'] = f['ingredient_id']
        if f.get('reported_from'):
            where.append('p.reported_on>=:b_from')
            binds['b_from'] = f['reported_from']
        if f.get('reported_to'):
            where.append('p.reported_on<=:b_to')
            binds['b_to'] = f['reported_to']
        if f.get('production') in ('active', 'ended'):
            where.append('p.production_ended=:b_prod')
            binds['b_prod'] = 'Y' if f['production'] == 'ended' else 'N'
        return ' AND '.join(where), binds

    def products(self, filters, offset, limit, sort='recent'):
        where, binds = self._product_filters(filters)
        total = int(self.tx.scalar('SELECT count(*) FROM fs_products p WHERE ' + where, binds))
        # NULLS LAST both ways: Oracle puts NULL first in DESC, SQLite last (an undated product must not lead either list)
        order = 'p.reported_on DESC NULLS LAST, p.report_no' if sort == 'recent' else 'p.product_name NULLS LAST, p.report_no'
        rows = self._page('''SELECT p.report_no,p.product_name,p.maker_id,p.maker_name,t.type_name,p.food_type_id,p.reported_on,
            p.production_ended,p.has_i1250,p.has_c002,p.origin,p.last_updated_on FROM fs_products p LEFT JOIN fs_food_types t ON t.food_type_id=p.food_type_id
            WHERE ''' + where + ' ORDER BY ' + order, binds, offset, limit)
        return [self._product_item(r) for r in rows], total

    @staticmethod
    def _product_item(r):
        return {'report_no': r['report_no'], 'name': r['product_name'], 'maker': {'maker_id': r['maker_id'], 'name': r['maker_name']},
                'food_type': {'food_type_id': r['food_type_id'], 'name': r['type_name']}, 'reported_on': r['reported_on'],
                'last_updated_on': r['last_updated_on'],
                'production': {'Y': 'ended', 'N': 'active'}.get(r['production_ended'], 'unknown'),
                'datasets': [d for d, flag in (('I1250', r['has_i1250']), ('C002', r['has_c002'])) if int(flag or 0)],
                'origin': r['origin']}

    def product(self, report_no):
        rows = self.tx.rows('''SELECT p.*,t.type_name FROM fs_products p LEFT JOIN fs_food_types t ON t.food_type_id=p.food_type_id
            WHERE p.report_no=:b_r''', {'b_r': report_no})
        if not rows:
            return None
        r = {k: self._t(v) for k, v in rows[0].items()}
        item = self._product_item(r)
        ingredients = self.tx.rows('''SELECT pi.position,pi.raw_segment,pi.order_no,i.ingredient_id,i.normalized_name,i.base_name,i.detail_text,
            i.kind,i.rule_group FROM fs_product_ingredients pi JOIN fs_ingredients i ON i.ingredient_id=pi.ingredient_id
            WHERE pi.report_no=:b_r ORDER BY pi.position''', {'b_r': report_no})
        foods = self.tx.rows('''SELECT l.food_id,f.canonical_name,l.match_kind,l.matched_name FROM fs_food_links l JOIN food_entities f ON f.food_id=l.food_id
            WHERE l.report_no=:b_r AND l.status='ACTIVE' ORDER BY f.canonical_name''', {'b_r': report_no})
        sources = self.tx.rows('''SELECT service,origin,version_no,source_changed_on,first_seen_at,last_seen_at,changed_at FROM fs_source_rows
            WHERE report_no=:b_r ORDER BY service''', {'b_r': report_no})
        item.update({
            'license_no': r['license_no'], 'industry': r['industry'], 'shelf_life': r['shelf_life'], 'quality_keep_days': r['quality_keep_days'],
            'usage': r['usage_text'], 'purpose': r['purpose_text'], 'product_form': r['product_form'], 'packaging': r['packaging'],
            'high_calorie_low_nutrition': r['high_cal_low_nutrition'], 'child_certified': r['child_certified'],
            'domestic_export': {'N': 'domestic', 'O': 'domestic_and_export'}.get(r['domestic_export']),
            'raw_materials_text': r['raw_materials_text'],
            'ingredients': [{'position': int(i['position']), 'label': i['raw_segment'], 'order_no': None if i['order_no'] is None else int(i['order_no']),
                             'ingredient_id': i['ingredient_id'], 'normalized_name': i['normalized_name'], 'base_name': i['base_name'],
                             'detail': i['detail_text'], 'kind': i['kind'], 'rule_group': i['rule_group']} for i in ingredients],
            'foods': [{'food_id': f['food_id'], 'canonical_name': f['canonical_name'], 'match': f['match_kind'], 'matched_name': f['matched_name']}
                      for f in foods],
            'provenance': [{'dataset': s['service'], 'origin': s['origin'], 'version': int(s['version_no']), 'source_changed_on': ymd(s['source_changed_on']),
                            'first_seen_at': _stamp(s['first_seen_at']), 'last_seen_at': _stamp(s['last_seen_at']), 'changed_at': _stamp(s['changed_at'])}
                           for s in sources],
            'first_seen_at': _stamp(r['first_seen_at']), 'last_seen_at': _stamp(r['last_seen_at']), 'updated_at': _stamp(r['updated_at']),
        })
        return item

    def _scoped(self, food_id):
        if not food_id:
            return '', {}
        return " AND EXISTS (SELECT 1 FROM fs_food_links l WHERE l.report_no=p.report_no AND l.food_id=:b_food AND l.status='ACTIVE')", {'b_food': food_id}

    def ingredients(self, q, kind, food_id, offset, limit):
        scope, binds = self._scoped(food_id)
        where = ['1=1']
        if q:
            where.append("UPPER(i.normalized_name) LIKE UPPER(:b_q) ESCAPE '\\'")
            binds['b_q'] = _like(normalize_segment(q))
        if kind:
            where.append('i.kind=:b_kind')
            binds['b_kind'] = kind
        base = '''FROM fs_ingredients i JOIN fs_product_ingredients pi ON pi.ingredient_id=i.ingredient_id JOIN fs_products p ON p.report_no=pi.report_no
            WHERE ''' + ' AND '.join(where) + scope
        total = int(self.tx.scalar('SELECT count(DISTINCT i.ingredient_id) ' + base, binds))
        rows = self._page('''SELECT i.ingredient_id,i.normalized_name,i.base_name,i.detail_text,i.kind,i.rule_group,count(DISTINCT p.report_no) AS products
            ''' + base + ' GROUP BY i.ingredient_id,i.normalized_name,i.base_name,i.detail_text,i.kind,i.rule_group ORDER BY products DESC, i.normalized_name',
                          binds, offset, limit)
        return [{'ingredient_id': r['ingredient_id'], 'name': r['normalized_name'], 'base_name': r['base_name'], 'detail': r['detail_text'],
                 'kind': r['kind'], 'rule_group': r['rule_group'], 'products': int(r['products'])} for r in rows], total

    def makers(self, q, food_id, offset, limit):
        scope, binds = self._scoped(food_id)
        where = ''
        if q:
            where = " AND UPPER(m.maker_name) LIKE UPPER(:b_q) ESCAPE '\\'"
            binds['b_q'] = _like(q)
        base = 'FROM fs_makers m JOIN fs_products p ON p.maker_id=m.maker_id WHERE 1=1' + where + scope
        total = int(self.tx.scalar('SELECT count(DISTINCT m.maker_id) ' + base, binds))
        rows = self._page('SELECT m.maker_id,m.maker_name,m.industry,count(*) AS products,min(p.reported_on) AS first_reported_on,max(p.reported_on) AS latest_reported_on '
                          + base + ' GROUP BY m.maker_id,m.maker_name,m.industry ORDER BY products DESC, m.maker_name', binds, offset, limit)
        return [{'maker_id': r['maker_id'], 'name': r['maker_name'], 'industry': r['industry'], 'products': int(r['products']),
                 'first_reported_on': r['first_reported_on'], 'latest_reported_on': r['latest_reported_on']} for r in rows], total

    def food_types(self, food_id):
        scope, binds = self._scoped(food_id)
        rows = self.tx.rows('''SELECT t.food_type_id,t.type_name,count(*) AS products FROM fs_food_types t JOIN fs_products p ON p.food_type_id=t.food_type_id
            WHERE 1=1''' + scope + ' GROUP BY t.food_type_id,t.type_name ORDER BY products DESC, t.type_name', binds)
        return [{'food_type_id': r['food_type_id'], 'name': r['type_name'], 'products': int(r['products'])} for r in rows]

    def stats(self):
        q = self.tx.scalar
        counts = {
            'products': int(q('SELECT count(*) FROM fs_products')),
            'products_with_both_datasets': int(q('SELECT count(*) FROM fs_products WHERE has_i1250=1 AND has_c002=1')),
            'products_from_legacy_cache_only': int(q("SELECT count(*) FROM fs_products WHERE origin='legacy_cache'")),
            'makers': int(q('SELECT count(*) FROM fs_makers')), 'food_types': int(q('SELECT count(*) FROM fs_food_types')),
            'ingredients': int(q('SELECT count(*) FROM fs_ingredients')),
            'product_ingredient_links': int(q('SELECT count(*) FROM fs_product_ingredients')),
            'food_product_links': int(q("SELECT count(*) FROM fs_food_links WHERE status='ACTIVE'")),
            'source_rows': dict({I1250: 0, C002: 0, LEGACY: 0}, **{r['service']: int(r['n']) for r in self.tx.rows('SELECT service,count(*) AS n FROM fs_source_rows GROUP BY service')}),
            'source_row_versions_replaced': int(q('SELECT count(*) FROM fs_source_row_history')),
        }
        runs = self.tx.rows('''SELECT run_id,run_kind,trigger_kind,status,started_at,finished_at,requests,rows_fetched,products_new,products_changed,error_kind
            FROM fs_collection_runs ORDER BY started_at DESC''')
        last_ok = next((r for r in runs if r['run_kind'] == 'SYNC' and r['status'] in ('SUCCEEDED', 'PARTIAL')), None)
        foods = self.tx.rows('''SELECT s.food_id,s.canonical_name,s.last_mode,s.last_success_at,s.last_full_success_at,s.last_error_kind,s.source_totals_json,
            (SELECT count(*) FROM fs_food_links l WHERE l.food_id=s.food_id AND l.status='ACTIVE') AS linked FROM fs_food_sync s ORDER BY s.canonical_name''')
        coverage = []
        for f in foods:
            totals = _json(f['source_totals_json']) or {}
            provider = sum(int((t or {}).get(I1250) or 0) for t in totals.values()) if totals else None
            coverage.append({'food_id': f['food_id'], 'canonical_name': f['canonical_name'], 'linked_products': int(f['linked']),
                             'provider_i1250_total_for_names': provider, 'last_mode': f['last_mode'], 'last_success_at': _stamp(f['last_success_at']),
                             'last_full_success_at': _stamp(f['last_full_success_at']), 'last_error': f['last_error_kind']})
        return {'storage': 'oracle' if self.oracle else 'sqlite_stand_in', 'counts': counts, 'foods': coverage,
                'last_successful_sync_at': _stamp(last_ok['finished_at']) if last_ok else None,
                'runs': [{'run_id': r['run_id'], 'kind': r['run_kind'], 'trigger': r['trigger_kind'], 'status': r['status'],
                          'started_at': _stamp(r['started_at']), 'finished_at': _stamp(r['finished_at']), 'requests': int(r['requests']),
                          'rows_fetched': int(r['rows_fetched']), 'products_new': int(r['products_new']), 'products_changed': int(r['products_changed']),
                          'error_kind': r['error_kind']} for r in runs[:10]]}

    def synced(self, food_id):
        """{last_success_at, last_mode} of a food's last successful sync (or legacy import), None before the first."""
        rows = self.tx.rows('SELECT last_success_at,last_mode FROM fs_food_sync WHERE food_id=:b_f AND last_success_at IS NOT NULL', {'b_f': food_id})
        return {'last_success_at': _stamp(rows[0]['last_success_at']), 'last_mode': rows[0]['last_mode']} if rows else None

    def food_analysis(self, food_id, match=('core',)):
        """Per-month and per-year series of one food's linked products (core by default). Report counts, never sales."""
        marks = ','.join(':m%d' % i for i in range(len(match)))
        binds = {'b_food': food_id, **{'m%d' % i: m for i, m in enumerate(match)}}

        def linked(select, joins='', where='', group=''):
            return self.tx.rows('SELECT ' + select + """ FROM fs_food_links l JOIN fs_products p ON p.report_no=l.report_no """ + joins
                                + """ WHERE l.food_id=:b_food AND l.status='ACTIVE' AND l.match_kind IN (%s) AND p.reported_month IS NOT NULL """ % marks
                                + where + group, binds)
        year = 'SUBSTR(p.reported_month,1,4)'
        monthly = linked('p.reported_month AS month,count(*) AS products,count(DISTINCT p.maker_id) AS makers',
                         group=' GROUP BY p.reported_month ORDER BY p.reported_month')
        new_makers = {}
        for r in linked('p.maker_id,min(p.reported_month) AS first_month', where=' AND p.maker_id IS NOT NULL', group=' GROUP BY p.maker_id'):
            new_makers[r['first_month']] = new_makers.get(r['first_month'], 0) + 1
        cumulative, series = 0, []
        for r in monthly:
            cumulative += new_makers.get(r['month'], 0)
            series.append({'month': r['month'], 'products': int(r['products']), 'makers': int(r['makers']),
                           'new_makers': new_makers.get(r['month'], 0), 'cumulative_makers': cumulative})
        types = linked(year + ' AS yr,t.type_name,count(*) AS products', joins='LEFT JOIN fs_food_types t ON t.food_type_id=p.food_type_id',
                       group=' GROUP BY %s,t.type_name ORDER BY yr,products DESC' % year)
        per_year = {r['yr']: int(r['products']) for r in linked(year + ' AS yr,count(*) AS products', group=' GROUP BY ' + year)}
        with_materials = {r['yr']: int(r['products']) for r in linked(year + ' AS yr,count(DISTINCT p.report_no) AS products',
                                                                      joins='JOIN fs_product_ingredients pi ON pi.report_no=p.report_no',
                                                                      group=' GROUP BY ' + year)}
        by_year = {}
        for r in linked(year + ' AS yr,i.rule_group,count(DISTINCT p.report_no) AS products',
                        joins='JOIN fs_product_ingredients pi ON pi.report_no=p.report_no JOIN fs_ingredients i ON i.ingredient_id=pi.ingredient_id',
                        where=" AND i.kind='INGREDIENT' AND i.rule_group IS NOT NULL", group=' GROUP BY %s,i.rule_group' % year):
            base = with_materials.get(r['yr'])
            by_year.setdefault(r['yr'], []).append({'ingredient': r['rule_group'], 'products': int(r['products']),
                                                    'share': round(int(r['products']) / base, 3) if base else None})
        return {'basis': list(match), 'monthly': series,
                'food_types_by_year': [{'year': r['yr'], 'food_type': r['type_name'], 'products': int(r['products'])} for r in types],
                'ingredients_by_year': [{'year': y, 'products': per_year.get(y, 0), 'products_with_materials': with_materials.get(y, 0),
                                         'top': sorted(v, key=lambda x: (-x['products'], x['ingredient']))[:10]}
                                        for y, v in sorted(by_year.items())]}

def _stamp(value):
    if value is None:
        return None
    return utc(_aware(value)).strftime('%Y-%m-%dT%H:%M:%SZ')


# ---------------------------------------------------------------- CLI

def _open(mode, sqlite_path=None):
    from .runtime_storage import select
    from .target_db import SQLiteTarget
    if mode == 'sqlite-target':
        if not sqlite_path:
            raise SystemExit('--target-sqlite PATH is required for sqlite-target')
        return PublicDataStore(SQLiteTarget(sqlite_path)), lambda: None
    repo = select(mode)
    return PublicDataStore(repo.db), repo.db.close


def _foods(db):
    from .analytics_reader import TargetAnalyticsStore
    from .analytics_service import FoodAnalytics
    from .target_repository import TargetRepository
    return FoodAnalytics(TargetAnalyticsStore(TargetRepository(db))).foods(None, None, 'name')


def _same_but_tie_order(file_items, db_items, tx, food_id):
    """True when two recent-product lists show the same report dates and every product shown is linked to the food with
    that date (the file kept the provider's order among products reported on the same day)."""
    if [p['permitted_on'] for p in file_items] != [p['permitted_on'] for p in db_items]:
        return False
    nos = [p['report_no'] for p in file_items]
    rows = tx.rows("SELECT p.report_no,p.reported_on FROM fs_products p JOIN fs_food_links l ON l.report_no=p.report_no "
                   "WHERE l.food_id=:b_f AND l.status='ACTIVE'", {'b_f': food_id})
    dates = {r['report_no']: r['reported_on'] for r in rows}
    return all(dates.get(p['report_no']) == p['permitted_on'] for p in file_items) and len(set(nos)) == len(nos)


def verify_records(store, records_dir):
    """Compare each food's record in Oracle with the file record the app served before (same record version)."""
    out = []
    with store.db.transaction() as tx:
        for path in sorted(Path(records_dir).glob('FOOD_*.json')):
            food_id = path.stem
            file_record = json.loads(path.read_text(encoding='utf-8'))
            db_record = store.record(tx, food_id)
            if db_record is None:
                out.append({'food_id': food_id, 'equal': False, 'reason': 'no_record_in_oracle'})
                continue
            keys = sorted(set(file_record) | set(db_record))
            diff = [k for k in keys if file_record.get(k) != db_record.get(k)]
            entry = {'food_id': food_id, 'equal': not diff, 'differing_fields': diff}
            if 'recent_products' in diff and _same_but_tie_order(file_record['recent_products'], db_record['recent_products'], tx, food_id):
                entry['recent_products'] = 'same report dates; products of a tied date listed in another order'
            out.append(entry)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description='식품안전나라 I1250·C002 public data in Oracle (fs_* tables)')
    parser.add_argument('--store', choices=('oracle-production', 'oracle-test', 'sqlite-target'), required=True)
    parser.add_argument('--target-sqlite', help='sqlite-target: the SQLite stand-in target file (never the operational DB)')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--migrate', action='store_true', help='create the fs_* tables (explicit, resumable)')
    group.add_argument('--status', action='store_true', help='schema version, counts, sync state (read only)')
    group.add_argument('--import-legacy', metavar='DIR', help='load the earlier cache files (data/foodsafety) without any API call')
    group.add_argument('--sync', action='store_true', help='search the provider for the approved foods and store the result')
    group.add_argument('--verify-records', metavar='DIR', help='compare the records in Oracle with the files in DIR (read only)')
    group.add_argument('--rebuild', action='store_true', help='recompute ingredient labels, match kinds and records from the stored rows (no API call)')
    parser.add_argument('--food', action='append', default=[], help='--sync: only this FOOD_ID (repeatable)')
    parser.add_argument('--full', action='store_true', help='--sync: full re-search instead of the planned mode')
    parser.add_argument('--max-requests', type=int, default=60, help='--sync: request budget of this command (default 60)')
    parser.add_argument('--ledger', help='--sync: also count the requests in this daily ledger file (shared budget)')
    args = parser.parse_args(argv)
    store, close = _open(args.store, args.target_sqlite)
    try:
        if args.migrate:
            result = store.migrate()
        elif args.status:
            with store.db.transaction() as tx:
                if store.db.dialect == 'oracle':
                    tx.execute('SET TRANSACTION READ ONLY')
                result = {'schema_version': store.schema_version(tx), 'required_version': PUBLIC_DATA_SCHEMA_VERSION}
                if result['schema_version'] == PUBLIC_DATA_SCHEMA_VERSION:
                    result.update(PublicDataReader(tx, store.db.dialect).stats())
        elif args.verify_records:
            result = verify_records(store, args.verify_records)
        else:
            if not store.ready():
                raise SystemExit('public data schema not ready: run --migrate first')
            foods = _foods(store.db)
            if args.import_legacy:
                result = import_legacy(store, foods, args.import_legacy)
            elif args.rebuild:
                result = rebuild(store, foods)
            else:
                now = store.now()
                day = now.astimezone(KST).date().isoformat()
                used = read_ledger(args.ledger, day) if args.ledger else 0
                limit = used + max(0, args.max_requests)
                if args.ledger:   # an operator's sync counts against the same daily limit as the automatic loop
                    limit = min(limit, int(os.environ.get('FOODSAFETY_DAILY_LIMIT', '50')))
                budget = Budget(limit, used, on_take=ledger_writer(args.ledger, day) if args.ledger else None)
                client = ProviderClient(foodsafety.load_keys(), budget=budget)
                try:
                    result = sync(store, foods, client, now=now, trigger='MANUAL', force_full=args.full, food_ids=args.food)
                finally:
                    if args.ledger:
                        write_ledger(args.ledger, day, budget.used)
    except TargetError as exc:
        print(json.dumps({'ok': False, 'error': exc.code}))
        return 2
    finally:
        close()
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
