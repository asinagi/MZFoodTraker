"""TREND-UPGRADE-1: is an extracted name a food, and which existing food (if any) is it? Rule scores, not probabilities.

Classes: FOOD, FOOD_PRODUCT, INGREDIENT, BRAND, RESTAURANT, PERSON, GENERAL_KEYWORD, NON_FOOD, UNCERTAIN.
food_confidence is an additive rule score 0-100 with every part listed in `reasons`; it is not calibrated.

Relations to reviewed foods never merge anything: EXISTING (exact name/alias), ALIAS (an approved name abbreviates it,
두쫀쿠 <- 두바이쫀득쿠키, the existing discovery rule), VARIANT (an approved name plus a real qualifier). Related but different
dishes (두바이 초콜릿 vs 두바이 쫀득 쿠키) share no head and stay separate.
"""
import re

from . import food_lexicon as lex
from .discovery import PLACES, abbreviation_of, relation_to_known

JUDGE_VERSION = 'food-judge-v2'   # 2026-12-15: food brands and specific stores are subjects (type = metadata); platforms are not
SCORE_BASIS = '규칙 점수 0–100; 확률 또는 보정된 신뢰도가 아님'
FOOD_CLASSES = ('FOOD', 'FOOD_PRODUCT')
PRODUCT_CUES = ('출시', '신제품', '신상', '한정판', '편의점', '판매', '선보', '내놓', '런칭', '론칭')


def _store_word(flat, head):
    """The shop word a name ends with (떡집, 카페, 본점 ...), or None. A name ending in 빵 or 떡 is a food, not a shop."""
    if flat.endswith(('본점', '지점')):
        return '본점' if flat.endswith('본점') else '지점'
    if head in ('빵', '떡'):
        return None
    words = sorted((w for w in lex.STORE_WORDS if len(w) > 1 and flat.endswith(w)), key=len, reverse=True)
    return words[0] if words else None


def _contains_any(flat, words):
    return any(w and w in flat for w in words)


def judge(term, known=None, rejected=(), lexicon=None):
    """term: {normalized, surface, head, tokens, quoted_docs, docs, clusters, sources, outlets, contexts:{food,trend,product,person},
    brands, promo_docs, parts_only}. Returns {term_class, food_confidence, reasons, relation, generic}."""
    known, lexicon = known or {}, lexicon or {}
    flat = term['normalized']
    head = term.get('head') or lex.dish_head(flat)
    reasons, score = [], 0.0
    ctx = term.get('contexts') or {}

    def out(cls, conf, relation=None, generic=False):
        return {'term_class': cls, 'food_confidence': round(max(0.0, min(100.0, conf)), 1), 'reasons': reasons,
                'relation': relation, 'generic': generic, 'judge_version': JUDGE_VERSION, 'score_basis': SCORE_BASIS}

    if not 2 <= len(flat) <= 24:
        reasons.append('길이 범위 밖')
        return out('NON_FOOD', 0)
    relation = relation_to_known(flat, known) if known else None
    if relation and relation[0] == 'EXISTING':
        reasons.append('승인된 음식 이름·별칭과 정확히 같음')
        return out('FOOD', 95, ('EXISTING', relation[1]))
    if flat in lex.GENERAL_SET:
        reasons.append('일반 유행·유통 키워드(음식명 아님)')
        return out('GENERAL_KEYWORD', 5)
    # trend-v2.2: a distribution platform (convenience store, mart, delivery or shopping app) or a short Latin token is not
    # a food subject; a food brand or a specific food store is one, its class only metadata (never the reason to drop it)
    if flat in lex.PLATFORM_SET or (re.fullmatch(r'[a-z0-9]{1,5}', flat) and not head and flat not in lex.BRAND_SET):
        reasons.append('유통 플랫폼·편의점·마트·배달앱 또는 짧은 영문 토큰(식품 개체 아님)')
        return out('GENERAL_KEYWORD', 5)
    if flat in lex.BRAND_SET:
        reasons.append('식품 브랜드(개체 유형은 메타데이터, 제외 사유 아님)')
        return out('BRAND', 40)
    store = _store_word(flat, head)
    if store:
        stem = flat[:-len(store)]
        if not stem or stem in lex.GENERAL_SET or stem in PLACES or lex.dish_head(stem) or stem in lex.INGREDIENT_SET \
                or (known and relation_to_known(stem, known)):
            reasons.append('장소·일반어·음식명 + 매장 단어(특정 판매점 아님)')
            return out('GENERAL_KEYWORD', 5)
        reasons.append('식품 판매점·음식점 이름(개체 유형은 메타데이터, 제외 사유 아님)')
        return out('RESTAURANT', 40)
    if _contains_any(flat, lex.PERSON_CUES) and not head:
        reasons.append('인물 직책·호칭 포함')
        return out('PERSON', 5)
    if ctx.get('person', 0) and term.get('proper_noun') and not head and not ctx.get('food', 0):
        reasons.append('인물 문맥의 고유명사, 음식 문맥 없음')
        return out('PERSON', 10)
    if _contains_any(flat, lex.NON_FOOD) and not head:
        reasons.append('비식품 상품 단어 포함')
        return out('NON_FOOD', 3)
    if flat in rejected:
        reasons.append('관리자가 이미 거절한 이름(-60)')
        score -= 60

    cls, generic = 'UNCERTAIN', False
    if head:
        weak = head in lex.WEAK_HEADS
        if flat == head:
            cls, generic = 'FOOD', True
            score += 70 if not weak else 40
            reasons.append('일반 음식명 자체(%s)' % head)
        else:
            score += 45 if not weak else 20
            reasons.append('음식 머리말로 끝남(%s%s)' % (head, ', 짧은 머리말' if weak else ''))
            modifier = flat[:-len(head)]
            if modifier in lex.INGREDIENT_SET or any(modifier.startswith(i) or modifier.endswith(i) for i in lex.INGREDIENT_SET if len(i) > 1):
                score += 10
                reasons.append('재료·맛 수식어 + 음식 머리말')
            if modifier in lex.GENERAL_SET or modifier in lex.BRAND_SET:
                score -= 10
                reasons.append('수식어가 일반어·브랜드뿐(-10)')
            cls = 'FOOD'
    elif flat in lex.INGREDIENT_SET:
        cls, score = 'INGREDIENT', score + 60
        reasons.append('재료·맛 이름')
    elif flat in lexicon and lex.LEXICON_CLASS.get(lexicon[flat], ('FOOD', 55, False))[0]:
        cat = lexicon[flat]
        cls, points, generic = lex.LEXICON_CLASS.get(cat, ('FOOD', 55, False))
        score += points
        reasons.append('공공·정리 식품 사전 일치(%s)' % cat)
    else:
        if flat in lexicon:   # BRAND: noted, never a rejection (the LLM decides; request §8)
            reasons.append('공공 사전: 업체·브랜드명(음식 여부는 판정하지 않음)')
        if term.get('quoted_docs', 0):
            score += 15
            reasons.append('따옴표로 강조된 이름')
        if term.get('proper_noun'):
            score += 10
            reasons.append('사전에 없는 고유명사(신조어 가능)')
        abbr = abbreviation_of(flat, known) if known else None
        if abbr:
            score += 25
            reasons.append('승인 음식의 줄임말 관계')

    food_ctx = ctx.get('food', 0)
    if food_ctx:
        bonus = min(20, 7 * food_ctx)
        score += bonus
        reasons.append('같은 제목의 음식·소비 문맥 %d건(+%d)' % (food_ctx, bonus))
    if ctx.get('trend', 0):
        score += 5
        reasons.append('유행 문맥(+5)')
    clusters = term.get('clusters', 0)
    if clusters >= 3:
        score += 10
        reasons.append('서로 다른 문서 %d건(+10)' % clusters)
    elif clusters == 2:
        score += 5
        reasons.append('서로 다른 문서 2건(+5)')
    if len(term.get('sources') or ()) >= 2:
        score += 5
        reasons.append('서로 다른 출처 %d개(+5)' % len(term['sources']))
    if term.get('docs') and term.get('promo_docs', 0) == term.get('docs'):
        score -= 10
        reasons.append('광고성 문서에서만 나옴(-10)')
    if term.get('parts_only'):
        score -= 10
        reasons.append('더 긴 이름의 일부로만 나옴(-10)')
    if ctx.get('person', 0) and not head:
        score -= 15
        reasons.append('인물 문맥(-15)')

    if cls == 'UNCERTAIN' and score >= 55:
        cls = 'FOOD'
    if cls == 'FOOD' and not generic and (ctx.get('product', 0) or term.get('brands')):
        cls = 'FOOD_PRODUCT'
        reasons.append('출시·브랜드 문맥: 제품형 음식')
    rel = None
    if relation and relation[0] == 'VARIANT':
        rel = ('VARIANT', relation[1], relation[2])
        reasons.append('승인 음식 이름 + 수식어(변형 후보)')
    elif relation and relation[0] == 'NOISE':
        reasons.append('승인 음식 이름 + 잡음 접미어')
        return out('GENERAL_KEYWORD', 10, ('NOISE', relation[1]))
    elif known:
        abbr = abbreviation_of(flat, known)
        if abbr:
            rel = ('ALIAS', abbr)
    return out(cls, score, rel, generic)


def evidence_confidence(term):
    """HIGH / MEDIUM / LOW / INSUFFICIENT for a discovery term from how much independent evidence backs it."""
    clusters, sources = term.get('clusters', 0), len(term.get('sources') or ())
    if clusters >= 5 and sources >= 2:
        return 'HIGH'
    if clusters >= 3 and (sources >= 2 or clusters >= 4):
        return 'MEDIUM'
    if clusters >= 2 or sources >= 2:
        return 'LOW'
    return 'INSUFFICIENT'
