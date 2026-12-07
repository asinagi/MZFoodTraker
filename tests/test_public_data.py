"""FS-ORACLE-1: 식품안전나라 I1250·C002 in the fs_* tables (food_trends.public_data).

Offline on the SQLite stand-in; the same tests run on the disposable Oracle test schema in OraclePublicData (skipped
unless ORACLE_TEST_* is configured). No network: the provider is a fake that reads the request URL (service,
PRDLST_NM contained in the product name, CHNG_DT, row range) like the real OpenAPI does.
"""
import contextlib
import io
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import unquote

from food_trends import foodsafety, public_supply, target_schema
from food_trends import public_data as pd
from food_trends import public_data_schema as pds
from food_trends.target_db import IntegrityViolation, SQLiteTarget, TargetError, UniqueViolation
from food_trends.target_repository import TargetRepository

from oracle_support import (OWNED, ORACLE_READY, SKIP_REASON, drop_public_data_tables, oracle_target, reset_target_schema,
                            settle_after_ddl)

KEYS = {'I1250': 'k1', 'C002': 'k2'}
T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)   # 12:00 KST
DUJ = {'food_id': 'FOOD_DUJ', 'canonical_name': '두쫀쿠', 'entity_kind': 'PRODUCT', 'aliases': ['두쫀쿠', '두바이쫀득쿠키']}
YAK = {'food_id': 'FOOD_YAK', 'canonical_name': '약과', 'entity_kind': 'DISH', 'aliases': ['약과']}
FOODS = [DUJ, YAK]

# (report_no, name, PRMS_DT, maker, licence, food type, raw materials or None for no C002 row, production)
PRODUCTS = [
    ('20200280351531', '꼬랑지 두쫀쿠', '20260113', '꼬랑지마카롱', '20200280351', '과자',
     '땅콩또는견과류가공품, 백설탕, 건면, 물엿, 카카오분말, 버터, 정제수', '아니오'),
    ('2021036314847', '내가진짜두쫀쿠', '20260318', '금강베이커리', '2021036314', '과자',
     '탈지분유, 화이트초콜릿(설탕, 코코아버터(가나산)), 피스타치오, 가공버터', '아니오'),
    ('20110275040697', '대왕 두쫀쿠', '20260219', '파파브레드', '20110275040', '과자',
     '과자류, 식품첨가물, 설탕, 물엿, 코코아분말, 정제수, 마가린', '아니오'),
    ('20110275040698', '두바이쫀득쿠키 말차', '20260219', '파파브레드', '20110275040', '과자',
     '밀가루(밀:미국산), 말차분말, 설탕, 버터', '아니오'),
    ('20250280000011', '두쫀쿠케익', '20260301', '금강베이커리', '2021036314', '빵류', None, '아니오'),
    ('2016035539611', '80겹 페스츄리 꿀약과', '20250718', '소미한과', '2016035539', '과자', '밀가루, 조청, 참기름, 생강', '예'),
    ('20170383088145', '약과크림치즈쿠키', '20181212', '로로에프엔비', '20170383088', '과자', '밀가루, 크림치즈, 약과(밀가루, 조청), 설탕', '아니오'),
]
C002_ONLY = ('20260280000021', '두쫀쿠 미니', '20261125', '꼬랑지마카롱', '20200280351', '과자', '카다이프, 피스타치오스프레드, 마시멜로')


def i_row(no, name, day, maker, lcns, dcnm, production='아니오', changed=None, **extra):
    row = {'PRDLST_REPORT_NO': no, 'PRDLST_NM': name, 'PRMS_DT': day, 'BSSH_NM': maker, 'LCNS_NO': lcns, 'PRDLST_DCNM': dcnm,
           'LAST_UPDT_DTM': changed or day, 'PRODUCTION': production, 'INDUTY_CD_NM': '식품제조가공업', 'POG_DAYCNT': '제조일로부터 30일'}
    row.update(extra)
    return row


def c_row(no, name, day, maker, lcns, dcnm, raw, changed=None):
    order = ','.join(str(n) for n in range(1, len(foodsafety.split_ingredients(raw)) + 1))
    return {'PRDLST_REPORT_NO': no, 'PRDLST_NM': name, 'PRMS_DT': day, 'BSSH_NM': maker, 'LCNS_NO': lcns, 'PRDLST_DCNM': dcnm,
            'RAWMTRL_NM': raw, 'RAWMTRL_ORDNO': order, 'CHNG_DT': changed or day}


def fixture_rows():
    i_rows = [i_row(no, name, day, maker, lcns, dcnm, production) for no, name, day, maker, lcns, dcnm, _, production in PRODUCTS]
    c_rows = [c_row(no, name, day, maker, lcns, dcnm, raw) for no, name, day, maker, lcns, dcnm, raw, _ in PRODUCTS if raw]
    c_rows.append(c_row(*C002_ONLY))
    return {'I1250': i_rows, 'C002': c_rows}


def ok(service, rows, total):
    return {service: {'total_count': str(total), 'row': rows, 'RESULT': {'CODE': 'INFO-000', 'MSG': '정상'}}}


def code(service, value):
    return {service: {'total_count': '0', 'RESULT': {'CODE': value, 'MSG': value}}}


def changed_on(row):
    return re.sub(r'\D', '', str(row.get('LAST_UPDT_DTM') or row.get('CHNG_DT') or ''))[:8]


class Provider:
    """The OpenAPI from its URL: rows whose PRDLST_NM contains the searched name, changed on or after CHNG_DT."""

    def __init__(self, rows):
        self.rows = rows            # {service: [rows]}
        self.calls = []             # (service, name, start, end, since)
        self.script = []            # served first, one per request: a response dict or an exception

    def __call__(self, url, timeout):
        key, service, _, start, end, cond = url.split('/api/', 1)[1].split('/')
        filters = {k: unquote(v) for k, v in (p.split('=', 1) for p in cond.split('&'))}
        name, since = filters['PRDLST_NM'], filters.get('CHNG_DT')
        self.calls.append((service, name, int(start), int(end), since))
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        rows = [r for r in self.rows.get(service, []) if name in r['PRDLST_NM'] and (not since or changed_on(r) >= since)]
        if not rows:
            return code(service, 'INFO-200')
        return ok(service, rows[int(start) - 1:int(end)], len(rows))


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)
        return self.now


# ---------------------------------------------------------------- pure functions

class Parsing(unittest.TestCase):
    def test_commas_inside_nested_brackets_do_not_split_and_details_keep_nesting(self):
        items = pd.parse_ingredients('밀가루(밀:미국산), 콩기름(대두유(GMO), 비타민E), 물엿, 정제수', '1,2,3,4')
        self.assertEqual([i['raw_segment'] for i in items], ['밀가루(밀:미국산)', '콩기름(대두유(GMO), 비타민E)', '물엿', '정제수'])
        self.assertEqual((items[1]['base'], items[1]['detail'], items[1]['normalized']), ('콩기름', '대두유(GMO),비타민E', '콩기름(대두유(GMO),비타민E)'))
        self.assertEqual([i['order_no'] for i in items], [1, 2, 3, 4])
        self.assertEqual([i['position'] for i in items], [1, 2, 3, 4])

    def test_order_numbers_are_kept_only_when_they_align_with_the_segments(self):
        self.assertEqual([i['order_no'] for i in pd.parse_ingredients('설탕, 물엿', '1')], [None, None])
        self.assertEqual([i['order_no'] for i in pd.parse_ingredients('설탕, 물엿', '1,x')], [None, None])
        self.assertEqual(pd.parse_ingredients('', '1'), [])
        self.assertEqual(pd.parse_ingredients(None), [])

    def test_kinds_never_merge_different_names(self):
        self.assertEqual(pd.classify_ingredient('정제수'), ('WATER', None))
        self.assertEqual(pd.classify_ingredient('과자류'), ('COMPOSITE_LABEL', None))
        self.assertEqual(pd.classify_ingredient('합성향료(바닐라향)'), ('ADDITIVE', None))
        self.assertEqual(pd.classify_ingredient('코코아분말'), ('INGREDIENT', '카카오'))   # a documented rule group, not a merge
        # the stored identity is the normalized label text: only whitespace and Unicode form are folded
        self.assertEqual(pd.normalize_segment(' 코코아 분말 '), pd.normalize_segment('코코아분말'))
        self.assertNotEqual(pd.normalize_segment('코코아분말'), pd.normalize_segment('카카오분말'))

    def test_product_takes_product_fields_from_i1250_and_materials_from_c002(self):
        no, name, day, maker, lcns, dcnm, raw, production = PRODUCTS[1]
        i, c = i_row(no, name, day, maker, lcns, dcnm, production), c_row(no, name, day, maker, lcns, dcnm, raw)
        legacy = {'report_no': no, 'name': 'old name', 'raw_materials': 'old', 'permitted_on': '2020-01-01'}
        p = pd.product_from_rows(no, i, c, legacy)
        self.assertEqual((p['product_name'], p['reported_on'], p['reported_month'], p['raw_materials_text']), (name, '2026-03-18', '2026-03', raw))
        self.assertEqual((p['license_no'], p['production_ended'], p['has_i1250'], p['has_c002'], p['origin']), (lcns, 'N', 1, 1, 'live_api'))
        only_c = pd.product_from_rows(no, None, c)
        self.assertEqual((only_c['product_name'], only_c['has_i1250'], only_c['production_ended']), (name, 0, None))
        from_cache = pd.product_from_rows(no, legacy=legacy)
        self.assertEqual((from_cache['product_name'], from_cache['reported_on'], from_cache['origin']), ('old name', '2020-01-01', 'legacy_cache'))
        self.assertEqual(p['content_hash'], pd.product_from_rows(no, dict(reversed(list(i.items()))), c)['content_hash'])

    def test_matcher_v2_uses_the_food_type_and_the_name_outside_brackets(self):
        kind = foodsafety.match_kind
        self.assertEqual(kind('대왕 두쫀쿠', ['두쫀쿠'], '과자'), 'core')
        self.assertEqual(kind('탕후루분말B-1', ['탕후루'], '당류가공품'), 'derived')            # a powder, not the food
        self.assertEqual(kind('버터떡', ['버터떡'], '간편조리세트'), 'derived')                  # a kit by its food type
        self.assertEqual(kind('죽향골 김은례 한과 (약과 5호)', ['약과'], '과자'), 'core')         # named only in brackets
        self.assertEqual(kind('설화 타르트(약과)', ['약과'], '빵류'), 'derived')
        self.assertEqual(kind('선물세트(약과6P&누가크래커8P)', ['약과'], '과자'), 'derived')
        self.assertEqual(kind('쿠키', ['약과'], '과자'), 'other')
        self.assertEqual(kind('대왕 두쫀쿠', ['두쫀쿠']), 'core')                                # food type optional

    def test_dates_and_production_flags(self):
        self.assertEqual(pd.ymd('20260113'), '2026-01-13')
        self.assertEqual(pd.ymd('2026-01-13 10:22:33'), '2026-01-13')
        self.assertIsNone(pd.ymd('2026'))
        self.assertEqual([pd.production_flag(v) for v in ('예', '아니오', 'N', '', None, '?')], ['Y', 'N', 'N', None, None, None])

    def test_plan_mode_is_full_weekly_and_incremental_in_one_chng_dt_window(self):
        names = ['두쫀쿠', '두바이쫀득쿠키']
        self.assertEqual(pd.plan_mode(None, names, T0), ('FULL', None))
        state = {'searched_names_json': list(reversed(names)), 'last_full_success_at': T0 - timedelta(days=1),
                 'last_success_at': datetime(2026, 11, 30, 15, 30, tzinfo=timezone.utc)}   # 2026-12-01 00:30 KST
        self.assertEqual(pd.plan_mode(state, names, T0), ('INCREMENTAL', '20261130'))
        self.assertEqual(pd.plan_mode(state, names + ['두바이'], T0), ('FULL', None))           # a new alias needs its full search
        self.assertEqual(pd.plan_mode(dict(state, last_full_success_at=T0 - timedelta(days=7)), names, T0), ('FULL', None))
        self.assertEqual(pd.plan_mode(dict(state, last_success_at=None), names, T0), ('FULL', None))
        self.assertEqual(pd.estimate_requests('INCREMENTAL', names, state), 4)
        self.assertEqual(pd.estimate_requests('FULL', names, {'source_totals_json': {'두쫀쿠': {'I1250': 2345, 'C002': 0}}}), 3 + 1 + 1 + 1)


class Schema(unittest.TestCase):
    def test_public_data_schema_is_separate_from_the_core_schema(self):
        for dialect in ('oracle', 'sqlite'):
            core = ' '.join(target_schema.ddl(dialect))
            self.assertIsNone(re.search(r'\bfs_', core, re.I))        # the core checksum and version 10 are unchanged
            own = pds.ddl(dialect)
            self.assertTrue(all(re.search(r'\bfs_', s, re.I) for s in own))
            self.assertEqual(len(pds.checksum(dialect)), 64)
        self.assertEqual(target_schema.TARGET_SCHEMA_VERSION, 10)
        self.assertTrue(pds.owned_tables() <= OWNED)                   # the test schema reset may drop them

    def test_keys_and_relations(self):
        spec = pds.BY_NAME
        self.assertEqual(spec['fs_products'].pk, ('report_no',))
        self.assertEqual(spec['fs_product_ingredients'].pk, ('report_no', 'position'))
        self.assertEqual(spec['fs_food_links'].pk, ('food_id', 'report_no'))
        self.assertEqual(spec['fs_source_rows'].pk, ('service', 'report_no'))
        self.assertEqual(spec['fs_source_row_history'].pk, ('service', 'report_no', 'version_no'))
        oracle = ' '.join(pds.ddl('oracle'))
        for parent in ('fs_makers', 'fs_food_types', 'fs_products', 'fs_ingredients', 'food_entities', 'fs_collection_runs'):
            self.assertRegex(oracle, r'REFERENCES %s\b' % parent)


class OperatorScript(unittest.TestCase):
    def test_the_server_wrapper_is_strict_lf_and_never_resets_or_wipes(self):
        data = (Path(__file__).resolve().parents[1] / 'deploy' / 'vm' / 'public_data.sh').read_bytes()
        text = data.decode('utf-8')
        self.assertNotIn(b'\r', data)
        self.assertIn('set -euo pipefail', text)
        self.assertIn('--store oracle-production', text)
        self.assertIn('--ledger /data/run/foodsafety-daily.json', text)    # a manual sync shares the collector's daily budget
        for forbidden in ('down -v', 'volume rm', 'DROP ', 'drop ', 'TRUNCATE', 'reset_target_schema', 'table_exists_action', 'oracle-test'):
            self.assertNotIn(forbidden, text)

    def test_the_ledger_keeps_its_mode_when_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'run' / 'foodsafety-daily.json'
            pd.write_ledger(path, '2026-12-07', 11)
            self.assertEqual(pd.read_ledger(path, '2026-12-07'), 11)
            self.assertEqual(pd.read_ledger(path, '2026-12-08'), 0)
            pd.write_ledger(path, '2026-12-07', 23)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'day': '2026-12-07', 'requests': 23})
            self.assertFalse(path.with_suffix('.tmp').exists())


# ---------------------------------------------------------------- provider client

class Client(unittest.TestCase):
    def setUp(self):
        self.sleeps = []

    def client(self, provider, budget=None, keys=KEYS):
        return pd.ProviderClient(keys, fetch_json=provider, sleep=self.sleeps.append, budget=budget)

    def test_pages_by_1000_until_the_total(self):
        rows = [{'PRDLST_REPORT_NO': str(n), 'PRDLST_NM': '약과 %d' % n, 'LAST_UPDT_DTM': '20261201'} for n in range(2345)]
        provider = Provider({'I1250': rows})
        got, total = self.client(provider).search('I1250', '약과')
        self.assertEqual((len(got), total), (2345, 2345))
        self.assertEqual([c[2:4] for c in provider.calls], [(1, 1000), (1001, 2000), (2001, 2345)])

    def test_incremental_search_sends_chng_dt_and_no_data_is_empty(self):
        provider = Provider(fixture_rows())
        got, total = self.client(provider).search('C002', '두쫀쿠', since='20261120')
        self.assertEqual(([r['PRDLST_REPORT_NO'] for r in got], total), (['20260280000021'], 1))
        self.assertEqual(provider.calls[0][4], '20261120')
        self.assertEqual(self.client(provider).search('I1250', '마라탕'), ([], 0))

    def test_transient_failures_are_retried_and_every_attempt_is_budgeted(self):
        provider = Provider(fixture_rows())
        provider.script = [code('I1250', 'ERROR-500'), OSError('reset')]
        budget = pd.Budget(10)
        client = self.client(provider, budget)
        got, total = client.search('I1250', '약과')
        self.assertEqual((len(got), total, client.requests, budget.used, self.sleeps), (2, 2, 3, 3, [3, 10]))

    def test_provider_limits_and_client_errors_are_not_retried(self):
        for response, kind in ((code('I1250', 'INFO-300'), 'provider_limit:INFO-300'),
                               (code('I1250', 'ERROR-503'), 'provider_limit:ERROR-503'),
                               (code('I1250', 'ERROR-310'), 'provider_code:ERROR-310'),
                               (HTTPError('u', 401, 'unauthorized', None, None), 'http_401')):
            provider = Provider(fixture_rows())
            provider.script = [response]
            with self.subTest(kind=kind), self.assertRaises(pd.ProviderError) as raised:
                self.client(provider).search('I1250', '약과')
            self.assertEqual((raised.exception.kind, len(provider.calls)), (kind, 1))
        provider = Provider(fixture_rows())
        provider.script = [HTTPError('u', 503, 'busy', None, None)] * 3
        with self.assertRaises(pd.ProviderError) as raised:
            self.client(provider).search('I1250', '약과')
        self.assertEqual((raised.exception.kind, len(provider.calls)), ('http_503', 3))

    def test_budget_and_missing_key_stop_before_a_request(self):
        rows = [{'PRDLST_REPORT_NO': str(n), 'PRDLST_NM': '약과', 'LAST_UPDT_DTM': '20261201'} for n in range(1500)]
        provider = Provider({'I1250': rows})
        with self.assertRaises(pd.BudgetExhausted):
            self.client(provider, pd.Budget(1)).search('I1250', '약과')
        self.assertEqual(len(provider.calls), 1)
        with self.assertRaises(pd.ProviderError) as raised:
            self.client(provider, keys={'I1250': ''}).search('I1250', '약과')
        self.assertEqual((raised.exception.kind, len(provider.calls)), ('missing_key', 1))

    def test_the_key_is_never_part_of_an_error(self):
        provider = Provider(fixture_rows())
        provider.script = [HTTPError('u', 401, 'unauthorized', None, None)]
        with self.assertRaises(pd.ProviderError) as raised:
            self.client(provider, keys={'I1250': 'SECRET-KEY'}).search('I1250', '약과')
        self.assertNotIn('SECRET-KEY', str(raised.exception) + raised.exception.kind)


# ---------------------------------------------------------------- store on a target

class TargetCase(unittest.TestCase):
    """One target per class (core schema + fs_* tables + the two approved foods); each test starts with empty fs_* rows."""

    @classmethod
    def make_target(cls):
        return SQLiteTarget(Path(cls.tmp.name) / 'target.sqlite3')

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = cls.make_target()
        cls.repo = TargetRepository(cls.db)
        cls.repo.migrate()
        cls.first_migration = pd.PublicDataStore(cls.db).migrate()
        with cls.db.transaction() as tx:
            for f in FOODS:
                cls.repo.upsert(tx, 'food_entities', {'food_id': f['food_id'], 'canonical_name': f['canonical_name'], 'entity_kind': f['entity_kind'],
                                                      'status': 'ACTIVE', 'revision': 1, 'default_scope': 'GLOBAL', 'merged_into': None,
                                                      'created_at': T0, 'updated_at': T0})
        settle_after_ddl(cls.db)

    @classmethod
    def tearDownClass(cls):
        close = getattr(cls.db, 'close', None)
        if close:
            close()
        cls.tmp.cleanup()

    def setUp(self):
        with self.db.transaction() as tx:
            for table in reversed(pds.TABLES):
                tx.execute('DELETE FROM %s' % table.name)
        self.clock = Clock(T0)
        self.store = pd.PublicDataStore(self.db, clock=self.clock)
        self.provider = Provider(fixture_rows())
        self.sleeps = []
        self.dir = Path(tempfile.mkdtemp(dir=self.tmp.name))

    # helpers -------------------------------------------------------

    def client(self, budget=100):
        return pd.ProviderClient(KEYS, fetch_json=self.provider, sleep=self.sleeps.append, budget=pd.Budget(budget))

    def app(self, db=None, public_data=True):
        """The app API over this target (the same wiring as app_api.main for a target store)."""
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import FoodAnalytics
        from food_trends.app_api import AppApi
        from food_trends.public_data_api import PublicDataSource
        db = db or self.db
        return AppApi(FoodAnalytics(TargetAnalyticsStore(TargetRepository(db))), public_data=PublicDataSource(db) if public_data else None)

    def controller(self, db=None):
        """The server's execution controller (refresh_supply) over this target, without the rest of the runtime."""
        from types import SimpleNamespace
        from food_trends.oracle_rss import OracleExecutionController
        controller = object.__new__(OracleExecutionController)
        db = db or self.db
        controller.execution, controller.last_supply = SimpleNamespace(repo=TargetRepository(db), db=db, now=self.clock), None
        return controller

    def loop_env(self, ledger, files):
        from food_trends.oracle_rss import OracleExecutionController
        real = pd.ProviderClient
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.dict('os.environ', {'FOODSAFETY_LEDGER': str(ledger), 'FOODSAFETY_DAILY_LIMIT': '50'}))
        stack.enter_context(mock.patch.object(public_supply, 'RECORD_DIR', files))
        stack.enter_context(mock.patch.object(foodsafety, 'load_keys', return_value=KEYS))
        stack.enter_context(mock.patch.object(pd, 'ProviderClient', side_effect=lambda keys: real(keys, fetch_json=self.provider, sleep=self.sleeps.append)))
        return stack, stack.enter_context(mock.patch.object(OracleExecutionController, 'discover_reports', return_value=None))

    def sync(self, budget=100, **kw):
        return pd.sync(self.store, FOODS, self.client(budget), now=self.clock(), **kw)

    def add_food(self, food_id, name, kind, aliases=()):
        """An approval (admin or trend bridge): an ACTIVE food entity with ACTIVE aliases; removed after the test."""
        with self.db.transaction() as tx:
            self.repo.upsert(tx, 'food_entities', {'food_id': food_id, 'canonical_name': name, 'entity_kind': kind, 'status': 'ACTIVE',
                                                   'revision': 1, 'default_scope': 'GLOBAL', 'merged_into': None,
                                                   'created_at': self.clock(), 'updated_at': self.clock()})
            for i, alias in enumerate(aliases):
                self.repo.upsert(tx, 'food_aliases', {'alias_id': 'ALIAS_%s_%d' % (food_id, i), 'food_id': food_id, 'surface_form': alias,
                                                      'normalized_form': alias, 'scope': 'GLOBAL', 'normalization_version': 'test',
                                                      'status': 'ACTIVE', 'revision': 1, 'created_at': self.clock(), 'updated_at': self.clock()})

        def remove():
            with self.db.transaction() as tx:
                for table in ('fs_food_links', 'fs_food_sync', 'food_aliases', 'food_entities'):
                    tx.execute('DELETE FROM %s WHERE food_id=:b_f' % table, {'b_f': food_id})
        self.addCleanup(remove)

    def count(self, table, where='1=1', binds=None):
        with self.db.transaction() as tx:
            return int(tx.scalar('SELECT count(*) FROM %s WHERE %s' % (table, where), binds or {}))

    def counts(self):
        return {t.name: self.count(t.name) for t in pds.TABLES}

    def one(self, sql, binds=None):
        with self.db.transaction() as tx:
            rows = tx.rows(sql, binds or {})
            return {k: (v.read() if hasattr(v, 'read') else v) for k, v in rows[0].items()} if rows else None

    def reader(self, fn):
        with self.db.transaction() as tx:
            if self.db.dialect == 'oracle':
                tx.execute('SET TRANSACTION READ ONLY')   # how the app API reads
            return fn(pd.PublicDataReader(tx, self.db.dialect))

    def drop(self, report_no):
        for rows in self.provider.rows.values():
            rows[:] = [r for r in rows if r['PRDLST_REPORT_NO'] != report_no]

    def row(self, service, report_no):
        return next(r for r in self.provider.rows[service] if r['PRDLST_REPORT_NO'] == report_no)


class PublicDataOnTarget(TargetCase):
    """The pipeline's flows on the SQLite stand-in (and, by OraclePublicData, on Oracle)."""

    # schema --------------------------------------------------------

    def test_migrate_is_explicit_idempotent_and_checksummed(self):
        self.assertEqual(self.first_migration['applied'], [1])
        self.assertEqual(self.first_migration['created_objects'], len(pds.ddl(self.db.dialect)))
        self.assertEqual(self.store.migrate(), {'version': 1, 'applied': [], 'created_objects': 0})
        self.assertTrue(self.store.ready())
        with self.db.transaction() as tx:
            tx.execute("UPDATE fs_schema_migrations SET checksum='tampered'")
        try:
            with self.assertRaises(IntegrityViolation) as raised:
                self.store.migrate()
            self.assertEqual(raised.exception.code, 'public_data_schema_checksum_mismatch')
        finally:
            with self.db.transaction() as tx:
                tx.execute('UPDATE fs_schema_migrations SET checksum=:b_c', {'b_c': pds.checksum(self.db.dialect)})
        self.assertEqual(self.repo.schema_version(), target_schema.TARGET_SCHEMA_VERSION)   # the core schema is untouched

    # sync ----------------------------------------------------------

    def test_full_sync_stores_products_makers_types_ingredients_links_and_records(self):
        report = self.sync()
        self.assertEqual((report['status'], report['requests'], report['rows_fetched']), ('SUCCEEDED', 6, 7 + 7))
        self.assertEqual([f['mode'] for f in report['foods']], ['FULL', 'FULL'])
        self.assertEqual(self.count('fs_products'), 8)
        self.assertEqual(self.count('fs_products', 'has_i1250=1 AND has_c002=1'), 6)
        self.assertEqual(self.count('fs_products', 'has_i1250=0'), 1)                       # C002 only
        self.assertEqual(self.count('fs_products', 'has_c002=0'), 1)                        # I1250 only, no raw materials
        self.assertEqual((self.count('fs_makers'), self.count('fs_food_types')), (5, 2))
        self.assertEqual(self.count('fs_product_ingredients'), 7 + 4 + 7 + 4 + 4 + 4 + 3)
        self.assertEqual(self.count('fs_product_ingredients', 'order_no IS NULL'), 0)
        self.assertEqual(self.count('fs_source_rows'), 14)
        self.assertEqual((self.count('fs_food_links', 'food_id=:b_f', {'b_f': DUJ['food_id']}),
                          self.count('fs_food_links', 'food_id=:b_f', {'b_f': YAK['food_id']})), (6, 2))
        link = self.one("SELECT matched_name,match_kind,match_version FROM fs_food_links WHERE report_no='20110275040698'")
        self.assertEqual(link, {'matched_name': '두바이쫀득쿠키', 'match_kind': foodsafety.match_kind('두바이쫀득쿠키 말차', DUJ['aliases']),
                                'match_version': pd.MATCH_VERSION})
        self.assertEqual(self.one("SELECT match_kind FROM fs_food_links WHERE report_no='20250280000011'")['match_kind'], 'derived')
        run = self.one('SELECT status,run_kind,trigger_kind,requests,rows_fetched,products_new FROM fs_collection_runs')
        self.assertEqual(run, {'status': 'SUCCEEDED', 'run_kind': 'SYNC', 'trigger_kind': 'MANUAL', 'requests': 6, 'rows_fetched': 14, 'products_new': 8})
        with self.db.transaction() as tx:
            record = self.store.record(tx, DUJ['food_id'])
            state = self.store.sync_state(tx)[DUJ['food_id']]
        self.assertEqual(record['record_version'], public_supply.RECORD_VERSION)
        self.assertEqual(record['counts']['products'], 6)
        self.assertEqual(record['searched_names'], ['두쫀쿠', '두바이쫀득쿠키'])
        self.assertEqual(state['source_totals_json'], {'두쫀쿠': {'I1250': 4, 'C002': 4}, '두바이쫀득쿠키': {'I1250': 1, 'C002': 1}})
        self.assertEqual((state['last_mode'], state['last_full_success_at']), ('FULL', T0))
        files = public_supply.FilePublicSupply(self.dir)    # the record keeps the shape the app already serves
        files.put(record)
        self.assertEqual(files.get(DUJ['food_id']), record)

    def test_a_product_both_search_names_return_is_stored_linked_and_counted_once(self):
        # 두쫀쿠 and its alias 두바이쫀득쿠키 are searched separately; a product named with both words comes back from both
        # searches (I1250 and C002). It is one product, one link (to the first name), one count; each name's provider total keeps it.
        both = ('20110275040699', '두쫀쿠(두바이쫀득쿠키) 오리지널', '20260220', '파파브레드', '20110275040', '과자', '밀가루, 카다이프, 피스타치오, 버터')
        self.provider.rows['I1250'].append(i_row(*both[:6]))
        self.provider.rows['C002'].append(c_row(*both))
        report = self.sync()
        self.assertEqual((report['status'], report['requests']), ('SUCCEEDED', 6))
        self.assertEqual(sum(1 for service, name, *_ in self.provider.calls if name == '두바이쫀득쿠키'), 2)   # the alias was searched
        no = {'b_n': both[0]}
        self.assertEqual(self.count('fs_products', 'report_no=:b_n', no), 1)
        self.assertEqual(self.count('fs_source_rows', 'report_no=:b_n', no), 2)        # one I1250 row and one C002 row, not four
        self.assertEqual(self.count('fs_product_ingredients', 'report_no=:b_n', no), 4)
        self.assertEqual(self.count('fs_food_links', 'report_no=:b_n', no), 1)
        self.assertEqual(self.one('SELECT matched_name FROM fs_food_links WHERE report_no=:b_n', no)['matched_name'], '두쫀쿠')
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': DUJ['food_id']}), 7)
        with self.db.transaction() as tx:
            record = self.store.record(tx, DUJ['food_id'])
            state = self.store.sync_state(tx)[DUJ['food_id']]
        self.assertEqual((record['counts']['products'], record['market']['products']), (7, 7))
        self.assertEqual(state['source_totals_json'], {'두쫀쿠': {'I1250': 5, 'C002': 5}, '두바이쫀득쿠키': {'I1250': 2, 'C002': 2}})
        analysis = self.reader(lambda r: r.food_analysis(DUJ['food_id'], match=('core', 'derived', 'other')))
        self.assertEqual(sum(m['products'] for m in analysis['monthly']), 7)                # the monthly series counts it once too

    def test_a_rerun_writes_nothing_new(self):
        self.sync()
        before = self.counts()
        self.clock.advance(hours=1)
        report = self.sync(force_full=True)
        for food in report['foods']:
            self.assertEqual({k: food[k] for k in ('source_new', 'source_changed', 'products_new', 'products_changed', 'links_new',
                                                   'links_revoked', 'ingredient_rows')}, dict.fromkeys(
                ('source_new', 'source_changed', 'products_new', 'products_changed', 'links_new', 'links_revoked', 'ingredient_rows'), 0))
        self.assertEqual((report['products_unchanged'], report['products_new']), (8, 0))
        after = self.counts()
        self.assertEqual(after.pop('fs_collection_runs'), before.pop('fs_collection_runs') + 1)
        self.assertEqual(after, before)
        self.assertEqual(self.count('fs_source_rows', 'last_run_id=:b_r', {'b_r': report['run_id']}), 14)   # seen again, not rewritten
        self.assertEqual(self.count('fs_source_rows', 'version_no<>1'), 0)

    def test_a_changed_row_keeps_its_previous_version(self):
        self.sync()
        self.clock.advance(days=1)
        self.row('I1250', '2021036314847').update(POG_DAYCNT='제조일로부터 60일', LAST_UPDT_DTM='20261202')
        self.row('C002', '2021036314847').update(RAWMTRL_NM='탈지분유, 피스타치오, 가공버터', RAWMTRL_ORDNO='1,2,3', CHNG_DT='20261202')
        report = self.sync(force_full=True)
        duj = report['foods'][0]
        self.assertEqual((duj['source_changed'], duj['products_changed'], duj['products_new']), (2, 1, 0))
        self.assertEqual(self.count('fs_source_row_history'), 2)
        history = self.one("SELECT version_no,payload_json,replaced_by_run FROM fs_source_row_history WHERE service='I1250'")
        self.assertEqual((history['version_no'], pd._json(history['payload_json'])['POG_DAYCNT'], history['replaced_by_run']),
                         (1, '제조일로부터 30일', report['run_id']))
        self.assertEqual(self.one("SELECT version_no,source_changed_on FROM fs_source_rows WHERE service='I1250' AND report_no='2021036314847'"),
                         {'version_no': 2, 'source_changed_on': '20261202'})
        self.assertEqual(self.one("SELECT shelf_life,last_updated_on FROM fs_products WHERE report_no='2021036314847'"),
                         {'shelf_life': '제조일로부터 60일', 'last_updated_on': '2026-12-02'})
        self.assertEqual(self.count('fs_product_ingredients', "report_no='2021036314847'"), 3)
        self.assertEqual(self.count('fs_ingredients', "normalized_name='화이트초콜릿(설탕,코코아버터(가나산))'"), 1)   # never deleted

    def test_a_full_search_revokes_links_an_incremental_one_cannot(self):
        self.sync()
        self.drop('20250280000011')
        self.clock.advance(days=1)
        report = self.sync()
        self.assertEqual([f['mode'] for f in report['foods']], ['INCREMENTAL', 'INCREMENTAL'])
        self.assertEqual(self.count('fs_food_links', "status='ACTIVE'"), 8)
        report = self.sync(force_full=True)
        self.assertEqual(report['foods'][0]['links_revoked'], 1)
        self.assertEqual(self.one("SELECT status FROM fs_food_links WHERE report_no='20250280000011'")['status'], 'REVOKED')
        self.assertEqual(self.count('fs_products'), 8)                     # the product and its history stay
        self.provider.rows = fixture_rows()
        self.sync(force_full=True)
        link = self.one("SELECT status,revoked_at FROM fs_food_links WHERE report_no='20250280000011'")
        self.assertEqual(link, {'status': 'ACTIVE', 'revoked_at': None})

    def test_incremental_sync_asks_for_changed_rows_only(self):
        self.sync()
        self.clock.advance(days=1)
        self.provider.rows['I1250'].append(i_row('20260280000031', '두쫀쿠 라이트', '20261201', '꼬랑지마카롱', '20200280351', '과자', changed='20261202'))
        self.provider.rows['C002'].append(c_row('20260280000031', '두쫀쿠 라이트', '20261201', '꼬랑지마카롱', '20200280351', '과자', '카다이프, 설탕',
                                                changed='20261202'))
        self.provider.calls.clear()
        report = self.sync()
        self.assertEqual({c[4] for c in self.provider.calls}, {'20261130'})   # the day before the last success, in KST
        self.assertEqual((report['requests'], report['products_new'], report['rows_fetched']), (6, 1, 2))
        self.assertEqual(self.count('fs_products'), 9)
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': DUJ['food_id']}), 7)
        with self.db.transaction() as tx:
            state = self.store.sync_state(tx)[DUJ['food_id']]
            record = self.store.record(tx, DUJ['food_id'])
        self.assertEqual((state['last_mode'], state['last_full_success_at'], state['last_success_at']), ('INCREMENTAL', T0, self.clock()))
        self.assertEqual(record['counts']['products'], 7)
        self.clock.advance(days=7)
        self.assertEqual([f['mode'] for f in self.sync()['foods']], ['FULL', 'FULL'])

    def test_the_budget_skips_whole_foods(self):
        report = self.sync(budget=5)                                           # 두쫀쿠 needs 4, 약과 2
        self.assertEqual((report['status'], report['skipped_for_budget'], report['requests']), ('PARTIAL', [YAK['food_id']], 4))
        self.assertEqual(self.one('SELECT status FROM fs_collection_runs')['status'], 'PARTIAL')
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': YAK['food_id']}), 0)

    def test_a_provider_limit_stops_the_run(self):
        self.provider.script = [code('I1250', 'INFO-300')]
        report = self.sync()
        self.assertEqual((report['status'], report['failed'], report['requests']), ('FAILED', [DUJ['food_id'], YAK['food_id']], 1))
        self.assertEqual(self.one('SELECT status,error_kind FROM fs_collection_runs'), {'status': 'FAILED', 'error_kind': 'provider_limit:INFO-300'})
        self.assertEqual(self.one('SELECT last_error_kind,last_success_at FROM fs_food_sync WHERE food_id=:b_f', {'b_f': DUJ['food_id']}),
                         {'last_error_kind': 'provider_limit:INFO-300', 'last_success_at': None})
        self.assertEqual(self.count('fs_products'), 0)

    def test_a_failed_food_keeps_what_it_had(self):
        self.sync()
        before = self.counts()
        self.clock.advance(days=1)
        self.provider.script = [HTTPError('u', 503, 'busy', None, None)] * 3
        report = self.sync()
        self.assertEqual((report['status'], report['failed']), ('PARTIAL', [DUJ['food_id']]))
        self.assertEqual(self.sleeps, [3, 10])
        with self.db.transaction() as tx:
            state = self.store.sync_state(tx)
        self.assertEqual((state[DUJ['food_id']]['last_success_at'], state[YAK['food_id']]['last_success_at']), (T0, self.clock()))
        self.assertEqual(self.one('SELECT last_error_kind FROM fs_food_sync WHERE food_id=:b_f', {'b_f': DUJ['food_id']})['last_error_kind'], 'http_503')
        after = self.counts()
        self.assertEqual(after.pop('fs_collection_runs'), before.pop('fs_collection_runs') + 1)
        self.assertEqual(after, before)

    def test_a_store_error_fails_one_food_and_a_unique_race_is_retried(self):
        original = self.store.apply

        def failing(tx, run_id, food, *args, **kw):
            if food['food_id'] == DUJ['food_id']:
                raise TargetError('storage_unavailable')
            return original(tx, run_id, food, *args, **kw)

        with mock.patch.object(self.store, 'apply', side_effect=failing):
            report = self.sync()
        self.assertEqual((report['status'], report['failed']), ('PARTIAL', [DUJ['food_id']]))
        self.assertEqual(report['foods'][0]['error'], 'store:storage_unavailable')
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': DUJ['food_id']}), 0)
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': YAK['food_id']}), 2)
        calls = []

        def racing(*args, **kw):
            calls.append(1)
            if len(calls) == 1:
                raise UniqueViolation('unique_violation')
            return original(*args, **kw)

        self.clock.advance(hours=1)
        with mock.patch.object(self.store, 'apply', side_effect=racing):
            report = self.sync(food_ids=[DUJ['food_id']])
        self.assertEqual((report['status'], len(calls)), ('SUCCEEDED', 2))
        self.assertEqual(self.count('fs_food_links', 'food_id=:b_f', {'b_f': DUJ['food_id']}), 6)

    def test_sync_due_runs_once_per_korean_day_inside_the_shared_ledger(self):
        ledger = self.dir / 'foodsafety-daily.json'
        client = pd.ProviderClient(KEYS, fetch_json=self.provider, sleep=self.sleeps.append)
        report = pd.sync_due(self.store, FOODS, ledger, now=self.clock(), client=client)
        self.assertEqual((report['status'], report['day']), ('SUCCEEDED', '2026-12-01'))
        self.assertEqual(json.loads(ledger.read_text(encoding='utf-8')), {'day': '2026-12-01', 'requests': 6})
        self.assertEqual(self.one('SELECT trigger_kind FROM fs_collection_runs')['trigger_kind'], 'AUTOMATIC')
        calls = len(self.provider.calls)
        again = pd.sync_due(self.store, FOODS, ledger, now=self.clock.advance(hours=1), client=client)
        self.assertEqual((again['status'], len(self.provider.calls)), ('NOTHING_DUE', calls))
        self.clock.advance(hours=12)                                           # 2026-12-01 16:00 UTC = 2026-12-02 01:00 KST
        ledger.write_text(json.dumps({'day': '2026-12-02', 'requests': 48}), encoding='utf-8')   # other 식품안전나라 calls today
        report = pd.sync_due(self.store, FOODS, ledger, now=self.clock(), client=client)
        self.assertEqual((report['day'], report['status'], report['skipped_for_budget']), ('2026-12-02', 'PARTIAL', [DUJ['food_id']]))
        self.assertEqual(json.loads(ledger.read_text(encoding='utf-8')), {'day': '2026-12-02', 'requests': 50})
        self.assertIsNone(pd.sync_due(self.store, FOODS, self.dir / 'other.json', now=self.clock(), keys={'I1250': '', 'C002': ''}))
        self.assertFalse((self.dir / 'other.json').exists())

    # earlier file cache ------------------------------------------

    def write_cache(self, food, aliases, numbers, fetched_at='2026-11-20T01:00:00Z', name=None):
        rows = fixture_rows()
        i = [r for r in rows['I1250'] if r['PRDLST_REPORT_NO'] in numbers]
        c = [r for r in rows['C002'] if r['PRDLST_REPORT_NO'] in numbers]
        report = foodsafety.build_report(food, aliases, i, c, fetched_at=fetched_at)
        path = self.dir / 'cache' / (name or '%s-0001.json' % food)
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        return path

    def test_the_earlier_cache_is_loaded_without_a_call_and_then_superseded(self):
        numbers = ['20200280351531', '2021036314847', '20110275040697', '20110275040698']
        self.write_cache('두쫀쿠', ['두바이쫀득쿠키'], numbers)
        self.write_cache('마라탕', [], numbers[:1])
        (self.dir / 'cache' / 'notes.json').write_text('{"x": 1}', encoding='utf-8')
        result = pd.import_legacy(self.store, FOODS, self.dir / 'cache')
        self.assertEqual(self.provider.calls, [])
        self.assertEqual((result['status'], result['products_new'], result['rows_fetched']), ('SUCCEEDED', 4, 4))
        self.assertEqual(sorted(u['reason'] for u in result['unmatched_files']), ['no_matching_approved_food', 'not_a_food_cache'])
        self.assertEqual(self.count('fs_products', "origin='legacy_cache' AND has_i1250=0"), 4)
        self.assertEqual(self.count('fs_product_ingredients'), 7 + 4 + 7 + 4)
        with self.db.transaction() as tx:
            state = self.store.sync_state(tx)[DUJ['food_id']]
            record = self.store.record(tx, DUJ['food_id'])
        self.assertEqual((state['last_mode'], state['last_full_success_at']), ('LEGACY', None))
        self.assertEqual(state['last_success_at'], datetime(2026, 11, 20, 1, 0, tzinfo=timezone.utc))   # when the cache was fetched
        self.assertEqual((record['counts']['products'], record['fetched_at']), (4, '2026-11-20T01:00:00Z'))
        self.assertEqual(pd.import_legacy(self.store, FOODS, self.dir / 'cache')['products_unchanged'], 4)   # idempotent
        report = self.sync()
        self.assertEqual(report['foods'][0]['mode'], 'FULL')                   # a cache is never a full search
        self.assertEqual(self.count('fs_products', "origin='live_api'"), 8)
        self.assertEqual(self.count('fs_source_rows', "service='LEGACY'"), 4)  # provenance kept
        detail = self.reader(lambda r: r.product('2021036314847'))
        self.assertEqual([p['dataset'] for p in detail['provenance']], ['C002', 'I1250', 'LEGACY'])

    # reads -------------------------------------------------------

    def test_reader_filters_pages_and_details(self):
        self.sync()

        def read(r):
            out = {}
            items, out['food'] = r.products({'food_id': DUJ['food_id']}, 0, 2)
            out['first'] = [i['report_no'] for i in items]
            out['core'] = r.products({'food_id': DUJ['food_id'], 'match': 'core'}, 0, 50)[1]
            out['q'] = r.products({'q': '두쫀쿠'}, 0, 50)[1]
            out['maker'] = r.products({'maker_id': 'LCNS_2021036314'}, 0, 50)[1]
            types = {t['name']: t for t in r.food_types(DUJ['food_id'])}
            out['types'] = {k: v['products'] for k, v in types.items()}
            out['bread'] = r.products({'food_type_id': types['빵류']['food_type_id']}, 0, 50)[1]
            out['ended'] = r.products({'production': 'ended'}, 0, 50)[1]
            out['active'] = r.products({'production': 'active'}, 0, 50)[1]
            out['window'] = r.products({'reported_from': '2026-02-19', 'reported_to': '2026-03-18'}, 0, 50)[1]
            page, out['all'] = r.products({}, 6, 5, sort='name')
            out['page'] = len(page)
            sugar, out['sugar_total'] = r.ingredients('설탕', None, None, 0, 10)
            out['sugar'] = {i['name']: i['products'] for i in sugar}
            out['water'] = [(i['name'], i['products'], i['kind']) for i in r.ingredients(None, 'WATER', None, 0, 10)[0]]
            pistachio = [i for i in r.ingredients('피스타치오', 'INGREDIENT', None, 0, 10)[0] if i['name'] == '피스타치오'][0]
            out['pistachio'] = [i['report_no'] for i in r.products({'ingredient_id': pistachio['ingredient_id']}, 0, 10)[0]]
            makers, out['makers_total'] = r.makers(None, DUJ['food_id'], 0, 10)
            out['makers'] = sorted((m['name'], m['products']) for m in makers)
            out['detail'] = r.product('2021036314847')
            out['c_only'] = r.product('20260280000021')
            out['none'] = r.product('nope')
            out['stats'] = r.stats()
            out['analysis'] = r.food_analysis(DUJ['food_id'], ('core', 'derived'))
            return out

        out = self.reader(read)
        self.assertEqual((out['food'], out['first']), (6, ['20260280000021', '2021036314847']))
        self.assertEqual(out['core'], sum(foodsafety.match_kind(n, DUJ['aliases']) == 'core' for _, n, *rest in PRODUCTS[:5] + [C002_ONLY]))
        self.assertEqual((out['q'], out['maker'], out['bread'], out['ended'], out['active'], out['window']), (5, 2, 1, 1, 6, 4))
        self.assertEqual(out['types'], {'과자': 5, '빵류': 1})
        self.assertEqual((out['all'], out['page']), (8, 2))
        self.assertEqual(out['sugar'], {'설탕': 3, '백설탕': 1, '화이트초콜릿(설탕,코코아버터(가나산))': 1})
        self.assertEqual(out['sugar_total'], 3)
        self.assertEqual(out['water'], [('정제수', 2, 'WATER')])
        self.assertEqual(out['pistachio'], ['2021036314847'])
        self.assertEqual((out['makers_total'], out['makers']), (3, [('금강베이커리', 2), ('꼬랑지마카롱', 2), ('파파브레드', 2)]))
        detail = out['detail']
        self.assertEqual((detail['datasets'], detail['production'], detail['maker']['maker_id']), (['I1250', 'C002'], 'active', 'LCNS_2021036314'))
        self.assertEqual([(i['position'], i['order_no'], i['label']) for i in detail['ingredients']][1],
                         (2, 2, '화이트초콜릿(설탕, 코코아버터(가나산))'))
        self.assertEqual(detail['ingredients'][1]['detail'], '설탕,코코아버터(가나산)')
        self.assertEqual([(f['food_id'], f['matched_name']) for f in detail['foods']], [(DUJ['food_id'], '두쫀쿠')])
        self.assertEqual([p['dataset'] for p in detail['provenance']], ['C002', 'I1250'])
        self.assertEqual((out['c_only']['datasets'], out['c_only']['production']), (['C002'], 'unknown'))
        self.assertIsNone(out['none'])
        counts = out['stats']['counts']
        self.assertEqual((counts['products'], counts['products_with_both_datasets'], counts['makers'], counts['food_product_links']), (8, 6, 5, 8))
        self.assertEqual(counts['source_rows'], {'C002': 7, 'I1250': 7, 'LEGACY': 0})
        coverage = {f['food_id']: f for f in out['stats']['foods']}
        self.assertEqual((coverage[DUJ['food_id']]['linked_products'], coverage[DUJ['food_id']]['provider_i1250_total_for_names']), (6, 5))
        self.assertEqual(out['stats']['last_successful_sync_at'], '2026-12-01T03:00:00Z')
        monthly = out['analysis']['monthly']
        self.assertEqual([(m['month'], m['products'], m['makers'], m['new_makers'], m['cumulative_makers']) for m in monthly],
                         [('2026-01', 1, 1, 1, 1), ('2026-02', 2, 1, 1, 2), ('2026-03', 2, 1, 1, 3), ('2026-11', 1, 1, 0, 3)])
        year = out['analysis']['ingredients_by_year'][0]
        self.assertEqual((year['year'], year['products'], year['products_with_materials']), ('2026', 6, 5))
        self.assertTrue(all(0 < t['share'] <= 1 for t in year['top']))

    def test_an_undated_product_never_leads_a_list(self):
        self.provider.rows['I1250'].append(i_row('20250280000099', '두쫀쿠 무일자', '', '꼬랑지마카롱', '20200280351', '과자'))
        self.sync()
        first = self.reader(lambda r: [i['report_no'] for i in r.products({'food_id': DUJ['food_id']}, 0, 50)[0]])
        self.assertEqual((first[0], first[-1]), ('20260280000021', '20250280000099'))

    def test_like_wildcards_in_a_query_are_literal(self):
        self.sync()
        self.assertEqual(self.reader(lambda r: r.products({'q': '%'}, 0, 10)[1]), 0)
        self.assertEqual(self.reader(lambda r: r.products({'q': '_'}, 0, 10)[1]), 0)

    def test_products_of_one_day_are_listed_by_report_number_and_verify_notes_tie_order(self):
        self.sync()
        with self.db.transaction() as tx:
            record = self.store.record(tx, DUJ['food_id'])
        recent = [p['report_no'] for p in record['recent_products']]
        self.assertLess(recent.index('20110275040698'), recent.index('20110275040697'))
        records = self.dir / 'records'
        records.mkdir()
        (records / 'FOOD_DUJ.json').write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
        swapped = dict(record, recent_products=list(record['recent_products']))
        a, b = recent.index('20110275040698'), recent.index('20110275040697')
        swapped['recent_products'][a], swapped['recent_products'][b] = swapped['recent_products'][b], swapped['recent_products'][a]
        (records / 'FOOD_YAK.json').write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
        (records / 'FOOD_NONE.json').write_text('{}', encoding='utf-8')
        result = {r['food_id']: r for r in pd.verify_records(self.store, records)}
        self.assertTrue(result['FOOD_DUJ']['equal'])
        self.assertFalse(result['FOOD_YAK']['equal'])
        self.assertEqual(result['FOOD_NONE']['reason'], 'no_record_in_oracle')
        (records / 'FOOD_DUJ.json').write_text(json.dumps(swapped, ensure_ascii=False), encoding='utf-8')
        tie = {r['food_id']: r for r in pd.verify_records(self.store, records)}['FOOD_DUJ']
        self.assertEqual((tie['equal'], tie['differing_fields']), (False, ['recent_products']))
        self.assertIn('same report dates', tie['recent_products'])

    def test_the_app_reads_records_from_the_store(self):
        files = public_supply.FilePublicSupply(self.dir / 'files')
        self.sync()
        with self.db.transaction() as tx:
            stored = self.store.record(tx, DUJ['food_id'])
        files.put(dict(stored, counts=dict(stored['counts'], products=999)))   # a stale file must not win once the store is ready
        supply = pd.OraclePublicSupply(self.db, fallback=files)
        self.assertEqual(supply.get(DUJ['food_id']), stored)
        self.assertIsNone(supply.get('FOOD_UNSYNCED'))                         # NOT_COLLECTED, not the file
        with self.assertRaises(ValueError):
            supply.get('../x')
        with self.db.transaction() as tx:
            self.store._update(tx, 'fs_food_sync', {'food_id': YAK['food_id'], 'record_json': dict(stored)}, ['record_json'])
        with self.assertRaises(public_supply.RecordUnreadable) as raised:
            supply.get(YAK['food_id'])
        self.assertEqual(raised.exception.reason, 'public_supply_record_food_mismatch')

    def test_rebuild_relabels_ingredients_of_an_earlier_rule_version_and_keeps_the_label_text(self):
        self.sync()
        with self.db.transaction() as tx:
            segments = tx.rows('SELECT report_no,position,ingredient_id,raw_segment,order_no FROM fs_product_ingredients ORDER BY report_no,position')
            iid = tx.scalar("SELECT ingredient_id FROM fs_ingredients WHERE normalized_name='밀가루'")
            tx.execute("UPDATE fs_ingredients SET kind='ADDITIVE', rule_group=NULL, rule_version='fs-ingredient-rules-v1' WHERE ingredient_id=:b_i", {'b_i': iid})
            tx.execute("UPDATE fs_ingredients SET rule_version='fs-ingredient-rules-v1' WHERE normalized_name='설탕'")
        result = pd.rebuild(self.store, FOODS)
        self.assertEqual((result['status'], result['rule_version']), ('SUCCEEDED', pd.RULE_VERSION))
        self.assertEqual(result['ingredients_relabelled'], [{'name': '밀가루', 'from': ['ADDITIVE', None], 'to': ['INGREDIENT', '밀가루']}])
        self.assertEqual(self.count('fs_ingredients', 'rule_version<>:b_v', {'b_v': pd.RULE_VERSION}), 0)   # the version moved on everywhere
        with self.db.transaction() as tx:
            self.assertEqual(tx.rows('SELECT report_no,position,ingredient_id,raw_segment,order_no FROM fs_product_ingredients '
                                     'ORDER BY report_no,position'), segments)                          # the label text is untouched
        self.assertEqual(pd.rebuild(self.store, FOODS)['ingredients_relabelled'], [])                   # a second rebuild changes nothing

    def test_rebuild_recomputes_matches_and_records_without_a_call(self):
        self.sync()
        calls = len(self.provider.calls)
        before = self.counts()
        with mock.patch.object(foodsafety, 'match_kind', side_effect=lambda name, names, food_type=None: 'derived' if '대왕' in (name or '') else 'core'):
            result = pd.rebuild(self.store, FOODS + [{'food_id': 'FOOD_NEW', 'canonical_name': '신메뉴', 'aliases': []}])
        self.assertEqual(len(self.provider.calls), calls)
        self.assertEqual((result['status'], result['not_synced']), ('SUCCEEDED', ['FOOD_NEW']))
        duj = result['foods'][0]
        self.assertEqual((duj['links'], duj['match_changes']), (6, {'core->derived': 1, 'derived->core': 1}))
        self.assertEqual(self.one("SELECT match_kind FROM fs_food_links WHERE report_no='20110275040697'")['match_kind'], 'derived')
        with self.db.transaction() as tx:
            record = self.store.record(tx, DUJ['food_id'])
            state = self.store.sync_state(tx)[DUJ['food_id']]
        self.assertEqual((record['counts']['products'], record['counts']['core_products'], record['fetched_at']), (6, 5, '2026-12-01T03:00:00Z'))
        self.assertEqual((state['last_success_at'], state['last_mode']), (T0, 'FULL'))           # sync state untouched
        after = self.counts()
        self.assertEqual(after.pop('fs_collection_runs'), before.pop('fs_collection_runs') + 1)
        self.assertEqual(after, before)
        self.assertEqual(self.one("SELECT run_kind,status FROM fs_collection_runs WHERE run_id=:b_r", {'b_r': result['run_id']}),
                         {'run_kind': 'REBUILD', 'status': 'SUCCEEDED'})

    def test_app_routes_answer_from_the_store_within_the_contract(self):
        from food_trends import app_contract as contract
        doc, api = contract.openapi(), self.app()
        P = '/api/v1/public-data'

        def get(target, status=200):
            code, body, _ = api.handle('GET', target, {'Host': '127.0.0.1:8030'})
            self.assertEqual(code, status, (target, body))
            _, operation = contract.operation_for(doc, target.split('?')[0])
            schema = (contract.response_schema(doc, operation, code) if str(code) in operation['responses']
                      else {'$ref': '#/components/schemas/ErrorResponse'})
            self.assertEqual(contract.check(doc, body, schema), [], target)
            return body

        before = get(P + '/foods/FOOD_DUJ/analysis')['data']                    # never synced: no number is made up
        self.assertEqual((before['state'], before['monthly'], before['last_success_at']), ('NOT_COLLECTED', [], None))
        self.assertEqual(get(P + '/products')['page']['total_items'], 0)
        self.sync()
        first = get(P + '/products?limit=3')
        self.assertEqual((first['page']['total_items'], len(first['data']['items'])), (self.count('fs_products'), 3))
        rest = get(P + '/products?limit=3&cursor=' + first['page']['next_cursor'])
        nos = [p['report_no'] for p in first['data']['items'] + rest['data']['items']]
        self.assertEqual(len(set(nos)), 6)
        self.assertEqual(get(P + '/products?limit=3&q=x&cursor=' + first['page']['next_cursor'], 400)['error']['code'], 'INVALID_CURSOR')
        core = get(P + '/products?food_id=FOOD_DUJ&match=core&limit=100')['data']['items']
        self.assertEqual(len(core), self.count('fs_food_links', "food_id='FOOD_DUJ' AND status='ACTIVE' AND match_kind='core'"))
        detail = get(P + '/products/20200280351531')['data']
        self.assertEqual([i['label'] for i in detail['ingredients']],
                         ['땅콩또는견과류가공품', '백설탕', '건면', '물엿', '카카오분말', '버터', '정제수'])
        self.assertEqual([f['food_id'] for f in detail['foods']], ['FOOD_DUJ'])
        self.assertEqual(sorted(p['dataset'] for p in detail['provenance']), ['C002', 'I1250'])
        self.assertEqual(get(P + '/products/20250280000011')['data']['ingredients'], [])  # no C002 row: empty, not invented
        self.assertEqual(get(P + '/products/1', 404)['error']['code'], 'PRODUCT_NOT_FOUND')
        for bad in ('/products/12a', '/products?match=core', '/products?reported_from=2026-03-01&reported_to=2026-01-01',
                    '/products?maker_id=x', '/products?sort=price', '/ingredients?kind=SUGAR', '/products?q=' + 'a' * 101):
            self.assertEqual(get(P + bad, 400)['error']['code'], 'INVALID_PARAMETER', bad)
        self.assertEqual(get(P + '/products?food_id=FOOD_NOPE', 404)['error']['code'], 'FOOD_NOT_FOUND')
        butter = next(i for i in get(P + '/ingredients?q=버터&limit=5')['data']['items'] if i['name'] == '버터')
        self.assertEqual(get(P + '/products?ingredient_id=' + butter['ingredient_id'])['page']['total_items'], butter['products'])
        makers = get(P + '/makers?food_id=FOOD_DUJ')['data']['items']
        self.assertEqual(sum(m['products'] for m in makers), self.count('fs_food_links', "food_id='FOOD_DUJ' AND status='ACTIVE'"))
        self.assertEqual(sum(t['products'] for t in get(P + '/food-types')['data']['items']), self.count('fs_products'))
        status = get(P + '/status')['data']
        self.assertEqual(status['counts']['products'], self.count('fs_products'))
        self.assertEqual([f['food_id'] for f in status['foods']], ['FOOD_DUJ', 'FOOD_YAK'])
        analysis = get(P + '/foods/FOOD_DUJ/analysis')['data']
        dated_core = self.count('fs_food_links l JOIN fs_products p ON p.report_no=l.report_no',
                                "l.food_id='FOOD_DUJ' AND l.status='ACTIVE' AND l.match_kind='core' AND p.reported_month IS NOT NULL")
        self.assertEqual((analysis['state'], sum(m['products'] for m in analysis['monthly'])), ('COLLECTED', dated_core))
        core_only = sum(m['products'] for m in get(P + '/foods/FOOD_YAK/analysis')['data']['monthly'])
        wider = sum(m['products'] for m in get(P + '/foods/FOOD_YAK/analysis?match=core_and_derived')['data']['monthly'])
        self.assertEqual(wider - core_only, self.count('fs_food_links l JOIN fs_products p ON p.report_no=l.report_no',
                                                       "l.food_id='FOOD_YAK' AND l.status='ACTIVE' AND l.match_kind='derived' AND p.reported_month IS NOT NULL"))
        self.assertEqual(get(P + '/foods/FOOD_YAK/analysis?match=all', 400)['error']['code'], 'INVALID_PARAMETER')

    def test_the_automatic_loop_syncs_into_the_store_and_mirrors_the_files(self):
        ledger, files = self.dir / 'foodsafety-daily.json', self.dir / 'by_food'
        stack, discover = self.loop_env(ledger, files)
        with stack, mock.patch.object(public_supply, 'daily_refresh', side_effect=AssertionError('file refresh after the migration')):
            controller = self.controller()
            report = controller.refresh_supply()
            calls = len(self.provider.calls)
            self.assertIs(controller.refresh_supply(), report)                   # the same KST day: no second run, no request
        self.assertEqual((report['status'], sorted(report['mirrored'])), ('SUCCEEDED', ['FOOD_DUJ', 'FOOD_YAK']))
        self.assertEqual(len(self.provider.calls), calls)
        self.assertEqual(json.loads(ledger.read_text(encoding='utf-8')), {'day': '2026-12-01', 'requests': calls})   # shared daily budget
        discover.assert_called_once_with(str(ledger))                                                              # discovery still follows
        with self.db.transaction() as tx:
            stored = self.store.record(tx, 'FOOD_DUJ')
        self.assertEqual(public_supply.FilePublicSupply(files).get('FOOD_DUJ'), stored)                            # the files are a copy
        self.assertEqual(self.one('SELECT trigger_kind FROM fs_collection_runs')['trigger_kind'], 'AUTOMATIC')

    def test_the_next_days_automatic_run_loads_new_and_changed_rows(self):
        # FS-ORACLE-2 section 2 in a test schema: the server loop itself (refresh_supply), not an operator command, stores
        # a newly reported product and a changed raw-material label on the next KST day, in INCREMENTAL mode.
        ledger, files = self.dir / 'ledger.json', self.dir / 'by_food'
        stack, _ = self.loop_env(ledger, files)
        with stack:
            controller = self.controller()
            controller.refresh_supply()                                          # day 1: FULL for both foods
            products = self.count('fs_products')
            duj_day1 = public_supply.FilePublicSupply(files).get('FOOD_DUJ')['counts']['products']
            self.clock.advance(days=1)                                           # day 2: one new report, one changed label
            new = ('20110275040700', '두쫀쿠 피스타치오', '20261202', '파파브레드', '20110275040', '과자', '카다이프, 피스타치오, 버터')
            self.provider.rows['I1250'].append(i_row(*new[:6], changed='20261202'))
            self.provider.rows['C002'].append(c_row(*new, changed='20261202'))
            self.row('C002', '2021036314847').update(RAWMTRL_NM='탈지분유, 피스타치오, 가공버터', RAWMTRL_ORDNO='1,2,3', CHNG_DT='20261202')
            calls = len(self.provider.calls)
            report = controller.refresh_supply()
        self.assertEqual((report['status'], {f['food_id']: f['mode'] for f in report['foods']}),
                         ('SUCCEEDED', {'FOOD_DUJ': 'INCREMENTAL', 'FOOD_YAK': 'INCREMENTAL'}))
        self.assertTrue(all(c[4] == '20261130' for c in self.provider.calls[calls:]))   # CHNG_DT from the day before the last success
        run = self.one('SELECT trigger_kind,status,products_new,products_changed FROM fs_collection_runs WHERE run_id=:b_r', {'b_r': report['run_id']})
        self.assertEqual(run, {'trigger_kind': 'AUTOMATIC', 'status': 'SUCCEEDED', 'products_new': 1, 'products_changed': 1})
        self.assertEqual(self.count('fs_products'), products + 1)
        self.assertEqual(self.count('fs_source_row_history', "service='C002' AND report_no='2021036314847'"), 1)   # the earlier label is kept
        self.assertEqual(self.count('fs_product_ingredients', "report_no='2021036314847'"), 3)
        self.assertEqual(sorted(report['mirrored']), ['FOOD_DUJ', 'FOOD_YAK'])
        self.assertEqual(public_supply.FilePublicSupply(files).get('FOOD_DUJ')['counts']['products'], duj_day1 + 1)   # the copy follows

    def test_a_food_approved_after_the_days_run_is_collected_at_the_next_hourly_pass(self):
        ledger, files = self.dir / 'ledger.json', self.dir / 'by_food'
        stack, discover = self.loop_env(ledger, files)
        with stack:
            controller = self.controller()
            day = controller.refresh_supply()                                    # 12:00 KST: the day's run (두쫀쿠, 약과)
            products, sources, calls = self.count('fs_products'), self.count('fs_source_rows'), len(self.provider.calls)
            # approved later that day: an ACTIVE food with an alias; its one product is also 약과's
            self.add_food('FOOD_KKUL', '꿀약과', 'DISH', aliases=['페스츄리 꿀약과'])
            self.clock.advance(hours=1)
            self.assertIs(controller.refresh_supply(), day)                      # the next hourly pass
            late = day['new_food_runs'][-1]
            self.assertEqual((late['foods'], late['status'], late['requests'], late['mirrored']), (['FOOD_KKUL'], 'SUCCEEDED', 4, ['FOOD_KKUL']))
            searched = self.provider.calls[calls:]
            self.assertEqual(({c[1] for c in searched}, {c[4] for c in searched}), ({'꿀약과', '페스츄리 꿀약과'}, {None}))  # FULL, both names
            self.assertEqual((self.count('fs_products'), self.count('fs_source_rows')), (products, sources))   # the stored product is reused
            self.assertEqual(self.count('fs_food_links', 'report_no=:b_n', {'b_n': '2016035539611'}), 2)       # linked to both foods
            self.assertEqual(public_supply.FilePublicSupply(files).get('FOOD_KKUL')['counts']['products'], 1)
            self.assertEqual(json.loads(ledger.read_text(encoding='utf-8'))['requests'], calls + 4)            # same daily budget
            self.clock.advance(hours=1)
            controller.refresh_supply()                                          # tried once that day: no more requests
            self.assertEqual(len(self.provider.calls), calls + 4)
            discover.assert_called_once()                                        # report discovery stays once a day
            self.clock.advance(days=1)                                           # the next day it is incremental like the others
            modes = {f['food_id']: f['mode'] for f in controller.refresh_supply()['foods']}
            self.assertEqual(modes['FOOD_KKUL'], 'INCREMENTAL')
            with self.db.transaction() as tx:                                    # tracking ends: the food is retired
                tx.execute("UPDATE food_entities SET status='RETIRED' WHERE food_id='FOOD_KKUL'")
            self.clock.advance(days=1)
            report = controller.refresh_supply()
        self.assertNotIn('FOOD_KKUL', [f['food_id'] for f in report['foods']])  # no longer searched
        self.assertEqual(self.count('fs_food_links', "food_id='FOOD_KKUL' AND status='ACTIVE'"), 1)           # what it had is kept
        self.assertEqual(self.count('fs_food_sync', "food_id='FOOD_KKUL'"), 1)

    def test_an_interrupted_run_is_closed_and_its_foods_are_searched_again(self):
        old = self.store.start_run('SYNC', 'AUTOMATIC')                         # cut off by a restart: never finished
        self.clock.advance(hours=5)
        recent = self.store.start_run('SYNC', 'MANUAL')                         # an operator's run still going
        self.clock.advance(hours=2)
        client = pd.ProviderClient(KEYS, fetch_json=self.provider, sleep=self.sleeps.append)
        report = pd.sync_due(self.store, FOODS, self.dir / 'ledger.json', now=self.clock(), client=client)
        self.assertEqual((report['status'], report['interrupted_runs_closed'], len(report['foods'])), ('SUCCEEDED', [old], 2))
        with self.db.transaction() as tx:
            runs = {r['run_id']: r for r in tx.rows('SELECT run_id,status,error_kind,finished_at FROM fs_collection_runs')}
        self.assertEqual((runs[old]['status'], runs[old]['error_kind'], runs[old]['finished_at'] is not None), ('FAILED', 'interrupted', True))
        self.assertEqual((runs[recent]['status'], runs[recent]['finished_at']), ('RUNNING', None))

    def test_the_ledger_counts_a_request_before_it_is_sent(self):
        ledger, seen = self.dir / 'ledger.json', []

        def fetch(url, timeout):
            seen.append(json.loads(ledger.read_text(encoding='utf-8'))['requests'])
            return self.provider(url, timeout)
        pd.sync_due(self.store, FOODS, ledger, now=self.clock(), client=pd.ProviderClient(KEYS, fetch_json=fetch, sleep=self.sleeps.append))
        self.assertEqual(seen, list(range(1, 7)))   # a process stopped at any request has already counted it

    def test_naive_timestamps_read_back_as_utc(self):
        self.sync()
        with self.db.transaction() as tx:
            state = self.store.sync_state(tx)[DUJ['food_id']]
        self.assertEqual(state['last_success_at'].utcoffset(), timedelta(0))
        self.assertEqual(state['last_success_at'], T0)


class Cli(TargetCase):
    """The operator command on the SQLite stand-in (read-only status and the explicit migration)."""

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pd.main(['--store', 'sqlite-target', '--target-sqlite', str(Path(self.tmp.name) / 'target.sqlite3')] + list(argv))
        return code, json.loads(out.getvalue())

    def test_status_and_migrate(self):
        self.sync()
        code, status = self.run_cli('--status')
        self.assertEqual((code, status['schema_version'], status['storage'], status['counts']['products']), (0, 1, 'sqlite_stand_in', 8))
        code, migrated = self.run_cli('--migrate')
        self.assertEqual((code, migrated['applied']), (0, []))

    def test_a_manual_sync_stays_inside_the_shared_daily_limit(self):
        ledger = self.dir / 'ledger.json'
        day = datetime.now(timezone.utc).astimezone(pd.KST).date().isoformat()   # the command runs on the real clock
        real = pd.ProviderClient
        for limit, used in (('50', 50), ('0', 0)):
            pd.write_ledger(ledger, day, used)
            with mock.patch.dict('os.environ', {'FOODSAFETY_DAILY_LIMIT': limit}), \
                    mock.patch.object(foodsafety, 'load_keys', return_value=KEYS), \
                    mock.patch.object(pd, 'ProviderClient', side_effect=lambda keys, budget: real(keys, fetch_json=self.provider,
                                                                                                  sleep=self.sleeps.append, budget=budget)):
                code, result = self.run_cli('--sync', '--max-requests', '30', '--ledger', str(ledger))
            with self.subTest(limit=limit):
                self.assertEqual((code, result['requests'], len(self.provider.calls), pd.read_ledger(ledger, day)), (0, 0, 0, used))
        with mock.patch.dict('os.environ', {'FOODSAFETY_DAILY_LIMIT': '50'}), mock.patch.object(foodsafety, 'load_keys', return_value=KEYS), \
                mock.patch.object(pd, 'ProviderClient', side_effect=lambda keys, budget: real(keys, fetch_json=self.provider,
                                                                                              sleep=self.sleeps.append, budget=budget)):
            pd.write_ledger(ledger, day, 10)
            code, result = self.run_cli('--sync', '--max-requests', '30', '--ledger', str(ledger))
        self.assertEqual((code, pd.read_ledger(ledger, day)), (0, 10 + result['requests']))
        self.assertGreater(result['requests'], 0)

    def test_the_file_records_are_served_until_the_store_is_migrated(self):
        target = SQLiteTarget(self.dir / 'core-only.sqlite3')
        TargetRepository(target).migrate()
        files = public_supply.FilePublicSupply(self.dir / 'files')
        record = public_supply.record_from_report(DUJ, foodsafety.build_report('두쫀쿠', ['두바이쫀득쿠키'], fixture_rows()['I1250'][:1], []))
        files.put(record)
        supply = pd.OraclePublicSupply(target, fallback=files)
        self.assertEqual(supply.get(DUJ['food_id']), record)
        self.assertIsNone(pd.OraclePublicSupply(target).get(DUJ['food_id']))
        pd.PublicDataStore(target).migrate()
        self.assertIsNone(pd.OraclePublicSupply(target, fallback=files).get(DUJ['food_id']))

    def test_routes_answer_503_before_the_migration_and_without_a_store(self):
        target = SQLiteTarget(self.dir / 'core-only.sqlite3')
        TargetRepository(target).migrate()
        for api, reason in ((self.app(target), 'public_data_not_ready'), (self.app(target, public_data=False), 'public_data_not_configured')):
            status, body, _ = api.handle('GET', '/api/v1/public-data/status', {'Host': '127.0.0.1'})
            self.assertEqual((status, body['error']['code'], body['error']['details'][0]['reason']), (503, 'DATA_UNAVAILABLE', reason))
        pd.PublicDataStore(target).migrate()
        status, body, _ = self.app(target).handle('GET', '/api/v1/public-data/status', {'Host': '127.0.0.1'})
        self.assertEqual((status, body['data']['counts']['products']), (200, 0))

    def test_errors_keep_their_status_when_the_server_runs_as_a_script(self):
        """The server runs `python -m food_trends.app_api`, so that module is __main__, a second copy of its classes; the
        public-data routes' errors must still be the ones its handler catches (production answered 500 for these)."""
        import runpy
        import warnings
        from food_trends.analytics_reader import TargetAnalyticsStore
        from food_trends.analytics_service import FoodAnalytics
        from food_trends.public_data_api import PublicDataSource
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)   # "found in sys.modules": the second copy is the point
            script = runpy.run_module('food_trends.app_api', run_name='__fs_oracle_as_script__')
        api = script['AppApi'](FoodAnalytics(TargetAnalyticsStore(TargetRepository(self.db))), public_data=PublicDataSource(self.db))
        for target, expected in (('/api/v1/public-data/products/1234', (404, 'PRODUCT_NOT_FOUND')),
                                 ('/api/v1/public-data/products/12a', (400, 'INVALID_PARAMETER')),
                                 ('/api/v1/public-data/products?match=core', (400, 'INVALID_PARAMETER')),
                                 ('/api/v1/public-data/products?reported_from=2026-13-01', (400, 'INVALID_PARAMETER')),
                                 ('/api/v1/public-data/makers?q=' + '%01', (400, 'INVALID_PARAMETER'))):
            with self.subTest(target=target):
                status, body, _ = api.handle('GET', target, {'Host': '127.0.0.1'})
                self.assertEqual((status, body['error']['code']), expected)

    def test_the_automatic_loop_keeps_the_file_refresh_until_the_migration(self):
        target = SQLiteTarget(self.dir / 'core-only.sqlite3')
        TargetRepository(target).migrate()
        stack, _ = self.loop_env(self.dir / 'ledger.json', self.dir / 'by_food')
        with stack, mock.patch.object(public_supply, 'daily_refresh', return_value={'day': '2026-12-01', 'refreshed': []}) as refresh, \
                mock.patch.object(pd, 'sync_due', side_effect=AssertionError('no fs_* tables yet')):
            self.assertEqual(self.controller(target).refresh_supply(), {'day': '2026-12-01', 'refreshed': []})
        refresh.assert_called_once()
        self.assertFalse(pd.PublicDataStore(target).ready())

    def test_a_target_without_the_core_schema_is_refused(self):
        empty = SQLiteTarget(self.dir / 'empty.sqlite3')
        with self.assertRaises(TargetError) as raised:
            pd.PublicDataStore(empty).migrate()
        self.assertEqual(raised.exception.code, 'core_target_schema_missing')
        self.assertFalse(pd.PublicDataStore(empty).ready())


@unittest.skipUnless(ORACLE_READY, SKIP_REASON)
class OraclePublicData(PublicDataOnTarget):
    """The same flows on the real disposable Oracle test schema (python-oracledb, TIMESTAMP WITH TIME ZONE, CLOBs, FETCH)."""

    @classmethod
    def make_target(cls):
        db = oracle_target()
        reset_target_schema(db)
        return db

    @classmethod
    def tearDownClass(cls):
        try:
            drop_public_data_tables(cls.db)   # other branches' resets refuse tables they do not own
        finally:
            super().tearDownClass()


if __name__ == '__main__':
    unittest.main()
