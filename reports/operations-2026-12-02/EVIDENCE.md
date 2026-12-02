# MZFoodTraker 운영 실증 데이터

- 생성: 2026-12-02T02:22:43+00:00 (기준 시간대 Asia/Seoul)
- 집계 기간: 2026-12-01 ~ 2026-12-02 (2일, 기록이 있는 날만)
- 표기: **[실측·원천]** 제공자가 돌려준 레코드·보낸 요청, **[실측·DB]** 파이프라인이 저장한 내부 행, **[계산]** 실측값의 산술. 추정치는 쓰지 않습니다.

## 1. 데이터 출처, 형식, 수집 방법

| 출처 | 형식 | 수집 방법 | 정책 |
| --- | --- | --- | --- |
| Google Trends RSS | 공개 RSS 2.0 XML (한국 급상승 검색어) | 30분마다 1회 요청, 항목 원본·회차 관측 보존, 규칙 기반 FOOD/REVIEW/NON_FOOD 분류 | 공개 피드, 인증 없음 |
| Instagram Graph API | JSON (해시태그 검색 → 최근 게시물) | 승인 음식의 해시태그를 1시간마다, 음식당 최대 3페이지 | 7일간 신규 해시태그 28개 이하(제공자 한도 30), 캡션 30일 보관 |
| YouTube Data API v3 | JSON (search + videos) | 승인 음식 검색어를 6시간마다, 하루 검색 40회 이하 | 영상 메타데이터만 보관, 음식 관측 지표로 쓰지 않음(정책상 비활성) |
| NAVER DataLab 검색어 트렌드 | JSON (상대 검색 지수) | 상세 화면에서 사용자가 누를 때만 조회(하루 100회 이하) | 응답·지수를 저장하지 않음(스키마 제약으로 차단) |
| 식품안전나라 OpenAPI (I1250·C002) | JSON (품목제조보고·원재료) | 승인 음식마다 하루 1회 갱신(하루 50회 이하) | 음식별 신고 제품 기록 파일로 보관 |

## 2. 수집 규모 (기간 합계)

| 출처 | 요청 [실측·원천] | 성공 요청 | 원천 레코드 [실측·원천] | 저장 후보 [실측·DB] | 신규 고유 항목 [실측·DB] | 중복 제거 [계산] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Google Trends RSS | 37 | 37 (100.0%) | 370 | 370 | 140 | 230 (62.2%) |
| Instagram Graph API | 458 | 456 (99.6%) | 3012 | 3012 | 238 | 2774 (92.1%) |
| YouTube Data API v3 | 54 | 54 (100.0%) | 1257 | 1257 | 586 | 671 (53.4%) |
| NAVER DataLab 검색어 트렌드 | 1 | 1 (100.0%) | 1 | 0 | 0 | — |

- NAVER 응답은 저장하지 않으므로 저장 행이 0입니다(정책). 식품안전나라는 DB가 아니라 음식별 기록 파일입니다: 현재 5개 음식 기록.
- 원천 레코드는 반복 수집 때마다 같은 게시물·영상이 다시 돌아오므로, 신규 고유 항목과의 차이가 중복 제거량입니다.

## 3. 정제 전후 변화

| 출처 | 원천 레코드 [실측·원천] | 검증 통과·저장 [실측·DB] | 검증 탈락 [실측·DB] |
| --- | ---: | ---: | ---: |
| Google Trends RSS | 370 | 370 | 0 |
| Instagram Graph API | 3012 | 3012 | 0 |
| YouTube Data API v3 | 1257 | 1257 | 0 |
| NAVER DataLab 검색어 트렌드 | 1 | 0 | 0 |

품질 규칙 검사 결과 [실측·DB]: NOT_APPLICABLE 370, PASS 29868, WARN 909

## 4. 음식 식별 (후보·검수·연결)

- 신규 후보 [실측·DB]: google_trends_rss/NEEDS_REVIEW 1, instagram_cotag/NEEDS_REVIEW 20, user_input/RESOLVED 4
- 검수 이벤트 [실측·DB]: alias/APPROVED 4, candidate/NEEDS_REVIEW 25, candidate/RESOLVED 4, candidate/SUBMITTED 25, food/CREATED 4
- 정확 별칭으로 연결된 언급 [실측·DB]: instagram_graph 179
- 새 별칭 [실측·DB]: 4개, 그중 정규화 적용 0개

## 5. 음식별 관측 증가 [실측·DB]

| 날짜 | 음식 | 출처 | 관측 행 | 확인 게시물·항목 합 |
| --- | --- | --- | ---: | ---: |
| 2026-12-01 | 두쫀쿠 | instagram_graph | 7 | 524 |
| 2026-12-01 | 버터떡 | instagram_graph | 7 | 131 |
| 2026-12-01 | 약과 | instagram_graph | 7 | 68 |
| 2026-12-01 | 탕후루 | instagram_graph | 7 | 70 |
| 2026-12-01 | 피자설기 | instagram_graph | 7 | 301 |
| 2026-12-02 | 두쫀쿠 | instagram_graph | 12 | 939 |
| 2026-12-02 | 버터떡 | instagram_graph | 12 | 255 |
| 2026-12-02 | 약과 | instagram_graph | 12 | 134 |
| 2026-12-02 | 탕후루 | instagram_graph | 12 | 88 |
| 2026-12-02 | 피자설기 | instagram_graph | 12 | 502 |

## 6. 일별 요청·성공률

| 날짜 | 출처 | 요청 | 작업 성공률 [계산] |
| --- | --- | ---: | ---: |
| 2026-12-01 | google_trends_rss | 15 | 100.0% |
| 2026-12-01 | instagram_graph | 170 | 100.0% |
| 2026-12-01 | naver_datalab | 1 | 100.0% |
| 2026-12-01 | youtube | 34 | 100.0% |
| 2026-12-02 | google_trends_rss | 22 | 100.0% |
| 2026-12-02 | instagram_graph | 288 | 100.0% |
| 2026-12-02 | youtube | 20 | 100.0% |

## 7. 저장 규모와 서버 자원 (생성 시점)

- DB 전체 행 [실측·DB]: 69830행, 스키마 저장공간 125.4 MB
- 행이 많은 테이블: QUALITY_RESULTS 42253, RUN_ITEMS 5824, ITEM_QUERY_MATCHES 4544, EXECUTION_ITEM_RECEIPTS 4359, ITEM_SNAPSHOTS 2478, SOURCE_CONTENTS 1619
- 일일 원장(당일 요청 수만 보관): foodsafety-daily {'day': '2026-12-02', 'requests': 22}, naver-ondemand {'day': '2026-12-02', 'count': 3}
- 디스크: 19.5 / 102.9 GB 사용
- 컨테이너: mzfoodtraker-app-1 CPU 0.1% · 101.5MiB, mzfoodtraker-oracle-1 CPU 3.4% · 2.065GiB, mzfoodtraker-caddy-1 CPU 0.0% · 12.87MiB
- 부하 평균(1·5·15분): 0.80 0.22 0.12

## 8. 추출 방법

서버: `deploy/vm/metrics.sh` (매일 23:55 KST 자동, 언제든 수동 실행 가능) → `/srv/mzfoodtraker/metrics/metrics_<날짜>.json`.
이 보고서: `python deploy/vm/metrics_report.py metrics_<날짜>.json --since <운영 시작일> --output EVIDENCE.md`.
정의: 지표 파일의 `definitions` 항목.
