"""simple-v1 (2026-12-08 simplification round): two questions instead of a stack of scores and gates.

  1. Is the name about food?   Food Relevance: a yes / no / unknown gate with the entity type as metadata. Dishes, compound
                               names, everyday dishes (김밥, 라면), food products, food brands and food stores count; what is
                               clearly not food is out (people, places and events, news and commerce words, distribution
                               channels such as convenience stores and delivery apps). Relevance never raises a score: a sure
                               food is not a more trending food.
  2. Is interest in it growing now?
       Popularity   independent non-promotional mentions of the last 7 days (document clusters, posts, trending entries),
                    on a log scale: 100 * ln(1+n) / ln(1+popularity_reference_docs).
       Momentum     the last window against the one before, 24 h / 72 h / 7 d (momentum-v1's window rule: a source counts only
                    when both of its windows were read without a gap; an unread window is unknown, never zero; fewer than
                    momentum.min_events mentions in the pair is unknown; a source not read for longer than its gap is not
                    observing now). Headline 72 h, else 7 d, else 24 h.
       Score        simple_weights.popularity * Popularity + simple_weights.momentum * Momentum, only when both exist.

Tiers of a food-related name (request §5, three separate questions):
  OBSERVE        worth watching: relevant and >= observe_min_docs independent mentions in 30 days. Automatic, no LLM, no
                 admin, no external request; the worker re-scores it every cycle.
  RANK           worth showing: OBSERVE, >= rank_min_docs mentions in 7 days and momentum > rank_min_momentum (50: rising;
                 0: any known momentum). The public candidate list (new_candidates) is this tier by score.
  LOW_FREQUENCY  relevant but nothing in the last 7 days: kept, not ranked (DORMANT after dormant_days, the existing rule).
  track_recommended  RANK for >= auto_approval_gates.min_provisional_hours with >= rank_entry.min_sources sources: a hint only.
                 Tracking that spends a collection budget (Instagram hashtags, search batches) stays an admin decision.
  Also: EXCLUDED (not food), UNKNOWN (the rule cannot tell: the internal path or an admin decides), SEEN (one mention),
  APPROVED (an approved food or the rule's abbreviation of one: it is in the food lists).

Two paths (request §6):
  public    rule judgement and admin decisions only (food_judge, candidate_filter, the public lexicon, override_json); no
            LLM output is read. The public lists use this tier.
  internal  the same, but the LLM's entity type stands in for the rule where it judged the name (NVIDIA trial terms:
            evaluation and Shadow only; admin pages, never the public lists while llm_output_public is false).

What the production replay of 2026-12-08 changed (reports/trend-upgrade/SIMPLE_ALGORITHM.md; post hoc, stated as such):
  - The pre-registered relevance (any rule BRAND, any food word beside the name, any rule food class) put mostly non-food
    names on the list (food precision of the top 30: 0.10): the rule judge's BRAND class also holds every short Latin token,
    food words beside a name come with the all-topic trending feed, and words ending in a dish syllable (도전, 출전) get a
    low-confidence food class. strict_relevance keeps only the name's own evidence: a food class at the rule's own bar
    (watchlist.min_food_confidence) or a food entry of the public lexicon, a listed food brand, a food store; an ingredient
    word only the all-topic feed carries (a homonym) and the lexicon's business-name entries are unknown, not food.
  - The pre-registered momentum floor (> 50, rising only) is kept: without it the list grew from 21 to 86 names at the last
    replay point, but neither top 30 held a labelled trend (all past their peak by then) and over the replay it found 3
    of them against 2 -- no clear gain. simple.rank_min_momentum = 0 ranks every name with a known momentum instead.
"""
import math
from datetime import date, datetime, timedelta

from . import discovery
from . import food_lexicon as lex
from .trend_scoring import growth_value, kst_day, momentum_events, tanh_score, window_change
from .trend_settings import DEFAULTS as SETTINGS

VERSION = 'simple-v1'
# Members of food_lexicon.BRANDS that sell or deliver everything (retail, delivery apps, department stores, a railway):
# a channel, not a food brand. Food makers, cafe, bakery and restaurant chains stay food brands.
CHANNELS = {lex._flat(x) for x in (
    'cu', 'gs25', '세븐일레븐', '이마트24', '이마트', '홈플러스', '롯데마트', '코스트코', '쿠팡', '마켓컬리', '컬리', '신세계', '현대백화점', '갤러리아',
    '다이소', '올리브영', '배민', '배달의민족', '요기요', '쿠팡이츠', 'gs', 'bgf', '코레일', '미니스톱')}
FOOD_STORE_WORDS = ('카페', '식당', '레스토랑', '베이커리', '빵집', '떡집')   # a RESTAURANT-class name that is a food store, not a place
# A name that is exactly a country or a large foreign city is a place, not a food (2026-12-10: a country name reached the
# public candidate list through the public lexicon's ingredient-of-origin entries). Exact names only: 베트남쌀국수,
# 뉴욕치즈케이크 and 부산어묵 are compounds and untouched. Names that are also a food or a food brand (가나, 조지아,
# 두바이) are left out on purpose. Korean regions come from discovery.PLACES.
FOREIGN_PLACES = {
    '한국', '대한민국', '코리아', '중국', '일본', '미국', '베트남', '태국', '영국', '프랑스', '이탈리아', '스페인', '독일', '인도', '멕시코',
    '터키', '튀르키예', '대만', '홍콩', '싱가포르', '말레이시아', '인도네시아', '필리핀', '호주', '캐나다', '러시아', '브라질', '그리스', '스위스',
    '네덜란드', '벨기에', '오스트리아', '몽골', '우즈베키스탄', '카자흐스탄', '아르헨티나', '칠레', '페루', '뉴질랜드', '노르웨이', '스웨덴',
    '핀란드', '덴마크', '포르투갈', '폴란드', '체코', '헝가리', '이집트', '모로코', '이란', '이스라엘', '캄보디아', '라오스', '미얀마', '네팔',
    '도쿄', '오사카', '교토', '후쿠오카', '삿포로', '오키나와', '방콕', '다낭', '하노이', '호치민', '나트랑', '푸꾸옥', '세부', '발리', '괌',
    '사이판', '하와이', '파리', '런던', '뉴욕', '로마', '베이징', '상하이', '타이베이', '마카오'}
PLACE_NAMES = {lex._flat(x) for x in FOREIGN_PLACES | discovery.PLACES}
NOT_FOOD_CLASSES = ('PERSON', 'GENERAL_KEYWORD', 'NON_FOOD')
RULE_TYPES = {'FOOD': 'DISH', 'FOOD_PRODUCT': 'FOOD_PRODUCT', 'INGREDIENT': 'INGREDIENT'}
LLM_FOOD_TYPES = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')
WINDOWS = (('24h', 24), ('72h', 72), ('7d', 168))
HEADLINE = ('72h', '7d', '24h')
TIERS = ('APPROVED', 'EXCLUDED', 'UNKNOWN', 'SEEN', 'LOW_FREQUENCY', 'OBSERVE', 'RANK')


def settings_of(s):
    """trend_settings 'simple' and 'simple_weights' (defaults there)."""
    out = dict(SETTINGS['simple'], **(s.get('simple') or {}))
    out['weights'] = dict(SETTINGS['simple_weights'], **(s.get('simple_weights') or {}))
    return out


# ---------------------------------------------------------------- 1. food relevance

FOOD_BRANDS = {b for b in lex.BRAND_SET if b not in CHANNELS}


def rule_relevance(norm, verdict, filt, lexicon_category=None, override=None, strict=False, min_confidence=60):
    """{'relevant': True | False | None, 'type', 'reason'} from the rule side and admin decisions only (no LLM output).
    An admin's entity type or rejection is a human decision and wins over the rule.

    strict (the public path since the replay of 2026-12-08, see the module notes): only the name's own evidence says
    "food" -- a food class at the rule's own food bar (watchlist.min_food_confidence) or a food entry of the public lexicon
    (an everyday dish and a lexicon name count: request §2), a listed food brand, a food store. A low-confidence rule class,
    a short Latin token the judge calls BRAND and food words merely beside the name are UNKNOWN: the internal path (LLM) or
    an admin decides those."""
    cls = verdict['term_class']
    rel = verdict.get('relation')
    if rel and rel[0] in ('EXISTING', 'ALIAS'):   # an approved food or the rule's abbreviation of one: not a new name
        return {'relevant': True, 'type': 'APPROVED_FOOD', 'reason': 'APPROVED_NAME' if rel[0] == 'EXISTING' else 'ALIAS_OF_APPROVED'}
    override = override or {}
    if override.get('manual') == 'REJECT':
        return {'relevant': False, 'type': 'ADMIN_REJECTED', 'reason': 'ADMIN_REJECT'}
    if override.get('entity_type'):
        kind = override['entity_type']
        food = kind in LLM_FOOD_TYPES or (kind in ('BRAND', 'RESTAURANT') and norm not in CHANNELS)
        return {'relevant': food, 'type': RULE_TYPES.get(kind, kind), 'reason': 'ADMIN_' + kind}
    if norm in PLACE_NAMES:
        return {'relevant': False, 'type': 'PLACE', 'reason': 'PLACE_NAME'}
    if norm in CHANNELS:
        return {'relevant': False, 'type': 'CHANNEL', 'reason': 'DISTRIBUTION_CHANNEL'}
    if cls in NOT_FOOD_CLASSES:
        return {'relevant': False, 'type': cls, 'reason': 'RULE_CLASS_' + cls}
    lex_food = bool(lexicon_category) and bool(lex.LEXICON_CLASS.get(lexicon_category, (None,))[0])
    if cls == 'BRAND':
        if strict and norm not in FOOD_BRANDS:
            return {'relevant': None, 'type': 'UNKNOWN', 'reason': 'BRAND_CLASS_NOT_A_KNOWN_FOOD_BRAND'}
        return {'relevant': True, 'type': 'BRAND', 'reason': 'FOOD_BRAND'}
    if cls == 'RESTAURANT':
        if any(norm.endswith(w) for w in FOOD_STORE_WORDS):
            return {'relevant': True, 'type': 'STORE', 'reason': 'FOOD_STORE'}
        return {'relevant': False, 'type': 'PLACE', 'reason': 'PLACE_OR_NON_FOOD_STORE'}
    noise = (filt or {}).get('noise')
    if noise:
        return {'relevant': False, 'type': 'NOISE', 'reason': noise}
    if strict and cls == 'INGREDIENT' and (filt or {}).get('general_only'):
        # one ingredient word seen only in the all-topic trending feed is usually a homonym (은행 bank, 사과 apology)
        return {'relevant': None, 'type': 'UNKNOWN', 'reason': 'INGREDIENT_WORD_FROM_GENERAL_FEED_ONLY'}
    if cls in RULE_TYPES and (not strict or verdict['food_confidence'] >= min_confidence or lex_food):
        return {'relevant': True, 'type': 'GENERIC_DISH' if verdict.get('generic') else RULE_TYPES[cls], 'reason': 'RULE_CLASS_' + cls}
    if strict and lex_food:
        return {'relevant': True, 'type': 'FOOD_RELATED', 'reason': 'LEXICON_FOOD'}
    if not strict and lexicon_category == 'BRAND':
        # strict: the public lexicon's BRAND entries are business names, many of them everyday words (no food signal)
        return {'relevant': True, 'type': 'BRAND', 'reason': 'LEXICON_BUSINESS'}
    if cls in RULE_TYPES:
        return {'relevant': None, 'type': 'UNKNOWN', 'reason': 'RULE_CONFIDENCE_BELOW_%d' % min_confidence}
    if not strict and (filt or {}).get('food_signal'):
        return {'relevant': True, 'type': 'FOOD_RELATED', 'reason': 'FOOD_SIGNAL'}
    return {'relevant': None, 'type': 'UNKNOWN', 'reason': 'NO_FOOD_SIGNAL'}


def llm_relevance(rule, entity_type, food_confidence, min_confidence=80):
    """Internal path: the LLM's entity type where it judged the name, the rule elsewhere. A food type needs the existing
    entry confidence (auto_approval_gates.min_llm_food_confidence); a BRAND or RESTAURANT answer keeps the rule's view of
    whether it is a food business; an unsure answer falls back to the rule. An admin decision is never replaced."""
    if not entity_type or rule.get('type') == 'APPROVED_FOOD' or str(rule.get('reason', '')).startswith('ADMIN_'):
        return dict(rule, by='rule')
    if entity_type in LLM_FOOD_TYPES and (food_confidence or 0) >= min_confidence:
        return {'relevant': True, 'type': entity_type, 'reason': 'LLM_FOOD', 'by': 'llm'}
    if entity_type in ('GENERAL_KEYWORD', 'PERSON', 'NON_FOOD'):
        return {'relevant': False, 'type': entity_type, 'reason': 'LLM_' + entity_type, 'by': 'llm'}
    if entity_type in ('BRAND', 'RESTAURANT'):
        return {'relevant': rule.get('relevant') is True, 'type': entity_type, 'reason': 'LLM_%s_RULE_%s' % (entity_type, rule.get('reason')),
                'by': 'llm+rule'}
    return dict(rule, by='rule')


# ---------------------------------------------------------------- 2. popularity and momentum

def mention_keys(events, now, hours):
    """Independent non-promotional mention keys of the last `hours` (product reports are a supply signal, not a mention)."""
    return {key for src, at, key in events if 0 <= (now - at).total_seconds() < hours * 3600}


def popularity(events, now, ss):
    n7 = len(mention_keys(events, now, 24 * 7))
    ref = max(1.0, float(ss['popularity_reference_docs']))
    return round(min(100.0, 100.0 * math.log1p(n7) / math.log1p(ref)), 1), n7


def fresh_coverage(coverage, now, s):
    """The reads of the sources that are being read now: a source (an Instagram food) whose latest successful read is older
    than its momentum gap (momentum.max_gap_hours, instagram_max_gap_hours) is not observing the present, so its windows
    are unknown rather than windows that ended days ago."""
    m = s['momentum']
    out = {}
    for src, runs in coverage.items():
        if src == 'instagram_by_food':
            gap = timedelta(hours=m['instagram_max_gap_hours'])
            out[src] = {f: r for f, r in (runs or {}).items() if r and now - r[-1][0] <= gap}
        elif runs and now - runs[-1][0] <= timedelta(hours=m['max_gap_hours']):
            out[src] = runs
    return out


def momentum(events, coverage, found_by, s, memo=None):
    windows = {label: window_change(events, coverage, found_by, hours, s, memo) for label, hours in WINDOWS}
    for label in HEADLINE:
        if windows[label]['value'] is not None:
            return windows[label]['value'], label, windows
    return None, None, windows


# ---------------------------------------------------------------- 3. tiers

def tier_of(rel, n30, n7, mom, ss):
    if rel.get('type') == 'APPROVED_FOOD':
        return 'APPROVED'
    if rel.get('relevant') is False:
        return 'EXCLUDED'
    if rel.get('relevant') is None:
        return 'UNKNOWN'
    if n30 < ss['observe_min_docs']:
        return 'SEEN'
    if n7 == 0:
        return 'LOW_FREQUENCY'
    if n7 >= ss['rank_min_docs'] and mom is not None and mom > ss['rank_min_momentum']:
        return 'RANK'
    return 'OBSERVE'


def momentum_settings(s, ss=None):
    """The settings the momentum windows read, with simple.momentum_alpha / momentum_min_events in place of the shared
    alpha.documents / momentum.min_events when set (small-sample correction, 2026-12-09; None = the shared values)."""
    ss = ss or settings_of(s)
    if ss.get('momentum_alpha') is None and ss.get('momentum_min_events') is None:
        return s
    out = dict(s)
    if ss.get('momentum_alpha') is not None:
        out['alpha'] = dict(s.get('alpha') or {}, documents=float(ss['momentum_alpha']))
    if ss.get('momentum_min_events') is not None:
        out['momentum'] = dict(s.get('momentum') or {}, min_events=int(ss['momentum_min_events']))
    return out


def evaluate(norm, verdict, filt, agg, coverage, now, s, lexicon_category=None, previous=None, llm=None, override=None, memo=None,
             exclude=None, only=None, relevance=None):
    """parts['simple'] of one term: relevance (public = rule and admin only; internal = the LLM where it judged), popularity,
    momentum with every window, the score and the tier of each path. coverage: fresh_coverage() of DiscoveryEngine._coverage
    over >= 15 days (7 d vs 7 d), made once per run; memo: a dict kept for that run; `previous` is the term's simple parts of
    the last cycle (tier history); `llm` = {'entity_type', 'food_confidence'} for the internal path, or None; `override` =
    the admin's override_json. `exclude`: mention keys that are no evidence of this name (documents about another domain,
    simple.context_filter); `only`: count only these mention keys (the semantic record's own documents); `relevance`: a
    rule_relevance() to use instead of the name's own (an entity's representative: its strongest member's)."""
    ss = settings_of(s)
    events = momentum_events(agg) if agg else []
    if only is not None:
        events = [e for e in events if e[2] in only]
    unfiltered = events
    if exclude:
        events = [e for e in events if e[2] not in exclude]
    s = momentum_settings(s, ss)
    found_by = sorted((agg or {}).get('found_by') or ())
    n30 = len({key for _, _, key in events})
    pop, n7 = popularity(events, now, ss)
    mom, basis, windows = momentum(events, coverage, found_by, s, memo) if events else (None, None, {})
    score = None
    if mom is not None:
        w = ss['weights']
        score = round(w['popularity'] * pop + w['momentum'] * mom, 1)
    sources_7d = sorted({src for src, at, key in events if 0 <= (now - at).total_seconds() < 7 * 86400})
    # KST days with a mention in each momentum window (rise_view: a rise spread over days, not one day's burst)
    active_days = {label: len({kst_day(at) for src, at, key in events if 0 <= (now - at).total_seconds() < hours * 3600})
                   for label, hours in WINDOWS}
    rel = relevance or rule_relevance(norm, verdict, filt, lexicon_category, override, strict=ss['strict_relevance'],
                                      min_confidence=(s.get('watchlist') or {}).get('min_food_confidence', 60))
    tier = tier_of(rel, n30, n7, mom, ss)
    held = False
    if tier == 'RANK' and len(unfiltered) != len(events):
        # a document left out never lifts a name onto the list (the filter only takes evidence away): leaving out the
        # older off-topic documents raises the momentum of what remains, which is no new interest in the name
        u_pop, u_n7 = popularity(unfiltered, now, ss)
        u_mom = momentum(unfiltered, coverage, found_by, s, memo)[0]
        if tier_of(rel, len({k for _, _, k in unfiltered}), u_n7, u_mom, ss) != 'RANK':
            tier, held = 'OBSERVE', True
    previous = previous or {}
    probes = sum(1 for f in found_by if str(f).startswith('probe:'))
    out = {'version': VERSION, 'relevant': rel['relevant'], 'type': rel['type'], 'reason': rel['reason'], 'mentions_30d': n30,
           # who found its Instagram co-tag evidence (round 4): the approved foods' searches, candidate probes', or both
           'ig_found_by': None if not found_by else 'PROBES' if probes == len(found_by) else 'FOODS' if not probes else 'BOTH',
           'excluded_mentions': len(unfiltered) - len(events), 'held_by_filter': held,
           'mentions_7d': n7, 'sources_7d': sources_7d, 'popularity': pop, 'momentum': mom, 'momentum_basis': basis,
           'windows': {k: {x: v.get(x) for x in ('value', 'reason', 'recent', 'previous', 'sources')} for k, v in windows.items()},
           'active_days': active_days, 'score': score, 'rising': mom is not None and mom > 50, 'tier': tier,
           'tier_since': previous.get('tier_since') if previous.get('tier') == tier and previous.get('tier_since') else now.isoformat()}
    out['rank_since'] = (previous.get('rank_since') or now.isoformat()) if tier == 'RANK' else None
    gates = s.get('auto_approval_gates') or {}
    out['track_recommended'] = bool(tier == 'RANK' and len(sources_7d) >= (s.get('rank_entry') or {}).get('min_sources', 2)
                                    and _hours_since(out['rank_since'], now) >= gates.get('min_provisional_hours', 24))
    if llm is not None:
        irel = llm_relevance(rel, llm.get('entity_type'), llm.get('food_confidence'), gates.get('min_llm_food_confidence', 80))
        out['internal'] = {'relevant': irel['relevant'], 'type': irel['type'], 'reason': irel['reason'], 'by': irel['by'],
                           'tier': tier_of(irel, n30, n7, mom, ss)}
    return out


def _hours_since(iso, now):
    if not iso:
        return 0.0
    at = datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
    return (now - at).total_seconds() / 3600


def _semantic_on(parts, s):
    sem = (parts or {}).get('semantic')
    ss = settings_of(s or {})
    if not sem or sem.get('error') or not (ss['semantic'] and ss['semantic_public']):
        return None, ss
    return sem, ss


def semantic_entry(parts, s=None):
    """New discovery (semantic refinement, request §7; v2 2026-12-09): the name is a specific entity of its own (decision
    KEEP; for an entity with several names, its representative) with >= simple.rank_min_docs of its OWN independent mentions
    in 7 days (documents where it is the subject or, for a specific name, part of a longer variant of it, over all names of
    the entity) and an own score, or its own popularity while no momentum is known (2026-12-10). Neither long-term growth nor a momentum floor is required: a specific new name is a
    discovery while it is mentioned, and its own score orders the list. True / False, or None when the term has no semantic
    record or simple.semantic_public is off (the RANK rule applies)."""
    sem, ss = _semantic_on(parts, s)
    if sem is None:
        return None
    own = sem.get('own') or {}
    if 'own' not in sem:   # a v1 record: its own count, the name's score
        own = {'mentions_7d': (sem.get('context_relevance') or {}).get('own_7d') or 0, 'score': ((parts or {}).get('simple') or {}).get('score')}
    # 2026-12-10 (final service spec, F04): a brand-new name has no momentum yet (its earlier window was never read), so it
    # has no own score; its own popularity (current interest) places it until a momentum exists -- missing history marks a
    # name as early, it never hides it. entry_value() is the number it is ranked by.
    return bool(sem.get('decision') == 'KEEP' and (own.get('mentions_7d') or 0) >= ss['rank_min_docs'] and entry_value(own) is not None)


def entry_value(own):
    """new_candidates rank value of a semantic entry: the own score (popularity and momentum), else the own popularity while
    the momentum is unknown."""
    own = own or {}
    return own.get('score') if own.get('score') is not None else own.get('popularity')


RISE_STATES = ('RISING', 'EARLY_SIGNAL', 'STEADY', 'FALLING', 'UNKNOWN')


RISE_SCOPES = ('OWN_MENTIONS', 'TRACKING')
TRACKING_DAYS = 3   # one period of a tracked name's own search: 3 complete KST days (the 72 h window in whole days)


def tracking_window(stats, now, s):
    """The tracked name's change read from its own Instagram search (candidate_probe; stats_json of its ACTIVE probe), in one
    collection scope: the last TRACKING_DAYS complete KST days against the TRACKING_DAYS complete days right before them,
    six consecutive days the same hashtag search read in full (discovery_engine.probe_stats). 2026-12-11, scope check after
    the final spec: what a search adds when it starts is never compared (its first day is read only in part, so it is no
    complete day), and every day it reads in full after that is -- the search's own observations are not left out for
    good. None while the search has fewer such days, when they do not end yesterday or the day before (a search that
    stopped reading is not the present) or hold fewer than momentum.min_events posts; the caller then reads the name's own
    mentions. Returns an evaluate()-shaped dict for rise_view (window '72h', scope TRACKING, the two periods' dates)."""
    stats = stats or {}
    days = stats.get('posts_by_day') or {}
    complete = sorted(str(d) for d in stats.get('complete_days') or [])[-2 * TRACKING_DAYS:]
    if len(complete) < 2 * TRACKING_DAYS:
        return None
    try:
        dates = [date.fromisoformat(d) for d in complete]
    except ValueError:
        return None
    if any((b - a).days != 1 for a, b in zip(dates, dates[1:])) or (kst_day(now) - dates[-1]).days > 2:
        return None
    count = lambda ds: sum(int(days.get(d) or 0) for d in ds)  # noqa: E731
    before, recent = count(complete[:TRACKING_DAYS]), count(complete[TRACKING_DAYS:])
    s = momentum_settings(s)
    if before + recent < int(s['momentum'].get('min_events', 3)):
        return None
    m = tanh_score(growth_value(recent, before, s['alpha']['documents']), s['momentum']['scale'])
    return {'momentum': m, 'momentum_basis': '72h', 'windows': {'72h': {'value': m, 'recent': recent, 'previous': before}},
            'active_days': {'72h': sum(1 for d in complete[TRACKING_DAYS:] if days.get(d))}, 'scope': 'TRACKING',
            'periods': {'previous': [complete[0], complete[TRACKING_DAYS - 1]], 'recent': [complete[TRACKING_DAYS], complete[-1]]}}


def rise_view(o, previous, now, s):
    """Is interest in the name rising, read from one constant-scope evaluation `o` (evaluate() over the name's own mentions
    that every window pair observed alike: the candidate probes' own searches left out, since a search that starts or stops
    changes how much is seen, not how much is posted), or, for a name under active tracking whose own search has read two
    whole periods, from that search (tracking_window, scope TRACKING). 2026-12-11, final spec F04 re-check: a high momentum
    on a handful of mentions is no rise. One status, its reason and the numbers it was read from:
      RISING        momentum >= lifecycle.rising_growth (65: about +25 % in the window against the one before), with
                    >= rise_min_previous mentions in the earlier window (a baseline exists), >= rise_min_recent in the later
                    one and mentions on >= rise_min_days KST days of it
      EARLY_SIGNAL  the same increase without that evidence: NO_BASELINE (a first appearance: no rate to compute),
                    FEW_MENTIONS, ONE_DAY (a single day's burst)
      FALLING       momentum <= 100 - rising_growth with >= rise_min_recent mentions in the earlier window
      STEADY        a known momentum in between (SMALL_CHANGE when above 50)
      UNKNOWN       no momentum: the windows were not both observed or held too few mentions (the window's reason)
    `previous`: the name's rise of the last cycle; `since` is when the current status began (carried while it holds)."""
    ss = settings_of(s)
    level = float((s.get('lifecycle') or SETTINGS['lifecycle'])['rising_growth'])
    m, label = o.get('momentum'), o.get('momentum_basis')
    windows = o.get('windows') or {}
    w = windows.get(label or '') or {}
    recent, before = w.get('recent'), w.get('previous')
    days = (o.get('active_days') or {}).get(label) if label else None
    out = {'status': 'UNKNOWN', 'reason': None, 'window': label, 'recent': recent, 'previous': before, 'active_days': days,
           'momentum': m, 'change_pct': None, 'mentions_7d': o.get('mentions_7d'), 'since': None,
           'scope': o.get('scope') if o.get('scope') in RISE_SCOPES else 'OWN_MENTIONS', 'periods': o.get('periods')}
    if m is None:
        why = sorted({v.get('reason') for v in windows.values() if v.get('reason')})
        out['reason'] = 'TOO_FEW_EVENTS' if 'TOO_FEW_EVENTS' in why else 'WINDOW_NOT_OBSERVED' if why else 'NO_RECENT_EVIDENCE'
    elif m >= level:
        if (before or 0) < ss['rise_min_previous']:
            out.update(status='EARLY_SIGNAL', reason='NO_BASELINE')
        elif (recent or 0) < ss['rise_min_recent']:
            out.update(status='EARLY_SIGNAL', reason='FEW_MENTIONS')
        elif (days or 0) < ss['rise_min_days']:
            out.update(status='EARLY_SIGNAL', reason='ONE_DAY')
        else:
            out.update(status='RISING', reason='INCREASE_WITH_EVIDENCE')
    elif m <= 100 - level and (before or 0) >= ss['rise_min_recent']:
        out.update(status='FALLING', reason='DECREASE_WITH_EVIDENCE')
    else:
        out.update(status='STEADY', reason='SMALL_CHANGE' if m > 50 else 'NO_INCREASE')
    if recent is not None and before and before >= ss['rise_min_previous']:
        out['change_pct'] = round(100.0 * (recent - before) / before, 1)
    previous = previous or {}
    out['since'] = previous.get('since') if previous.get('status') == out['status'] and previous.get('since') else now.isoformat()
    return out


def _view(own):
    """The values a candidate list reads: the constant-scope ones ('base', since 2026-12-11) where the record has them."""
    own = own or {}
    base = own.get('base')
    return base if isinstance(base, dict) else own


def candidate_value(parts, kind, s=None):
    """Candidate lists of names that are not approved foods (v2, 2026-12-09; public only with simple.semantic_public).
    Read from the name's OWN evidence (semantic record 'own': documents where it is the subject), never from documents
    where it is a component, a brand beside a product or a homonym; for an everyday name (GENERIC) only its mentions that
    do not come through the approved foods' own Instagram searches (a co-tag there is background, not interest in it).
    Since 2026-12-11 (final spec F04 re-check) both lists read the constant-scope view of those mentions (own 'base': the
    candidate probes' own searches left out, so a name is not lifted by being searched) and its rise (own 'rise'):
      rising   KEEP or GENERIC (an everyday dish, an ingredient or a brand may trend again: being common never excludes a
               name, request §2 of the defect round) whose rise is RISING (an increase seen with enough mentions on both
               sides, simple_trend.rise_view); ranked by its momentum. An increase on a handful of mentions is an early
               signal (rise EARLY_SIGNAL), shown with the name on the other lists, never ranked here
      popular  KEEP, or GENERIC with interest of its own (a rise, a trending query with food news, a quoted trend
               article), with >= rank_min_docs own mentions in 7 days; ranked by own popularity
    Returns the value to rank by, or None."""
    sem, ss = _semantic_on(parts, s)
    if sem is None or sem.get('decision') not in ('KEEP', 'GENERIC'):
        return None
    if sem['decision'] == 'GENERIC' and not sem.get('interest'):   # an everyday name needs interest of its own
        return None
    own = sem.get('own') or {}
    view = _view(own)
    if (view.get('mentions_7d') or 0) < ss['rank_min_docs']:
        return None
    if kind == 'rising':
        rise = own.get('rise') or {}
        return rise.get('momentum') if rise.get('status') == 'RISING' else None
    if kind == 'popular':
        return view.get('popularity')
    raise ValueError(kind)


def public_entry(parts, use_llm=False, s=None):
    """The simple parts when the term belongs on the public candidate list, else None. The rule path's tier RANK with a
    score, or semantic_entry when simple.semantic_public is on (2026-12-09; on by default since 2026-12-10); the internal (LLM) tier only
    where the provider's terms allow public use (llm_output_public).

    A food store (type STORE: a restaurant-class name with a store word, mostly place + 카페 / 떡집 hashtags) is a place, not
    a food name (request §2 lists dishes, products, brands, menus and recipes): it stays OBSERVE / RANK for the admin and
    is on the public list only with simple.public_stores (post-deploy review 2026-12-08)."""
    simple = (parts or {}).get('simple') or {}
    if simple.get('merged_into'):   # another name of the same entity carries it (semantic-rules-v2, simple.entity_merge)
        return None
    if use_llm and (simple.get('internal') or {}).get('tier'):
        tier, kind = simple['internal']['tier'], simple['internal'].get('type')
    elif semantic_entry(parts, s) is not None:
        return simple if semantic_entry(parts, s) else None
    else:
        tier, kind = simple.get('tier'), simple.get('type')
    if kind == 'STORE' and not settings_of(s or {})['public_stores']:
        return None
    return simple if tier == 'RANK' and simple.get('score') is not None else None
