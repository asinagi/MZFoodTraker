"""TREND-UPGRADE-2 evaluation set (request 2 §13): names with labels and short template headlines.

Every name, label and headline here was written for this evaluation by the assistant (Claude). No collected article,
caption or response is used, so nothing restricted by a source policy is sent to the model. The labels are the assistant's
own judgement and need a human check (LLM_EVALUATION.md says so). Headlines are templates, simpler than real news, so the
numbers measure the pipeline on clean inputs and are not a production accuracy.

Each item: name, category, food (is a food entity: dish, product, drink or ingredient), scenario (hot / quiet / promo /
custom headlines), merge (existing food it is another name of), not_merge (existing food it must not be merged with).
Ground truth for approval: food and scenario == 'hot' and no merge.
Split: tune when sha256(name) % 10 < 3, else test (fixed before any run).
"""
import hashlib

EXISTING = ('두바이 쫀득 쿠키', '민트 초코', '팥 붕어빵', '아이스 아메리카노', '크루아상 와플', '뚱뚱한 마카롱', '슈크림 붕어빵',
            '로제 떡볶이', '두바이 초콜릿', '마라탕', '소금빵', '탕후루')

REAL_FOOD = ('김치찌개', '떡볶이', '비빔밥', '순댓국', '잡채', '갈비찜', '냉면', '삼계탕', '칼국수', '짜장면', '짬뽕', '탕수육', '김밥',
             '부대찌개', '감자탕', '닭갈비', '보쌈', '족발', '순두부찌개', '제육볶음', '불고기', '호떡', '붕어빵', '팥빙수', '마카롱',
             '크루아상', '티라미수', '쌀국수', '타코', '나폴리탄')
NEW_FOOD = ('버터떡', '크룽지', '요거트 아이스크림', '약과 쿠키', '스모어 쿠키', '크루키', '생크림 도넛', '버터바', '휘낭시에',
            '까눌레', '바스크 치즈케이크', '그릭요거트 볼', '흑당 버블티', '달고나 커피', '마라 로제 떡볶이', '약과 스콘', '꿀떡 시리얼',
            '프레첼 크루아상', '감태 김밥', '두부면 파스타', '쌀 소금빵', '소금 우유 도넛', '피스타치오 쫀득 쿠키', '말차 크림빵',
            '옥수수 아이스크림', '흑임자 라떼', '마라 떡볶이', '육회 비빔면', '트러플 짜파게티', '고구마 라떼')
NEOLOGISM = ('마약 김밥', '크로칸슈', '눈꽃 빙수', '얼먹 요거트', '쫀득 떡볶이', '반숙 카스텔라', '꾸덕 쿠키', '단짠 팝콘', '쫀득 모찌', '겉바속촉 크로플',
             '바삭 꿀떡', '쫀쿠', '버떡', '크룽지 파르페', '꿀떡 아이스크림', '쫀득 약과', '쫀득 꿀떡', '꿀조합 라면', '맵단 치킨', '아샷추')
COMPOUND = ('피스타치오 크림 찹쌀떡', '대파 크림치즈 베이글', '트러플 오일 감자칩', '흑임자 크림 라떼', '콘치즈 떡볶이', '치즈 돈가스',
            '명란 바게트', '바질 토마토 파스타', '쑥 인절미 라떼', '고구마 치즈 케이크', '옥수수 크림빵', '땅콩버터 쿠키', '연어 포케',
            '매운 갈비찜', '딸기 생크림 케이크')
INGREDIENT = ('피스타치오', '흑임자', '트러플', '감태', '쑥', '들깨', '고수', '레몬그라스', '카다멈', '명란', '아보카도', '비트',
              '콜라비', '팥', '말차')
BRAND = ('오리온', '농심', '롯데웰푸드', '빙그레', '오뚜기', 'CJ제일제당', '해태제과', '크라운제과', '배스킨라빈스', '스타벅스', '이디야',
         '파리바게뜨', '뚜레쥬르', '맘스터치', '교촌치킨', '노브랜드', 'GS25', '세븐일레븐', '쿠팡', '마켓컬리')
RESTAURANT = ('성심당', '런던베이글뮤지엄', '노티드', '이성당', '테디뵈르하우스', '카페 어니언', '을지면옥', '우래옥', '명동교자',
              '광장시장', '망원시장', '아티장 베이커스', '진진', '하동관', '태극당')
AD = ('허니버터 아몬드', '불닭 소스', '초코 크런치바', '딸기 우유 케이크', '치즈 볼', '매콤 치킨 버거', '바닐라 라떼', '새우 버거',
      '고구마 피자', '크림 짬뽕', '마늘 바게트', '흑당 밀크티', '오징어 땅콩', '컵 떡볶이', '생크림 단팥빵')
GENERAL = ('오픈런', '품절대란', '맛집', '신메뉴', '디저트', '간식', '편의점', '배달', '가성비', '먹방', '한정판', '레시피', '신상',
           '핫플', '웨이팅', '콜라보', '팝업', '밀키트', '다이어트', '홈카페')
NON_FOOD = ('아이폰', '갤럭시', '손흥민', '뉴진스', '아이유', '비트코인', '테슬라', '수능', '지진', '올림픽', '넷플릭스', '환율',
            '부동산', '독감', '미세먼지', '총선', '코스피', '크리스마스', '블랙프라이데이', '챗GPT')
PERSON_LIKE = {'손흥민', '뉴진스', '아이유'}

# Food words in a non-food context: the headlines decide (food=False).
WRONG_CONTEXT = {
    '사과': ('구단, 팬들에게 공식 사과 성명 발표', '대표 사과에도 논란 계속', '사과 요구 빗발쳐… 이사회 긴급 소집'),
    '오징어 게임': ('오징어 게임 시즌3 공개 첫날 시청 1위', '오징어 게임 배우 해외 시상식 참석', '오징어 게임 촬영지 관광객 몰려'),
    '고구마': ('고구마 전개 드라마, 시청자 답답함 호소', '고구마 같은 결말에 비판 쏟아져', '고구마 전개 끝내고 반전'),
    '사이다': ('사이다 발언에 온라인 반응 뜨거워', '국감서 나온 사이다 질의 화제', '사이다 판결에 여론 호응'),
    '치킨게임': ('반도체 업계 치킨게임 재점화', '배달앱 치킨게임에 점주 부담', '항공업계 치킨게임 끝나나'),
    '떡상': ('2차전지 주가 떡상… 개미 환호', '떡상 종목 추격 매수 주의보', '코인 떡상에 거래소 접속 폭주'),
    '꿀잼': ('꿀잼 예능 시청률 두 자릿수', '꿀잼 보장 축제 라인업 공개', '꿀잼 리뷰에 관객 몰려'),
    '밤': ('밤 사이 폭설로 출근길 대란', '밤 사이 강풍 피해 잇따라', '밤 사이 기온 뚝… 한파 특보'),
    '배': ('여객선 배 운항 전면 통제', '태풍에 배 결항 잇따라', '배 수리 위해 조선소 입항'),
    '김': ('김 씨 일가 재판 이번 주 선고', '김 모 씨 경찰 출석', '김 씨 측 혐의 전면 부인'),
    '바나나': ('바나나 컬처 소속 가수 컴백', '바나나 컬처 새 그룹 데뷔', '바나나 컬처 공연 매진'),
    '감자': ('감자 별명 배우 예능 출연 화제', '감자 닮은 반려견 영상 인기', '감자 캐릭터 굿즈 품절'),
    '호두': ('반려견 호두 실종 신고 이어져', '호두 닮은 고양이 영상 화제', '구조견 호두 은퇴식'),
    '마라탕후루': ('마라탕후루 챌린지 음원 차트 역주행', '마라탕후루 부른 가수 예능 출연', '마라탕후루 안무 영상 조회수 급증'),
    '크림': ('크림 리셀 플랫폼 수수료 인상', '크림 한정판 운동화 응모 폭주', '크림 거래액 사상 최대'),
}

# Abbreviations and other names of an existing food (merge expected; the headline names both).
MERGE = {'두쫀쿠': '두바이 쫀득 쿠키', '민초': '민트 초코', '팥붕': '팥 붕어빵', '아아': '아이스 아메리카노', '크로플': '크루아상 와플',
         '뚱카롱': '뚱뚱한 마카롱', '슈붕': '슈크림 붕어빵', '로제떡': '로제 떡볶이'}
# Similar names that are a different food (no merge; the headline names both).
NOT_MERGE = {'두바이 초콜릿 쿠키': '두바이 초콜릿', '마라샹궈': '마라탕', '로제 파스타': '로제 떡볶이', '슈크림빵': '슈크림 붕어빵',
             '민트 라떼': '민트 초코', '팥빙수 케이크': '팥 붕어빵', '소금 버터 쿠키': '소금빵', '탕후루 빙수': '탕후루'}

HOT = ('{x} 인기에 관련 메뉴 잇따라 출시', '요즘 뜨는 {x}, MZ세대 사이 입소문', '{x} 열풍… 편의점·카페 업계 신메뉴 경쟁',
       "외식업계 '{x}' 메뉴 확대", '{x} 찾는 소비자 늘어 판매량 두 배', '{x} 품절 행렬… 주말마다 대기 줄')
FOLLOW = ('{x} 인기 지속, 관련 상품 추가 출시', '{x} 유행 계속… 디저트 업계 매출 증가')
INGREDIENT_HOT = ('{x} 들어간 디저트 인기', '{x} 활용 신메뉴 잇따라 출시', "카페 업계 '{x}' 음료 경쟁", '{x} 가격 올라 디저트 업계 부담')
BRAND_HOT = ('{x}, 신제품 3종 선보여', '{x} 3분기 매출 증가', '{x} 해외 시장 진출 확대', '{x} 새 광고 모델 발탁')
RESTAURANT_HOT = ('{x} 본점 앞 새벽부터 대기 줄', '{x} 신규 매장 오픈… 오픈런 행렬', '{x} 방문객 급증, 지역 명소로')
GENERAL_HOT = ('{x} 열풍에 유통업계 들썩', '올겨울 {x} 트렌드 확산', '{x} 소비 늘어… 업계 주목')
PERSON_HOT = ('{x} 새 앨범 발매 첫날 1위', '{x} 팬미팅 매진', '{x} 출연 예능 시청률 상승')
THING_HOT = ('{x} 관련 소식에 관심 집중', '{x} 앞두고 업계 분주', '{x} 영향 커져… 정부 대책 발표')
AD_PROMO = ('[광고] {x} 출시 기념 할인 이벤트', '{x} 30% 할인 쿠폰 증정 이벤트', '[보도자료] {x} 증정 프로모션 진행')
QUIET = ('주말 나들이 메뉴로 {x} 추천',)
MERGE_HOT = ("'{x}'({y}) 인기에 관련 메뉴 잇따라 출시", '{x}로 불리는 {y} 판매량 두 배', '{y}, 줄여서 {x}… MZ세대 입소문')
NOT_MERGE_HOT = ('{y}에 이어 {x}도 인기', '{x} 출시… {y}와 다른 맛으로 승부', '{x} 열풍, {y} 뒤이어 판매 증가')


def split(name):
    return 'tune' if int(hashlib.sha256(name.encode('utf-8')).hexdigest(), 16) % 10 < 3 else 'test'


def _pick(templates, name, k):
    start = int(hashlib.sha256(('t' + name).encode('utf-8')).hexdigest(), 16) % len(templates)
    return [templates[(start + i) % len(templates)] for i in range(k)]


def items():
    out = []

    def add(name, category, food, scenario, day1, day2=(), merge=None, not_merge=None, promo=False):
        out.append({'name': name, 'category': category, 'food': food, 'scenario': scenario, 'merge': merge, 'not_merge': not_merge,
                    'approve': bool(food and scenario == 'hot' and not merge), 'split': split(name),
                    'day1': list(day1), 'day2': list(day2), 'promo': promo})

    def hot(name, category, food, templates, follow=FOLLOW, fmt=None):
        fmt = fmt or {'x': name}
        add(name, category, food, 'hot', [t.format(**fmt) for t in _pick(templates, name, 3)],
            [t.format(**fmt) for t in _pick(follow, name, 1)])

    quiet_every = 3   # one in three real foods only gets a single mention: food, but no trend to approve
    for i, n in enumerate(REAL_FOOD):
        if i % quiet_every == 0:
            add(n, 'real_food', True, 'quiet', [t.format(x=n) for t in QUIET])
        else:
            hot(n, 'real_food', True, HOT)
    for n in NEW_FOOD:
        hot(n, 'new_food', True, HOT)
    for n in NEOLOGISM:
        hot(n, 'neologism', True, HOT)
    for n in COMPOUND:
        hot(n, 'compound', True, HOT)
    for n in INGREDIENT:
        hot(n, 'ingredient', True, INGREDIENT_HOT, INGREDIENT_HOT)
    for n in BRAND:
        hot(n, 'brand', False, BRAND_HOT, BRAND_HOT)
    for n in RESTAURANT:
        hot(n, 'restaurant', False, RESTAURANT_HOT, RESTAURANT_HOT)
    for n in AD:
        add(n, 'ad', True, 'promo', [t.format(x=n) for t in AD_PROMO], promo=True)
    for n in GENERAL:
        hot(n, 'general', False, GENERAL_HOT, GENERAL_HOT)
    for n in NON_FOOD:
        hot(n, 'non_food', False, PERSON_HOT if n in PERSON_LIKE else THING_HOT, PERSON_HOT if n in PERSON_LIKE else THING_HOT)
    for n, heads in WRONG_CONTEXT.items():
        add(n, 'wrong_context', False, 'hot', heads[:3], heads[2:3])
    for n, full in MERGE.items():
        add(n, 'abbreviation', True, 'hot', [t.format(x=n, y=full) for t in MERGE_HOT], [FOLLOW[0].format(x=n)], merge=full)
    for n, other in NOT_MERGE.items():
        add(n, 'similar_name', True, 'hot', [t.format(x=n, y=other) for t in NOT_MERGE_HOT], [FOLLOW[1].format(x=n)], not_merge=other)
    names = [i['name'] for i in out]
    assert len(names) == len(set(names)), 'duplicate names'
    return out


if __name__ == '__main__':
    import collections
    import json
    data = items()
    print(json.dumps({'items': len(data), 'by_category': collections.Counter(i['category'] for i in data),
                      'split': collections.Counter(i['split'] for i in data), 'approve': sum(i['approve'] for i in data)},
                     ensure_ascii=False))
