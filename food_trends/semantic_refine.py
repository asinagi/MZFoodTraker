"""Semantic refinement of extracted names (2026-12-09 round, "LLM 역할 재정의 및 의미 기반 키워드 정제"): which names are
worth tracking on their own, before any score is read.

Kiwi finds every noun run of every document; the rule judge (food_judge) says whether a NAME looks like food. Neither says
what a document is about. Here every document is read as a unit:

  document roles   For each name in a document (a press or trending-news title, a trending query with its news, one
                   Instagram post's co-hashtags):
                     COMPONENT      the name is part of a longer food name in the same document (초코 in 초코설기,
                                    찹쌀떡 in 과일찹쌀떡, a tail the extractor marked part_of): the longer name is the subject
                     BRAND_CONTEXT  a brand next to one of its products or menus (농심 beside 삼계탕라면): the product is
                                    the subject, the brand is related
                     UNRELATED      the document's own words are about something else (sport, politics, markets, shows)
                                    and nothing in it is about eating: a homonym (커리 the player)
                     CORE           otherwise: the name is the subject of the document
                   Only CORE mentions count as the name's own evidence (popularity, the candidate lists). A document never
                   gives every word in it the same trend evidence.
  specificity      SPECIFIC  a modified or coined dish, a product, a quoted name, a coinage Kiwi does not know
                   BROAD     a name the public food lexicon already lists (a known, common name: being absent from it never
                             makes a name non-food), an everyday dish by itself, a common ingredient word, a big brand
  decision         KEEP | GENERIC | MERGE | EXCLUDE | UNCERTAIN, with canonical_name, entity_type, parent_entity,
                   aliases, related_brand, specificity, context_relevance, evidence_ids and reason (request §4).
                   The entity type is metadata, never the reason to drop a name: a brand, a product or an ingredient is KEEP
                   when it is the specific subject. GENERIC names stay observed at low priority; one with independent
                   interest of its own (a trending search for the name itself, a press title that makes it the subject with
                   a trend word) is flagged `interest` and may enter the discovery list again (request §6).

Everything here is local rule work on data this service already holds; nothing is sent anywhere and no LLM output is read
(the public path). The LLM variant of the same record (semantic_llm, internal evaluation only) is compared against this one.
"""
import math
from collections import Counter, defaultdict
from datetime import timedelta

from . import food_lexicon as lex
from .discovery import PLACES as _DOMESTIC_PLACES

VERSION = 'semantic-rules-v2'
DECISIONS = ('KEEP', 'GENERIC', 'MERGE', 'EXCLUDE', 'UNCERTAIN')
ROLES = ('CORE', 'COMPONENT', 'BRAND_CONTEXT', 'UNRELATED')

# Words of a title that put it in another domain. Multi-character words only (a short one matches inside anything).
NON_FOOD_CONTEXT = (
    # sport
    '경기', '득점', '실점', '골키퍼', '우승', '준우승', '리그', '선수', '감독', '구단', '이적', '트레이드', '자유계약', '홈런', '타율',
    '3점슛', '어시스트', '리바운드', '복귀전', '출전', '선발', '결승', '준결승', '토너먼트', '올림픽', '월드컵', '라운드', '원정', '홈경기',
    # entertainment
    '드라마', '예능', '배우', '가수', '아이돌', '앨범', '신곡', '컴백', '데뷔', '출연', '방송', '시청률', '시상식', '영화', '개봉', '콘서트',
    '팬미팅', '열애', '결혼', '이혼', '출산', '득녀', '득남', '임신',
    # politics, law, markets, accidents, weather
    '대통령', '국회', '의원', '장관', '정부', '선거', '여당', '야당', '검찰', '경찰', '법원', '재판', '판결', '기소', '구속', '혐의',
    '주가', '증시', '코스피', '코스닥', '나스닥', '금리', '환율', '비트코인', '가상자산', '부동산', '아파트', '분양', '청약',
    '사망', '부상', '화재', '교통사고', '날씨', '기온', '강수', '태풍', '미사일', '전쟁', '공습',
)
# Words of a title about a food as goods: its price, supply, origin or safety (우유 가격 인상, 식약처 회수 조치). Such a title is
# about the food itself even when a market, politics or accident word is in it too, so the context filter never calls it
# another domain (round 4, fixed before the R2' export of SEMANTIC_V2_PREREG.md §9). Read only by doc_role: the food cue,
# and with it the semantic record's food-context counts, stay as they were.
FOOD_MARKET_WORDS = ('가격', '물가', '원가', '원재료', '작황', '수급', '품귀', '산지', '원산지', '수입산', '리콜', '회수', '식중독', '이물질',
                     '검출', '식약처', '식품의약품안전처', '위생', '유통기한', '소비기한', '알레르기', '판매중단', '생산중단', '농가', '출하',
                     '농산물', '축산물', '수산물')
# A food word in a title: the existing context list plus eating and product words.
FOOD_TITLE_WORDS = tuple(sorted(set(lex.FOOD_CONTEXT) | {'음식', '요리', '식품', '디저트', '먹방', '맛집', '레시피', '간식', '신제품', '신상',
                                                         '새상품', '한정판', '메뉴', '출시', '품절', '시식', '셰프', '빵', '떡', '과자'}))
# Words that make a name a trend subject in a press title (request §6: interest of its own).
TREND_WORDS = tuple(lex.TREND_CONTEXT)
# Words that state a real relation between a brand and a food in a title (v2, request §5 of the defect round): a launch, a
# sale, a menu, making it. Sharing a document is not a relation (an Instagram post's co-tags never link a brand).
RELATION_WORDS = ('출시', '선보', '선봬', '판매', '신제품', '신메뉴', '메뉴', '한정', '콜라보', '협업', '제조', '생산', '내놓', '런칭', '론칭',
                  '리뉴얼', '재출시', '새로나', '공개')
# Spelling variants of one word (the second is the form names are merged into). A dish named with either is one dish.
SPELLING = {'케익': '케이크', '도너츠': '도넛', '크로와상': '크루아상', '초콜렛': '초콜릿', '돈까스': '돈가스', '카라멜': '캐러멜',
            '쵸코': '초코', '티라미슈': '티라미수'}
# Two possible names of one dish (과일 찹쌀떡 and 과일모찌). A head swap is only a candidate: v2 merges the pair only when
# documents name the item both ways (CO_NAMED, identity_evidence); a spelling variant is the same word and always merges.
HEAD_SYNONYMS = {'모찌': '찹쌀떡'}
CO_NAMED_MIN_SHARE = 0.1   # shared documents >= max(1, 10 % of the smaller name's documents)
# A domestic region before a food name (a city + 머랭롤): an area's hashtag for the same food, not another food (final spec
# F02, 2026-12-10). A name of the public food lexicon (a regional dish) stays itself, and a foreign place is left alone (there
# the place names a style).
DOMESTIC_PLACES = tuple(sorted({lex._flat(p) for p in _DOMESTIC_PLACES}, key=len, reverse=True))
STORE_SUFFIXES = tuple(sorted({w for w in lex.STORE_WORDS if len(w) > 1} | {'방앗간', '떡공방', '공방', '제과점', '빵앗간'}, key=len, reverse=True))


def _flat(text):
    return ''.join(str(text or '').split()).casefold()


def title_cues(text):
    """{'food', 'nonfood', 'market', 'person', 'trend', 'keyword', 'relation'} cues of one title (local only; titles never leave
    the server)."""
    low = _flat(text).replace('경기도', '')
    raw = str(text or '')
    return {'food': any(w in low for w in FOOD_TITLE_WORDS), 'nonfood': any(w in low for w in NON_FOOD_CONTEXT),
            'market': any(w in low for w in FOOD_MARKET_WORDS), 'person': any(c in raw for c in lex.PERSON_CUES), 'trend': any(w in low for w in TREND_WORDS), 'keyword': False,
            'relation': any(w in low for w in RELATION_WORDS)}


def keyword_cues(keyword, news_titles):
    """Cues of a trending query: its news titles say what the query is about (the query itself is too short)."""
    cues = merge_cues([title_cues(keyword)] + [title_cues(n) for n in news_titles or ()])
    cues['keyword'] = True
    cues['relation'] = False   # a query's news are about many things: never a brand relation
    return cues


CTX_KEYS = ('part_of', 'quoted', 'product_cue', 'brands')


def agg_row(row):
    """(doc key, source, observed_at, context, mention key, promo) of one evidence row (DiscoveryEngine.aggregate's row);
    the context keeps only what refine() reads (the worker holds one of these per evidence row of the last 31 days)."""
    ctx = row.get('context') or {}
    small = {k: ctx[k] for k in CTX_KEYS if ctx.get(k)}
    return (row.get('doc_id') or row.get('signal_key'), row['source_code'], row.get('observed_at'), small or None,
            row.get('cluster_id') or row.get('signal_key'), bool(row.get('promo')))


def merge_cues(cues):
    out = {'food': False, 'nonfood': False, 'market': False, 'person': False, 'trend': False, 'keyword': False, 'relation': False}
    for c in cues:
        for k in out:
            out[k] = out[k] or bool(c.get(k))
    return out


class DocIndex:
    """Which names each document holds, and the document's own context cues. Built once per run from the evidence rows
    DiscoveryEngine.aggregate already reads (a press or trending document by doc_id, an Instagram post by its signal)."""

    def __init__(self):
        self.members = defaultdict(set)
        self.quoted = defaultdict(set)
        self.cues = {}
        self.kw_cues = {}   # {trending-keyword document id: cues} set by the caller before the rows are added

    @staticmethod
    def key(row):
        return row.get('doc_id') or row.get('signal_key')

    def add(self, row, title=None, cues=None):
        k = self.key(row)
        if not k or row.get('evidence_kind') == 'PRODUCT_REPORT':
            return
        self.members[k].add(row['term_id'])
        if (row.get('context') or {}).get('quoted'):
            self.quoted[k].add(row['term_id'])
        if k not in self.cues:
            if cues is not None:
                self.cues[k] = cues
            elif title is not None:
                self.cues[k] = title_cues(title)

    def set_cues(self, key, cues):
        self.cues[key] = cues


# ---------------------------------------------------------------- names

class Names:
    """What the roles need to know about any name in a document: its form, whether it is food-like and whether it is a
    brand. `forms` {term_id: normalized}, `classes` {term_id: stored term_class}; lexicon {form: category}."""

    def __init__(self, forms, classes, lexicon, known=None):
        self.forms, self.classes, self.lexicon = forms, classes, lexicon or {}
        self.known = known or {}
        self.by_form = {f: tid for tid, f in forms.items()}

    def food_like(self, form, tid=None):
        if lex.dish_head(form) or form in lex.INGREDIENT_SET:
            return True
        cat = self.lexicon.get(form)
        if cat and lex.LEXICON_CLASS.get(cat, (None,))[0]:
            return True
        cls = self.classes.get(tid) if tid else self.classes.get(self.by_form.get(form))
        return cls in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')

    def brand(self, form, tid=None):
        if form in lex.BRAND_SET or self.lexicon.get(form) == 'BRAND':
            return True
        cls = self.classes.get(tid) if tid else self.classes.get(self.by_form.get(form))
        return cls == 'BRAND'


def _food_material(rest):
    """Does the rest of a longer name hold food material (a dish head, an ingredient, a food lexicon word inside)?"""
    if not rest:
        return False
    if lex.dish_head(rest) or rest in lex.INGREDIENT_SET:
        return True
    return any(i in rest for i in lex.INGREDIENT_SET if len(i) > 1) or any(h in rest for h in lex.HEADS_BY_LENGTH if len(h) > 1)


def is_longer_food_name(form, u):
    """Is `u` a longer food name made from `form` (초코 -> 초코설기)? A longer name that only adds a place, a store word, an
    event or a general word (a place + 두쫀쿠, 두쫀쿠맛집, 라면 문화유산) is the same subject, not a more specific one."""
    if not u or u == form or form not in u or len(u) <= len(form):
        return False
    rest = u.replace(form, '', 1)
    if rest in lex.GENERAL_SET or any(u.endswith(w) for w in STORE_SUFFIXES):
        return False
    return _food_material(rest)


def component_parent(form, others):
    """The longer food names in a document that `form` is a part of."""
    return [u for u in others if is_longer_food_name(form, u)]


def doc_role(tid, form, key, index, names, ctx=None):
    """(role, parent or product names) of one name in one document."""
    others = [names.forms.get(m) for m in index.members.get(key, ()) if m != tid]
    others = [o for o in others if o]
    parents = component_parent(form, others)
    part_of = (ctx or {}).get('part_of')
    if part_of and is_longer_food_name(form, part_of):
        parents.append(part_of)
    if parents:
        return 'COMPONENT', sorted(set(parents), key=lambda x: (-len(x), x))
    if names.brand(form, tid):
        products = [o for o in others if names.food_like(o) and not names.brand(o) and o not in lex.GENERAL_SET]
        if products:
            return 'BRAND_CONTEXT', sorted(set(products))
    cues = index.cues.get(key)
    if cues and cues.get('nonfood') and not cues.get('food') and not cues.get('market'):
        return 'UNRELATED', []
    return 'CORE', []


# ---------------------------------------------------------------- one name

def identity_partners(form, existing_forms):
    """[(other form, why)] of existing names that MAY be the same entity: a spelling variant in either direction (SPELLING)
    or a head synonym swap (HEAD_SYNONYM, a candidate only: entity_groups asks the documents)."""
    out = []
    for a, b in SPELLING.items():
        for x, y in ((a, b), (b, a)):
            if x in form:
                out.append((form.replace(x, y), 'SPELLING'))
    for a, b in HEAD_SYNONYMS.items():
        for x, y in ((a, b), (b, a)):
            if form.endswith(x) and len(form) > len(x):
                out.append((form[:-len(x)] + y, 'HEAD_SYNONYM'))
    for p in DOMESTIC_PLACES:
        if form.startswith(p) and len(form) > len(p) + 1:
            out.append((form[len(p):], 'PLACE_PREFIX'))
    seen = set()
    return [(f, why) for f, why in out if f != form and f in existing_forms and not (f in seen or seen.add(f))]


def entity_groups(rows_by_term, names, blocked=()):
    """Names that are one food entity (v2): {term_id: {'rep', 'members', 'links'}} for each member of a group of two or more
    names with evidence (rows_by_term: {term_id: [agg_row()]}). A spelling variant is the same word. A head synonym
    (모찌 / 찹쌀떡) is the same item only when documents name it both ways (CO_NAMED): shared documents >= max(1,
    CO_NAMED_MIN_SHARE of the smaller name's documents); otherwise the two stay separate entities. A domestic region before
    a food name with evidence of its own is the same food (PLACE_PREFIX), unless the whole name is a food of the public
    lexicon. Names in `blocked` (an admin decision on them) are never grouped. The representative is the member with the
    most independent non-promotional mentions (ties: the shorter form, then the form), never a region-prefixed name while
    the plain one is a member, so the entity keeps one record whichever of its names leads."""
    docs = {tid: {r[0] for r in rows} for tid, rows in rows_by_term.items()}
    mentions = {tid: len({r[4] for r in rows if not r[5]}) for tid, rows in rows_by_term.items()}
    parent, links, pairs, prefixed = {}, [], set(), set()

    def find(x):
        while parent.get(x, x) != x:
            x = parent[x]
        return x
    for tid in rows_by_term:
        form = names.forms.get(tid)
        if not form or tid in blocked:
            continue
        for other, why in identity_partners(form, names.by_form):
            oid = names.by_form[other]
            pair = frozenset((tid, oid))
            if oid == tid or oid not in rows_by_term or oid in blocked or pair in pairs:
                continue
            pairs.add(pair)
            shared = len(docs[tid] & docs[oid])
            if why == 'HEAD_SYNONYM' and shared < max(1, math.ceil(CO_NAMED_MIN_SHARE * min(len(docs[tid]), len(docs[oid])))):
                continue
            if why == 'PLACE_PREFIX':
                if (not names.food_like(other, oid) or names.brand(form, tid)
                        or lex.LEXICON_CLASS.get(names.lexicon.get(form), (None,))[0]):
                    continue   # the rest is no food name, or the whole name is a brand or a regional dish the lexicon lists
                prefixed.add(tid)
            ra, rb = find(tid), find(oid)
            parent.setdefault(tid, tid)
            parent.setdefault(oid, oid)
            if ra != rb:
                parent[find(tid)] = find(oid)
            links.append({'a': form, 'b': other, 'why': why if why in ('SPELLING', 'PLACE_PREFIX') else 'CO_NAMED', 'shared_docs': shared})
    groups = defaultdict(list)
    for tid in parent:
        groups[find(tid)].append(tid)
    out = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        forms = {m: names.forms.get(m) or '' for m in members}
        rep = max(members, key=lambda m: (m not in prefixed, mentions.get(m, 0), -len(forms[m]), forms[m]))
        mine = [l for l in links if l['a'] in forms.values() and l['b'] in forms.values()]
        g = {'rep': rep, 'members': sorted(members), 'links': mine}
        for m in members:
            out[m] = g
    return out


def specificity(form, verdict, lexicon_category, rare, quoted, brand_name):
    """(SPECIFIC | BROAD | UNKNOWN, reason). An everyday name is one the public food lexicon lists or one common enough
    that Kiwi's model knows it as a word: a dish name Kiwi does not know (rare) is an uncommon dish, not an everyday one."""
    cls = verdict.get('term_class')
    head = lex.dish_head(form)
    if lexicon_category:
        return 'BROAD', 'LEXICON_KNOWN_NAME'
    if brand_name:
        if form in lex.BRAND_SET:
            return 'BROAD', 'KNOWN_BRAND'
        return ('SPECIFIC', 'NEW_BRAND_NAME') if rare else ('BROAD', 'BRAND_NAME')
    if verdict.get('generic') or (head and form == head):
        return ('SPECIFIC', 'UNCOMMON_DISH') if rare else ('BROAD', 'EVERYDAY_DISH')
    if form in lex.INGREDIENT_SET or cls == 'INGREDIENT':
        return ('SPECIFIC', 'RARE_INGREDIENT') if rare else ('BROAD', 'COMMON_INGREDIENT')
    if cls == 'FOOD_PRODUCT' or quoted:
        return 'SPECIFIC', 'PRODUCT_OR_QUOTED'
    if head and len(form) > len(head):
        return 'SPECIFIC', 'MODIFIED_DISH'
    if rare:
        return 'SPECIFIC', 'COINAGE'
    return 'UNKNOWN', 'NO_SPECIFICITY_SIGNAL'


def structural_food(form, quoted_product, rare=False):
    """A name the rule judge could not call food, read by its structure (the §8 proposals of the simplification round):
    a food word followed by a short dish head (머랭 + 롤), or a quoted product name in a product-launch title of the food
    press, or the last part of one (‘매콤마요 볶음너구리’: the product line 볶음너구리). A quoted name counts only when it
    holds food material or is a word Kiwi does not know (v2: an everyday loanword quoted in a launch title, such as a theme word,
    is the launch's theme, not a product). Returns (entity_type, reason) or None."""
    head = lex.dish_head(form)
    if head and head in lex.WEAK_HEADS and len(form) > len(head):
        rest = form[:-len(head)]
        if lex.dish_head(rest) or rest in lex.INGREDIENT_SET:
            return 'FOOD', 'FOOD_WORD_PLUS_SHORT_HEAD'
    if quoted_product and (rare or _food_material(form)):
        return 'FOOD_PRODUCT', 'QUOTED_IN_PRODUCT_LAUNCH'
    return None


def _recent(at, now, days=7):
    return at is not None and timedelta(0) <= now - at < timedelta(days=days)


def unrelated_signals(tid, rows, index, names):
    """The mention keys of a name's documents that are about another domain (v2, request §3 of the defect round): the
    documents where its role is UNRELATED (the document's own words, its title or a trending query's news, are non-food
    only: sport, politics, markets, shows; nothing in them is about eating) and the name is not quoted. The same role the
    semantic record counts, so the public path and the record agree. The public simple path leaves these out of the name's
    mention counts and momentum (simple.context_filter): 커리 in basketball news is no evidence, 커리 in food news is."""
    out = set()
    form = names.forms.get(tid) or ''
    for key, source, at, ctx, signal, promo in rows:
        if (ctx or {}).get('quoted'):
            continue
        if doc_role(tid, form, key, index, names, ctx)[0] == 'UNRELATED':
            out.add(signal)
    return out


def refine(term, verdict, relevance, agg_rows, index, names, now, lexicon_category=None, rare=False, approved_name=None,
           members=None, entity=None):
    """The semantic record of one name. term: {term_id, normalized_form, surface_form}; verdict: food_judge.judge();
    relevance: simple_trend.rule_relevance() (strict, public; for a representative, the entity's relevance: its strongest
    member's); agg_rows: [agg_row()] of its active evidence (product reports left out); approved_name: the approved food's
    name when the rule relates the name to one (EXISTING / ALIAS); entity: entity_groups()'s group when the name is one of
    several names of one entity; members: {other member term id: its agg rows} for the representative, whose own evidence is
    the entity's (v2: one entity, one count; each member's documents are read with that member's own roles).
    rec['_own'] holds the sorted own mention keys for the caller (popped before storing)."""
    tid, form = term['term_id'], term['normalized_form']
    rec = {'version': VERSION, 'canonical_name': term.get('surface_form') or form, 'entity_type': None, 'parent_entity': None, 'aliases': [],
           'related_brand': None, 'specificity': None, 'context_relevance': None, 'evidence_ids': [], 'decision': None, 'reason': None,
           'interest': False, 'by': 'rule'}
    keys = defaultdict(set)
    recent = defaultdict(set)
    parents, brands = Counter(), Counter()
    quoted_product = False
    interest_keys = set()
    cue_docs, food_docs = set(), set()
    member_keys = defaultdict(lambda: defaultdict(set))   # {member tid: {role: keys}} of the other names of the entity
    sources_of = defaultdict(set)                          # {mention key: sources}

    def read(mtid, mform, rows, mine):
        nonlocal quoted_product
        for key, source, at, ctx, signal, promo in rows:
            ctx = ctx or {}
            sources_of[signal].add(source)
            role, related = doc_role(mtid, mform, key, index, names, ctx)
            if not mine:
                member_keys[mtid][role].add(signal)
                if not promo and _recent(at, now):
                    member_keys[mtid][role + '_7d'].add(signal)
                continue
            keys[role].add(signal)
            if not promo and _recent(at, now):
                recent[role].add(signal)
            cues = index.cues.get(key)
            if cues is not None:
                cue_docs.add(signal)
                others_food = any(names.food_like(names.forms.get(m) or '', m) for m in index.members.get(key, ()) if m != mtid)
                if cues.get('food') or others_food or ctx.get('quoted'):
                    food_docs.add(signal)
            launch = source.startswith('press_') and (ctx.get('product_cue') or (cues or {}).get('food'))
            # the last part of a quoted product name in a launch title is its product line (a Korean compound ends in its
            # head): ‘매콤마요 볶음너구리’ -> 볶음너구리
            if launch and any((names.forms.get(m) or '').endswith(mform) and len(names.forms.get(m) or '') > len(mform)
                              for m in index.quoted.get(key, ()) if m != mtid):
                quoted_product = True
            if role == 'COMPONENT':
                parents.update(related[:1])
            elif role == 'CORE':
                # a brand is related only where the document states a relation (a launch, a sale, a menu, making it)
                if ctx.get('product_cue') or (cues or {}).get('relation'):
                    for b in ctx.get('brands') or ():
                        if b != mform:
                            brands[b] += 1
                if ctx.get('quoted') and launch:
                    quoted_product = True
                if _recent(at, now) and ((source == 'google_trends_rss' and (cues or {}).get('keyword') and (cues or {}).get('food'))
                                         or (source.startswith('press_') and (cues or {}).get('trend') and ctx.get('quoted'))):
                    interest_keys.add(signal)
    read(tid, form, agg_rows, True)
    for mtid, rows in (members or {}).items():
        read(mtid, names.forms.get(mtid) or '', rows, False)
    every = set().union(*keys.values()) if keys else set()
    brand_name = names.brand(form, tid) or relevance.get('type') == 'BRAND'
    spec, spec_reason = specificity(form, verdict, lexicon_category, rare, quoted_product, brand_name)
    own = keys['CORE'] | (keys['COMPONENT'] if spec == 'SPECIFIC' else set())
    own_7d = recent['CORE'] | (recent['COMPONENT'] if spec == 'SPECIFIC' else set())
    for mtid, mk in member_keys.items():   # the other names of the entity: their documents where they are the subject
        own |= mk['CORE'] | (mk['COMPONENT'] if spec == 'SPECIFIC' else set())
        own_7d |= mk['CORE_7d'] | (mk['COMPONENT_7d'] if spec == 'SPECIFIC' else set())
    if entity:
        rec['aliases'] = sorted(names.forms.get(m) or '' for m in entity['members'] if m != tid)
        rec['entity'] = {'members': len(entity['members']), 'links': entity['links'][:6], 'representative': names.forms.get(entity['rep'])}
    rec['context_relevance'] = {'core': len(keys['CORE']), 'component': len(keys['COMPONENT']), 'brand_context': len(keys['BRAND_CONTEXT']),
                                'unrelated': len(keys['UNRELATED']), 'mentions': len(every), 'own': len(own), 'own_7d': len(own_7d),
                                'context_known': len(cue_docs), 'food_context': len(food_docs)}
    rec['evidence_ids'] = sorted(own)[:8]
    rec['_own'] = sorted(own)
    # mentions that do not come through the approved foods' own Instagram searches (a co-tag on a post found by an approved
    # food is background for an everyday word: a flavour or an ingredient tagged beside the food); what an everyday name's own interest is read from
    rec['_own_independent'] = sorted(k for k in own if sources_of[k] - {'instagram_cotag'})
    if parents:
        rec['parent_entity'] = parents.most_common(1)[0][0]
    rec['specificity'] = spec
    rec['interest_signal'] = bool(interest_keys)

    def done(decision, reason, entity_type=None):
        rec['decision'], rec['reason'] = decision, reason
        rec['entity_type'] = entity_type or rec['entity_type'] or relevance.get('type')
        # a brand is linked to a specific product or menu only (never to an everyday word it shares a post with)
        if brands and decision in ('KEEP', 'MERGE') and spec == 'SPECIFIC':
            rec['related_brand'] = brands.most_common(1)[0][0]
        return rec

    rtype, rel, rreason = relevance.get('type'), relevance.get('relevant'), str(relevance.get('reason') or '')
    if rtype == 'APPROVED_FOOD':
        rec['canonical_name'] = approved_name or rec['canonical_name']
        return done('MERGE', rreason, 'FOOD')
    if rreason.startswith('ADMIN_'):
        return done('EXCLUDE' if rel is False else 'KEEP', rreason)
    if rel is False:
        entity_type = {'STORE': 'STORE', 'PLACE': 'PLACE', 'CHANNEL': 'BRAND'}.get(rtype, rtype)
        return done('EXCLUDE', 'NOT_FOOD:' + rreason, entity_type)
    if rtype == 'STORE':
        return done('EXCLUDE', 'FOOD_STORE_IS_A_PLACE', 'STORE')
    # a homonym: most of its documents are about something else (sport, politics, markets) and none of its own is about food
    unrelated = len(keys['UNRELATED'])
    if every and unrelated * 2 >= len(every) and len(keys['CORE']) <= unrelated and not quoted_product:
        return done('EXCLUDE', 'CONTEXT_NOT_FOOD', 'NON_FOOD')
    # no document that can be read says anything about food (a news word, a place, a person in trending news)
    weak_rel = rel is None or rreason in ('LEXICON_FOOD', 'RULE_CLASS_INGREDIENT')
    if weak_rel and len(cue_docs) >= 2 and not food_docs and len(cue_docs) * 2 >= len(every) and not quoted_product:
        return done('EXCLUDE', 'NO_FOOD_CONTEXT', 'NON_FOOD')
    if entity and entity['rep'] != tid:
        rec['canonical_name'] = names.forms.get(entity['rep']) or rec['canonical_name']
        whys = {l['why'] for l in entity['links'] if form in (l['a'], l['b'])} or {l['why'] for l in entity['links']}
        why = next(iter(whys)) if len(whys) == 1 else 'CO_NAMED'
        return done('MERGE', 'SAME_ENTITY:' + why, 'FOOD' if rel else (rtype or 'UNKNOWN'))
    if rel is None:
        got = structural_food(form, quoted_product, rare)
        if got is None:
            return done('UNCERTAIN', 'RULE_UNKNOWN:' + rreason, 'UNKNOWN')
        rtype, (spec, spec_reason) = got[0], ('SPECIFIC', got[1])
        rec['specificity'] = spec
    entity_type = {'DISH': 'FOOD', 'GENERIC_DISH': 'FOOD', 'FOOD_RELATED': 'FOOD'}.get(rtype, rtype)
    rec['interest'] = bool(interest_keys)
    if spec != 'SPECIFIC' and every and len(keys['COMPONENT']) * 2 > len(every):
        return done('GENERIC', 'MOSTLY_PART_OF_LONGER_NAME', entity_type)
    if brand_name and spec != 'SPECIFIC':
        return done('GENERIC', 'BRAND_' + spec_reason, 'BRAND')
    if spec == 'BROAD':
        return done('GENERIC', spec_reason, entity_type)
    if spec == 'SPECIFIC':
        if not own:
            return done('GENERIC', 'NO_OWN_MENTION', entity_type)
        return done('KEEP', spec_reason, 'BRAND' if brand_name else entity_type)
    return done('UNCERTAIN', spec_reason, entity_type)


def list_ok(rec):
    """May the name be on a discovery list: KEEP, or a GENERIC name with interest of its own (request §6)."""
    return bool(rec) and (rec.get('decision') == 'KEEP' or (rec.get('decision') == 'GENERIC' and rec.get('interest')))
