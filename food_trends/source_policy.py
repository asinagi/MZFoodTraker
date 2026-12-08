"""TREND-UPGRADE-1 Policy Guard: what each discovery / backfill source may do, checked before every request and use.

This is reviewed configuration (code), not data. A source is used only when its status is ACTIVE and the operation is in
its allowed operations; every stored document row records POLICY_VERSION. A competitor using a source is never taken as
permission (request §2.2): each entry below records the evidence checked on 2026-12-07.

Statuses:
  ACTIVE                 used by the worker within its budget
  BLOCKED_POLICY         terms or machine-readable instructions do not allow the automated use; the code path refuses
  PENDING_VERIFICATION   may become ACTIVE only after a recorded verification (and an operator switch)
  NOT_CONFIGURED         needs a credential or an application the owner has not made
  UNREACHABLE            the official endpoint could not be reached (left off, re-checked on request)
  REFERENCE_ONLY         compared by hand in reports, never collected
  UNSUITABLE             allowed but verified not to measure Korean food interest (kept off)
"""
import os

POLICY_VERSION = 'trend-source-policy-v1'


class PolicyBlocked(Exception):
    def __init__(self, source, operation, status, reason):
        super().__init__('%s:%s:%s' % (source, operation, status))
        self.source, self.operation, self.status, self.reason = source, operation, status, reason


# Request budgets are the worker's own ceilings (requests per KST day, minimum seconds between requests to one host).
SOURCES = {
    'press_kfoodtimes': {
        'name': '한국외식신문 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.kfoodtimes.com/rss/allArticle.xml'},
        'interval_seconds': 7200, 'daily_requests': 24, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': '공식 RSS 목록 /rssIndex.html 제공. robots.txt는 /admin/만 금지(/rss/ 허용). 저작권 정책 제2조: 승낙 없는 복제·배포·전송 '
                    '금지, 출처 표시 → 제목은 내부 추출·관리자 근거로만 30일 보관, 사용자 화면에는 매체명·날짜·원문 링크만 표시(재배포 없음).',
        'checked': '2026-12-07'},
    'press_thinkfood': {
        'name': '식품음료신문 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.thinkfood.co.kr/rss/allArticle.xml', 'new_products': 'https://www.thinkfood.co.kr/rss/S1N8.xml'},
        'interval_seconds': 7200, 'daily_requests': 30, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': 'RSS 안내 "RSS파일을 이용해 사이트의 각종 정보를 수집할 수 있습니다". robots.txt는 /admin/만 금지. 이용약관 제7조 상업적 '
                    '다수 배포 금지 → 제목은 내부 추출·관리자 근거로만 30일 보관, 사용자 화면은 링크만.',
        'checked': '2026-12-07'},
    # Added in the 2026-12-07 discovery-engine round (request §7): food trade papers with the same title-only terms as the two
    # above. Robots, terms and a one-time feed read were checked from the development PC; the server re-checks reachability.
    'press_foodnews': {
        'name': '식품저널 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.foodnews.co.kr/rss/allArticle.xml'},
        'interval_seconds': 7200, 'daily_requests': 14, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': 'robots.txt "User-agent: * / Disallow: /admin/"(RSS 허용). RSS 안내 페이지가 다른 사이트에서의 RSS 구독·게시를 설명. '
                    '저작권 조항 "회사의 승낙 없이 복제, 출판, 전송, 배포, 판매 … 금지"(기존 두 매체와 같은 틀) → 제목은 내부 추출·관리자 근거로만 '
                    '30일 보관, 사용자 화면은 매체명·날짜·링크만, LLM에는 제목 미전송. 2026-12-07 제목 검색: 감바스짜파게티(10-13)·과일 찹쌀떡'
                    '(10-30)·볶음너구리(11-17)·삼계탕라면(12-03) 기사 확인(놓친 음식을 실제로 다룸).', 'checked': '2026-12-07'},
    'press_foodtoday': {
        'name': '푸드투데이 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.foodtoday.or.kr/data/rss/news.xml'},
        'interval_seconds': 7200, 'daily_requests': 14, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': 'robots.txt에 "*" 그룹 없음(지정 봇만, Googlebot 그룹도 /data/rss/ Allow) → 일반 RSS 리더 제한 없음. 하단 "무단복제 사용할 경우 '
                    '… 제재" → 제목 내부 처리만, 재배포·LLM 전송 없음. 2026-12-07 표본 하루 약 16건 중 음식 56%, 제품명 약 4건.',
        'checked': '2026-12-07'},
    'press_foodicon': {
        'name': '푸드아이콘 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.foodicon.co.kr/rss/allArticle.xml'},
        'interval_seconds': 7200, 'daily_requests': 14, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': 'robots.txt "/admin/"만 금지. 하단 "무단 전재와 복사, 배포 등을 금합니다" → 제목 내부 처리만, 재배포·LLM 전송 없음. '
                    '2026-12-07 표본에 삼계탕라면(12-03).', 'checked': '2026-12-07'},
    'press_foodbank': {
        'name': '식품외식경제 RSS', 'kind': 'discovery', 'status': 'ACTIVE',
        'feeds': {'all': 'https://www.foodbank.co.kr/rss/allArticle.xml'},
        'interval_seconds': 7200, 'daily_requests': 14, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate', 'author'], 'not_stored': ['description (기사 앞부분)', '본문'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms', 'count_mentions'],
        'evidence': '재확인(2026-12-07 오후): www.foodbank.co.kr/rss/allArticle.xml HTTP 200, 50건(오전에는 m. 인증서 불일치·rssIndex 302로 '
                    'UNREACHABLE 처리했음). robots.txt "/admin/"만 금지. 하단 "무단 전재와 복사, 배포 등을 금합니다" → 제목 내부 처리만. '
                    '외식·프랜차이즈 메뉴 위주. 서버에서 닿지 않으면 수집기가 FAILED로 기록하고 관측일에서 빠짐(0으로 채우지 않음).',
        'checked': '2026-12-07'},
    # Added in the 2026-12-08 backend round (request §6): a food maker's own newsroom. Owned media: its releases name new
    # products on launch day, so a name is found and timestamped early, but every item is stored promo=1 and never counts as an
    # independent mention, source or outlet (a maker announcing its own product is not evidence that people talk about it).
    'press_smdnewsroom': {
        'name': '상미당(SPC) 뉴스룸 RSS', 'kind': 'discovery', 'status': 'ACTIVE', 'owned_media': True,
        'feeds': {'all': 'https://www.smdnewsroom.co.kr/feed/'},
        'interval_seconds': 21600, 'daily_requests': 6, 'min_gap_seconds': 10,
        'stored_fields': ['title', 'link', 'pubDate'], 'not_stored': ['description (본문 앞부분)', '본문', '이미지'],
        'title_retention_days': 30, 'public_display': 'link_only',
        'operations': ['fetch', 'store_metadata', 'extract_terms'],
        'evidence': 'robots.txt "User-agent: *"는 /wp-admin/, /wp-content/plugins/, /*?s= 등만 금지(/feed/ 허용). 운영정책 §2(https://www.'
                    'smdnewsroom.co.kr/policy/) "상미당 뉴스룸이 직접 제작한 기사와 이미지는 누구나 자유롭게 사용할 수 있습니다", 조건은 출처·링크 '
                    '표기, 임의 변경·가공 금지, 상업적 목적 사용 금지 → 제목은 내부 추출·관리자 근거로만 30일 보관, 사용자 화면은 매체명·날짜·원문 '
                    '링크만, LLM에는 제목 미전송. 피드 10건(약 5일치), 월 약 54건, 대부분 파리바게뜨·삼립·던킨·배스킨라빈스 신제품. 2026-12-08 조사: '
                    '놓친 유행 음식 가운데 초코쫀득츄러스의 출시 보도자료(2026-09-02)를 출시 당일 게시한 유일한 허용 출처. 자사 매체라 모든 항목을 '
                    '홍보(promo=1)로 저장: 이름 발견과 첫 관측 시각에만 쓰고, 독립 언급·출처·매체 수, 언급 추세, 승인 관문에는 넣지 않음.',
        'checked': '2026-12-08'},
    'google_news_rss': {
        'name': 'Google 뉴스 검색 RSS', 'kind': 'discovery', 'status': 'BLOCKED_POLICY', 'feeds': {},
        'operations': [],
        'evidence': 'news.google.com/robots.txt: User-agent * "Disallow: /"이고 /rss는 Allow 목록에 없음. Google 서비스 약관(2026-07-30) '
                    '"robots.txt 등 기계 판독 지침을 위반하는 자동화된 방식의 콘텐츠 접근" 금지. 경쟁 서비스가 쓴다는 사실은 허용 근거가 아님.',
        'checked': '2026-12-07'},
    'google_trends_rss': {
        'name': 'Google 트렌드 급상승 RSS (기존 수집)', 'kind': 'discovery', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['extract_terms', 'count_mentions'],
        'evidence': '기존 수집기(rss-existing-v1)가 저장한 검색어·뉴스 제목을 추가 요청 없이 읽기만 함. trends.google.com/robots.txt는 '
                    '/trending/rss를 금지하지 않음.', 'checked': '2026-12-07'},
    'trends_explore_related': {
        'name': 'Google 트렌드 탐색 연관·급상승 검색어 (gt_store 읽기)', 'kind': 'discovery', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['extract_terms', 'count_mentions'],
        'evidence': 'Explore 수집·저장은 gt_* 파이프라인(병행 세션) 한 곳에서만 함. 발견 엔진은 gt_store.related()가 돌려주는 연관·급상승 검색어 '
                    '문자열을 추가 요청 없이 읽기만 하며, 정책상 ACTIVE인 수집 방식(현재 관리자 수동 CSV, 승인 후 공식 API)의 배치만 읽음. '
                    '검색 관심도 값은 발견 근거 건수에 넣지 않고 별도 검색 성장 지표로만 씀. 출처 표기 "Data source: Google Trends".',
        'checked': '2026-12-07'},
    'instagram_cotag': {
        'name': 'Instagram 공동 해시태그 (기존 수집)', 'kind': 'discovery', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['extract_terms', 'count_mentions'],
        'evidence': '기존 수집(해시태그 예산 7일 28개)의 캡션 해시태그만 30일 캡션 보존 기간 안에서 읽음. 캡션 본문은 추출에 쓰지 않음. '
                    '근거 행은 캡션 만료와 함께 만료.', 'retention_days': 30, 'checked': '2026-12-07'},
    'foodsafety_reports': {
        'name': '식품안전나라 신규 품목제조보고 (기존 수집)', 'kind': 'discovery', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['extract_terms', 'market_signal'],
        'evidence': '공공데이터. 기존 하루 1회 CHNG_DT 증분 조회 결과 파일을 읽음(추가 요청 없음). 신고 ≠ 유행: 제품화 신호로만 사용.',
        'checked': '2026-12-07'},
    'youtube': {
        'name': 'YouTube Data API (기존)', 'kind': 'tracking', 'status': 'BLOCKED_POLICY', 'feeds': {}, 'operations': [],
        'evidence': '기존 정책 youtube-existing-v1: 영상별 표시만, 음식 지표·합산·순위·학습 금지, 29일 보존.', 'checked': '2026-12-07'},
    'naver_search': {
        'name': 'NAVER 검색·데이터랩 (기존)', 'kind': 'tracking', 'status': 'BLOCKED_POLICY', 'feeds': {}, 'operations': [],
        'evidence': 'API HUB 약관 7.3③ 무단 저장·가공 금지. 즉석 조회만 하고 저장·추출·점수에 쓰지 않음. 자동 추적은 소유자 결정으로 중지.',
        'checked': '2026-12-07'},
    'gdelt_doc': {
        'name': 'GDELT DOC 2.0 API', 'kind': 'backfill', 'status': 'UNSUITABLE', 'feeds': {}, 'operations': [],
        'evidence': '2026-12-07 검증(병행 세션): 한글 키워드(두쫀쿠·버터떡·탕후루·피자설기, sourcelang:korean 포함)는 30/90/365일 모두 빈 응답, '
                    '약과는 "keyword too short". 기계 번역된 영문 본문만 검색되어 한국어 매체가 잡히지 않음. 영문 키워드도 하루 최대 2건 수준이고 '
                    '다른 음식(일본 버터모찌 등)이 섞임. 123회 중 96회 HTTP 429 후 IP 제한 지속. 운영 수집원으로 쓰지 않음.',
        'checked': '2026-12-07'},
    'trends_explore_trendspyg': {
        'name': 'Google Trends Explore (trendspyg)', 'kind': 'backfill', 'status': 'BLOCKED_POLICY', 'feeds': {},
        'operations': [],
        'evidence': 'trendspyg 1.9.0(MIT) 코드 확인(2026-12-07): HTTP 엔진은 Python 요청에 데스크톱 Chrome User-Agent를 붙이고, '
                    '브라우저 엔진은 AutomationControlled 비활성·enable-automation 스위치 제거로 자동화 흔적을 숨김. 둘 다 금지된 '
                    '"브라우저 식별 위장"이라 사용하지 않음(selenium 필수 의존성도 서버 이미지에 넣지 않음). 같은 비공개 엔드포인트'
                    '(/trends/api/explore, robots.txt상 금지 아님)를 정직한 User-Agent로 부르는 자체 클라이언트는 비공식 출처라 소유자 '
                    '승인 전에는 만들거나 호출하지 않음. 공식 경로: Trends API 알파 신청, 관리자 수동 CSV.',
        'checked': '2026-12-07'},
    'trends_explore_manual': {
        'name': 'Google Trends Explore 수동 CSV (관리자 업로드)', 'kind': 'backfill', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['store_series'],
        'evidence': 'Google Trends 공식 화면의 내보내기 파일. Trends 도움말: 서비스 약관 범위에서 사용, "Data source: Google Trends" 출처 표시.',
        'checked': '2026-12-07'},
    'trends_api_official': {
        'name': 'Google Trends API (공식, 알파)', 'kind': 'backfill', 'status': 'NOT_CONFIGURED', 'feeds': {}, 'operations': [],
        'evidence': 'developers.google.com/search/apis/trends: 알파 테스터 신청서로만 접근. 소유자 신청 필요.', 'checked': '2026-12-07'},
    'trends_explore_direct_http': {
        'name': 'Google Trends Explore 내부 위젯 API 직접 호출(/trends/api/*)', 'kind': 'backfill', 'status': 'BLOCKED_POLICY', 'feeds': {},
        'operations': [],
        'evidence': 'trends.google.com/robots.txt(2026-12-07): User-agent * 에 Disallow /explore? 와 /trends/explore? 만 있고 '
                    '/trends/api/는 적혀 있지 않음. 그러나 공개 문서가 없는 화면용 내부 엔드포인트이고 Google은 같은 데이터의 공식 '
                    'API(알파)를 따로 운영함. 허용 여부가 불명확하므로 실제 요청을 하지 않음(요청 코드 없음). 소유자 승인과 Google의 '
                    '명시적 허용이 확인되면 다시 검토.', 'checked': '2026-12-07'},
    'trends_explore_browser': {
        'name': 'Google Trends Explore 화면 브라우저 자동화(Playwright·Selenium·확장 프로그램)', 'kind': 'backfill',
        'status': 'BLOCKED_POLICY', 'feeds': {}, 'operations': [],
        'evidence': 'trends.google.com/robots.txt: User-agent * Disallow /explore?, /trends/explore? → 조회 조건이 붙은 Explore 화면의 '
                    '자동 접근 금지. Google 서비스 약관 "robots.txt 등 기계 판독 지침을 위반하는 자동화된 방식의 콘텐츠 접근" 금지. '
                    'google-trends-browser-fetch의 Playwright 경로(자동화 표식 숨김, 로그인 세션 재사용 포함)는 가져오지 않음.',
        'checked': '2026-12-07'},
    'public_food_lexicon': {
        'name': '공공 식품 사전(공공데이터포털 파일데이터, 서비스키 불필요)', 'kind': 'lexicon', 'status': 'ACTIVE', 'feeds': {},
        'operations': ['load_files'],
        'evidence': '2026-12-07 확인: 식약처 전국통합식품영양성분정보 표준데이터(음식 15100070·가공식품 15100066·원재료성 15100065), 한식진흥원 '
                    '한식메뉴 외국어표기 800선(15129784), 한국국제교류재단 한국음식정보(15044203) 모두 로그인·키 없이 포털 다운로드 버튼으로 받는 '
                    '파일이며 이용허락범위 "제한 없음". 운영자가 받은 파일을 서버에서 lexicon_loader로 적재(추가만, 외부 요청 없음). 포털의 내부 '
                    '다운로드 호출을 자동화하지 않음. OpenAPI(15127578)는 키가 필요해 쓰지 않음. 사전은 보조 신호: 일치해도 유행이 아니고 '
                    '없어도 후보에서 빠지지 않음.', 'checked': '2026-12-07'},
    'mukping': {
        'name': '먹핑(trendplace.co.kr) 공개 순위', 'kind': 'reference', 'status': 'REFERENCE_ONLY', 'feeds': {}, 'operations': [],
        'evidence': '비교 검증용으로 공개 화면만 사람이 확인. 상시 수집원으로 쓰지 않음. 인용 시 출처 표기.', 'checked': '2026-12-07'},
}


# What may be sent to the external LLM (request 2 §11), checked by llm_judge before every request (2026-12-07 review):
#   TERM_AND_FEATURES  the locally extracted name and this service's own counts and cue-word matches; no headline text
#   QUERY_STRINGS      trending query strings (Google Trends attribution kept); the feed's news titles are not sent
#   TERM_AND_COUNTS    public product-report names and counts
#   NONE               nothing, not even a derived name or count
LLM_TRANSFER = {
    'press_kfoodtimes': ('TERM_AND_FEATURES', '저작권보호정책 제2조 "승낙 없이 ... 전송, 배포" 금지, 이용약관 제10조 제3자 이용 금지 → 기사 제목은 '
                                              '외부로 보내지 않고 로컬에서 추출한 음식명과 자체 집계만 보냄. 제목 전송은 언론사 승낙 후 운영자 스위치.'),
    'press_thinkfood': ('TERM_AND_FEATURES', '저작권보호정책 §2.2 "승낙 없이 복제, 출판, 전송" 금지 → 제목 미전송, 추출 음식명·자체 집계만.'),
    'press_foodnews': ('TERM_AND_FEATURES', '기존 두 매체와 같은 저작권 조항(승낙 없는 전송 금지) → 제목 미전송, 추출 음식명·자체 집계만.'),
    'press_foodtoday': ('TERM_AND_FEATURES', '"무단복제 … 제재" → 제목 미전송, 추출 음식명·자체 집계만.'),
    'press_foodicon': ('TERM_AND_FEATURES', '"무단 전재와 복사, 배포 금지" → 제목 미전송, 추출 음식명·자체 집계만.'),
    'press_foodbank': ('TERM_AND_FEATURES', '"무단 전재와 복사, 배포 금지" → 제목 미전송, 추출 음식명·자체 집계만.'),
    'press_smdnewsroom': ('TERM_AND_FEATURES', '운영정책 "임의 변경·가공 금지, 상업적 목적 사용 금지" → 제목 미전송, 추출 음식명·자체 집계만.'),
    'google_trends_rss': ('QUERY_STRINGS', 'Trends 도움말 "Google Trends 정보는 Google 서비스 약관에 따라 사용 가능, 출처 표기" → 급상승 검색어 '
                                           '문자열만. 피드 안의 언론사 뉴스 제목은 제3자 콘텐츠라 보내지 않음.'),
    'foodsafety_reports': ('TERM_AND_COUNTS', '식품안전나라 공공데이터(품목제조보고)의 제품명·건수·식품유형만.'),
    'trends_explore_related': ('QUERY_STRINGS', 'Trends 도움말 "Google Trends 정보는 Google 서비스 약관에 따라 사용 가능, 출처 표기" → 연관·급상승 '
                                                '검색어 문자열만(급상승 RSS와 같은 근거, 병행 세션과 합의 2026-12-07).'),
    'instagram_cotag': ('NONE', 'Meta Platform Terms §3.c·§5.a: 파생 데이터도 Platform Data, 서면 처리위탁 계약 없는 제3자 제공 불가 → '
                                'Instagram에서만 나온 이름·건수·캡션은 보내지 않음(다른 출처에서 독립적으로 나온 같은 이름만 그 출처 자격으로 전송).'),
    'youtube': ('NONE', 'YouTube API 개발자 정책 III.E.4 파생 데이터 금지.'),
    'naver_search': ('NONE', 'NAVER 검색 API 약관 §2.3 "데이터를 AI에 입력하거나 학습, 개선, 평가 ... 활용하는 행위" 금지.'),
    'naver_datalab': ('NONE', 'NAVER 응답 저장·가공·제3자 제공 금지(일반 약관 7.3③).'),
}


def llm_transfer(source, environ=None):
    """The transfer level for one source; an owner switch can allow press titles only after the publisher's permission."""
    env = os.environ if environ is None else environ
    level = LLM_TRANSFER.get(source, ('NONE', ''))[0]
    if level == 'TERM_AND_FEATURES' and source.startswith('press_') and source in {s.strip() for s in env.get('TREND_LLM_PRESS_TITLES_PERMITTED', '').split(',') if s.strip()}:
        return 'TITLE'
    return level


# Every press feed in the registry (whatever its current status, so stored history keeps being read after a switch-off).
PRESS_SOURCES = tuple(k for k, e in SOURCES.items() if k.startswith('press_') and e.get('feeds'))
# The fixed two-paper panel of the approved-food press series (trend_scoring.FoodScorer): its day counts stay comparable
# over time; feeds added later count as discovery evidence and diffusion, never as a change of that series' unit.
PRESS_PANEL = ('press_kfoodtimes', 'press_thinkfood')


def status(source, environ=None):
    """Effective status: an operator switch can turn an ACTIVE source off; nothing here turns a blocked or pending one on."""
    env = os.environ if environ is None else environ
    entry = SOURCES[source]
    disabled = {s.strip() for s in env.get('TREND_DISABLED_SOURCES', '').split(',') if s.strip()}
    if source in disabled and entry['status'] == 'ACTIVE':
        return 'DISABLED_BY_OPERATOR'
    return entry['status']


def require(source, operation, environ=None):
    entry = SOURCES.get(source)
    if entry is None:
        raise PolicyBlocked(source, operation, 'UNKNOWN', '등록되지 않은 출처')
    state = status(source, environ)
    if state != 'ACTIVE' or operation not in entry.get('operations', []):
        raise PolicyBlocked(source, operation, state, entry.get('evidence', ''))
    return entry


def allowed(source, operation, environ=None):
    try:
        require(source, operation, environ)
        return True
    except PolicyBlocked:
        return False


def summary(environ=None):
    """Public description of every source for the admin screen and the reports (no credential is involved)."""
    out = []
    for code, entry in SOURCES.items():
        out.append({'source_code': code, 'name': entry['name'], 'kind': entry['kind'], 'status': status(code, environ),
                    'operations': entry.get('operations', []), 'stored_fields': entry.get('stored_fields'),
                    'title_retention_days': entry.get('title_retention_days'), 'public_display': entry.get('public_display'),
                    'daily_requests': entry.get('daily_requests'), 'interval_seconds': entry.get('interval_seconds'),
                    'evidence': entry['evidence'], 'checked': entry['checked'],
                    'llm_transfer': llm_transfer(code, environ), 'llm_transfer_basis': LLM_TRANSFER.get(code, ('NONE', ''))[1]})
    return {'policy_version': POLICY_VERSION, 'sources': out}
