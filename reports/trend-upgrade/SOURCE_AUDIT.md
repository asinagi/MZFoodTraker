# 수집원 감사 — 신규 음식 발견·과거 추세 확보용 출처

작성 2026-12-07 · 대상: MZFoodTraker 운영자·개발자 · 근거 코드: `food_trends/source_policy.py`(정책 버전 `trend-source-policy-v1`)

## 1. 원칙
- 출처별 허용 여부는 코드에 적힌 검토 결과(`SOURCES`)로만 정합니다. 워커는 요청과 사용 직전에 `source_policy.require(출처, 작업)`를 호출하고, 허용되지 않으면 `PolicyBlocked`로 멈춥니다.
- 경쟁 서비스가 같은 출처를 쓴다는 사실은 허용 근거로 쓰지 않았습니다(먹핑의 Google 뉴스 RSS 사용이 그 예입니다).
- 외부 요청은 GCP 서버의 trend 컨테이너만 보냅니다. 로컬에는 수집 스위치(`TREND_COLLECT_ENABLED`)를 켜지 않으며, 기존 로컬 수집 차단 표식도 그대로입니다.
- 모든 요청은 정직한 User-Agent 하나(`MZFoodTraker/1.0 (food trend research; RSS reader; +서비스 주소)`)를 씁니다. 프록시·IP 교체·CAPTCHA 해결·브라우저 위장은 어떤 출처에도 쓰지 않습니다.

## 2. 출처별 판정
| 출처 | 용도 | 상태 | 근거(2026-12-07 확인) | 허용 작업 |
|---|---|---|---|---|
| 한국외식신문 RSS | 발견 | **ACTIVE** | 공식 RSS 목록 제공, robots.txt는 /admin/만 금지. 저작권 정책 제2조(승낙 없는 복제·배포·전송 금지) → 제목은 내부 추출·관리자 근거로만 30일 보관, 사용자 화면은 매체명·날짜·링크만 | 수집, 메타데이터 저장, 이름 추출, 언급 집계 |
| 식품음료신문 RSS(전체·신제품) | 발견 | **ACTIVE** | RSS 안내문이 수집 이용을 안내, robots.txt는 /admin/만 금지. 이용약관 제7조 상업적 다수 배포 금지 → 위와 같은 보관·표시 제한 | 위와 같음 |
| 식품외식경제 RSS | 발견 | UNREACHABLE | 인증서 이름 불일치, RSS 안내 페이지가 외부 오류 페이지로 이동. 공식 경로를 확인하지 못함 | 없음 |
| Google 트렌드 급상승 RSS(기존 수집) | 발견 | **ACTIVE** | 기존 수집기가 저장한 검색어·뉴스 제목을 추가 요청 없이 읽기만 함 | 이름 추출, 언급 집계 |
| Instagram 공동 해시태그(기존 수집) | 발견 | **ACTIVE** | 기존 해시태그 예산(7일 28개)·토큰 제한 그대로. 캡션 해시태그만 30일 보존 기간 안에서 읽고, 근거 행은 캡션 만료와 함께 만료 | 이름 추출, 언급 집계 |
| 식품안전나라 품목제조보고(기존 수집) | 발견·시장 신호 | **ACTIVE** | 공공데이터, 기존 하루 1회 증분 조회 결과 파일만 읽음. 신고는 유행이 아니므로 제품화 신호로만 씀 | 이름 추출, 시장 확장 점수 |
| Google 뉴스 검색 RSS | 발견 | BLOCKED_POLICY | news.google.com/robots.txt가 `Disallow: /`이고 /rss는 허용 목록에 없음. Google 약관이 기계 판독 지침을 어기는 자동 접근을 금지 | 없음 |
| YouTube Data API(기존) | 추적 | BLOCKED_POLICY(발견·점수용) | 기존 정책: 영상별 표시만, 합산·순위·학습 금지, 29일 보존 | 없음 |
| NAVER 검색·데이터랩(기존) | 추적 | BLOCKED_POLICY(발견·점수용) | 응답 저장·가공 금지. 즉석 조회만 유지, 데이터랩 자동 추적은 소유자 결정으로 계속 중지 | 없음 |
| GDELT DOC 2.0 | 백필 | UNSUITABLE | 한국어 키워드가 빈 응답, 영문은 다른 음식이 섞임, 123회 중 96회 HTTP 429 | 없음 |
| Google Trends Explore(trendspyg) | 백필 | BLOCKED_POLICY | 라이브러리 두 엔진 모두 신원 위장(HTTP 엔진: Python 요청에 데스크톱 Chrome User-Agent, 브라우저 엔진: 자동화 흔적 숨김). 자세한 내용은 TRENDSPYG_INTEGRATION.md | 없음 |
| Google Trends Explore 수동 CSV | 백필 | **ACTIVE**(경로만. 12-07 운영 업로드 0건) | Google Trends 공식 화면의 내보내기 파일을 관리자가 올림. 출처 표기 "Data source: Google Trends" | 시계열 저장 |
| Google Trends API(공식, 알파) | 백필 | NOT_CONFIGURED | 알파 테스터 신청서로만 접근. 소유자 신청 필요 | 없음 |
| 식약처 식품영양성분DB OpenAPI | 사전 | NOT_CONFIGURED | data.go.kr 서비스키 필요. 키가 없어 공공 식품명 사전은 비어 있음(운영 `tr_lexicon` 0행, 12-07 감사). 판별은 코드에 든 정리된 어휘(`food_lexicon.py`)와 LLM으로 하고, 식품안전나라 신규 품목 근거에는 식품유형이 특징으로 붙음(사전 아님) | 없음 |
| 먹핑 공개 순위 | 참고 | REFERENCE_ONLY | 비교 검증용 공개 화면만 사람이 확인, 상시 수집 안 함 | 없음 |

## 3. 요청 예산(워커 자체 상한)
| 출처 | 주기 | 하루 요청 상한 | 같은 호스트 최소 간격 | 저장 필드 | 저장하지 않는 것 |
|---|---|---|---|---|---|
| 한국외식신문 RSS | 2시간 | 24 | 10초 | 제목, 링크, 발행 시각, 기자 | 기사 앞부분(description), 본문 |
| 식품음료신문 RSS | 2시간 | 30 | 10초 | 위와 같음 | 위와 같음 |

조건부 요청(ETag·Last-Modified)을 쓰고, 실패하면 기록만 남긴 뒤 다음 주기에 다시 시도합니다(재시도 폭주 없음). 한 출처가 실패해도 다른 단계와 기존 서비스는 계속 돕니다(테스트 `test_one_failing_step_does_not_stop_the_others`).

## 4. LLM 전송 등급
LLM에 무엇을 보낼 수 있는지는 같은 파일의 `LLM_TRANSFER`가 정합니다. 기본값과 근거는 LLM_DATA_POLICY.md에 있습니다. 요약하면 다음과 같습니다.
- 전문지 기사: 로컬에서 뽑은 음식명과 자체 집계만 보냅니다. 제목은 보내지 않습니다.
- Google 트렌드: 급상승 검색어 문자열만 보냅니다.
- 식품안전나라: 제품명·건수·식품유형만 보냅니다.
- Instagram·YouTube·NAVER: 아무것도 보내지 않습니다.

## 5. 남은 결정(소유자)
- Google Trends API 알파 신청: 자동 과거 추세 확보의 유일한 공식 경로입니다.
- 비공식 Explore 엔드포인트 사용 여부: 위장 없는 자체 클라이언트를 만들지 결정해야 합니다. 승인 전에는 만들지도 호출하지도 않습니다.
- 전문지 제목을 LLM에 보내는 것: 언론사 승낙이 있어야 하며, 승낙 후 `TREND_LLM_PRESS_TITLES_PERMITTED`에 출처 코드를 넣습니다.
- data.go.kr 식품영양성분DB 서비스키 발급.
