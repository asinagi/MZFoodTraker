"""Public food lexicon loader (2026-12-07 discovery-engine round, request §8, decision 6): data.go.kr file data, no service key.

Files (downloaded by an operator from the portal's own download button; this module makes no request):
  food_std_15100070.csv     식약처 전국통합식품영양성분정보(음식)표준데이터   대표식품명/식품중분류명 -> GENERAL_FOOD,
                            franchise menu names (식품명 after '_') -> BRAND_PRODUCT, 업체명 -> BRAND, 식품대분류명 -> FOOD_TYPE
  raw_*_15100065.csv        (원재료성식품) RDA·NIFS                            대표식품명/중분류 -> INGREDIENT, "넙치(광어)" ->
                            광어 ALIAS_INGREDIENT, 식품대분류명 -> FOOD_TYPE
  processed_std_15100066.csv (가공식품, 137 MB)                               대표식품명 -> PROCESSED_FOOD, 식품소분류명(식품유형)
                            -> FOOD_TYPE, 제조사명/유통업체명 -> BRAND (product names only with --products)
  hansik800_15129784.xlsx   한식진흥원 한식메뉴 외국어표기 800선                요리명 -> GENERAL_FOOD, 로마자·영어 -> ALIAS_FOOD
  kf_food_en_15044203.csv   한국국제교류재단 한국음식정보(CP949)               음식명 -> GENERAL_FOOD, 영문 -> ALIAS_FOOD, 구분 -> FOOD_TYPE
Licence of all five: 공공데이터포털 "이용허락범위 제한 없음" (checked 2026-12-07); the source is recorded per row.

The lexicon is an auxiliary signal (request §8): a match raises the rule judge's food confidence and lowers a name's
novelty (an everyday dish is not new); a BRAND match never rejects a name (요아정-like store/brand names can be the trend);
absence never removes a name. Rows are additive and idempotent (tr_lexicon unique normalized_form + lexicon_source);
nothing is deleted. Production loads run on the GCP server (python -m food_trends.lexicon_loader --store oracle-production
--dir <files>); --dry-run only counts.
"""
import argparse
import csv
import json
import re
import zipfile
from collections import Counter, OrderedDict
from pathlib import Path
from xml.etree import ElementTree

from .term_extract import flat
from .trend_store import digest

LOADER_VERSION = 'public-lexicon-loader-v1'
CATEGORIES = ('GENERAL_FOOD', 'PROCESSED_FOOD', 'INGREDIENT', 'FOOD_TYPE', 'BRAND', 'BRAND_PRODUCT', 'ALIAS_FOOD', 'ALIAS_INGREDIENT')
LICENCE = '공공데이터포털 파일데이터, 이용허락범위 제한 없음(2026-12-07 확인). 출처: %s'
NONE = {'', '해당없음', '-', '없음'}
SIZE = re.compile(r'\((?:[A-Za-z ]{1,12}|레귤러|라지|미디움|스몰|점보|\d+(?:\.\d+)?\s*(?:g|ml|mL|kg|L|개입|입|인분|조각|cm|호))\)', re.I)
PAREN_ALIAS = re.compile(r'([가-힣]{1,12})\(([가-힣]{1,12})\)')
COMPANY = re.compile(r'\(주\)|㈜|주식회사|\(유\)|유한회사|농업회사법인|영농조합법인|\s+', re.U)
HANGUL = re.compile(r'[가-힣]')
LATIN = re.compile(r"^[A-Za-z][A-Za-z '\-]{1,40}$")


def clean(text):
    text = SIZE.sub('', str(text or ''))
    text = re.sub(r'^\s*(?:NEW|new|New)\s*', '', text)
    return re.sub(r'\s+', ' ', text).strip(' _-')


def _ok(name, latin=False):
    f = flat(name)
    if not 2 <= len(f) <= 24:
        return False
    return bool(LATIN.match(name)) if latin else bool(HANGUL.search(name)) and not re.search(r'[0-9+%()\[\]]', f)


class Entries:
    def __init__(self):
        self.rows = OrderedDict()

    def add(self, surface, category, source, latin=False):
        surface = clean(surface)
        if surface in NONE or not _ok(surface, latin):
            return
        self.rows.setdefault((flat(surface), source, category), surface)

    def items(self):
        """One row per (normalized form, source): the first category seen wins inside one source."""
        out, seen = [], set()
        for (norm, source, category), surface in self.rows.items():
            if (norm, source) in seen:
                continue
            seen.add((norm, source))
            out.append({'normalized_form': norm, 'surface_form': surface, 'category': category, 'lexicon_source': source})
        return out


def _csv(path, encoding='utf-8-sig'):
    with open(path, encoding=encoding, newline='') as fh:
        yield from csv.DictReader(fh)


def _xlsx_rows(path):
    """Rows of the first sheet as lists of strings (stdlib only: shared strings + inline values)."""
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as z:
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            for si in ElementTree.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
                shared.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
        sheet = sorted(n for n in z.namelist() if n.startswith('xl/worksheets/sheet'))[0]
        for row in ElementTree.fromstring(z.read(sheet)).iter('{%s}row' % ns['m']):
            cells = {}
            for c in row.findall('m:c', ns):
                ref = re.match(r'([A-Z]+)', c.get('r', 'A')).group(1)
                col = 0
                for ch in ref:
                    col = col * 26 + ord(ch) - 64
                v = c.find('m:v', ns)
                text = ''
                if c.get('t') == 's' and v is not None:
                    text = shared[int(v.text)]
                elif c.get('t') == 'inlineStr':
                    text = ''.join(t.text or '' for t in c.iter('{%s}t' % ns['m']))
                elif v is not None:
                    text = v.text or ''
                cells[col] = text
            if cells:
                yield [cells.get(i, '') for i in range(1, max(cells) + 1)]


def load_food(path, e, source='mfds_std_food_15100070'):
    for r in _csv(path):
        e.add(r.get('대표식품명'), 'GENERAL_FOOD', source)
        e.add(r.get('식품중분류명'), 'GENERAL_FOOD', source)
        e.add(r.get('식품대분류명'), 'FOOD_TYPE', source)
        brand = (r.get('업체명') or '').strip()
        if brand not in NONE:
            e.add(brand, 'BRAND', source)
            name = r.get('식품명') or ''
            if '_' in name:   # franchise menu item: "피자_리치킨 BBQ 피자 (M)" -> 리치킨 BBQ 피자
                e.add(name.rsplit('_', 1)[1], 'BRAND_PRODUCT', source)


def load_raw(path, e, source):
    for r in _csv(path):
        e.add(r.get('대표식품명'), 'INGREDIENT', source)
        e.add(r.get('식품대분류명'), 'FOOD_TYPE', source)
        mid = (r.get('식품중분류명') or '').strip()
        if mid not in NONE and '(' not in mid:
            e.add(mid, 'INGREDIENT', source)
        for canon, alias in PAREN_ALIAS.findall(r.get('식품명') or ''):
            e.add(canon, 'INGREDIENT', source)
            e.add(alias, 'ALIAS_INGREDIENT', source)


def load_processed(path, e, source='mfds_std_processed_15100066', products=False):
    for r in _csv(path):
        e.add(r.get('대표식품명'), 'PROCESSED_FOOD', source)
        e.add(r.get('식품소분류명'), 'FOOD_TYPE', source)
        for col in ('제조사명', '유통업체명'):
            maker = COMPANY.sub('', r.get(col) or '')
            if maker:
                e.add(maker, 'BRAND', source)
        if products:
            e.add(r.get('식품명'), 'BRAND_PRODUCT', source)


def load_hansik800(path, e, source='hansik_menu800_15129784'):
    rows = list(_xlsx_rows(path))
    header_at = next((i for i, r in enumerate(rows[:5]) if '요리명' in r), None)
    if header_at is None:
        raise ValueError('hansik800: header row not found')
    header = rows[header_at]
    name_col = header.index('요리명')
    latin_col = header.index('라틴어 발음') if '라틴어 발음' in header else None
    english_col = header.index('영어') if '영어' in header else None
    for r in rows[header_at + 1:]:
        if len(r) <= name_col:
            continue
        e.add(r[name_col], 'GENERAL_FOOD', source)
        for col in (latin_col, english_col):
            if col is not None and len(r) > col:
                e.add(r[col], 'ALIAS_FOOD', source, latin=True)


def load_kf(path, e, source='kf_korean_food_15044203'):
    for r in _csv(path, encoding='cp949'):
        e.add(r.get('음식명'), 'GENERAL_FOOD', source)
        e.add(r.get('구분'), 'FOOD_TYPE', source)
        e.add(r.get('영문'), 'ALIAS_FOOD', source, latin=True)


LOADERS = (
    ('food_std_15100070*.csv', lambda p, e, a: load_food(p, e)),
    ('raw_rda_15100065*.csv', lambda p, e, a: load_raw(p, e, 'mfds_std_raw_rda_15100065')),
    ('raw_nifs_15100065*.csv', lambda p, e, a: load_raw(p, e, 'mfds_std_raw_nifs_15100065')),
    ('processed_std_15100066*.csv', lambda p, e, a: load_processed(p, e, products=a.get('products', False))),
    ('hansik800_15129784*.xlsx', lambda p, e, a: load_hansik800(p, e)),
    ('kf_food_en_15044203*.csv', lambda p, e, a: load_kf(p, e)),
)


def collect(directory, products=False):
    """(entries, files) from every known file in `directory`; unknown files are ignored."""
    e, files = Entries(), []
    for pattern, fn in LOADERS:
        for path in sorted(Path(directory).glob(pattern)):
            fn(path, e, {'products': products})
            files.append(path.name)
    return e.items(), files


def write(store, entries, now=None):
    """Insert rows that are not there yet (idempotent). Returns {'inserted', 'present'}."""
    now = now or store.now()
    inserted = 0
    with store.tx() as t:
        for r in entries:
            inserted += t.insert_ignore('tr_lexicon', dict(
                entry_id=digest('lexicon', r['lexicon_source'], r['normalized_form']), normalized_form=r['normalized_form'],
                surface_form=r['surface_form'][:1000], category=r['category'], lexicon_source=r['lexicon_source'],
                licence_note=LICENCE % r['lexicon_source'], added_at=now))
    return {'inserted': inserted, 'present': len(entries) - inserted}


def summary(entries):
    by = Counter((r['lexicon_source'], r['category']) for r in entries)
    return {'rows': len(entries), 'distinct_forms': len({r['normalized_form'] for r in entries}),
            'by_category': dict(Counter(r['category'] for r in entries)), 'by_source_category': {'%s/%s' % k: v for k, v in sorted(by.items())}}


def main(argv=None):
    parser = argparse.ArgumentParser(description='공공 식품 사전 적재(tr_lexicon, 추가만·멱등, 외부 요청 없음)')
    parser.add_argument('--dir', required=True, help='운영자가 내려받은 공공데이터 파일 디렉터리')
    parser.add_argument('--store', choices=('oracle-production', 'oracle-test'))
    parser.add_argument('--products', action='store_true', help='가공식품 개별 제품명까지 적재(기본: 대표식품명·식품유형·업체명만)')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    entries, files = collect(args.dir, args.products)
    out = {'loader': LOADER_VERSION, 'files': files, **summary(entries)}
    if not args.dry_run:
        if not args.store:
            parser.error('--store가 필요합니다(또는 --dry-run)')
        import os
        from .runtime_storage import select
        from .trend_store import TrendStore
        store = TrendStore(select(args.store, dict(os.environ)).db)
        if not store.ready():
            raise SystemExit('trend schema not ready')
        out.update(write(store, entries))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
