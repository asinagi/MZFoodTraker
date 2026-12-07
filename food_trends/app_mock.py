"""Mock app API: the real /api/v1 implementation over a deterministic synthetic dataset.

Every food is named "[MOCK] ...", every observation has origin mock and every response says
data_mode "mock" with a notice; nothing here is a real trend. The dataset is written through the real
B4 ingestion and B5 linking services on a fixed clock (2026-11-03 12:00 KST), into a temporary database
that never touches the configured one, so responses are byte-stable for app development and tests.
Building takes seconds (hundreds of real service transactions), so the result is cached once per code
version in the user's temp directory and every server or test works on its own copy.

    python -m food_trends.app_mock [--port 8030] [--host 0.0.0.0]   serve (LAN binding is allowed: synthetic data only)
    python -m food_trends.app_mock --write-examples docs/app-api/examples
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from .analytics_reader import SQLiteAnalyticsStore
from .analytics_service import FoodAnalytics
from .app_api import AppApi, make_app_server
from .observation_writer import ObservationWriter, ScratchStorage
from .storage import Storage

DATASET_VERSION = 'mock-dataset-v1'
MOCK_NOW = datetime(2026, 11, 3, 3, 0, tzinfo=timezone.utc)
KST = timezone(timedelta(hours=9))
TODAY = date(2026, 11, 3)
RSS_START, IG_START = TODAY - timedelta(days=180), TODAY - timedelta(days=40)
FOODS = (  # food_id suffix, name, aliases, kind, created (KST date)
    ('DUJJONKU', '두쫀쿠', ('두쫀쿠', '두바이쫀득쿠키', '두바이 쫀득 쿠키'), 'PRODUCT', date(2026, 5, 1)),
    ('MALATANG', '마라탕', ('마라탕',), 'DISH', date(2026, 5, 1)),
    ('TANGHULU', '탕후루', ('탕후루',), 'DISH', date(2026, 5, 1)),
    ('YAKGWA', '약과', ('약과',), 'PRODUCT', date(2026, 5, 1)),
    ('PISTACHIO', '피스타치오 크림', ('피스타치오 크림', '피스타치오크림'), 'INGREDIENT', date(2026, 5, 1)),
    ('HEUGIMJA', '흑임자 라떼', ('흑임자 라떼', '흑임자라떼'), 'DISH', date(2026, 5, 1)),
    ('DUBAI_COOKIE', '두바이 쿠키', ('두바이쿠키',), 'PRODUCT', date(2026, 5, 1)),
    ('JJAPJJONKU', '짭쫀쿠', ('짭쫀쿠',), 'PRODUCT', date(2026, 9, 1)),
    ('BUTTERTTEOK', '버터떡', ('버터떡',), 'PRODUCT', date(2026, 10, 31)),
)
QUERIES = (  # query id, hashtag, food, numeric media prefix, first tracked day
    ('Q_MOCK_DUJJONKU', '두쫀쿠', 'DUJJONKU', '11', IG_START), ('Q_MOCK_DUBAI_JJONDEUK', '두바이쫀득쿠키', 'DUJJONKU', '12', IG_START),
    ('Q_MOCK_MALATANG', '마라탕', 'MALATANG', '21', IG_START), ('Q_MOCK_TANGHULU', '탕후루', 'TANGHULU', '31', IG_START),
    ('Q_MOCK_YAKGWA', '약과', 'YAKGWA', '41', IG_START), ('Q_MOCK_BUTTERTTEOK', '버터떡', 'BUTTERTTEOK', '51', date(2026, 10, 31)),
)


def food_id(suffix):
    return 'FOOD_MOCK_' + suffix


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), KST)


def rss_entries(day):
    """Deterministic Google Trends RSS feed of one day: food trends, food news titles and non-food filler."""
    j, published = (day - RSS_START).days, at(day, 6).isoformat()
    entries = [{'keyword': '[MOCK] 프로야구 결과', 'traffic': '20,000+'},
               {'keyword': '[MOCK] 아이돌 컴백', 'traffic': '50,000+', 'news': ['컴백 무대 뒤 마라탕 먹방 화제'] if j % 4 == 1 else []}]
    if j >= 100 and j % 2 == 0:
        entries.append({'keyword': '두쫀쿠', 'traffic': '10,000+' if j >= 170 else '5,000+' if j >= 150 else '2,000+'})
    if j >= 120 and j % 3 == 0:
        entries.append({'keyword': '[MOCK] 편의점 신상', 'traffic': '5,000+', 'news': ['두바이 쫀득 쿠키 품절 대란']})
    if 60 <= j <= 140 and j % 5 == 0:
        entries.append({'keyword': '두바이쿠키', 'traffic': '1,000+'})
    if j % 7 == 0:
        entries.append({'keyword': '마라탕', 'traffic': '1,000+'})
    if (j < 90 and j % 2 == 1) or (j >= 90 and j % 9 == 1):
        entries.append({'keyword': '탕후루', 'traffic': '2,000+' if j < 90 else '500+'})
    if j >= 140 and j % 6 == 2:
        entries.append({'keyword': '피스타치오 크림', 'traffic': '1,000+'})
    if j >= 150 and j % 10 == 3:
        entries.append({'keyword': '짭쫀쿠', 'traffic': '500+'})
    if j >= 172:
        entries.append({'keyword': '버터떡', 'traffic': '1,000+' if j >= 177 else '500+'})
    if j % 15 == 7:
        entries.append({'keyword': '약과', 'traffic': '500+'})
    return [dict(e, published_at=published) for e in entries]


def instagram_posts(query, day, evening=False):
    """Posts a hashtag search returns: today's posts plus two of yesterday's (still recent), deterministic counts."""
    query_id, hashtag, food, prefix, first = query
    i = (day - IG_START).days
    count = {'DUJJONKU': 4 + i // 3, 'MALATANG': 10 + i % 3, 'TANGHULU': max(1, 14 - i // 3), 'YAKGWA': 5 + i % 4,
             'BUTTERTTEOK': 3 * ((day - first).days + 1)}[food]
    if prefix == '12':
        count = 2 + i // 6

    def post(n, k):
        tags = [hashtag, '디저트' if food in ('DUJJONKU', 'YAKGWA', 'BUTTERTTEOK') else hashtag + '맛집']
        if prefix == '11' and k == 0:
            tags.append('두바이쫀득쿠키')  # one post per day carries both aliases and is found by both queries
        if food == 'MALATANG' and k % 5 == 4:
            tags.append('탕후루')
        return {'id': '%s%03d%03d' % (prefix, n, k), 'tags': tags}
    posts = [post(i, k) for k in range(count + (1 if evening else 0))]
    if day > first:
        posts += [post(i - 1, k) for k in range(2)]
    if prefix == '12':
        posts += [{'id': '11%03d000' % i, 'tags': ['두쫀쿠', '디저트', '두바이쫀득쿠키']},
                  {'id': '19%03d000' % i, 'tags': ['디저트'], 'caption': '두바이 쿠키 먹방 #디저트 (검색 결과지만 별칭 태그 없음)'}]
    return posts


def coverage(query, day):
    if query[2] == 'YAKGWA' and day == date(2026, 10, 30):
        return 'NONE'
    if query[2] == 'YAKGWA' and day == date(2026, 11, 1):
        return 'LIMITED'
    if query[0] == 'Q_MOCK_DUBAI_JJONDEUK' and day == date(2026, 10, 15):
        return 'NONE'
    return 'COMPLETE'


def events():
    """(instant, kind, payload) in time order."""
    out = []
    for n in range((TODAY - RSS_START).days + 1):
        day = RSS_START + timedelta(days=n)
        out.append((at(day, 9), 'rss', (day, day != date(2026, 7, 20))))
        if TODAY - timedelta(days=14) <= day < TODAY:
            out.append((at(day, 21), 'rss', (day, day != date(2026, 10, 29))))
    for query in QUERIES:
        for n in range((TODAY - query[4]).days):
            day = query[4] + timedelta(days=n)
            out.append((at(day, 13), 'instagram', (query, day, False)))
            if day >= TODAY - timedelta(days=7):
                out.append((at(day, 21, 30), 'instagram', (query, day, True)))
    out.append((at(date(2026, 10, 1), 0), 'merge', ('DUBAI_COOKIE', 'DUJJONKU')))
    out.append((at(date(2026, 10, 21), 9, 30), 'legacy', None))
    return sorted(out, key=lambda e: (e[0], e[1]))


def build(path):
    """Write the synthetic dataset into a new database at path. Returns the Storage."""
    storage = ScratchStorage.create(path)
    # One idle connection held open keeps each service connection from checkpointing the WAL on close.
    with closing(sqlite3.connect(storage.path)):
        _write_dataset(storage)
    return storage


def _write_dataset(storage):
    writer = ObservationWriter(storage, at=at(date(2026, 5, 1), 0))
    for suffix, name, aliases, kind, created in FOODS:
        writer.food(food_id(suffix), '[MOCK] ' + name, aliases, kind, at=at(created, 0))
    writer.relate(food_id('JJAPJJONKU'), food_id('DUJJONKU'), 'VARIANT_OF', at=at(date(2026, 9, 1), 0))
    for query_id, hashtag, *_ in QUERIES:
        writer.query(query_id, hashtag, at=at(date(2026, 9, 20), 0))
    for moment, kind, payload in events():
        if kind == 'rss':
            day, success = payload
            writer.rss_run(moment, rss_entries(day), success=success)
        elif kind == 'instagram':
            query, day, evening = payload
            state = coverage(query, day)
            posts = instagram_posts(query, day, evening) if state != 'NONE' else []
            writer.instagram_run(moment, query[0], [food_id(query[2])], posts, coverage=state)
        elif kind == 'merge':
            writer.merge(food_id(payload[0]), food_id(payload[1]), at=moment)
        else:
            writer.legacy_instagram(moment, [{'id': '29%03d001' % n, 'tags': ['마라탕', '마라탕맛집'],
                                              'seen_at': at(date(2026, 10, 8) + timedelta(days=n), 18)} for n in range(10)])
    writer.purge(MOCK_NOW)


def dataset_key():
    """Changes whenever any package module changes, so a cached dataset never outlives the code that wrote it."""
    digest = hashlib.sha256(DATASET_VERSION.encode())
    for file in sorted(Path(__file__).resolve().parent.glob('*.py')):
        digest.update(file.name.encode() + b'\0' + file.read_bytes())
    return digest.hexdigest()[:20]


def cached_dataset(directory):
    """A private copy of the dataset in directory, built at most once per code version."""
    cache = Path(tempfile.gettempdir()) / 'mzfoodtraker-mock-cache'
    cache.mkdir(exist_ok=True)
    target = cache / ('%s-%s.sqlite3' % (DATASET_VERSION, dataset_key()))
    if not target.is_file():
        partial = cache / ('building-%s.sqlite3' % uuid.uuid4().hex)
        try:
            build(partial)
            with closing(sqlite3.connect(partial)) as db:
                db.execute('PRAGMA journal_mode=DELETE')  # one self-contained file that read-only copies can open anywhere
            os.replace(partial, target)
            for old in cache.glob(DATASET_VERSION + '-*.sqlite3'):
                if old != target:
                    old.unlink(missing_ok=True)
        finally:
            for leftover in cache.glob(partial.name + '*'):
                leftover.unlink(missing_ok=True)
    copy = Path(directory) / 'mock.sqlite3'
    shutil.copyfile(target, copy)
    return Storage(copy)


# Synthetic 식품안전나라 records for /foods/{food_id}/public-supply. Not real products, makers or counts (report numbers are
# the MOCK_PD_ROWS ones below, so a product's ingredients come from /public-data/products/{report_no}):
# every name is marked [MOCK]. Foods not listed here answer state=NOT_COLLECTED.
def _mock_supply(suffix, name, months, ingredients, products):
    total = sum(n for _, n, _ in months)
    core = sum(c for _, _, c in months)
    return {'record_version': 1, 'food_id': food_id(suffix), 'canonical_name': '[MOCK] ' + name, 'searched_names': [name],
            'fetched_at': '2026-11-03T02:00:00Z',
            'counts': {'products': total, 'core_products': core, 'derived_products': total - core, 'with_raw_materials': total},
            'first_permitted_on': products[-1][3], 'latest_permitted_on': products[0][3],
            'monthly_permits': [{'month': m, 'products': n, 'core_products': c} for m, n, c in months],
            'ingredient_basis': 'core',
            'top_ingredients': [{'ingredient': i, 'products': n, 'share': round(n / core, 3), 'estimated': '추정' in i}
                                for i, n in ingredients],
            'recent_products': [{'report_no': no, 'name': '[MOCK] ' + n, 'maker': '[MOCK] ' + m,
                                 'food_type': t, 'permitted_on': d, 'match': k}
                                for n, m, t, d, k, no in products],
            'market': _mock_market(total, ingredients, products)}


def _mock_market(total, ingredients, products):
    """Synthetic market block: shares follow the mock products above, every maker is [MOCK]."""
    from collections import Counter
    share = lambda c: round(c / total, 3)

    def apportion(counter):  # scale the listed products up to `total`; largest remainders keep the sum exact
        raw = [(k, v * total / len(products)) for k, v in counter.most_common()]
        counts = {k: int(x) for k, x in raw}
        for k, _ in sorted(raw, key=lambda kv: -(kv[1] - int(kv[1])))[:total - sum(counts.values())]:
            counts[k] += 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    makers = apportion(Counter('[MOCK] ' + p[1] for p in products))
    rows = lambda counts: [{'name': k, 'products': v, 'share': share(v)} for k, v in counts]
    top = [i for i, _ in ingredients]
    return {'basis': 'related_products', 'products': total,
            'makers': {'distinct': len(makers), 'top': rows(makers), 'top3_share': share(sum(v for _, v in makers[:3])),
                       'hhi': round(sum((v / total) ** 2 for _, v in makers), 4)},
            'food_types': rows(apportion(Counter(p[2] for p in products))), 'industries': [{'name': '식품제조가공업', 'products': total, 'share': 1.0}],
            'production': {'active': total - 1, 'ended': 1, 'unknown': 0}, 'ingredient_basis': 'core', 'ingredient_products': total,
            'ingredient_pairs': [{'a': a, 'b': b, 'products': min(n, m) // 2, 'share': share(min(n, m) // 2)}
                                 for (a, n), (b, m) in zip(ingredients, ingredients[1:])],
            'main_ingredients': [{'name': top[0], 'products': total // 2, 'share': share(total // 2)}],
            'source_totals': [], 'truncated': False}


MOCK_SUPPLY = (
    _mock_supply('DUJJONKU', '두쫀쿠',
                 (('2026-06', 2, 2), ('2026-07', 6, 5), ('2026-08', 9, 8), ('2026-09', 5, 4), ('2026-10', 2, 2)),
                 (('카카오', 19), ('캔디류(마시멜로 추정)', 14), ('면류(카다이프 추정)', 13), ('버터', 11), ('피스타치오', 8)),
                 (('가상 두쫀쿠 A', '가상제과', '과자', '2026-10-20', 'core', '9999000001001'),
                  ('가상 두쫀쿠 말차', '가상베이커리', '과자', '2026-10-02', 'core', '9999000002001'),
                  ('가상 두쫀쿠 케이크', '가상디저트', '빵류', '2026-09-15', 'derived', '9999000003001'),
                  ('가상 두바이쫀득쿠키 B', '가상제과', '과자', '2026-08-11', 'core', '9999000001002'),
                  ('가상 두쫀쿠 C', '가상식품', '당류가공품', '2026-06-03', 'core', '9999000004001'))),
    _mock_supply('YAKGWA', '약과',
                 (('2026-05', 3, 3), ('2026-07', 4, 3), ('2026-09', 2, 2)),
                 (('밀가루', 8), ('물엿', 7), ('식물성 기름', 6), ('계피', 3)),
                 (('가상 꿀약과', '가상한과', '과자', '2026-09-21', 'core', '9999000005001'),
                  ('가상 미니약과', '가상한과', '과자', '2026-07-08', 'core', '9999000005002'),
                  ('가상 약과', '가상식품', '과자', '2026-05-12', 'core', '9999000004002'))),
)


# Synthetic 식품안전나라 I1250·C002 rows for /api/v1/public-data. Not real products or makers: every name is [MOCK] and
# every licence and report number starts with 9999. The real fs_* loader stores them in a SQLite stand-in on the mock clock.
MOCK_PD_FOODS = ('DUJJONKU', 'YAKGWA')
MOCK_PD_ROWS = (  # report_no, product name, PRMS_DT, maker, licence, food type, C002 raw materials (None: no C002 row), PRODUCTION
    ('9999000001001', '가상 두쫀쿠 A', '20261020', '가상제과', '9999000001', '과자',
     '카다이프, 피스타치오스프레드(피스타치오, 설탕), 마시멜로, 코코아분말, 버터', '아니오'),
    ('9999000002001', '가상 두쫀쿠 말차', '20261002', '가상베이커리', '9999000002', '과자', '카다이프, 말차분말, 마시멜로, 화이트초콜릿(설탕, 코코아버터)', '아니오'),
    ('9999000003001', '가상 두쫀쿠 케이크', '20260915', '가상디저트', '9999000003', '빵류', '밀가루(밀:미국산), 카다이프, 피스타치오, 버터, 정제수', '아니오'),
    ('9999000001002', '가상 두바이쫀득쿠키 B', '20260811', '가상제과', '9999000001', '과자', None, '아니오'),
    ('9999000004001', '가상 두쫀쿠 C', '20260603', '가상식품', '9999000004', '당류가공품', '마시멜로, 카다이프, 코코아분말', '예'),
    ('9999000005001', '가상 꿀약과', '20260921', '가상한과', '9999000005', '과자', '밀가루, 조청, 참기름, 생강', '아니오'),
    ('9999000005002', '가상 미니약과', '20260708', '가상한과', '9999000005', '과자', '밀가루, 물엿, 식물성유지, 계피', '아니오'),
    ('9999000004002', '가상 약과', '20260512', '가상식품', '9999000004', '과자', '밀가루, 조청, 참기름, 계피', '아니오'),
    ('9999000004003', '가상 약과쿠키', '20260415', '가상식품', '9999000004', '과자', '밀가루, 약과(밀가루, 조청), 설탕, 버터', '아니오'),
)


def _mock_pd_provider(url, timeout):
    """The 식품안전나라 OpenAPI as the loader calls it, over MOCK_PD_ROWS (PRDLST_NM contains the searched name)."""
    from urllib.parse import unquote
    from .foodsafety import split_ingredients
    _, service, _, start, end, cond = url.split('/api/', 1)[1].split('/')
    name = unquote(dict(p.split('=', 1) for p in cond.split('&'))['PRDLST_NM'])
    rows = []
    for no, product, day, maker, licence, kind, raw, production in MOCK_PD_ROWS:
        if name not in product or (service == 'C002' and raw is None):
            continue
        row = {'PRDLST_REPORT_NO': no, 'PRDLST_NM': '[MOCK] ' + product, 'PRMS_DT': day, 'BSSH_NM': '[MOCK] ' + maker, 'LCNS_NO': licence,
               'PRDLST_DCNM': kind}
        if service == 'I1250':
            row.update(LAST_UPDT_DTM=day, PRODUCTION=production, INDUTY_CD_NM='식품제조가공업', POG_DAYCNT='제조일로부터 30일')
        else:
            row.update(RAWMTRL_NM=raw, RAWMTRL_ORDNO=','.join(str(n) for n in range(1, len(split_ingredients(raw)) + 1)), CHNG_DT=day)
        rows.append(row)
    if not rows:
        return {service: {'total_count': '0', 'RESULT': {'CODE': 'INFO-200', 'MSG': '해당하는 데이터가 없습니다.'}}}
    return {service: {'total_count': str(len(rows)), 'row': rows[int(start) - 1:int(end)], 'RESULT': {'CODE': 'INFO-000', 'MSG': '정상'}}}


def mock_public_data(directory):
    """A new SQLite stand-in in directory holding MOCK_PD_ROWS, synced by the real loader (no network) at MOCK_NOW."""
    from . import public_data as pd
    from .public_data_api import PublicDataSource
    from .target_db import SQLiteTarget
    from .target_repository import TargetRepository
    db = SQLiteTarget(Path(directory) / ('public-data-%s.sqlite3' % uuid.uuid4().hex[:8]))
    repo = TargetRepository(db)
    repo.migrate()
    store = pd.PublicDataStore(db, clock=lambda: MOCK_NOW, run_suffix=lambda: 'mock0001', origin='mock')
    store.migrate()
    foods = [{'food_id': food_id(suffix), 'canonical_name': '[MOCK] ' + name, 'entity_kind': kind, 'aliases': list(aliases[:2])}
             for suffix, name, aliases, kind, _ in FOODS if suffix in MOCK_PD_FOODS]
    with db.transaction() as tx:
        for f in foods:
            repo.upsert(tx, 'food_entities', {'food_id': f['food_id'], 'canonical_name': f['canonical_name'], 'entity_kind': f['entity_kind'],
                                              'status': 'ACTIVE', 'revision': 1, 'default_scope': 'GLOBAL', 'merged_into': None,
                                              'created_at': MOCK_NOW, 'updated_at': MOCK_NOW})
    client = pd.ProviderClient({'I1250': 'mock', 'C002': 'mock'}, fetch_json=_mock_pd_provider, sleep=lambda _: None, budget=pd.Budget(50))
    pd.sync(store, foods, client, now=MOCK_NOW, trigger='AUTOMATIC')
    return PublicDataSource(db)


_SHARED_PUBLIC_DATA = {}


def shared_mock_public_data():
    """The mock rows for a mock-mode server built without a public-data source (SQLite or target), as MOCK_SUPPLY is for
    /public-supply: one store per process in a temporary directory removed at exit."""
    if 'source' not in _SHARED_PUBLIC_DATA:
        directory = tempfile.TemporaryDirectory(prefix='mzfoodtraker-mock-pd-', ignore_cleanup_errors=True)
        _SHARED_PUBLIC_DATA.update(directory=directory, source=mock_public_data(directory.name))
    return _SHARED_PUBLIC_DATA['source']


# Synthetic YouTube videos and NAVER interest for the mock server: not real videos, channels or search data ([MOCK]).
MOCK_VIDEO_FOODS = {'DUJJONKU': '두쫀쿠', 'YAKGWA': '약과'}


def mock_videos(food, limit):
    suffix = food['food_id'].replace('FOOD_MOCK_', '')
    if suffix not in MOCK_VIDEO_FOODS:
        items = []
    else:
        items = [{'video_id': 'MOCK%s%02d' % (suffix[:3], i), 'title': '[MOCK] %s 영상 %d' % (MOCK_VIDEO_FOODS[suffix], i),
                  'channel_title': '[MOCK] 가상 채널 %d' % (i % 3 + 1), 'published_at': '2026-11-%02dT03:00:00Z' % (3 - i % 3),
                  'thumbnail_url': None, 'view_count': None if i == 2 else 1000 * (6 - i), 'like_count': None if i == 4 else 10 * (6 - i),
                  'video_url': 'https://www.youtube.com/watch?v=MOCK%s%02d' % (suffix[:3], i), 'refreshed_at': '2026-11-03T02:00:00Z'}
                 for i in range(1, 6)]
    return {'food': food, 'state': 'AVAILABLE' if items else 'NOT_COLLECTED', 'fetched_at': '2026-11-03T02:00:00Z' if items else None,
            'provider': {'name': 'YouTube', 'attribution': '[MOCK] 가상 영상입니다. 실제 YouTube 데이터가 아닙니다.',
                         'terms_url': 'https://www.youtube.com/t/terms', 'privacy_url': 'https://policies.google.com/privacy', 'origin': 'mock'},
            'retention_days': 29, 'total_held': len(items), 'items': items[:limit],
            'notes': ['가상 데이터입니다. 실제 유행 분석 결과가 아닙니다.', '조회수·좋아요는 영상별 값이며 합산하지 않습니다.']}


def mock_search_interest(food, period, device=None, gender=None, age=None):
    from datetime import date, timedelta
    from .naver_ondemand import FILTER_NOTE, PERIODS, TIME_UNITS, filters_view
    days, unit = PERIODS[period], TIME_UNITS[period]
    end = date(2026, 11, 2)
    start = end - timedelta(days=days - 1)
    if unit == 'week':
        start -= timedelta(days=start.weekday())
        dates = [start + timedelta(days=7 * i) for i in range((end - start).days // 7 + 1)]
    else:
        dates = [start + timedelta(days=i) for i in range(days)]
    points = [{'date': d.isoformat(), 'ratio': round(40 + 60 * (i + 1) / len(dates), 1)} for i, d in enumerate(dates)]
    filtered = any((device, gender, age))
    return {'food': food, 'period': {'start_date': start.isoformat(), 'end_date': end.isoformat(), 'days': (end - start).days + 1,
                                     'timezone': 'Asia/Seoul'},
            'keywords': [food['canonical_name']], 'queried_at': '2026-11-03T03:00:00Z', 'scale': 'RELATIVE_0_100_WITHIN_REQUEST',
            'time_unit': unit, 'filters': filters_view(device, gender, age), 'partial_last_point': unit == 'week' and end.weekday() != 6,
            'points': points, 'budget': {'daily_limit': 100, 'used_today': 0},
            'provider': {'name': 'NAVER 데이터랩 (Mock)', 'stored': False, 'origin': 'mock'},
            'notes': ['가상 데이터입니다. NAVER에 조회하지 않았습니다.', '상대값(기간 최댓값=100)이며 검색량이 아닙니다.'] + ([FILTER_NOTE] if filtered else [])}


def mock_instagram_insights(food):
    """Synthetic insights for the two mock foods the screens use; every other food is NOT_COLLECTED. origin=mock."""
    suffix = food['food_id'].replace('FOOD_MOCK_', '')
    base = {'food': food, 'provider': {'name': 'Instagram (Mock)', 'origin': 'mock'},
            'notes': ['가상 데이터입니다. 실제 Instagram 게시물이 아닙니다.']}
    if suffix not in ('DUJJONKU', 'YAKGWA'):
        return dict(base, state='NOT_COLLECTED',
                    window={'evidence_days': 30, 'posts': 0, 'first_published_on': None, 'last_published_on': None,
                            'generated_at': '2026-11-03T03:00:00Z'},
                    sampling={'state': 'NONE', 'runs_complete': 0, 'runs_limited': 0, 'runs_failed': 0}, media_types=[],
                    posting_time={'timezone': 'Asia/Seoul', 'weekday_hour': [{'weekday': d, 'hours': [0] * 24} for d in range(7)], 'by_weekday': [0] * 7,
                                  'by_hour': [0] * 24, 'posts_with_time': 0},
                    co_tags={'posts_with_tags': 0, 'min_posts': 2, 'items': [], 'excluded_tags': 0}, co_foods=[])
    scale = 3 if suffix == 'DUJJONKU' else 1
    heat = [[((d * 7 + h * 3) % 5) * scale if 9 <= h <= 23 else 0 for h in range(24)] for d in range(7)]
    posts = sum(map(sum, heat))
    tags = [('피스타치오', 9), ('카다이프', 7), ('쫀득쿠키', 5)] if suffix == 'DUJJONKU' else [('개성주악', 4), ('양갱', 3)]
    return dict(base, state='AVAILABLE',
                window={'evidence_days': 30, 'posts': posts, 'first_published_on': '2026-10-04', 'last_published_on': '2026-11-02',
                        'generated_at': '2026-11-03T03:00:00Z'},
                sampling={'state': 'LIMITED', 'runs_complete': 10, 'runs_limited': 20, 'runs_failed': 0},
                media_types=[{'media_type': m, 'posts': c, 'share': round(c / posts, 3)} for m, c in
                             (('VIDEO', posts // 2), ('CAROUSEL_ALBUM', posts // 3), ('IMAGE', posts - posts // 2 - posts // 3))],
                posting_time={'timezone': 'Asia/Seoul', 'weekday_hour': [{'weekday': d, 'hours': heat[d]} for d in range(7)], 'by_weekday': [sum(r) for r in heat],
                              'by_hour': [sum(heat[d][h] for d in range(7)) for h in range(24)], 'posts_with_time': posts},
                co_tags={'posts_with_tags': posts, 'min_posts': 2, 'excluded_tags': 12,
                         'items': [{'tag': t, 'posts': c, 'share': round(c / posts, 3), 'food': None, 'variants': [t]} for t, c in tags]},
                co_foods=[])


class MockTrendsExplore:
    """One synthetic Explore import for the mock 두쫀쿠 screen (origin mock, never a real Google file)."""

    def for_food(self, food_ids):
        if 'FOOD_MOCK_DUJJONKU' not in food_ids:
            return []
        from .trends_explore import build_record
        rows = '\n'.join('2026-%02d-01,%d' % (m, v) for m, v in zip(range(1, 11), (3, 8, 21, 55, 100, 74, 40, 28, 19, 15)))
        record = build_record('Category: All categories\n\nMonth,두쫀쿠: (South Korea)\n' + rows + '\n', file_name='mock-multiTimeline.csv',
                              retrieved_on='2026-11-02', geo='KR', period_label='가상 데이터 (Mock)', food_ids=['FOOD_MOCK_DUJJONKU'],
                              note='가상 데이터입니다. Google 트렌드에서 내려받은 파일이 아닙니다.', now=MOCK_NOW)
        return [dict(record, import_id='GTX_' + '0' * 32, imported_at='2026-11-03T03:00:00Z')]


def mock_search_trend_batches(food_id):
    """Synthetic Explore requests for the mock 두쫀쿠 screen (origin mock), built through the real CSV parser and the common
    model: 12-month weekly and 90-day daily one-term series, related queries, regions and one 3-food comparison."""
    if food_id != 'FOOD_MOCK_DUJJONKU':
        return []
    from datetime import timedelta
    from . import gt_api, gt_model
    from .trends_explore import build_record
    weeks = [date(2025, 11, 2) + timedelta(days=7 * i) for i in range(53)]
    shape = [4, 5, 6, 9, 14, 22, 35, 52, 71, 88, 100, 93, 80, 66, 52, 41, 33, 27, 22, 19, 16, 14, 13, 12, 11, 10, 10, 9, 9, 9,
             10, 12, 16, 22, 30, 37, 41, 39, 34, 29, 25, 22, 20, 19, 18, 17, 17, 16, 16, 15, 15, 16, 14]
    days = [date(2026, 8, 5) + timedelta(days=i) for i in range(90)]
    daily = [max(1, int(30 + 25 * ((i % 7) in (5, 6)) + i * 0.4 - (i > 60) * (i - 60) * 0.9)) for i in range(90)]
    top = max(daily)
    daily = [round(100 * v / top) for v in daily]

    def record(text, name, plan, foods):
        rec = build_record(text, file_name=name, retrieved_on='2026-11-02', geo='KR', period_label='가상 데이터 (Mock)', food_ids=foods,
                           note='가상 데이터입니다.', now=MOCK_NOW)
        rec['query']['plan_id'] = plan
        rec['query']['terms'] = rec['query']['terms'] or [term]  # a related-list file does not name its term; a plan row does
        return rec
    nl = chr(10)
    term = '두쫀쿠 + 두바이쫀득쿠키'
    ts12 = 'Week,%s: (South Korea)' % term + nl + nl.join('%s,%d' % (d.isoformat(), v) for d, v in zip(weeks, shape)) + nl
    ts90 = 'Day,%s: (South Korea)' % term + nl + nl.join('%s,%d' % (d.isoformat(), v) for d, v in zip(days, daily)) + nl
    rq = nl.join(('TOP', '두바이쫀득쿠키 만들기,100', '두쫀쿠 파는곳,64', '버터떡,22', '두쫀쿠 칼로리,18', '', 'RISING', '버터떡,+350%',
                  '두쫀쿠 키링,Breakout', '흑임자 라떼,+120%')) + nl
    geo = nl.join(('Region,%s: (25. 11. 2.~26. 11. 2.)' % term, '서울특별시,100', '경기도,86', '부산광역시,71', '제주특별자치도,')) + nl
    rows = nl.join('%s,%d,%s,%d' % (d.isoformat(), v, '<1' if i < 30 else str(max(1, (i - 28) * 2)), 6 + (i % 3))
                   for i, (d, v) in enumerate(zip(weeks, shape)))
    group = 'Week,%s: (South Korea),버터떡: (South Korea),약과: (South Korea)' % term + nl + rows + nl
    names = {'FOOD_MOCK_DUJJONKU': ['두쫀쿠', '두바이쫀득쿠키'], 'FOOD_MOCK_BUTTERTTEOK': ['버터떡'], 'FOOD_MOCK_YAKGWA': ['약과']}
    out = []
    for n, (text, name, plan, foods) in enumerate((
            (ts12, 'mock-multiTimeline.csv', 'solo-mock-12m', ['FOOD_MOCK_DUJJONKU']),
            (ts90, 'mock-multiTimeline.csv', 'solo-mock-90d', ['FOOD_MOCK_DUJJONKU']),
            (rq, 'mock-relatedQueries.csv', 'solo-mock-90d', ['FOOD_MOCK_DUJJONKU']),
            (geo, 'mock-geoMap.csv', 'solo-mock-12m', ['FOOD_MOCK_DUJJONKU']),
            (group, 'mock-multiTimeline.csv', 'group-mock-12m', ['FOOD_MOCK_DUJJONKU', 'FOOD_MOCK_BUTTERTTEOK', 'FOOD_MOCK_YAKGWA']))):
        batch = gt_model.from_csv_record(record(text, name, plan, foods), food_names=names)
        out.append(gt_api.from_model(batch, 'GTB_MOCK_%02d' % n))
    return out


def mock_api(storage):
    from .public_supply import StaticPublicSupply
    return AppApi(FoodAnalytics(SQLiteAnalyticsStore(storage), clock=lambda: MOCK_NOW, origin='mock'), data_mode='mock',
                  public_supply=StaticPublicSupply(MOCK_SUPPLY), public_data=mock_public_data(Path(storage.path).parent))


# Screen-by-screen examples (docs/app-api/examples): (file, summary, method, path, query, headers, in_spec)
D, F = '/api/v1', '/api/v1/foods/'
EXAMPLES = (
    ('health', '연결 확인', 'GET', D + '/health', {}, {}, True),
    ('foods-list', '음식 목록 (가나다순)', 'GET', D + '/foods', {}, {}, True),
    ('foods-search', '음식 검색 (별칭 부분 일치)', 'GET', D + '/foods', {'q': '쿠키'}, {}, True),
    ('foods-search-empty', '검색 결과 없음 (200, 빈 목록)', 'GET', D + '/foods', {'q': '없는음식'}, {}, True),
    ('foods-recent-page-1', '최근 관측순 첫 페이지 (커서 포함)', 'GET', D + '/foods', {'sort': '-last_observed_at', 'limit': '3'}, {}, True),
    ('food-detail', '음식 상세 (별칭·관계·병합 ID·출처 제공 여부)', 'GET', F + 'FOOD_MOCK_DUJJONKU', {}, {}, True),
    ('food-detail-merged-redirect', '병합된 이전 ID로 상세 요청', 'GET', F + 'FOOD_MOCK_DUBAI_COOKIE', {}, {}, True),
    ('food-timeline-7d', '일별 추이 7일 (Instagram 상승, RSS 관측)', 'GET', F + 'FOOD_MOCK_DUJJONKU/timeline', {'period': '7d'}, {}, True),
    ('food-timeline-30d', '일별 추이 30일 (기본값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/timeline', {}, {}, False),
    ('food-timeline-90d-week', '주별 추이 90일 (근거 만료·미관측 주 포함)', 'GET', F + 'FOOD_MOCK_DUJJONKU/timeline',
     {'period': '90d', 'granularity': 'week'}, {}, False),
    ('food-timeline-partial', '부분 관측 (수집 실패일 NOT_OBSERVED, 페이지 상한 LIMITED)', 'GET', F + 'FOOD_MOCK_YAKGWA/timeline',
     {'period': '7d', 'source': 'instagram_graph'}, {}, True),
    ('food-timeline-not-observed', '미관측과 정상 0 (RSS 0, Instagram 미추적)', 'GET', F + 'FOOD_MOCK_HEUGIMJA/timeline', {'period': '7d'}, {}, True),
    ('food-timeline-today', '오늘 포함 (complete=false)', 'GET', F + 'FOOD_MOCK_BUTTERTTEOK/timeline',
     {'period': '7d', 'end_date': '2026-11-03', 'source': 'google_trends_rss'}, {}, True),
    ('food-metrics-7d', '플랫폼별 7일 통계 (증가율, 제공자 표시값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/metrics', {'period': '7d'}, {}, True),
    ('food-metrics-insufficient', '신규 추적 음식 (기간 일부만 관측)', 'GET', F + 'FOOD_MOCK_BUTTERTTEOK/metrics', {'period': '7d'}, {}, True),
    ('food-metrics-legacy', '출처 불명 과거 데이터 별도 표시', 'GET', F + 'FOOD_MOCK_MALATANG/metrics',
     {'period': '30d', 'source': 'instagram_graph'}, {}, True),
    ('food-public-supply', '공공데이터 공급·원재료 (식품안전나라, 가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/public-supply', {}, {}, True),
    ('food-public-supply-not-collected', '공공데이터 미수집 음식 (NOT_COLLECTED)', 'GET', F + 'FOOD_MOCK_MALATANG/public-supply', {}, {}, True),
    ('food-videos', '최근 YouTube 영상 (가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/videos', {'limit': '5'}, {}, True),
    ('food-videos-not-collected', 'YouTube 검색 결과 없음 (NOT_COLLECTED)', 'GET', F + 'FOOD_MOCK_MALATANG/videos', {}, {}, True),
    ('food-search-interest', 'NAVER 검색 관심도 (가상 값, 외부 호출 없음)', 'GET', F + 'FOOD_MOCK_DUJJONKU/search-interest', {'period': '7d'}, {}, True),
    ('food-search-interest-365d-filtered', 'NAVER 검색 관심도 1년·주별·조건 (가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/search-interest',
     {'period': '365d', 'device': 'mo', 'gender': 'f', 'age': '20s'}, {}, True),
    ('food-instagram-insights', 'Instagram 게시물 특성 (가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/instagram-insights', {}, {}, True),
    ('food-instagram-insights-not-collected', 'Instagram 확인 게시물 없음 (NOT_COLLECTED)', 'GET', F + 'FOOD_MOCK_MALATANG/instagram-insights', {}, {}, True),
    ('food-trends-explore', 'Google 트렌드 Explore 가져오기 (가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/trends-explore', {}, {}, True),
    ('food-trends-explore-not-collected', 'Explore 가져오기 없음 (NOT_COLLECTED)', 'GET', F + 'FOOD_MOCK_MALATANG/trends-explore', {}, {}, True),
    ('food-search-trends', 'Google 트렌드 장기·연관·비교·지역 (가상 값)', 'GET', F + 'FOOD_MOCK_DUJJONKU/search-trends', {}, {}, True),
    ('food-search-trends-not-collected', 'Google 트렌드 조회 없음 (NOT_COLLECTED)', 'GET', F + 'FOOD_MOCK_MALATANG/search-trends', {}, {}, True),
    ('rankings-instagram-7d', 'Instagram 7일 순위', 'GET', D + '/trends/rankings', {'source': 'instagram_graph', 'period': '7d'}, {}, True),
    ('rankings-rss-7d', 'Google 트렌드 RSS 7일 순위', 'GET', D + '/trends/rankings', {'source': 'google_trends_rss', 'period': '7d'}, {}, True),
    ('rankings-rss-30d-zero', 'Google 트렌드 RSS 30일 순위 (정상 관측 0 포함)', 'GET', D + '/trends/rankings',
     {'source': 'google_trends_rss', 'period': '30d', 'include_zero': 'true', 'limit': '5'}, {}, False),
    ('sources-status', '데이터 갱신·수집 범위', 'GET', D + '/sources/status', {}, {}, True),
    ('public-data-products', '식품안전나라 제품 목록 (음식 연결·보고일 최신순, 가상 값)', 'GET', D + '/public-data/products',
     {'food_id': 'FOOD_MOCK_DUJJONKU', 'limit': '3'}, {}, True),
    ('public-data-products-search', '제품명 검색·연결 분류 필터 (가상 값)', 'GET', D + '/public-data/products',
     {'q': '약과', 'food_id': 'FOOD_MOCK_YAKGWA', 'match': 'derived'}, {}, True),
    ('public-data-product', '제품 상세: 원재료·연결 음식·원본 이력 (가상 값)', 'GET', D + '/public-data/products/9999000001001', {}, {}, True),
    ('public-data-product-without-c002', 'C002 원재료 행이 없는 제품 (ingredients 빈 목록)', 'GET', D + '/public-data/products/9999000001002', {}, {}, True),
    ('public-data-ingredients', '원재료 표기별 제품 수 (가상 값)', 'GET', D + '/public-data/ingredients', {'food_id': 'FOOD_MOCK_DUJJONKU', 'limit': '5'}, {}, True),
    ('public-data-makers', '제조사별 보고 제품 수 (가상 값)', 'GET', D + '/public-data/makers', {}, {}, True),
    ('public-data-food-types', '식품유형별 제품 수 (가상 값)', 'GET', D + '/public-data/food-types', {'food_id': 'FOOD_MOCK_DUJJONKU'}, {}, True),
    ('public-data-status', '식품안전나라 저장 현황·수집 회차 (가상 값)', 'GET', D + '/public-data/status', {}, {}, True),
    ('public-data-analysis', '음식별 제품화 분석 (가상 값)', 'GET', D + '/public-data/foods/FOOD_MOCK_DUJJONKU/analysis', {}, {}, True),
    ('public-data-analysis-not-collected', '수집 전 음식 (NOT_COLLECTED, 빈 시계열)', 'GET', D + '/public-data/foods/FOOD_MOCK_MALATANG/analysis',
     {}, {}, True),
    ('error-invalid-parameter', '지원하지 않는 기간', 'GET', F + 'FOOD_MOCK_DUJJONKU/timeline', {'period': '14d'}, {}, True),
    ('error-unknown-parameter', '계약에 없는 파라미터 (오타)', 'GET', D + '/trends/rankings', {'source': 'instagram_graph', 'perod': '7d'}, {}, True),
    ('error-invalid-cursor', '손상된 커서', 'GET', D + '/foods', {'cursor': 'not-a-cursor'}, {}, False),
    ('error-food-not-found', '없는 음식', 'GET', F + 'FOOD_UNKNOWN', {}, {}, True),
    ('error-product-not-found', '없는 제품 (품목제조보고번호)', 'GET', D + '/public-data/products/1234', {}, {}, True),
    ('error-source-not-rankable', '정책상 순위 미제공 출처', 'GET', D + '/trends/rankings', {'source': 'youtube'}, {}, True),
    ('error-admin-header-rejected', '관리 토큰을 보낸 요청', 'GET', D + '/health', {}, {'X-MZ-Admin-Token': '<관리 토큰 값>'}, False),
    ('error-forbidden-host', '도메인 이름 Host (DNS 재바인딩 방어)', 'GET', D + '/health', {}, {'Host': 'attacker.example:8030'}, False),
    ('error-method-not-allowed', 'GET 외 메서드', 'POST', D + '/foods', {}, {}, False),
    ('error-route-not-found', '없는 경로', 'GET', '/api/v1/trends', {}, {}, False),
    ('error-unavailable-mock', '저장소 사용 불가 (Mock 서버 X-Mock-Error: 503)', 'GET', D + '/sources/status', {}, {'X-Mock-Error': '503'}, True),
    ('error-internal-mock', '서버 내부 오류 (Mock 서버 X-Mock-Error: 500)', 'GET', D + '/sources/status', {}, {'X-Mock-Error': '500'}, False),
)


def examples(api):
    """[(file stem, document)] for EXAMPLES; the page-2 example follows the page-1 cursor."""
    from urllib.parse import urlencode
    out = []
    for stem, summary, method, path, query, headers, in_spec in EXAMPLES:
        request = dict(headers, **({'Host': headers['Host']} if 'Host' in headers else {'Host': '127.0.0.1:8030'}))
        status, body, _ = api.handle(method, path + ('?' + urlencode(query) if query else ''), request)
        out.append((stem, {'summary': summary, 'request': {'method': method, 'path': path, 'query': query, 'headers': headers},
                           'status': status, 'in_spec': in_spec, 'response': body}))
        if stem == 'foods-recent-page-1':
            follow = dict(query, cursor=body['page']['next_cursor'])
            status, body, _ = api.handle('GET', path + '?' + urlencode(follow), {'Host': '127.0.0.1:8030'})
            out.append(('foods-recent-page-2', {'summary': '최근 관측순 두 번째 페이지 (next_cursor 사용)',
                                                'request': {'method': 'GET', 'path': path, 'query': follow, 'headers': {}},
                                                'status': status, 'in_spec': True, 'response': body}))
    return out


def write_examples(directory, api):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for stem, document in examples(api):
        (directory / (stem + '.json')).write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
        written.append(stem)
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description='앱 API Mock 서버 (가상 데이터, 외부 호출·운영 DB 없음)')
    parser.add_argument('--host', default='127.0.0.1', help='실기기 테스트 시 0.0.0.0 또는 PC의 LAN IP (가상 데이터만 제공)')
    parser.add_argument('--port', type=int, default=8030)
    parser.add_argument('--write-examples', metavar='DIR', help='화면별 예시 JSON을 DIR에 쓰고 종료')
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix='mzfoodtraker-mock-') as directory:
        print('Preparing %s (fixed clock %s; the first run builds it, about 15 s)...' % (DATASET_VERSION, MOCK_NOW.isoformat()), flush=True)
        api = mock_api(cached_dataset(directory))
        if args.write_examples:
            print(json.dumps({'written': write_examples(args.write_examples, api)}, ensure_ascii=False))
            return 0
        server = make_app_server(api, host=args.host, port=args.port, any_origin=True, allow_lan=True)
        shown = '127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host
        print('Mock app API (synthetic data): http://%s:%d/api/v1/health' % (shown, server.server_port), flush=True)
        if args.host not in ('127.0.0.1', 'localhost', '::1'):
            print('LAN binding: same-network devices can reach this mock server (synthetic data only).', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
