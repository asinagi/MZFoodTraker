# 데이터 카탈로그 (2026-12-03)

수치 기준: 운영 Oracle `MZ_APP`(GCP) 읽기 전용 감사 **2026-12-02T16:32:42Z** ([data_audit.json](gcp/server-audit-20261202T163233Z/data_audit.json)), 서버 상태 17:29Z, 일일 원장. 표기: **[원천]** 제공자가 돌려준 레코드·보낸 요청, **[DB]** 저장된 행, **[파일]** JSON 파일. `legacy_unknown`은 2026-11-07 SQLite→Oracle 이전 때 옮긴 이전 수집분, `live_api`는 Oracle 운영 이후 실제 수집분이다.

## 1. 저장 방식 구분

| 저장 방식 | 데이터 |
| --- | --- |
| **Oracle 저장** (`MZ_APP`) | Google Trends RSS, Instagram 해시태그 게시물, YouTube 영상 메타데이터, 음식 등록부·후보·검수 이력, 추적·실행·할당량 기록, 음식별 관측 지표 |
| **JSON 파일 저장** (`/data/foodsafety/by_food/<FOOD_ID>.json`) | 식품안전나라 음식별 신고 제품 요약(건수·월별·원재료 빈도·최근 제품) |
| **실시간 조회만(저장 안 함)** | NAVER DataLab 검색어 트렌드(상세 화면 버튼), NAVER 뉴스·블로그·카페 검색(관리자 후보 확인 버튼). 저장하는 것은 하루 호출 횟수뿐 |

## 2. 데이터셋별

### 2.1 Google 트렌드 RSS (한국 급상승 검색어)

| 항목 | 내용 |
| --- | --- |
| 제공 | Google Trends, 공개 RSS 피드 |
| URL | `https://trends.google.com/trending/rss?geo=KR` (`food_trends/collector.py`) |
| 수집 방식 | 30분마다 1회 GET, 인증 없음 (`food_trends/oracle_rss.py`) |
| 원천 형식 | RSS 2.0 XML (`ht:` 확장) |
| 주요 원본 필드 | `title`(검색어), `ht:approx_traffic`, `pubDate`, `ht:news_item`(제목·요약·URL·언론사) → 정규화 필드 `keyword`, `traffic`, `published_at`, `published_raw`, `news[]`, `related_queries` |
| 수집 시작 | 2026-10-13(이전 SQLite 수집, 370건 이전), Oracle 운영 2026-11-07 23:26Z |
| 호출 한도 | 공식 한도 없음(공개 피드). 자체 주기 30분 |
| 약관·저장 | Google 서비스 약관. 항목 원본·회차 관측 보관, 별도 보존 기한 없음(정책 `rss-existing-v1`) |
| 누적 수집 [원천] | 실행 66회 모두 성공, 항목 660건(회당 10건) |
| 저장 [DB] | 고유 항목 232(+이전 370) = `source_items` 602, 회차 관측 `rss_observations` 660, 분류 `rss_classifications` 602, 스냅숏 1,148 |
| 보존 | 기한 없음 |
| 테이블 | `rss_runs`, `rss_observations`, `rss_classifications`, `rss_classification_history`, `source_items`, `source_contents`, `item_snapshots`, `run_items`, `quality_results`, `metric_observations`(항목별 `rss.approx_traffic`) |
| 화면 | 상세 "출처별 관측 기록"의 Google 트렌드 RSS 막대(음식 별칭이 검색어·뉴스 제목에 그대로 나온 항목 수), 관리자 RSS 목록, 신규 후보(분류 REVIEW) |

### 2.2 Instagram Graph API (해시태그 검색)

| 항목 | 내용 |
| --- | --- |
| 제공 | Meta, Instagram Graph API (비즈니스 계정) |
| URL | `https://graph.facebook.com/{version}/ig_hashtag_search`, `/{hashtag-id}/recent_media` (`food_trends/instagram_graph.py`) |
| 수집 방식 | 승인 음식의 해시태그를 1시간마다, 음식당 최대 3쪽 |
| 원천 형식 | JSON |
| 주요 원본 필드 | `id`, `caption`, `timestamp`, `media_type`, `permalink` → 정규화 `id`, `caption`, `caption_tags[]`, `published_at`, `media_type`, `permalink`, `source` |
| 수집 시작 | 2026-10-26(이전 185건), Oracle 운영 2026-11-07 23:26Z, 자동 수집 2026-12-01 |
| 호출 한도 | 7일간 고유 해시태그 30개(제공자). 자체 한도 28개, 현재 창(12-01 06:45Z~12-08) 5/28 사용 |
| 약관·저장 | Meta 플랫폼 약관. 캡션 30일 후 비움(`INSTAGRAM_CAPTION_RETENTION_DAYS=30`), 응답 원본 캐시 없음 |
| 누적 수집 [원천] | HTTP 200 795회(응답 상태 기록 없는 시도 2회), 응답 레코드 6,029 |
| 저장 [DB] | 적재 실행 166회(완전 33·쪽수 상한 133), 적재 레코드 5,051 → 고유 게시물 394(+이전 185) = 579. 캡션 비운 이전 게시물 184 |
| 보존 | 캡션 30일, 연결(`food_mentions`)·지표는 근거 만료와 함께 EXPIRED |
| 테이블 | `source_items`, `source_contents`, `item_snapshots`, `run_items`, `item_query_matches`, `food_mentions`, `metric_observations`(`instagram.observed_posts`), `quality_results`, 실행·할당량 테이블 |
| 화면 | 홈 "지금 뜨는 음식"(Instagram 7일 순위 또는 최근 관측 목록), 상세 Instagram 막대·요약, 신규 음식 발견 |

### 2.3 YouTube Data API v3

| 항목 | 내용 |
| --- | --- |
| 제공 | Google, YouTube Data API v3 |
| URL | `https://www.googleapis.com/youtube/v3/search`, `/videos` (`food_trends/youtube.py`) |
| 수집 방식 | 승인 음식 검색어를 6시간마다, 1쪽 |
| 원천 형식 | JSON |
| 주요 원본 필드 | `id.videoId`, `snippet.title/description/channelId/channelTitle/publishedAt/thumbnails`, `statistics.viewCount/likeCount/commentCount`, `contentDetails.duration`, `status.privacyStatus` → 정규화 `video_id`, `title`, `description`, `channel_id`, `channel_title`, `published_at`, `thumbnail_url`, `view_count`, `like_count`, `comment_count`, `duration`, `privacy_status` |
| 수집 시작 | Oracle 운영 2026-11-07 23:26Z |
| 호출 한도 | 하루 10,000 단위(search 100·videos 1). 자체 한도 하루 검색 40회, 오늘 5/40 |
| 약관·저장 | YouTube API 서비스 약관: 통계 캐시 30일 이내 → 29일 보존(`youtube-existing-v1`). 음식 지표로 쓰지 않음(영상별 표시만, 합산·순위 금지) |
| 누적 수집 [원천] | HTTP 200 76회, 응답 레코드 3,522 |
| 저장 [DB] | 적재 실행 38회(완전 13·상한 25), 적재 레코드 1,761 → 고유 영상 705, 스냅숏 1,393 |
| 보존 | 29일 |
| 테이블 | `source_items`, `source_contents`, `item_snapshots`, `run_items`, `item_query_matches`, `quality_results` (지표 테이블에는 저장 금지) |
| 화면 | 상세 "최근 YouTube 영상"(영상별 조회수·좋아요 그대로, 약관·개인정보 링크) |

### 2.4 NAVER DataLab 검색어 트렌드 (API HUB)

| 항목 | 내용 |
| --- | --- |
| 제공 | NAVER Cloud API HUB, 데이터랩 검색어 트렌드 |
| URL | `https://naverapihub.apigw.ntruss.com/search-trend/v1/search` (`food_trends/naver_datalab.py`) |
| 수집 방식 | **저장 수집 없음.** 상세 화면에서 사용자가 누를 때만 1회 조회(10초 재요청 금지), 자동 추적 대상은 소유자 결정으로 PAUSED(2026-12-01) |
| 원천 형식 | JSON (`results[].data[].{period, ratio}`) |
| 호출 한도 | API HUB 월 50,000회(한시적 무료). 자체 하루 100회 |
| 약관·저장 | API HUB 약관 7.3③: 무단 저장(캐시 포함)·가공 금지. 요청마다 기간 최댓값=100으로 다시 매기는 상대값이라 누적 비교 불가. **스키마가 저장을 막음**(`metric_observations.source_code` 제약) |
| 누적 [원천] | 자동 수집 시절 HTTP 200 2회(저장 0). 즉석 조회는 일일 원장에 횟수만 |
| 화면 | 상세 "NAVER 검색어 트렌드" 버튼(7/30/90일, 응답 그대로 그래프) |

### 2.5 NAVER 검색 — 뉴스·블로그·카페 (API HUB)

| 항목 | 내용 |
| --- | --- |
| URL | `https://naverapihub.apigw.ntruss.com/search/v1/{news,blog,cafearticle}` (`food_trends/naver_search.py`) |
| 수집 방식 | **저장 없음.** 관리자가 후보를 검토할 때 "NAVER 뉴스·블로그·카페 확인"을 누르면 3회 조회, 총건수와 앞 3건을 그대로 보여 주고 버림 |
| 원천 형식·필드 | JSON `total`, `items[].{title, link, description, pubDate/postdate, bloggername/cafename}` |
| 한도 | 검색 API 하루 25,000회. 자체 하루 100회 |
| 약관 | API HUB 약관 7.3③, 검색 약관 2.1(결과 변경 금지) → 본문에서 음식명을 뽑아 저장하는 발견 수집원으로 쓰지 않음 |
| 확인 | 2026-12-01·02 실제 호출 HTTP 200(뉴스 21,976건, 블로그 899,683건, 카페 116,761건) |
| 화면 | 관리자 후보 카드 |

### 2.6 식품안전나라 OpenAPI (I1250 품목제조보고, C002 원재료)

| 항목 | 내용 |
| --- | --- |
| 제공 | 식품의약품안전처 식품안전나라 |
| URL | `https://openapi.foodsafetykorea.go.kr/api/{key}/{I1250,C002}/json/{start}/{end}/PRDLST_NM=...` (`food_trends/foodsafety.py`), 신규 신고 발견은 `CHNG_DT=YYYYMMDD` 증분 조회 (`food_trends/foodsafety_discovery.py`) |
| 수집 방식 | 승인 음식마다 하루 1회 대표명·별칭으로 조회(음식당 최대 1,000행), 신규 신고 발견 하루 1회(약 3회 호출) |
| 원천 형식 | JSON (`I1250.row[]`, `C002.row[]`) |
| 주요 원본 필드 | I1250 `PRDLST_REPORT_NO`(품목보고번호), `PRDLST_NM`, `BSSH_NM`(제조사), `PRDLST_DCNM`(식품유형), `PRMS_DT`(허가일), `LAST_UPDT_DTM`, `CHNG_DT`; C002 `PRDLST_REPORT_NO`, `RAWMTRL_NM`(원재료) |
| 수집 시작 | 2026-12-01(두쫀쿠 실측 시험), 자동 일일 갱신 2026-12-01부터 |
| 호출 한도 | 공식 일일 한도 별도 안내 없음. 자체 하루 50회(원장 `foodsafety-daily.json`) |
| 약관·저장 | 공공데이터. 신고 제품 수는 판매량·생산량이 아님. 요약 JSON 파일로 보관 |
| 실제 저장 [파일] | 음식 5개, 2026-12-02 01:20~01:21Z 갱신: 두쫀쿠 42건, 버터떡 168, 탕후루 141, 피자설기 76, 약과 1,000(조회 상한 → "1000건 이상" 표시). 원재료 기재 비율 100% |
| 신규 신고 발견 [원천] | 2026-12-02 16:31Z: 최근 7일 변경 2,733행 중 신규 신고 992건, 요청 3회 |
| 테이블 | DB 없음(파일). 앱 API `public-supply`가 파일을 읽음 |
| 화면 | 상세 "공공데이터 신고 제품"(건수, 월별 신고, 자주 기재된 원재료, 최근 신고 제품), 관리자 "식품안전나라 신규 신고 음식명" |

## 3. 전체 저장 규모 (2026-12-02, 배포 세션 측정)

- DB 52개 테이블, 행 수·저장공간은 [gcp/REPORT.md](gcp/REPORT.md)와 `gcp/server-audit-*/db.json`. 12-02 02:22Z 백업 기준 69,830행(복구 훈련에서 완전 일치).
- Oracle 볼륨 4.656 GB(데이터 파일 포함), 서버 디스크 19/96 GB.
