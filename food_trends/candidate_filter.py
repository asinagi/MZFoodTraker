"""Post-Kiwi candidate filter (2026-12-07 discovery-engine round, request §5): who may be looked at by the LLM, and in which order.

Two filters over the same rule-judge output, so they can be compared on one input:
  STRICT       the rule before this round: a food-like class, rule food confidence >= llm.min_rule_confidence (30) and
               >= llm.min_clusters (2) independent documents. It dropped real foods whose rule score is low because the
               judge knows no head word for them (피스타치오스프레드 10, 수제두바이 0) or that one document carried.
  HIGH_RECALL  removes only what is clearly not a food name and keeps every ambiguous one: new compounds, spaced names,
               abbreviations and proper nouns go on to the LLM queue (the LLM, not this filter, says what is a food).
               Removed: the rule judge's non-food classes, numbers and dates, headline phrases (3+ words without a food
               word), Latin-only phrases, names that end in or contain news/event/sector words, short common nouns that
               are neither proper nouns, quoted nor rare to Kiwi (a coinage like 요아정 is kept), and a name that only ever appeared inside a longer extracted name
               (the longer one is the candidate).
The public lexicon is an auxiliary keep-signal only: being in it never makes a name a trend and being absent never removes
one (request §8).

Priority (0-100) orders the LLM queue inside the daily budget (trend_settings.llm_queue): the Early Discovery Score,
the rule food confidence, and cues a new food name shows (proper noun, quoted, specific dish word, several sources);
an everyday dish name by itself (케이크) is last. A low priority waits; nothing is dropped for budget.
GENERAL ONLY: the daily trending-search feed covers every topic, so a name seen only there with no food signal of its own
(no dish head word, no food-class rule verdict, no food lexicon entry, no food word beside it) has its priority halved.
Measured on production 2026-12-07 (read-only): without this, 256 of the first 300 queue slots were trending-search names
such as politicians, places and sports teams, ahead of every food-press and Instagram-corroborated name.
"""
import re

from . import food_lexicon as lex
from . import source_policy

FILTER_VERSION = 'candidate-filter-v1'
FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'UNCERTAIN')

# A name ending in one of these is a headline about an event, not a dish (no food head word in the name).
EVENT_ENDINGS = (
    '개통', '매각', '매각설', '감형', '검거', '호소', '위기', '반영', '급등', '급증', '급락', '상승', '하락', '상승폭', '하락폭', '논란', '의혹',
    '발표', '개최', '협약', '체결', '선정', '수상', '출범', '단속', '적발', '판결', '선고', '구속', '기소', '사망', '부상', '사고', '화재', '폭발',
    '파업', '합의', '인수', '합병', '상장', '투자', '계약', '실적', '적자', '흑자', '전망', '결과', '발언', '논의', '회의', '방문', '참석', '취임',
    '사퇴', '결혼', '이혼', '열애', '출산', '컴백', '데뷔', '은퇴', '눈물', '고백', '근황', '폭로', '해명', '사과', '반박', '비하인드', '하이라이트',
    '중계', '일정', '순위', '결승', '우승', '패배', '승리', '경기', '라인업', '개정', '시행', '도입', '확대', '축소', '연장', '중단', '재개', '돌입',
    '위원', '위원회', '위원장', '개발위원', '협회', '조합', '재단', '공단', '공사', '센터', '시설', '사업', '정책', '예산', '세금', '지원금',
)
# A name containing one of these belongs to another domain (politics, finance, sports, entertainment, transport, education ...).
DOMAIN_WORDS = (
    '정부', '국회', '대통령', '장관', '정당', '민주당', '국민의힘', '선거', '검찰', '경찰', '법원', '재판', '주가', '증시', '나스닥', '코스피',
    '코스닥', '환율', '금리', '부동산', '전세', '대출', '반도체', '배터리', '전기차', '축구', '야구', '농구', '배구', '골프', '리그', '월드컵',
    '올림픽', '드라마', '예능', '콘서트', '앨범', '날씨', '태풍', '미세먼지', '지하철', '공항', '항공', '병원', '학교', '대학', '입시', '수능',
    '교육', '채용', '일자리', '연금', '적자', '사업부', '매각', '멤버십', '요금', '통신', '플랫폼', '게임', '주식', '코인', '비트코인',
)
NUMERIC = re.compile(r'\d')
LATIN_ONLY = re.compile(r"^[A-Za-z0-9 .&'’\-:!?]+$")
HANGUL = re.compile(r'[가-힣]')


def _has_food_word(flat_name, head, view):
    lexicon = getattr(view, 'lexicon', None) or {}
    return bool(head) or flat_name in lex.INGREDIENT_SET or flat_name in lexicon


GENERAL_SOURCES = ('google_trends_rss',)   # daily trending searches: every topic (Explore related queries come from food seeds)


def food_signal(info, verdict, view=None):
    """A reason in the name or its context to think it is a food, wherever it was seen."""
    lexicon = getattr(view, 'lexicon', None) or {}
    category = lexicon.get(info['normalized'])
    return bool(info.get('head') or verdict['term_class'] in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')
                or (category and lex.LEXICON_CLASS.get(category, (None,))[0]) or (info.get('contexts') or {}).get('food'))


def general_only(sources):
    return bool(sources) and all(s in GENERAL_SOURCES for s in sources)


def sendable(sources):
    """At least one source whose policy lets something about the name reach the external LLM (never Instagram-only)."""
    return any(source_policy.LLM_TRANSFER.get(s, ('NONE',))[0] != 'NONE' for s in sources or ())


def noise_reason(term, info, verdict, view=None):
    """The reason a name is clearly not a food name, or None when it is (or may be) one."""
    if verdict['term_class'] not in FOODISH:
        return 'RULE_CLASS_' + verdict['term_class']
    surface = (term.get('surface_form') or info.get('surface') or '').strip()
    flat_name = info['normalized']
    head = info.get('head') or lex.dish_head(flat_name)
    food_word = _has_food_word(flat_name, head, view)
    quoted = (info.get('quoted_docs') or 0) > 0
    words = surface.split()
    if NUMERIC.search(flat_name) and not head:
        return 'NUMERIC'
    if LATIN_ONLY.match(surface) and not HANGUL.search(surface):
        if len(words) > 1 or not (info.get('contexts') or {}).get('food'):
            return 'LATIN_ONLY'
    if len(words) >= 3 and not head and not quoted:
        return 'HEADLINE_PHRASE'
    if not food_word:
        if any(flat_name.endswith(w) for w in EVENT_ENDINGS):
            return 'EVENT_WORD'
        if any(w in flat_name for w in DOMAIN_WORDS):
            return 'OTHER_DOMAIN'
        if (len(words) == 1 and len(flat_name) <= 3 and not info.get('proper_noun') and not quoted and not info.get('rare_word')
                and not (info.get('contexts') or {}).get('food')):
            return 'COMMON_NOUN'
    if info.get('parts_only'):
        return 'PART_OF_LONGER_NAME'
    return None


def strict_pass(info, verdict, s):
    """The pre-round rule (kept for comparison and as the fallback when llm_queue.high_recall is off)."""
    return (verdict['term_class'] in FOODISH and verdict['food_confidence'] >= s['llm']['min_rule_confidence']
            and info.get('clusters', 0) >= s['llm']['min_clusters'])


def prefilter(term, info, verdict, view=None, settings=None):
    """{'version', 'high_recall': bool, 'noise': reason|None, 'strict': bool|None, 'sendable': bool, 'food_signal': bool,
    'general_only': bool}."""
    reason = noise_reason(term, info, verdict, view)
    out = {'version': FILTER_VERSION, 'high_recall': reason is None, 'noise': reason, 'sendable': sendable(info.get('sources')),
           'food_signal': food_signal(info, verdict, view), 'general_only': general_only(info.get('sources'))}
    if settings is not None:
        out['strict'] = strict_pass(info, verdict, settings)
    return out


def queue_priority(info, verdict, early, filt):
    """0-100 order of the LLM queue; None when the high-recall filter removed the name."""
    if not filt or not filt.get('high_recall'):
        return None
    p = 0.55 * (early or 0.0) + 0.20 * verdict['food_confidence']
    head = info.get('head')
    if info.get('proper_noun'):
        p += 10
    if info.get('rare_word'):
        p += 6    # a coined word (두쫀쿠, 요아정): how new food names usually look
    if (info.get('quoted_docs') or 0) > 0:
        p += 8
    if head and info['normalized'] != head:
        p += 6
    if len(info.get('sources') or ()) >= 2:
        p += 6
    if (info.get('contexts') or {}).get('trend'):
        p += 5
    if verdict.get('generic'):
        p -= 30   # an everyday dish name by itself is common, not new (request §8)
    if (info.get('promo_docs') or 0) and info.get('promo_docs') == info.get('docs'):
        p -= 20
    if filt.get('general_only') and not filt.get('food_signal'):
        p *= 0.5   # waits behind every name with food evidence; never dropped
    return round(max(0.0, min(100.0, p)), 1)
