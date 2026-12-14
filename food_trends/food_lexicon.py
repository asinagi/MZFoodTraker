"""TREND-UPGRADE-1: curated vocabulary for food-name extraction and classification (versioned code, reviewed by hand).

These lists are category and form words, not a catalogue of trend names: a new dish name is found because it ENDS in a
food head (…쿠키, …떡, …빵) or is an unknown proper noun that the context calls food, never because it is listed here.
tr_lexicon adds names at run time: an admin OVERRIDE that marks a term as food (trend_admin), and since the 2026-12-07
discovery-engine round the public lexicon loader (lexicon_loader: data.go.kr file data, no service key). 식품안전나라 food
types also travel as evidence features on PRODUCT_REPORT evidence.
"""

# How a tr_lexicon category speaks to the rule judge (an auxiliary signal, request §8): (class, food-confidence points,
# generic). BRAND never rejects (a store or brand name can be the trend, e.g. 요아정); FOOD_TYPE words are categories.
LEXICON_CLASS = {
    'FOOD': ('FOOD', 55, False), 'FOOD_PRODUCT': ('FOOD', 55, False), 'GENERAL_FOOD': ('FOOD', 55, False),
    'PROCESSED_FOOD': ('FOOD', 50, False), 'INGREDIENT': ('INGREDIENT', 55, False), 'ALIAS_INGREDIENT': ('INGREDIENT', 45, False),
    'ALIAS_FOOD': ('FOOD', 45, False), 'BRAND_PRODUCT': ('FOOD', 40, False), 'FOOD_TYPE': ('FOOD', 30, True), 'BRAND': (None, 0, False),
}
# Which category speaks for a form that several sources list (admin first, then the most specific food meaning).
LEXICON_ORDER = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'GENERAL_FOOD', 'PROCESSED_FOOD', 'ALIAS_INGREDIENT', 'ALIAS_FOOD',
                 'BRAND_PRODUCT', 'FOOD_TYPE', 'BRAND')


def lexicon_rank(source, category):
    return (0 if source == 'admin_override' else 1, LEXICON_ORDER.index(category) if category in LEXICON_ORDER else len(LEXICON_ORDER))
LEXICON_VERSION = 'food-lexicon-v1'

# Words that end a dish / product name (the "head"). Longest first when matching suffixes.
DISH_HEADS = (
    '쿠키', '케이크', '케익', '떡', '빵', '라떼', '젤리', '마카롱', '뚱카롱', '도넛', '도너츠', '약과', '탕후루', '아이스크림', '빙수', '타르트',
    '푸딩', '설기', '와플', '크로플', '베이글', '소금빵', '샌드', '샌드위치', '파이', '스콘', '마들렌', '휘낭시에', '카스텔라', '롤케이크', '티라미수',
    '요거트', '스무디', '에이드', '밀크티', '라면', '면', '떡볶이', '김밥', '국밥', '덮밥', '파스타', '피자', '버거', '햄버거', '치킨', '타코',
    '만두', '찹쌀떡', '인절미', '호떡', '꽈배기', '츄러스', '크루아상', '크로와상', '브라우니', '모찌', '파블로바', '머랭', '양갱', '경단', '식혜',
    '수정과', '다쿠아즈', '샐러드', '강정', '붕어빵', '계란빵', '빵빵', '쫀쿠', '초콜릿', '초콜렛', '쿠키슈', '슈', '에클레어', '컵케이크',
    '치즈케이크', '롤', '칩', '스낵', '과자', '쿠키샌드', '음료', '주스', '커피', '맥주', '하이볼', '칵테일', '막걸리', '소주', '와인',
    '탕', '찌개', '전골', '볶음', '구이', '찜', '튀김', '조림', '무침', '비빔밥', '죽', '수프', '스프', '카레', '커리', '짜장', '짬뽕', '우동',
    '소바', '라멘', '쌀국수', '마라탕', '마라샹궈', '훠궈', '꼬치', '어묵', '순대', '족발', '보쌈', '삼겹살', '갈비', '불고기', '스테이크',
    '돈가스', '돈까스', '카츠', '오믈렛', '토스트', '핫도그', '또띠아', '부리또', '나초', '팝콘', '젤라또', '셔벗', '소르베', '파르페',
    '크레페', '팬케이크', '핫케이크', '누룽지', '전', '부침개', '떡국', '송편', '약밥', '한과', '유과', '정과', '엿', '누가', '캔디', '사탕',
    '푸딩', '무스', '그래놀라', '시리얼', '바게트', '식빵', '모닝빵', '단팥빵', '크림빵', '찐빵', '호빵', '도시락', '삼각김밥', '주먹밥',
    '유부초밥', '초밥', '스시', '포케', '덮밥', '볶음밥', '짜파게티', '라볶이', '쫄면', '냉면', '칼국수', '수제비', '감바스', '리조또',
    '그라탕', '라자냐', '뇨끼', '타코야키', '오코노미야키', '야키소바', '삼계탕', '대방어', '방어', '도루묵', '과메기', '굴', '대게', '킹크랩',
)
# Single words that are ingredients / flavours rather than a dish on their own (a dish name may contain them).
INGREDIENTS = (
    '피스타치오', '버터', '크림', '치즈', '말차', '흑임자', '쑥', '고구마', '감자', '초코', '바닐라', '딸기', '바나나', '망고', '레몬', '유자',
    '흑당', '카다이프', '두바이', '캐러멜', '카라멜', '꿀', '시나몬', '얼그레이', '밤', '팥', '콩', '인삼', '홍삼', '녹차', '호두', '아몬드',
    '땅콩', '코코넛', '요거트', '연유', '설탕', '소금', '마늘', '고추', '마라', '트러플', '명란', '김치', '불닭', '와사비', '로제', '갈릭',
    '허니', '블루베리', '라즈베리', '체리', '복숭아', '사과', '배', '귤', '한라봉', '샤인머스캣', '포도', '자몽', '오렌지', '무화과', '석류',
    '쌀', '찹쌀', '밀가루', '오트', '귀리', '카카오', '헤이즐넛', '마카다미아', '캐슈넛', '피칸', '단호박', '옥수수', '토마토', '아보카도',
    # food-material category words (2026-12-10): a dish named by one (fruit + mochi) is built like one named by a fruit
    # (strawberry + mochi); alone, each is a common ingredient (GENERIC), never a new food name
    '과일', '채소', '야채', '견과', '곡물', '해산물',
)
# Brands, chains, convenience stores and makers: a name that is only one of these is a BRAND, not a dish.
BRANDS = (
    'cu', 'gs25', '세븐일레븐', '이마트24', '이마트', '홈플러스', '롯데마트', '코스트코', '쿠팡', '마켓컬리', '컬리', '스타벅스', '투썸', '투썸플레이스',
    '이디야', '메가커피', '컴포즈', '빽다방', '할리스', '파스쿠찌', '폴바셋', '블루보틀', '파리바게뜨', '파리바게트', '뚜레쥬르', '성심당',
    '배스킨라빈스', '던킨', '크리스피크림', '맥도날드', '버거킹', '롯데리아', '맘스터치', 'kfc', '서브웨이', '교촌', 'bhc', 'bbq', '굽네', '노랑통닭',
    '농심', '오뚜기', '삼양', '삼양식품', '롯데', '롯데웰푸드', '오리온', '해태', '크라운', '빙그레', '동원', '풀무원', 'cj', 'cj제일제당', '대상',
    '청정원', '매일유업', '남양', '서울우유', 'hy', '하이트진로', '오비맥주', '아워홈', '신세계', '현대백화점', '갤러리아', '고디바', '노티드',
    '런던베이글뮤지엄', '아티장베이커스', '다이소', '올리브영', '배민', '배달의민족', '요기요', '쿠팡이츠', 'gs', 'bgf', '코레일', '미니스톱',
)
# trend-v2.2 (2026-12-15): distribution platforms, convenience-store and mart chains, department stores, delivery and
# shopping apps and non-food companies: names where food is sold or ordered, never a food trend of their own. A food maker,
# a café or bakery brand (the rest of BRANDS) is a trackable subject, its type metadata.
PLATFORMS = (
    'cu', 'gs25', '세븐일레븐', '이마트24', '이마트', '홈플러스', '롯데마트', '코스트코', '쿠팡', '마켓컬리', '컬리', '신세계', '현대백화점', '갤러리아',
    '다이소', '올리브영', '배민', '배달의민족', '요기요', '쿠팡이츠', 'gs', 'bgf', '코레일', '미니스톱', '노브랜드', '이마트몰', '네이버', '카카오',
)
# Words that make a term about a place, shop or business rather than a dish.
STORE_WORDS = ('점', '본점', '지점', '매장', '카페', '식당', '레스토랑', '베이커리', '빵집', '떡집', '맛집', '푸드코트', '팝업', '팝업스토어', '백화점',
               '마트', '편의점', '시장', '거리', '골목')
# Words that are never a food name on their own (trend talk, commerce, media, generic categories).
GENERAL = {
    '품절', '대란', '품절대란', '신제품', '신상', '신상품', '신메뉴', '한정판', '출시', '판매', '매출', '인기', '유행', '열풍', '화제', '돌풍', '트렌드',
    '먹방', 'sns', '인스타', '인스타그램', '유튜브', '틱톡', '쇼츠', '릴스', '오픈런', '웨이팅', '줄서기', '디저트', '간식', '음식', '음료', '식품',
    '메뉴', '레시피', '요리', '맛', '맛집', '편의점', '카페', '베이커리', '빵', '떡', '과자', '제품', '상품', '브랜드', '업체', '기업', '회사',
    '소비자', '고객', 'mz', 'mz세대', '세대', '젊은층', '2030', '한국', '국내', '해외', '글로벌', '수출', '시장', '업계', '외식', '외식업',
    '프랜차이즈', '가맹점', '본사', '가격', '할인', '이벤트', '프로모션', '행사', '선물', '세트', '기념', '시즌', '겨울', '여름', '봄', '가을',
    '연말', '크리스마스', '설', '추석', '명절', '오늘', '내일', '올해', '내년', '최근', '요즘', '이번', '다음', '신규', '최초', '최고', '대박',
    '건강', '다이어트', '단백질', '칼로리', '영양', '위생', '안전', '식약처', '정부', '정책', '규제', '인증', '수입', '원산지', '가성비', '프리미엄',
    '수제', '홈메이드', '집밥', '혼밥', '배달', '포장', '밀키트', '간편식', '가정간편식', 'hmr', '냉동', '냉장', '디저트류', '먹거리', '먹킷리스트',
    '기사', '뉴스', '사진', '영상', '포토', '인터뷰', '칼럼', '오피니언', '리포트', '조사', '결과', '발표', '개최', '모집', '협약', '수상',
}
PERSON_CUES = ('씨', '셰프', '대표', '회장', '사장', '배우', '가수', '아이돌', '유튜버', '인플루언서', '크리에이터', '선수', '감독', '의원')
NON_FOOD = ('폰', '스마트폰', '자동차', '전기차', '반도체', '화장품', '의류', '패션', '가방', '신발', '게임', '앱', '보험', '아파트', '부동산',
            '주식', '코인', '노트북', '태블릿', '가전', '냉장고', '세제', '샴푸', '향수', '굿즈', '인형', '키링', '스티커', '카드', '쿠폰')
# Context words in the same title that say "this is about something eaten / launched".
FOOD_CONTEXT = ('먹', '맛', '레시피', '시식', '식감', '풍미', '달콤', '쫀득', '바삭', '디저트', '간식', '메뉴', '신메뉴', '출시', '판매', '품절',
                '오픈런', '먹방', '굽', '요리', '조리', '음료', '베이커리', '빵집', '카페', '편의점')
TREND_CONTEXT = ('유행', '열풍', '인기', '화제', '대란', '품절', '오픈런', '돌풍', '트렌드', '바이럴', '급상승', '뜨는', '핫한', 'sns', '틱톡', '숏폼')
# Headline words that end a name: a noun run is split here (두쫀쿠 품절 행렬 -> 두쫀쿠 | 행렬), never part of a food name.
BOUNDARY = {'유행', '열풍', '인기', '화제', '대란', '품절', '돌풍', '트렌드', '바이럴', '급상승', '출시', '판매', '매출', '증가', '감소', '지속',
            '확산', '행렬', '경쟁', '돌입', '눈길', '주목', '공개', '선봬', '선보여', '선보', '론칭', '런칭', '개최', '진행', '기록', '돌파',
            '이어져', '계속', '전망', '분석', '조사', '발표', '협약', '수상', '선정', '오픈', '오픈런', '웨이팅', '추천', '후기', '광고', '협찬'}


def _flat(text):
    return ''.join(str(text or '').split()).casefold()


HEADS_BY_LENGTH = tuple(sorted({_flat(h) for h in DISH_HEADS}, key=len, reverse=True))
INGREDIENT_SET = {_flat(i) for i in INGREDIENTS}
BRAND_SET = {_flat(b) for b in BRANDS}
PLATFORM_SET = {_flat(b) for b in PLATFORMS}
GENERAL_SET = {_flat(g) for g in GENERAL}


WEAK_HEADS = {h for h in HEADS_BY_LENGTH if len(h) == 1} - {'떡', '빵'}  # 면, 전, 탕, 죽, 칩, 롤, 슈, 굴(얼굴) ...: need more evidence


def dish_head(flat):
    """The dish head a flat term ends with ('' when none). A head alone counts too (소금빵)."""
    return next((h for h in HEADS_BY_LENGTH if flat.endswith(h)), '')
