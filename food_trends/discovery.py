"""New-food discovery from Instagram co-hashtags that are already collected (no external request).

Posts found by an approved food's hashtag search carry other hashtags (caption_tags, kept only while the 30-day caption
window is open). Tags that keep appearing next to tracked foods, look like food names, and are not yet a food, alias or
candidate are proposed for human review with their evidence. Nothing is approved automatically: an admin approves a
candidate in the admin screen, and only then is a FOOD_ID and tracking created.

Three kinds of proposal are kept apart:
- NEW_FOOD: a tag that matches no approved food or alias.
- ALIAS: probably another name of an approved food: the food's name is an abbreviation of it (두쫀쿠 <- 두바이쫀득쿠키).
  (Sharing posts with one food is NOT used: when one food dominates the searches every co-tag would look like its alias.)
- VARIANT: a tag that contains an approved alias plus a real qualifier (e.g. 흑임자두쫀쿠), proposed with VARIANT_OF.
Tags that are an alias plus a noise suffix (두쫀쿠맛집, 두쫀쿠만들기) are dropped.

Every threshold is a DiscoverySettings field (environment: DISCOVERY_*).
"""
import json
import os
import re
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta, timezone

VERSION = 'instagram-cotag-discovery-v2'

# Promotion, community, generic and mood tags: never a food name.
GENERIC = {
    '맛스타그램', '먹스타그램', '먹방', '맛집', '맛집추천', '맛집탐방', '디저트', '디저트맛집', '디저트카페', '카페', '카페투어', '카페추천',
    '카페스타그램', '일상', '데일리', '소통', '선팔', '맞팔', '팔로우', '팔로잉', '좋아요', '좋반', '인스타', '인스타그램', '인스타푸드',
    '음식', '음식스타그램', '요리', '요리스타그램', '홈카페', '홈베이킹', '베이킹', '베이킹스타그램', '빵스타그램', '빵지순례', '간식',
    '간식스타그램', '먹부림', '먹킷리스트', '오늘뭐먹지', '저녁', '점심', '아침', '야식', '브런치', '신상', '신메뉴', '신제품', '추천',
    '선물', '답례품', '주문제작', '택배', '배송', '판매', '공구', '공동구매', '이벤트', '협찬', '광고', '체험단', '리뷰', '후기', '내돈내산',
    '존맛', '존맛탱', '꿀맛', '맛있다', '맛있어요', '맛있는', '행복', '최고', '감성', '감성카페', '분위기', '예쁜카페', '데이트', '데이트코스',
    'food', 'foodie', 'foodstagram', 'instafood', 'yummy', 'delicious', 'dessert', 'cafe', 'coffee', 'daily', 'follow', 'like', 'love',
    'korea', 'korean', 'koreanfood', 'seoul', 'reels', 'reel', 'instagood', 'mukbang', 'asmr', 'fyp', 'foryou', 'explore', 'viral',
    '릴스', '숏츠', '쇼츠', '먹방asmr', '꿀템', '쿠팡', '쿠팡추천', '편스토랑', '홈파티', '생일', '생일케이크', '기념일',
    'shorts', 'short', 'youtubeshorts', 'tiktok', '인스타툰', '웹툰', '만화', '그림', '일러스트', 'vlog', '브이로그',
}
# Substrings of shop, promotion or occasion tags (울산답례떡, 쿠팡꿀템, 홀케이크예약).
NOISE_SUBSTR = ('답례', '꿀템', '협찬', '광고', '공구', '이벤트', '예약', '택배', '맛집', '떡집', '빵집', '돌상', '백일', '상차림', '주문',
                '편의점', '신상', '툰', '추천템', '언박싱')  # channels and categories (편의점디저트, 편의점신상, 인스타툰), not dishes
# Suffixes that make a tag about places, shops or the act of eating rather than a dish.
NOISE_SUFFIX = ('맛집', '카페', '스타그램', '그램', '투어', '추천', '일상', '데일리', '맛스타', '먹스타', '빵집', '베이커리', '디저트맛집',
                '만들기', '레시피', '먹방', '챌린지', '택배', '주문', '판매', '공구', '세트', '선물', '후기', '리뷰', '이벤트', '맞팔', '선팔')
# Korean place names and place-word endings.
PLACES = {'서울', '부산', '대구', '인천', '광주', '대전', '울산', '세종', '제주', '경기', '강원', '충북', '충남', '전북', '전남', '경북', '경남',
          '강남', '홍대', '성수', '연남', '망원', '이태원', '한남', '압구정', '신사', '가로수길', '잠실', '여의도', '종로', '익선동', '을지로',
          '판교', '분당', '수원', '일산', '해운대', '광안리', '서면', '전주', '경주', '강릉', '속초', '여수', '김해', '구미', '안산', '철원',
          '화서', '창원', '청주', '천안', '포항', '진주', '평택', '용인', '고양', '의정부', '남양주', '파주', '김포', '시흥', '광명', '하남',
          '목포', '순천', '군산', '익산', '원주', '춘천', '양산', '거제', '통영', '안동', '김천', '동탄', '위례', '송도', '청라',
          # 2026-12-10 (final spec F02/F03): the other cities and the counties named on local food, so a local shop's
          # city + food hashtag is that food (semantic_refine PLACE_PREFIX) and not a new name or a probe. Names that are
          # also everyday words or a style/brand (화성 양주 구리 공주 상주 사천 청양 영광 예산 진도 고성 영양 음성 보은 장수
          # 인제 안성) are left out.
          '성남', '부천', '안양', '군포', '오산', '이천', '의왕', '포천', '여주', '동두천', '과천', '태백', '삼척', '동해', '충주', '제천',
          '보령', '아산', '서산', '논산', '계룡', '당진', '정읍', '남원', '김제', '나주', '광양', '영주', '영천', '문경', '경산', '밀양',
          '서귀포', '횡성', '보성', '의성', '성주', '담양', '고창', '완도', '하동', '양양', '평창', '정선', '단양', '괴산', '금산', '부여',
          '태안', '홍성', '해남', '곡성', '구례', '함평', '무안', '장흥', '강진', '영덕', '울진', '청도', '남해', '거창', '합천', '산청',
          '함양', '양평', '가평', '강화', '연천'}
PLACE_SUFFIX = ('동', '구', '역', '시', '군', '읍', '면', '리', '로', '길')
# Words that make a tag look like a food (any position).
FOOD_WORDS = ('쿠키', '케이크', '케익', '떡', '빵', '라떼', '크림', '젤리', '마카롱', '도넛', '도너츠', '약과', '탕후루', '버터', '초코', '말차',
              '피스타치오', '휘낭시에', '크로플', '붕어빵', '아이스크림', '빙수', '타르트', '푸딩', '설기', '와플', '베이글', '소금빵', '샌드',
              '쫀득', '쿠키', '라면', '떡볶이', '마라', '파이', '스콘', '마들렌', '카스텔라', '롤케이크', '티라미수', '치즈', '요거트', '스무디',
              '에이드', '밀크티', '흑당', '두바이', '카다이프', '쫀쿠', '강정', '김밥', '국밥', '덮밥', '파스타', '피자', '버거', '치킨', '타코',
              '만두', '찹쌀', '인절미', '흑임자', '쑥', '고구마', '감자', '호떡', '꽈배기', '츄러스', '크루아상', '크로와상', '브라우니', '쿠키슈',
              '모찌', '파블로바', '머랭', '롤', '찹쌀떡', '양갱', '경단', '식혜', '수정과', '다쿠아즈', '뚱카롱', '샐러드')
EMOJI_OR_SYMBOL = re.compile(r'[^0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ_]')


@dataclass(frozen=True)
class DiscoverySettings:
    window_days: int = 7          # current window; the previous window of the same length is the baseline
    min_posts: int = 3            # distinct posts carrying the tag in the window
    min_score: float = 5.0
    max_candidates: int = 10      # per run
    min_posts_plain: int = 8      # a tag with no food word needs this many posts, or to appear with 2+ tracked foods
    min_length: int = 2
    max_length: int = 15

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        values = {}
        for f in fields(cls):
            raw = env.get('DISCOVERY_' + f.name.upper())
            if raw not in (None, ''):
                values[f.name] = f.type(raw) if f.type in (int, float) else raw
        return cls(**values)


def _instant(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).replace('Z', '+00:00')
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _flat(value):
    return re.sub(r'\s+', '', str(value or '')).casefold()


def tag_kind(tag, settings):
    """None for a usable tag, else the reason it is dropped."""
    if not settings.min_length <= len(tag) <= settings.max_length:
        return 'length'
    if tag.isdigit() or EMOJI_OR_SYMBOL.search(tag):
        return 'symbol_or_number'
    if tag in GENERIC:
        return 'generic'
    if any(n in tag for n in NOISE_SUBSTR):
        return 'noise_substring'
    if any(tag.startswith(p) and len(tag) > len(p) for p in PLACES):
        return 'place_prefixed'
    if tag in PLACES or any(tag.startswith(p) and len(tag) <= len(p) + 2 for p in PLACES):
        return 'place'
    if any(tag.endswith(s) for s in NOISE_SUFFIX):
        return 'noise_suffix'
    if re.fullmatch(r'[가-힣]{2,4}', tag) and tag.endswith(PLACE_SUFFIX) and not any(w in tag for w in FOOD_WORDS):
        return 'place'
    return None


def relation_to_known(tag, known):
    """('EXISTING', food_id) when the tag is a known name; ('VARIANT', food_id, alias) when it adds a qualifier to one;
    ('NOISE', food_id) when it only adds a noise suffix; None for a new name."""
    if tag in known:
        return ('EXISTING', known[tag])
    for alias in sorted(known, key=len, reverse=True):
        if len(alias) >= 2 and alias in tag:
            rest = tag.replace(alias, '', 1)
            if not rest or any(rest == s or rest.endswith(s) for s in NOISE_SUFFIX) or rest in GENERIC or rest in PLACES:
                return ('NOISE', known[alias])
            return ('VARIANT', known[alias], alias)
    return None


def abbreviation_of(tag, known):
    """food_id when an approved name is an abbreviation of the tag: same first syllable, its syllables in order in the tag."""
    for alias, food_id in known.items():
        if 2 <= len(alias) < len(tag) and alias[0] == tag[0] and re.fullmatch(r'[가-힣]+', alias):
            rest = iter(tag)
            if all(ch in rest for ch in alias):
                return food_id
    return None


def score(stats, food_hint):
    """Food-name IDENTIFICATION score (is this tag a dish name with enough evidence?), additive and shown part by part.
    It says nothing about a trend: growth is judged separately by trend() and only when the earlier window was observed."""
    parts = {
        'posts': min(stats['posts'], 10),
        'food_words': 3 if food_hint else 0,
        'several_foods': 2 if stats['foods'] >= 2 else 0,
        'last_24h': 1 if stats['last_24h'] > 0 else 0,
        'latin_only': -2 if re.fullmatch(r'[a-z0-9_]+', stats['tag']) else 0,
    }
    return sum(parts.values()), parts


def trend(posts, previous_posts, previous_observed, min_posts=3):
    """Trend status kept apart from identification. An unobserved earlier window is never read as zero posts."""
    if not previous_observed:
        return {'status': 'INSUFFICIENT_DATA', 'previous_posts': None, 'growth': None,
                'reason': '직전 7일을 관측하지 않아(추적 시작 이후 기간 부족) 증가 여부를 판단하지 않습니다.'}
    if posts < min_posts and previous_posts < min_posts:
        return {'status': 'INSUFFICIENT_DATA', 'previous_posts': previous_posts, 'growth': None, 'reason': '두 기간 모두 게시물이 너무 적습니다.'}
    growth = None if previous_posts == 0 else round(posts / previous_posts - 1, 2)
    rising = previous_posts == 0 or posts >= previous_posts * 1.5
    return {'status': 'RISING' if rising else 'NOT_RISING', 'previous_posts': previous_posts, 'growth': growth,
            'reason': '직전 7일(관측됨) 대비 1.5배 이상' if rising else '직전 7일(관측됨) 대비 1.5배 미만'}


def analyse(posts, known, candidates, now, settings):
    """posts: [{item_key, at, tags, foods}], known: {flat name: food_id}, candidates: {flat surface form: status}.
    Returns {'proposals': [...], 'dropped': {reason: count}, 'posts': n}."""
    start, previous_start = now - timedelta(days=settings.window_days), now - timedelta(days=2 * settings.window_days)
    stats = defaultdict(lambda: {'posts': 0, 'previous_posts': 0, 'last_24h': 0, 'food_ids': set(), 'by_food': defaultdict(int),
                                 'items': [], 'first_seen': None})
    used, food_since = 0, {}
    for post in posts:  # when each food's own search was first observed (its tracking start, as far as data shows)
        if post['at'] is not None:
            for f in post['foods']:
                food_since[f] = min(food_since.get(f, post['at']), post['at'])
    for post in posts:
        at = post['at']
        if at is None or at < previous_start or at > now + timedelta(hours=1):
            continue
        used += 1
        for tag in set(post['tags']):
            s = stats[tag]
            if at >= start:
                s['posts'] += 1
                s['food_ids'].update(post['foods'])
                for f in post['foods']:
                    s['by_food'][f] += 1
                if len(s['items']) < 5:
                    s['items'].append(post['item_key'])
                if at >= now - timedelta(hours=24):
                    s['last_24h'] += 1
            else:
                s['previous_posts'] += 1
            s['first_seen'] = min(filter(None, (s['first_seen'], at)))
    dropped, proposals = defaultdict(int), []
    for tag, s in stats.items():
        if s['posts'] == 0:
            continue
        reason = tag_kind(tag, settings)
        if reason:
            dropped[reason] += 1
            continue
        relation = relation_to_known(tag, known)
        if relation and relation[0] in ('EXISTING', 'NOISE'):
            dropped['existing_food' if relation[0] == 'EXISTING' else 'existing_food_noise'] += 1
            continue
        if tag in candidates:
            dropped['already_candidate'] += 1
            continue
        if s['posts'] < settings.min_posts:
            dropped['too_few_posts'] += 1
            continue
        food_hint = any(w in tag for w in FOOD_WORDS)
        if not food_hint and not relation and s['posts'] < settings.min_posts_plain and len(s['food_ids']) < 2:
            dropped['no_food_word'] += 1
            continue
        row = {'tag': tag, 'posts': s['posts'], 'previous_posts': s['previous_posts'], 'last_24h': s['last_24h'], 'foods': len(s['food_ids'])}
        # The earlier window counts only when every food whose search found this tag was already observed before it began.
        previous_observed = bool(s['food_ids']) and all(food_since.get(f) and food_since[f] <= previous_start + timedelta(hours=12)
                                                         for f in s['food_ids'])
        total, parts = score(row, food_hint)
        if total < settings.min_score:
            dropped['low_score'] += 1
            continue
        alias_of = None if relation else abbreviation_of(tag, known)
        kind = 'VARIANT' if relation else 'ALIAS' if alias_of else 'NEW_FOOD'
        proposals.append(dict(row, kind=kind, alias_of=alias_of, sources=['instagram_cotag'],
                              identification={'food_words': food_hint, 'score': total, 'kind': kind},
                              trend=trend(s['posts'], s['previous_posts'], previous_observed),
                              observed_since=min((food_since[f] for f in s['food_ids'] if f in food_since), default=None),
                              food_share={k: round(v / s['posts'], 2) for k, v in s['by_food'].items()},
                              variant_of=relation[1] if relation else None,
                              variant_alias=relation[2] if relation else None, food_ids=sorted(s['food_ids']), score=total,
                              score_parts=parts, food_words=food_hint, sample_items=s['items'],
                              first_seen=s['first_seen'].isoformat() if s['first_seen'] else None))
        proposals[-1]['observed_since'] = proposals[-1]['observed_since'].isoformat() if proposals[-1]['observed_since'] else None
        if proposals[-1]['trend']['previous_posts'] is None:
            proposals[-1]['previous_posts'] = None  # not observed: never shown as 0
    proposals.sort(key=lambda p: (-p['score'], -p['posts'], p['tag']))
    return {'proposals': proposals[:settings.max_candidates], 'over_limit': max(0, len(proposals) - settings.max_candidates),
            'dropped': dict(dropped), 'posts': used, 'tags': len(stats)}


# ---- reading the target (Oracle MZ_APP or the SQLite stand-in); read-only

def read_target(db, now):
    """(posts, known, candidates) from the target. Captions whose 30-day window closed are not read."""
    with db.transaction() as cur:
        foods = {r['food_id']: r['canonical_name'] for r in cur.rows("SELECT food_id, canonical_name FROM food_entities WHERE status='ACTIVE'")}
        known = {_flat(name): fid for fid, name in foods.items()}
        for r in cur.rows("SELECT food_id, normalized_form FROM food_aliases WHERE status='ACTIVE'"):
            if r['food_id'] in foods:
                known.setdefault(_flat(r['normalized_form']), r['food_id'])
        candidates = {_flat(r['normalized_form']): r['status'] for r in cur.rows('SELECT normalized_form, status FROM food_candidates')}
        mentions = defaultdict(set)
        for r in cur.rows("SELECT item_key, food_id FROM food_mentions WHERE source_code='instagram_graph' AND status='ACTIVE'"):
            mentions[r['item_key']].add(r['food_id'])
        posts = []
        for r in cur.rows("SELECT c.item_key, c.content_json, c.captured_at, c.field_expires_at, c.field_purged_at, s.published_at "
                          "FROM source_contents c JOIN source_items s ON s.item_key = c.item_key WHERE c.source_code='instagram_graph'"):
            expires = _instant(r['field_expires_at'])
            if r['field_purged_at'] is not None or expires is None or expires <= now:
                continue
            body = r['content_json']
            body = json.loads(body) if isinstance(body, str) else (body or {})
            if body.get('caption') is None or not mentions.get(r['item_key']):
                continue  # only posts that a tracked food's search found
            posts.append({'item_key': r['item_key'], 'at': _instant(r['published_at']) or _instant(r['captured_at']),
                          'tags': [t for t in body.get('caption_tags') or [] if isinstance(t, str)], 'foods': sorted(mentions[r['item_key']])})
    return posts, known, candidates


def run(db, foods_service, now=None, settings=None, submit=True):
    """Analyse and (optionally) put the proposals in the review queue. Returns the full report (no caption text)."""
    now = now or datetime.now(timezone.utc)
    settings = settings or DiscoverySettings.from_env()
    posts, known, candidates = read_target(db, now)
    report = analyse(posts, known, candidates, now, settings)
    report.update(version=VERSION, at=now.replace(microsecond=0).isoformat(), settings=asdict(settings), submitted=[])
    if submit:
        for p in report['proposals']:
            result = foods_service.command('discover', {
                'request_key': 'discover:%s:%s:%s' % (VERSION, p['tag'], now.date().isoformat()), 'name': p['tag'],
                'evidence': {k: p[k] for k in ('kind', 'posts', 'previous_posts', 'last_24h', 'foods', 'food_ids', 'food_share', 'score',
                                               'score_parts', 'first_seen', 'variant_of', 'variant_alias', 'alias_of', 'identification',
                                               'trend', 'observed_since', 'sources')},
                'relations': [{'food_id': p['variant_of'], 'relation_type': 'VARIANT_OF'}] if p['variant_of'] else []})
            report['submitted'].append({'tag': p['tag'], 'candidate_id': result['candidate_id'], 'status': result['status']})
    return report


def summary(proposal):
    """One Korean line of evidence for the review queue."""
    kind = {'VARIANT': '기존 음식의 변형 후보', 'ALIAS': '기존 음식의 별칭 후보(승인 시 기존 음식에 연결)'}.get(proposal['kind'], '신규 음식 후보')
    tr = proposal.get('trend') or {}
    previous = '미관측' if proposal.get('previous_posts') is None else '%d건' % proposal['previous_posts']
    status = {'RISING': '증가', 'NOT_RISING': '증가 아님', 'INSUFFICIENT_DATA': '데이터 부족'}.get(tr.get('status'), '판단 안 함')
    return ('%s · [음식명 식별] Instagram 공동 해시태그: 최근 7일 게시물 %d건(24시간 %d건), 함께 나온 추적 음식 %d개, 식별 점수 %s %s. '
            '[유행 판단] %s — 직전 7일 %s. %s 자동 승인하지 않습니다.'
            % (kind, proposal['posts'], proposal['last_24h'], proposal['foods'], proposal['score'],
               json.dumps(proposal['score_parts'], ensure_ascii=False), status, previous, tr.get('reason', '')))


def new_request_key():
    return 'discover:' + uuid.uuid4().hex
