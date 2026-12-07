# 식품안전나라 I1250·C002 Oracle 연동 — 종합 감사, 파이프라인 통합, 최종 검증 보고서

- 작성: 2026-12-07 (1차 FS-ORACLE-1), 2026-12-07–08 (2차 FS-ORACLE-2, 최종 검증과 인계)
- 범위: 식품안전나라 품목제조보고(I1250)·원재료(C002) 데이터 감사, Oracle 운영 스키마(MZ_APP) 적재, 증분 자동 수집, 앱 API, 유행 음식 연결, 화면, GCP 운영 반영, 최종 검증, 시각화 세션 인계
- 서비스 ID:
  - 요청서의 "C0002"라는 서비스는 없습니다.
  - 실제 서비스는 **C002**(식품(첨가물)품목제조보고(원재료))입니다. 코드와 문서는 I1250·C002를 씁니다.
- 증거와 부속 문서:
  - 이 폴더의 `gcp/`(1차 운영 배포·검증 출력)와 `gcp/fs-oracle2/`(2차)
  - `matching/`(연결 표본·사람 검토표)
  - `analysis/`(2차 측정 스크립트·결과)
  - `DATA_CATALOG.md`(열 프로파일·구현 명세)
  - `HANDOVER_VISUALIZATION.md`(시각화 세션 인계서)

## 0. 최종 판정

| 구분 | 판정 | 근거 |
| --- | --- | --- |
| **운영 기능** | **PASS** | 2026-12-08 KST 첫 자동 실행이 성공했습니다(§20, §26).<br>- 회차 `FSRUN_20261207T153623Z_f92b9a0f`, `trigger=AUTOMATIC`, SUCCEEDED<br>- 12요청(I1250 6·C002 6), 원장 14/50<br>- 신규 66·변경 0·중복 46·실패 0<br>- Oracle 기록 = 파일 5/5, 화면 = Oracle 37/37<br>- 운영 백엔드(555e0de) 전체 회귀 975건, 실패 0<br>새 승인 음식의 당일 수집 경로는 운영에서 아직 일어나지 않았고, 테스트로만 검증했습니다 |
| **데이터 품질** | **PARTIAL PASS** | 원천 행·결합·원문 보존·페이지 누락은 전수로 확인했습니다: 1,637/1,637, 누락 0, 원재료 원문·순서 1,637/1,637. 자동 실행 뒤에도 결합·원문이 1,703/1,703이고, 음식 5개 모두 연결 수 = 제공처 총건수입니다. 매칭 정확도는 **Claude 1인 판정과의 일치도**뿐입니다(core 정밀도 0.955, 가중 0.936). 사람 검증은 아직 없고 검토표 150건만 준비했습니다. 알려진 오분류 6건이 남아 있습니다 |
| **전체 프로젝트 통합** | **PASS** | 식품안전나라 코드는 main에 있고, 운영에서 실행 중인 백엔드와 같습니다(5299ce0 이후 fs 파일 변경 0). 다른 세션 커밋을 덮어쓰지 않았고 강제 push도 없습니다. 전체 SHA가 다른 이유는 문서 커밋과 다른 세션의 기능 커밋이며, §26·§30에 구분해 적었습니다 |

1차 판정(PARTIAL PASS)의 세 사유는 다음처럼 정리되었습니다.
1. **자동 증분 수집이 운영에서 아직 돌지 않음** → **해소**: 2026-12-08 00:36 KST 운영 자동 실행 성공 (§20)
2. **정답표를 Claude 1명이 만듦** → 그대로 남아 있습니다. 사람 검토표 150건을 만들었고, 사람 판정 뒤 다시 계산합니다(§23). 그래서 데이터 품질은 PARTIAL PASS입니다.
3. **99041fd가 Oracle 테스트 스키마 회귀를 거치지 않음** → 해소. 전체 회귀와 MZ_TEST를 이 작업 배포 코드(5299ce0)와 지금 운영 백엔드(555e0de)에서 돌렸습니다: 각각 975건, 실패 0, 오류 0 (§26).

### 0.1 이번 작업에서 발견한 것

| # | 발견 | 영향 |
| --- | --- | --- |
| 1 | Oracle에 식품안전나라 테이블이 없음. JSON 파일이 원본이었고 제품당 7개 항목 요약만 남음 | 인허가번호·변경일자·원재료 순번·포장재질 등이 유실됨. 이력 없음 |
| 2 | 일일 갱신이 첫 페이지(1,000행)만 받음 | 약과 1,000/1,205 (205건, 17.0% 누락), 피자설기 79/81 |
| 3 | 증분 수집 없음 | 매일 같은 첫 1,000행을 다시 받음 |
| 4 | 동의어 사전이 서로 다른 원재료 표기를 저장 단계에서 합침 | 중력분·박력분 → 밀가루 등. 원 표기를 되돌릴 수 없음 |
| 5 | 연결 규칙을 한 음식(두쫀쿠)에 맞춰 만들었고 평가가 없었음 | core 정밀도 0.883 (Claude 판정 기준) |
| 6 | 제품 시트에 원재료 원문이 없음 | "앱 API에서 제공하지 않아요" 문구 |
| 7 | 배포 직후 없는 제품번호 조회가 500 | 운영 오류 응답 |
| 8 | 그날 수집 뒤 승인된 음식은 다음 KST 날까지 수집되지 않음 | 최대 하루 이상 대기 |
| 9 | 수집 중 재시작된 회차가 `RUNNING`으로 영원히 남음. 원장이 회차 끝에만 기록됨 | 멈춘 프로세스가 쓴 요청이 일일 한도에서 빠질 수 있었음 |
| 10 | 원재료 묶음 라벨 4건이 틀림 (`'밀가루' in '메밀가루'` 부분 문자열, 중첩 괄호 정규식, '…알칼리제') | 약과 core 2, derived 8개 제품의 라벨 |
| 11 | 검색 관심 시계열이 저장되지 않음 (`tr_series_points` 운영 0행) | 보고 건수와 검색 관심의 비교 불가 (측정 불가로 보고) |

### 0.2 수정 방법

| # | 수정 | 커밋 |
| --- | --- | --- |
| 1 | Oracle `fs_*` 10개 테이블(스키마 v1, PK 11·FK 12·UNIQUE 3). 원문 JSON·SHA-256·버전·이력 테이블. 이전 캐시 1,430건은 LEGACY로 보존 | `6436d95`, `122a55e` |
| 2 | 제공처 total_count에 닿을 때까지 모든 페이지 수집. 검색어당 상한 20,000행 | `6436d95` |
| 3 | `CHNG_DT` 증분(마지막 성공 −1일), 7일마다·검색어 변경 시 FULL, 하루 50요청 공유 원장 | `6436d95`, `f5eb150`, `7aea31d` |
| 4 | 저장은 표기 단위(NFC + 공백 제거만). 묶음은 별도 `rule_group` 라벨 | `6436d95` |
| 5 | fs-match-v2. 설계 표본 237건과 분리 표본 150건으로 평가 | `40c94e4` |
| 6 | 제품 시트에 C002 원재료 원문(표시 순서·개수) | `97342ae` |
| 7 | 없는 제품 404 `PRODUCT_NOT_FOUND`, 잘못된 매개변수 400 | `99041fd` |
| 8 | 같은 날의 정시 점검이 `fs_food_sync`가 없는 승인 음식을 FULL로 수집(남은 한도 안) | `811dde6` |
| 9 | 6시간 넘은 `RUNNING` 회차를 `FAILED`(`interrupted`)로 닫고 다시 검색. 원장은 요청 전에 한 건씩 기록 | `811dde6` |
| 10 | 원재료 규칙 v2. `--rebuild`가 API 호출 없이 저장된 라벨을 다시 계산(운영 772개 중 4개 변경) | `db71047` |
| 11 | 고치지 않음(다른 세션 영역). 측정 불가 사유와 필요한 저장 형식을 기록 | — |

자동 실행의 다음 날 적재 테스트(`5299ce0`)와 각 기능의 변이 검사(3/3)를 더했습니다.

### 0.3 실제로 확보한 데이터와 기능

데이터 (운영 Oracle MZ_APP, 2026-12-08 KST 자동 실행 뒤, 15:38 UTC 추출 기준)
- 제품 1,703개 (I1250·C002 모두 있음 1,703/1,703, C002 원재료 원문 그대로 1,703/1,703)
- 원천 행 I1250 1,703 · C002 1,703 · LEGACY 1,430
- 업체 434, 식품유형 24, 원재료 표기 786(규칙 v2), 제품 × 원재료 15,499
- 음식–제품 연결 1,703 (core 1,453 · derived 250)
- 음식 5개 모두 연결 수 = 제공처 총건수 (두쫀쿠 108, 버터떡 168, 약과 1,205, 탕후루 141, 피자설기 81)
- 보고일 1976-02-25 – 2026-12-05

기능
- 서버 자동 루프의 KST 하루 1회 증분 수집 (운영 첫 자동 실행 성공, 2026-12-08 00:36 KST)
- 7일마다·검색어 변경 시 FULL
- 하루 50요청 원장 (요청 전 기록)
- 끊긴 회차 정리
- 새로 승인된 음식은 다음 정시 점검 때 수집 (테스트 검증, 운영 미발생)
- 앱 API 8개 경로: `/public-data/*` 7개 + `/foods/{id}/public-supply`
- 제품 시트 원재료 원문
- `--rebuild` 라벨 재계산
- `--verify-records` 기록 대조

문서
- 데이터 카탈로그·ERD (운영 실측)
- 시각화 세션 인계서와 실제 API 응답 예시 11개
- 사람 검토표 150건

### 0.4 1차 판정 기록 (FS-ORACLE-1, 2026-12-07 09:30 UTC 기준): PARTIAL PASS

아래는 1차 당시 그대로입니다. 세 사유의 처리 결과는 §0 위쪽에 적었습니다.

식품안전나라 I1250·C002 데이터는 이제 운영 Oracle(MZ_APP)에 들어 있습니다. 운영 서버의 API와 화면도 이 데이터를 읽습니다.
운영 화면 숫자와 Oracle 숫자는 음식 5개 모두에서 같습니다(37/37). 다른 세션(mz-cf)이 따로 SQL로 다시 계산한 결과도 17항목 × 5개 음식에서 모두 같았습니다.
다음 세 가지가 남아 PASS가 아닌 PARTIAL PASS로 판정합니다.

1. **자동 증분 수집이 운영 서버에서 아직 한 번도 돌지 않았습니다.** 같은 코드로 운영자 명령 FULL 1회·INCREMENTAL 1회는 성공했고, 테스트 스키마와 오프라인 테스트도 통과했습니다.
   서버의 자동 루프가 Oracle에 저장하는 첫 실행은 2026-12-08 00:40 KST 무렵 예정입니다.
   `fs_collection_runs`에 `trigger=AUTOMATIC`, `status=SUCCEEDED`가 기록되고 `by_food` 파일이 다시 쓰여야 이 항목이 완료됩니다.
2. **연결 정확도의 정답표를 사람이 아니라 Claude 1명이 만들었습니다.** 기준은 표본 150건(설계 표본과 분리)입니다. 사람 검수자가 표본을 다시 판정하기 전까지는 추정치입니다.
3. **마지막 운영 수정 커밋(99041fd)은 Oracle 테스트 스키마 회귀를 다시 돌리지 못했습니다.** 다른 세션이 테스트 스키마 잠금을 쓰고 있었습니다.
   바뀐 것은 Python 모듈 이동뿐입니다. 전체 오프라인 회귀와 운영 검증은 이 커밋에서 통과했습니다(§13).

## 1. 감사 전 / 개선 후

감사 전 기준은 운영 서버(GCP, ced0390)를 2026-12-07 06:34 UTC에 읽기 전용으로 감사한 결과입니다. 개선 후 기준은 운영 서버 99041fd입니다.

| 항목 | 감사 전 | 개선 후 |
| --- | --- | --- |
| Oracle 저장 | MZ_APP에 식품안전나라 테이블 **0개** | `fs_*` 테이블 10개 + 버전 테이블 1개 (스키마 v1, PK 11·FK 12·UNIQUE 3·인덱스 28) |
| 원본 위치 | `/data/foodsafety` JSON 캐시 5개 + `by_food` 기록 5개 (파일) | Oracle이 원본. `by_food` 파일은 Oracle 기록의 복사본(롤백·대체용) |
| 저장 항목 | 제품당 7개 항목만 남긴 요약 (인허가번호·변경일자·원재료 순번·포장재질·소비기한 등 유실) | 제공처 응답 행 원문 JSON 전체 + SHA-256 해시 + 버전, 바뀐 행은 이력 테이블에 보존 |
| 수집 범위 | 약과 1,000/1,205건(205건, 17.0% 누락), 피자설기 79/81건 | 5개 음식 전 페이지: **1,637건**, 제공처 총건수와 일치 (두쫀쿠 42, 버터떡 168, 약과 1,205, 탕후루 141, 피자설기 81) |
| I1250·C002 결합 | 결합 결과만 파일에 저장 | 1,637건 모두 두 데이터셋 보유(`products_with_both_datasets` 1,637), 결합 키 PRDLST_REPORT_NO |
| 증분 수집 | 없음 (매일 음식 이름 검색 첫 1,000행을 다시 받음) | `CHNG_DT` 변경일 조건(최대 7일 창) 증분 + 7일마다/검색어 변경 시 전체 재검색(FULL) |
| 재실행 | 파일 덮어쓰기 | 해시가 같으면 쓰지 않음. 운영 재실행: 10요청·8행, **쓰기 0건** |
| 수집 이력 | 일일 원장(day, requests)뿐 | `fs_collection_runs`(회차·요청 수·신규/변경/유지·상태·오류), `fs_food_sync`(마지막 시도·성공·FULL 성공·오류) |
| 앱 API | `/foods/{id}/public-supply` 1개 (파일 읽기) | 위 경로는 Oracle 기록을 읽음 + `/public-data/*` 7개 경로 (목록·상세·원재료·제조사·식품유형·현황·음식별 분석) |
| 화면 | 제품 시트: "제품별 원재료 원문은 현재 앱 API에서 제공하지 않아요" | 제품 시트에 C002 원재료 원문(표시 순서·개수). 운영 화면 개수 = API 개수 (약과 8, 두쫀쿠 9) |
| 연결 정확도 | 평가 없음 (두쫀쿠 108건에 맞춘 이름 규칙) | 분리 표본 150건 평가: core 정밀도 0.883 → **0.955**, derived 0.974, 핵심 제품 재현율 106/106 |
| 원재료 통합 | 동의어 사전으로 다른 표기를 합쳐서 계산 (중력분·박력분 → 밀가루 등) | 저장은 표기 단위(공백·유니코드 정규화만). 묶음은 별도 `rule_group` 라벨로만 표시 |
| 운영 오류 응답 | — | 배포 직후 발견한 500 오류(없는 제품번호)를 수정해 재배포, 404·400으로 정상 응답 |

## 2. 기존 작업 감사 (팀원 작업과 이후 운영 작업)

팀원(100justin)의 커밋은 두 개입니다.
- `ee2b01b`(2026-11-10): `foodsafety.py` 617줄과 테스트 13개.
- `f3c4c79`(2026-11-23): `public_supply.py`, `/public-supply` API, 계약·Mock, 테스트 11개.

그 뒤 운영 세션이 다음 작업을 더했습니다.
- `3720e21`: 파일 일일 갱신
- `aed8518`: KST 날짜 수정
- `cfd6812`: 신규 제품 탐색
- `344377e`: 화면 연결

| 항목 | 판정 | 근거 |
| --- | --- | --- |
| I1250·C002 호출, PRDLST_REPORT_NO 결합 | **완료** | 실측 1,637/1,637건 결합, 공통 항목(LCNS_NO·BSSH_NM·PRMS_DT·PRDLST_NM·PRDLST_DCNM) 1,637/1,637 일치 |
| 결과 없음(INFO-200)·키 누락 처리 | **완료** | 0건과 미수집을 구분 (`NOT_COLLECTED`) |
| 음식 이름 검색과 core/derived 분류 | **부분 완료** | 규칙은 있었으나 평가가 없었음. 분리 표본에서 core 정밀도 0.883 (120건 중 14건 오분류) |
| 월별 신고 건수·원재료 빈도 분석 | **완료** | "허가일 ≠ 출시일", "share는 함량이 아님"을 문서에 명시 |
| 원재료 동의어 통합 | **결함** | 근거 없는 통합: 중력분·박력분·소맥분 → 밀가루, 채종유·대두유·해바라기유 → 식물성 기름, 건면·숙면 → "면류(카다이프 추정)". 원문 표기를 저장하지 않아 되돌릴 수 없었음 |
| 파일 캐시 | **부분 완료** | 7개 항목 요약만 저장 (인허가번호·변경일자·원재료 순번 유실) |
| FOOD_ID 연결과 `/public-supply` API | **완료** | 승인 음식·별칭 기준, 병합 ID 처리, 미수집 구분 |
| Oracle 적재 | **미구현** | 문서에 "다음 단계 후보 1. 파일 기록 대신 Oracle 테이블로 저장"으로 남아 있었음. 감사 시 MZ_APP 관련 테이블 0개 |
| 증분 수집 | **미구현** | `CHNG_DT` 미사용 |
| 자동 수집 | **미구현 (팀원 범위)** | 이후 `3720e21`에서 파일 일일 갱신만 추가 |
| 일일 갱신 상한 | **결함 (이후 운영 작업)** | `daily_refresh`의 `max_rows=1000` 때문에 약과 205건 누락 |
| 수집 이력·실패 기록 | **미구현** | 원장 외 기록 없음 |
| 테스트 | **부분 완료** | 오프라인 24개(외부 접속 없음), Oracle 테스트 없음 |

**팀원이 한 것**: API 호출과 결합, 이름 기반 연결 규칙, 공급 추이·원재료 분석, FOOD_ID 연결, 앱 API 1개, Mock·계약 문서, 오프라인 테스트.

**팀원이 하지 않은 것**: Oracle 저장, 증분 수집, 자동 수집, 수집 이력, 원문 보존, 연결 정확도 평가, Oracle 테스트.

API 연결과 화면 표시는 되어 있었지만 데이터가 Oracle에 들어간 적은 없었습니다. 그래서 이번 감사에서는 기존 작업을 "완료"로 보지 않았습니다.

## 3. 결함과 근본 원인

| # | 결함 | 근본 원인 | 조치 |
| --- | --- | --- | --- |
| 1 | Oracle 미적재 | 2단계를 "기존 DB는 읽기만, 스키마 변경 없음" 범위로 설계. 스키마 버전·이관·대조 결정을 미룬 채 파일을 원본으로 씀 | `fs_*` 스키마를 별도 버전(`fs_schema_migrations`)으로 추가해 핵심 스키마 v10은 그대로 둠. 이전 캐시 이관 → 전체 검색 → 대조 |
| 2 | 약과 205건 누락 | 일일 갱신이 음식마다 `max_rows=1000`(1페이지)만 받음 | 전 페이지 수집 (`search`: 총건수까지, 음식당 상한 20,000) |
| 3 | 항목 유실 | 캐시가 화면에 필요한 7개 항목만 저장 | 응답 행 원문 JSON 전체 저장, 해시·버전·이력 |
| 4 | 증분 불가·요청 낭비 | `CHNG_DT` 미사용 | 제공처 조건 실측 후 7일 창 증분 + 주 1회 FULL |
| 5 | 연결 정확도 미검증 | 두쫀쿠 108건에 맞춘 규칙만 있었음 | 설계 표본 237건과 분리 표본 150건으로 평가하고 fs-match-v2로 개선 |
| 6 | 근거 없는 원재료 통합 | 분석용 동의어 사전이 저장 단계에도 적용될 수 있는 구조 | 원재료는 표기 단위로 저장. 묶음은 `rule_group`(버전 있는 라벨)으로 분리 |
| 7 | 화면 제품 원재료 없음 | 제품별 API가 없었음 | `/public-data/products/{report_no}`와 제품 시트 연결 |

이번 작업 중 발견해 고친 결함입니다. 모두 숨기지 않고 커밋 메시지에 남겼습니다.

| 결함 | 원인 | 수정 |
| --- | --- | --- |
| Oracle 테스트 스키마에서 16/16 흐름 실패 | `IS JSON` CLOB 열을 드라이버가 이미 파싱해서 돌려줌 | `122a55e` |
| 보고일 없는 제품이 Oracle에서 목록 맨 앞 | Oracle 기본 정렬은 NULL을 앞에 둠 | `NULLS LAST` 명시 (`ff2c98c`) |
| 운영자 `--sync`가 일일 한도 50을 넘을 수 있음 | 예산 = 사용량 + `--max-requests` | 일일 한도로 상한 (`7aea31d`, 테스트 추가) |
| 운영에서 없는 제품번호 → **500** (잘못된 파라미터도 500) | 서버는 `python -m food_trends.app_api`로 실행되어 이 모듈이 `__main__`이 됨. `public_data_api`가 다른 `ApiError` 클래스를 던짐 | `ApiError`를 `app_errors.py`로 분리 (`99041fd`). 운영 검증에서 발견해 15분 안에 재배포. 이전 코드에서 4/5 실패하는 회귀 테스트 추가 |
| 배포 스크립트를 root로 실행 | 내 실행 실수 (`sudo bash`) | `.git` 파일 9개와 체크아웃 파일이 root 소유가 됨. 적재 전에 소유자를 gjgjs로 되돌림(남은 root 파일 0). 수정 배포는 gjgjs로 실행 |

## 4. 데이터 카탈로그와 프로파일 (2026-12-07 실측)

| 항목 | 값 |
| --- | --- |
| 전체 행 수 | I1250 1,091,148 / C002 1,091,032 (I1250 116건은 C002 행 없음) |
| 요청 단위 | 1회 1,000행. 응답 시간 0.3–18초 (26요청 측정) |
| 변경일 조건 | `CHNG_DT` 지원. 7일을 넘는 기간은 ERROR-303으로 거부. `PRDLST_NM`+`CHNG_DT` 조합 가능 |
| 변경량 | 2026-12-01 이후 7일 동안 서비스별 7,053행 변경 (전체 데이터 기준 하루 약 1,000행) |
| 결합 키 | `PRDLST_REPORT_NO`: 12–16자리 숫자 문자열(앞 0 보존 위해 텍스트), 음식 범위 1,637행에서 중복 0, 두 서비스 결합 1,637/1,637, `LCNS_NO`가 앞자리 접두어 1,637/1,637 |
| 원재료 순번 | `RAWMTRL_ORDNO`와 괄호 인식 분할 결과 1,637/1,637 일치. `RAWMTRL_NM` 최대 503자 |
| 생산 상태 | `PRODUCTION` = '아니오'(생산 종료 아님) 1,637건 전부 + 표본 6,000행 전부. 등록부 값이며 실제 판매 여부가 아님 |
| 빈 항목 | `CHILD_CRTFC_YN`, `PRPOS` 음식 범위 1,637건 전부 빈 값 |

**전수/표본 구분**
- 전수: 승인 음식 5개의 이름 검색 결과 전 페이지(서비스별 1,637행)를 받았고, 이것이 운영 적재 범위입니다.
- 표본: `CHNG_DT` 7일 변경분은 서비스별 6,000행을 표본으로 봤습니다.
- 받지 않은 것: 109만 건 전체는 받지 않았습니다. 서비스 목적(유행 음식의 제품화 신호)과 일일 한도 50요청을 넘기 때문입니다.

열별 결측·고유값·최대 길이는 `DATA_CATALOG.md`에 있습니다.

## 5. 정제 전 / 후

| 항목 | 정제 전 (파일 캐시) | 정제 후 (Oracle) |
| --- | --- | --- |
| 제품 수 | 1,430 (약과 1,000건에서 잘림) | 1,637 |
| 품목보고번호 | 문자열 | 숫자 문자열 검사, 텍스트 키(앞 0 보존) |
| 날짜 | `YYYYMMDD` | `YYYY-MM-DD`, 월(`reported_month`) 파생, 없는 날짜는 NULL로 두고 목록 맨 뒤 |
| 생산 여부 | 없음 | '예/아니오' → `production_ended` Y/N |
| 원재료 | 쉼표로 이은 원문 1개 | 괄호 인식 분할 → 제품 × 원재료 14,931행(제품당 평균 9.1), C002 순번 보존 |
| 원재료 표기 | 동의어 사전으로 합침 | 고유 표기 772개: INGREDIENT 638, ADDITIVE 111, WATER 2, COMPOSITE_LABEL 21. 공백 차이만 합침: '채종유(유채유 또는 카놀라유)' = '채종유(유채유또는카놀라유)' (204개 제품). 밀가루(903)·중력분(61)·박력분(35)은 따로 두고 `rule_group`='밀가루' 라벨만 공유 |
| 제조사 | 이름 문자열 | 인허가번호(`LCNS_NO`) 기준 414곳(UNIQUE) |
| 식품유형 | 이름 문자열 | 23종 (과자 1,118, 빵류 209, 과.채가공품 104 …) |
| 중복 | 음식별 파일 안에서만 제거 | (서비스, 보고번호) PK, 제품 1건 + 음식 연결 N건. 두 음식에 걸린 제품 0건 |

음식별로 화면에 보이는 값은 다음과 같습니다. 정제 전은 2026-12-06 15:42 UTC 파일 기록, 정제 후는 Oracle 기록입니다.

| 음식 | 제품 (전 → 후) | core | derived | 비고 |
| --- | --- | --- | --- | --- |
| 두쫀쿠 | 42 → 42 | 29 → 29 | 13 → 13 | 변화 없음 |
| 버터떡 | 168 → 168 | 158 → 152 | 10 → 16 | fs-match-v2 재분류 6건 |
| 약과 | 1,000 → **1,205** | 842 → 1,011 | 146 → 194 | 누락 205건 복구 + 재분류 32건 |
| 탕후루 | 141 → 141 | 131 → 114 | 10 → 27 | 재분류 17건 |
| 피자설기 | 79 → **81** | 79 → 81 | 0 → 0 | 신규 신고 2건 |

## 6. ERD

실제 구현 기준입니다(2차 갱신). `food_trends/public_data_schema.py`에서 그대로 생성했고(`analysis/catalog.py`), 모든 열과 PK·FK·UK를 표시합니다.
`FOOD_ENTITIES`·`FOOD_ALIASES`는 기존 핵심 스키마 테이블입니다. `FOOD_ALIASES`는 FK가 아니라 검색어 출처입니다(승인 음식의 ACTIVE 별칭).
나머지 관계는 모두 실제 FK이며, 운영 스키마에서 12개를 확인했습니다. 열별 의미·출처·운영 채움 수는 `DATA_CATALOG.md`에 있습니다.

```mermaid
erDiagram
  FOOD_ENTITIES ||--o{ FOOD_ALIASES : "food_id (핵심 스키마, 검색어 출처)"
  FS_COLLECTION_RUNS ||--o{ FS_SOURCE_ROWS : "first_run_id"
  FS_COLLECTION_RUNS ||--o{ FS_SOURCE_ROWS : "last_run_id"
  FS_COLLECTION_RUNS ||--o{ FS_SOURCE_ROW_HISTORY : "replaced_by_run"
  FS_MAKERS ||--o{ FS_PRODUCTS : "maker_id"
  FS_FOOD_TYPES ||--o{ FS_PRODUCTS : "food_type_id"
  FS_COLLECTION_RUNS ||--o{ FS_PRODUCTS : "last_run_id"
  FS_PRODUCTS ||--o{ FS_PRODUCT_INGREDIENTS : "report_no"
  FS_INGREDIENTS ||--o{ FS_PRODUCT_INGREDIENTS : "ingredient_id"
  FOOD_ENTITIES ||--o{ FS_FOOD_LINKS : "food_id"
  FS_PRODUCTS ||--o{ FS_FOOD_LINKS : "report_no"
  FOOD_ENTITIES ||--o{ FS_FOOD_SYNC : "food_id"
  FS_COLLECTION_RUNS ||--o{ FS_FOOD_SYNC : "last_run_id"
  FS_COLLECTION_RUNS {
    id run_id PK
    code run_kind
    code trigger_kind
    ts started_at
    ts finished_at
    code status
    int requests
    int rows_fetched
    int products_new
    int products_changed
    int products_unchanged
    code error_kind
    json details_json
  }
  FS_SOURCE_ROWS {
    code service PK
    code report_no PK
    json payload_json
    hash payload_hash
    code origin
    code source_changed_on
    int version_no
    ts first_seen_at
    ts last_seen_at
    ts changed_at
    id first_run_id FK
    id last_run_id FK
  }
  FS_SOURCE_ROW_HISTORY {
    code service PK
    code report_no PK
    int version_no PK
    json payload_json
    hash payload_hash
    code origin
    ts valid_from
    ts replaced_at
    id replaced_by_run FK
  }
  FS_MAKERS {
    id maker_id PK
    code license_no UK
    text maker_name
    text industry
    ts first_seen_at
    ts updated_at
  }
  FS_FOOD_TYPES {
    id food_type_id PK
    text type_name UK
    ts first_seen_at
  }
  FS_PRODUCTS {
    code report_no PK
    text product_name
    id maker_id FK
    text maker_name
    code license_no
    id food_type_id FK
    code reported_on
    code reported_month
    code last_updated_on
    code production_ended
    text industry
    text shelf_life
    text quality_keep_days
    clob usage_text
    text purpose_text
    text product_form
    text packaging
    code high_cal_low_nutrition
    code child_certified
    code domestic_export
    clob raw_materials_text
    text raw_materials_order
    int has_i1250
    int has_c002
    code origin
    code source_status
    hash content_hash
    ts first_seen_at
    ts last_seen_at
    ts updated_at
    id last_run_id FK
  }
  FS_INGREDIENTS {
    id ingredient_id PK
    text normalized_name UK
    text display_name
    text base_name
    text detail_text
    code kind
    text rule_group
    code rule_version
    ts first_seen_at
  }
  FS_PRODUCT_INGREDIENTS {
    code report_no PK,FK
    int position PK
    id ingredient_id FK
    text raw_segment
    int order_no
    code parse_version
  }
  FS_FOOD_LINKS {
    id food_id PK,FK
    code report_no PK,FK
    text matched_name
    code match_kind
    code match_version
    code status
    ts first_linked_at
    ts last_confirmed_at
    ts revoked_at
  }
  FS_FOOD_SYNC {
    id food_id PK,FK
    text canonical_name
    json searched_names_json
    code last_mode
    ts last_attempt_at
    ts last_success_at
    ts last_full_success_at
    id last_run_id FK
    code last_error_kind
    json source_totals_json
    json record_json
    int record_version
    ts record_computed_at
  }
```

## 7. 테이블 명세

| 테이블 | PK | UNIQUE·FK | 주요 CHECK·인덱스 | 운영 행 수 |
| --- | --- | --- | --- | ---: |
| `fs_schema_migrations` | version | — | 체크섬 | 1 |
| `fs_collection_runs` | run_id | — | run_kind ∈ LEGACY_IMPORT·SYNC·REBUILD, trigger ∈ AUTOMATIC·MANUAL, status ∈ RUNNING·SUCCEEDED·PARTIAL·FAILED, 요청·행 ≥ 0; idx started_at | 3 |
| `fs_source_rows` | (service, report_no) | FK first_run_id·last_run_id → runs | service ∈ I1250·C002·LEGACY, origin ∈ live_api·legacy_cache·mock, version ≥ 1; idx report_no | 4,704 |
| `fs_source_row_history` | (service, report_no, version_no) | FK replaced_by_run → runs | 추가만 (덮어쓰지 않음) | 0 |
| `fs_makers` | maker_id (`LCNS_`+인허가번호) | UNIQUE license_no | — | 414 |
| `fs_food_types` | food_type_id | UNIQUE type_name | — | 23 |
| `fs_products` | report_no | FK maker_id, food_type_id, last_run_id | has_i1250·has_c002 ∈ 0/1, source_status ∈ ACTIVE·NOT_SEEN, production_ended ∈ Y·N·NULL; idx reported_month, license_no | 1,637 |
| `fs_ingredients` | ingredient_id | UNIQUE normalized_name | kind ∈ INGREDIENT·ADDITIVE·WATER·COMPOSITE_LABEL; idx base_name | 772 |
| `fs_product_ingredients` | (report_no, position) | FK report_no → products, ingredient_id → ingredients | position ≥ 1 | 14,931 |
| `fs_food_links` | (food_id, report_no) | FK food_id → food_entities, report_no → products | match_kind ∈ core·derived·other, status ∈ ACTIVE·REVOKED | 1,637 |
| `fs_food_sync` | food_id | FK food_id → food_entities, last_run_id → runs | last_mode ∈ FULL·INCREMENTAL·LEGACY | 5 |

`fs_source_rows` 4,704행 = I1250 1,637 + C002 1,637 + 이전 캐시(LEGACY) 1,430. 캐시 행도 지우지 않았습니다.

용량: 테이블 10.8 MB + LOB 2.75 MB + 인덱스 6.88 MB = **20.4 MB**. MZ_APP 전체는 549.7 MB로 할당량 4,096 MB의 13.4%입니다.

## 8. 파이프라인 (요청 순서대로, 운영 실행 결과)

| 단계 | 방법 | 운영 결과 (2026-12-07 UTC) |
| --- | --- | --- |
| 1. 백업 | `deploy/vm/backup.sh`: Data Pump(SCN 고정) + 무결성 스냅샷 + 앱 데이터 tgz | 09:15:42, SCN 4477637, MZ_APP 70테이블·380,045행·객체 246, 덤프 193.8 MB |
| 2. 무결성 | 이전 캐시와 새 응답 대조(읽기 전용 감사) | 캐시 행 100%가 새 응답에 있음, 원재료 1,430행 동일, 제품명 동일 |
| 3. 정규화 | §5 규칙 (`public_data.py`, `foodsafety.split_ingredients`) | — |
| 4. 중복 제거 | (서비스, 보고번호) PK + 내용 해시 | 두 음식에 걸린 제품 0건 |
| 5. 스키마 | `public_data.sh --migrate` (명시적, 재실행 안전, 체크섬) | v1, 객체 24개 생성 |
| 6. 일괄 적재 | ① 이전 캐시 이관(API 호출 0) ② FULL 검색 | ① `FSRUN_20261207T092019Z_d32a0397`: 1,430건, 요청 0 ② `FSRUN_20261207T092033Z_c87279cb`: 요청 12, 3,274행, 신규 207, 원문으로 교체 1,430, 47초 |
| 7. 건수 검증 | `--verify-records`, `--status`, 화면 대 Oracle 검사 | 음식별 연결 수 = 제공처 총건수 (5/5). 화면 = Oracle 37/37 |
| 8. 누락분만 수집 | INCREMENTAL (`CHNG_DT` ≥ 마지막 성공 − 1일) | `FSRUN_20261207T092125Z_20429e6c`: since 20261206, 요청 10, 8행 |
| 9. 재실행 안전 | 해시 비교 | 위 8행 모두 해시 같음 → **쓰기 0건**. 변경 0, 신규 0 |

일일 요청 원장은 KST 2026-12-07 기준 18 → 30 → 40/50입니다. 신규 제품 탐색과 같은 원장을 씁니다.

`--verify-records`의 차이는 모두 설명 가능한 차이입니다. 근거는 `gcp/load.txt`에 있습니다.
- 모든 음식: `record_version` 1 → 2, `market` 추가.
- 버터떡·약과·탕후루: v2 재분류로 core/derived와 그에 따른 월별·원재료 값이 바뀜.
- 약과·피자설기: 누락분 복구.
- 탕후루: 같은 날짜 제품의 나열 순서.

## 9. 백엔드 API (Oracle 읽기 전용)

모든 경로는 읽기 전용 트랜잭션(`SET TRANSACTION READ ONLY`)을 쓰고, 페이징은 DB에서 합니다(`OFFSET … FETCH`).
계약 문서는 `docs/app-api/openapi.*`와 README이고, 오류 목록은 ERRORS.md입니다(`PRODUCT_NOT_FOUND` 추가).

| 요구 | 경로 |
| --- | --- |
| 제품 목록·검색·페이지 | `GET /api/v1/public-data/products?q=&food_id=&match=&food_type_id=&maker_id=&ingredient_id=&reported_from=&reported_to=&production=&sort=&limit=&cursor=` |
| 제품 상세·제품별 원재료 | `GET /api/v1/public-data/products/{report_no}` (원재료 표시 순서, 연결 음식, 원본 이력) |
| 원재료 목록·원재료별 제품 | `GET /api/v1/public-data/ingredients`, 제품 목록의 `ingredient_id` |
| 제조사별 | `GET /api/v1/public-data/makers`, 제품 목록의 `maker_id` |
| 식품유형별 | `GET /api/v1/public-data/food-types`, 제품 목록의 `food_type_id` |
| 통계·수집 현황 | `GET /api/v1/public-data/status` (건수, 음식별 마지막 성공·FULL, 최근 회차 10개) |
| 음식별 분석 | `GET /api/v1/public-data/foods/{food_id}/analysis` (월별 신고·제조사 진입, 연도별 유형·원재료) |
| 기존 화면 기록 | `GET /api/v1/foods/{id}/public-supply`: 이제 `fs_food_sync.record_json`을 읽음 (마이그레이션 전에는 파일) |

마이그레이션 전이나 저장소가 없으면 503 `public_data_not_ready`/`public_data_not_configured`를 돌려줍니다. 임의의 값을 만들지 않습니다.
운영 응답 시간은 이 PC에서 HTTPS로 43요청을 보내 측정했습니다: 중앙값 200 ms, p95 281 ms, 최대 404 ms.

## 10. 자동 수집

- **실행 위치**:
  - 운영 서버의 자동 루프(`oracle_rss.refresh_supply`, live-automatic 모드)만 수집합니다.
  - 로컬 PC는 2026-12-01부터 표지 파일 `data/ops-prod/run/collection-moved-to-cloud`로 수집이 막혀 있습니다(`scripts/ops/start-backend.ps1 -Collect` → 종료 코드 3).
  - 운영자 명령도 운영 승인 파일이 있는 서버 컨테이너 안에서만 운영 스키마를 엽니다.
- **주기**: 음식마다 KST 하루 한 번(`sync_due`). 같은 날 이미 성공한 음식은 건너뜁니다.
- **모드 결정**:
  - FULL 검색은 7일마다, 검색어(별칭)가 바뀔 때, 증분 기간이 6일을 넘을 때 합니다. 마지막 성공이 5일보다 오래되면 7일 창 제한을 지킬 수 없기 때문입니다.
  - 그 밖에는 INCREMENTAL입니다.
  - 삭제·이름 변경은 FULL에서만 알 수 있습니다. FULL에서 보이지 않은 연결은 지우지 않고 REVOKED로 바꿉니다.
- **예산**:
  - 하루 50요청(`FOODSAFETY_DAILY_LIMIT`)을 신규 제품 탐색과 같은 원장 파일에서 나눠 씁니다.
  - 예산이 모자라면 음식 단위로 건너뛰고(`skipped_for_budget`) 다음 날 다시 합니다.
  - 운영자 명령도 같은 한도를 지킵니다(`7aea31d`).
- **재시도**:
  - 네트워크 오류·HTTP 5xx·ERROR-500은 2회 재시도합니다(3초, 10초 대기). 재시도도 요청 수에 포함됩니다.
  - 제공처 한도 코드(INFO-300, ERROR-503, INFO-320)를 받으면 그 회차를 멈춥니다.
- **실패 격리**: 음식 하나가 한 트랜잭션이라, 실패한 음식은 이전 데이터를 유지하고 `last_error_kind`를 남깁니다.
- **이력**: 회차별 `fs_collection_runs`, 음식별 마지막 시도·성공·FULL 성공 시각.
- **파일 복사본**: 자동 실행 후 Oracle 기록으로 `by_food/*.json`을 다시 씁니다. 롤백한 이전 버전도 읽을 수 있게 하기 위해서입니다.
- **정직한 증분**:
  - 제공처의 증분 조건은 `CHNG_DT` 하나뿐이고, 7일 창 제한이 있습니다.
  - 삭제 통보는 없습니다. 그래서 "증분만으로 완전 동기화"라고 주장하지 않습니다.
  - 마지막 성공 하루 전부터 다시 덮습니다. 같은 날 변경분은 19:00 KST 이후에 나타나기 때문입니다.

## 11. 유행 음식 연결과 정확도

- 방식: 승인 음식의 이름·별칭으로 제품명을 검색합니다. 그다음 규칙 `match_kind(제품명, 검색어, 식품유형)`로 분류합니다.
  - core: 그 음식 자체·변형
  - derived: 그 음식 맛의 다른 제품
  - other: 무관
- 단순히 이름에 키워드가 들어 있다고 모두 연결하지 않습니다. 연결마다 분류·규칙 버전(`match_version`)·찾은 검색어가 남습니다.
- 평가: 표본 두 개를 서로 겹치지 않게 뽑았고, 판정자는 Claude 1명입니다. 파일은 `matching/`에 있습니다.
  - 설계 표본 237건 (seed 20261207, 음식 × v1 분류 층화)
  - 분리 표본 150건 (seed 424242). 규칙 수정 후 한 번만 채점했습니다.

| 분리 표본 150건 | v1 | v2 |
| --- | --- | --- |
| core 정밀도 | 106/120 = 0.883 | **106/111 = 0.955** |
| derived 정밀도 | 30/30 | 38/39 = 0.974 |
| 핵심 제품 재현율 | 106/106 | 106/106 |
| 무관 제품이 연결된 수 | 3 | 3 |

v2가 놓친 예:
- core인데 R(관련)로 판정: 약과 통밀 크리스피, 약과도나스, 버터떡 먼치킨
- core인데 U(무관)로 판정: 곤약과…쫀드기, 탕후루소녀 디카페인콜드브루
- derived인데 U: 달콤버터떡볶이분말

해석 제한은 화면과 API `notes`에 표시합니다.
- 품목제조보고 건수는 **판매량·소비량이 아닙니다**.
- 보고일(허가·신고일)은 **출시일이 아닙니다**. 화면 문구: "허가·신고일, 출시일과 다를 수 있음".
- 원재료 비율은 그 재료를 쓴 제품의 비율이지 함량이 아닙니다.
- 생산 여부는 등록부 값입니다.

## 12. 프론트엔드

- 제품 시트의 원재료: 제품을 누르면 `/public-data/products/{report_no}`에서 C002 원재료를 받아 표시 순서와 개수로 보여줍니다.
  - DB에 없는 제품: "아직 없어요"
  - 마이그레이션 전: "준비되지 않아…"
  - 받은 결과는 캐시합니다.
- 숫자 일치: 화면 제품 목록·건수는 `/public-supply`(Oracle 기록)를 읽습니다. 음식 5개 모두 다음 값이 Oracle 집계와 같습니다(37/37).
  - 제품 수
  - core·derived 수
  - 월별 core 합계
  - 최신 제품 상세
- Mock 데이터:
  - Mock 서버의 제품·제조사·음식은 `[MOCK]`과 `origin=mock`으로 표시합니다. 보고번호는 9999…로 시작합니다.
  - 운영 화면에는 Mock 음식이 0건입니다(check_public "no mock food shown").
  - 디자인 시안 페이지(`developer.html`)는 운영에서 404입니다.
- 데이터 부족:
  - 미수집 음식은 `NOT_COLLECTED`와 빈 시계열로 표시하고, 0건과 구분합니다.
  - C002 행이 없는 제품은 원재료를 빈 목록으로 표시합니다.

## 13. 테스트와 검증 증거

| 구분 | 대상 | 결과 |
| --- | --- | --- |
| 전체 오프라인 회귀 | 99041fd | **724건, 실패 0, 오류 0** (외부 의존 241건 건너뜀, 외부 접속 시도 0) |
| 전체 오프라인 회귀 | 7aea31d | 723건, 실패 0, 오류 0 (외부 의존 241건 건너뜀) |
| Oracle 테스트 스키마(MZ_TEST) | 7aea31d: `test_public_data.OraclePublicData` 21건 + `test_oracle_backend` + `test_app_oracle` | **86/86** |
| 앱 API 관련 모듈 14개 | 99041fd 수정 후 | 186건, 실패 0 (외부 의존 84 건너뜀) |
| 회귀 테스트가 결함을 잡는지 | 수정 전 코드 | 운영 500 재현 4/5 실패 → 수정 후 통과 |
| 변이 검사 | FULL 철회·해시 비교·KST 기준일 | 3/3 검출 |
| 프론트엔드 | test_server 19, data-core 41/41, live-dom 12항목, product-dom, product-flow, browser-check(Mock) 53/53 | 통과 (rebase 후 프론트 파일 변경 없음) |
| 운영 공개 점검 `check_public.py` | 99041fd | **43/43** (표준 점검 항목으로 NAVER 즉시 조회 1회 포함: 사용자 기능, 별도 일일 한도) |
| 운영 화면 = Oracle | 99041fd, GET만 | **37/37** |
| 운영 브라우저 `browser-check` real | 99041fd | **44/44**, 페이지 오류 0 |
| 운영 제품 시트 | 약과·두쫀쿠 | 화면 원재료 수 = API (8, 9), GET 외 요청 0, NAVER 호출 0 |
| 운영 `responsive-check` real | 99041fd | 21/26. 실패 5건은 홈 화면 문구 "검색 관심"이 금지어 규칙에 걸린 것. 이 문구는 트렌드 작업(`b0c94fc`, 이번 배포 전부터 운영)에 있었고 이번 변경과 무관. 담당 세션이 `24351a0`에서 "검색어 트렌드"로 수정, 다음 배포에 반영 예정 |
| 독립 대조 (mz-cf, 읽기 전용 컨테이너 3회) | 운영 Oracle | 고아 행·결합 키 오류 0, 이중 집계 0, 캐시에만 있는 행 0, `record_json` = SQL 재계산 = 운영 API 17항목 × 5개 음식 일치 (`/srv/mzfoodtraker/audit/dx-fs-*-20261207T09*`) |

## 14. 지표

| 지표 | 값 |
| --- | --- |
| 적재 제품 | 1,637 (I1250·C002 모두) |
| 제조사 / 식품유형 / 원재료 표기 | 414 / 23 / 772 |
| 제품 × 원재료 | 14,931 |
| 복구한 누락 제품 | 207 (약과 205, 피자설기 2) |
| FULL 1회 비용 | 요청 12, 47초 |
| INCREMENTAL 1회 비용 | 요청 10, 4초, 쓰기 0 |
| 이전 캐시 이관 비용 | 요청 0 |
| 저장 용량 | fs_* 20.4 MB, 스키마 549.7 / 4,096 MB |
| 운영 API 응답 | 중앙값 200 ms, p95 281 ms |
| 서버 자원 (배포 후) | 디스크 22% (21/96 GB), 가용 메모리 4.1 GB, 컨테이너 4개 정상 |

## 15. 한계

> 2차 결과: 1번(자동 실행 미확인)은 §20, 8번(`by_food` 파일)은 §20, 9번(99041fd 회귀)은 §26에서 해소되었습니다. 최신 한계와 남은 일은 §29에 있습니다.

1. 서버 자동 루프의 첫 Oracle 동기화는 2026-12-08 00:40 KST 무렵 예정이며 아직 확인 전입니다(§0).
2. 적재 범위는 승인 음식 5개의 이름 검색 결과뿐입니다. 109만 건 전체 등록부가 아닙니다. 음식·별칭이 늘면 요청 수가 늘어납니다.
   - 약과는 FULL 1회에 4요청을 씁니다.
   - 하루 50요청 안에서 음식 단위로 미뤄집니다.
3. 별칭이 추가되면 그 음식은 다음 실행에서 FULL로 다시 검색됩니다. 2026-12-07 09:35 UTC에 다른 세션(mz-dx)이 두쫀쿠 별칭 '두바이쫀득쿠키'를 등록했습니다. 그래서 12-08 자동 실행에서 두쫀쿠는 이름 2개로 FULL 검색합니다(일일 한도 안).
4. 삭제·이름 변경은 주 1회 FULL에서만 반영됩니다. 증분은 추가·변경만 압니다.
5. 연결 분류는 이름 규칙 추정입니다. 정확도 판정자가 사람이 아닙니다(§0).
6. 화면의 "핵심 원재료"는 `rule_group` 묶음 기준입니다. 이전 팀원 사전을 버전 라벨로 유지했습니다. 표기 단위 원자료는 API `ingredients`에서 따로 볼 수 있습니다.
7. `PRODUCTION` 값은 전부 '아니오'입니다. 실제 판매 상태를 뜻하지 않습니다.
8. `by_food` 파일은 다음 자동 실행 때까지 2026-12-06 기록으로 남아 있습니다. 앱은 Oracle을 읽으므로 화면에는 영향이 없습니다.
9. 99041fd는 Oracle 테스트 스키마 회귀를 다시 돌리지 않았습니다(§0).

## 16. 변경 파일 (ec3cb46 → 99041fd, 41개)

| 분류 | 파일 |
| --- | --- |
| 신규 | `food_trends/public_data.py`(1,324줄: 스키마 적용·적재·동기화·읽기·CLI), `public_data_schema.py`, `public_data_api.py`, `app_errors.py`, `deploy/vm/public_data.sh`, `tests/test_public_data.py`(976줄), `reports/…/matching/*`, 예시 JSON 11개 |
| 수정 | `food_trends/app_api.py`, `app_contract.py`, `app_mock.py`, `foodsafety.py`(fs-match-v2), `oracle_rss.py`(자동 루프), `deploy/vm/check_public.py`, `frontend/public/live-menus.js`·`data-core.js`, `frontend/serve.py`, `docs/FOODSAFETY.md`·`docs/app-api/*`, `tests/oracle_support.py`·`test_app_contract.py`·`test_oracle_backend.py`, 프론트 테스트 3개 |

## 17. 커밋·Push·SHA

| 위치 | SHA | 내용 |
| --- | --- | --- |
| 작업 브랜치 `feat/foodsafety-oracle-int` | ec3cb46 위 15커밋 (`6436d95` … `99041fd`) + 이 보고서 커밋 | rebase 후 fast-forward |
| origin/main | 이 보고서 커밋 (코드는 99041fd와 같음) | `git push origin HEAD:main` fast-forward. 다른 세션 커밋을 덮어쓰지 않음 |
| GCP 운영 서버 | **99041fd** (2026-12-07 09:29 UTC, `update.sh` healthy) | 이 보고서 커밋은 문서만 바꿈. 다음 배포(mz-dx)에 함께 반영 |
| 이전 운영 | c944972 → 7aea31d (09:18 UTC) → 99041fd (09:29 UTC) | 롤백 대상 7aea31d, c944972 |

주요 커밋:
- `6436d95` fs_* 스키마·적재·동기화
- `122a55e` IS JSON 수정
- `00b909d` API 경로
- `abceb4f` 운영 래퍼
- `40c94e4` fs-match-v2
- `f5eb150` API·자동 루프 연결
- `97342ae` 제품 시트
- `7aea31d` 예산 상한·Mock 예시
- `99041fd` 운영 500 수정

이전 브랜치 `origin/feat/foodsafety-oracle`(a07d848, rebase 전)는 남겨 두었습니다. 강제 push는 하지 않았습니다.

## 18. 운영 기록 위치

- 서버: `/srv/mzfoodtraker/audit/fs-oracle-20261207T091529Z/`
  - 배포 전후 상태, 백업 출력, `pd-*.json`, `fs-size.json`, `host.txt`
- 백업: `/srv/mzfoodtraker/backup/mz_app_20261207T091542Z.dmp`
- 저장소: 이 폴더의 `gcp/`
  - `deploy.txt`, `load.txt`, `hotfix.txt`
  - `check_public.txt`, `verify_pd_prod.*`, `browser-check.txt`, `responsive-check.txt`
  - `fs-size.json`, `before_files.txt`
  - 제품 시트 화면 2장
- 롤백:
  - `deploy/vm/update.sh 7aea31d`, 또는 `c944972`. c944972는 파일을 읽는 이전 버전으로, `fs_*` 테이블을 무시합니다.
  - 테이블은 지우지 않아도 됩니다.

---

# 2차: 잔여 감사와 최종 검증 (FS-ORACLE-2, 2026-12-07~08)

1차(§0–§18) 결과는 유지하고, 남은 운영 검증과 데이터 품질 검증을 했습니다. 서비스 ID는 I1250·C002입니다.
기준 데이터: 운영 MZ_APP 읽기 전용 추출 3회(SELECT만, `SET TRANSACTION READ ONLY`). 운영에 검증용 데이터를 넣지 않았습니다.
- 10:25 UTC: 배포 전
- 10:44 UTC: 배포·`--rebuild` 후
- 15:38 UTC (2026-12-08 00:38 KST): 자동 실행 후

## 19. 2차 작업 요약

| 요청 | 한 일 | 결과 | 절 |
| --- | --- | --- | --- |
| §2 자동 증분 수집 | 운영 자동 실행 확인 + 테스트 스키마에서 신규·변경 자동 적재 검증 + 중단 복구 보완 | **성공**: AUTOMATIC SYNC SUCCEEDED, 12요청(I1250 6·C002 6), 원장 14/50, 신규 66·변경 0·중복 46·실패 0 | §20 |
| §3 1,637건 범위 | 음식별 단계 건수, 누락 페이지, 전체 수집 판단 | 누락 0, 제공처 총건수와 5/5 일치 | §21 |
| §4 새 유행 음식 | 흐름 점검, 당일 승인 음식의 정시 수집 구현 | 수동 조치 불필요, 최대 대기 하루 이상 → 약 1시간 | §22 |
| §5 매칭 품질 | 지표 정의·계산식, 가중 추정, 사람 검토표 150건 | v2 core 정밀도 0.955 (가중 0.936), **Claude 일치도이며 사람 검증 전** | §23 |
| §6 시계열 | 날짜 열 검증, 지표 7종 계산, 편향 | 1–5·7 가능, 6 제한적, 8 측정 불가 | §24 |
| §7 원재료 정규화 | 전수 검증, 잘못된 라벨 수정 | 원문·순서 1,637/1,637 보존, 잘못된 라벨 4건 수정(규칙 v2) | §25 |
| §8 최종 테스트 | 오프라인·Oracle 전체 회귀, 운영 점검·브라우저 | 운영 백엔드 555e0de 전체 회귀 + MZ_TEST 975건, 실패 0·오류 0. 화면 = Oracle 37/37 | §26 |
| §9 보고서 | 이 2차 절, ERD·카탈로그 구현 기준 갱신, 시각화 세션 인계서 | §6 ERD, `DATA_CATALOG.md`, `HANDOVER_VISUALIZATION.md` | §28 |

## 20. 자동 증분 수집 운영 검증 (요청 §2)

**결과: 2026-12-08 KST 첫 자동 실행이 운영에서 성공했습니다.** 운영자 명령 없이 서버 자동 루프가 돌렸습니다.

| 항목 | 값 |
| --- | --- |
| 회차 | `FSRUN_20261207T153623Z_f92b9a0f`, `run_kind=SYNC`, **`trigger_kind=AUTOMATIC`**, **`status=SUCCEEDED`**, `error_kind` 없음 |
| 실제 시각 | 2026-12-07 15:36:23 – 15:36:44 UTC (= 2026-12-08 00:36:23 – 00:36:44 KST), 21초 |
| 실행 경로 | 앱 재시작(555e0de 배포, 12:35:00 UTC) 뒤 정시 점검이 :36 무렵. KST 날이 바뀐 뒤 첫 점검(정비 `last_maintenance` 15:36:22 UTC) → `refresh_supply` → `sync_due` |
| 대상 음식 | 승인 음식 5개 전부 (그날 성공 기록이 없는 음식) |
| 모드 | 두쫀쿠 **FULL** (검색어가 '두쫀쿠' → '두쫀쿠'+'두바이쫀득쿠키'로 바뀜). 버터떡·약과·탕후루·피자설기 **INCREMENTAL** (`CHNG_DT` ≥ 20261206) |
| 요청 (서비스별) | **I1250 6 + C002 6 = 12** (회차 기록 12와 같음 → 재시도 0). 두쫀쿠 이름 2 × 서비스 2 × 1페이지 = 4, 나머지 음식마다 서비스 2 × 1 = 2 |
| 같은 날 신규 보고 탐색 | 2요청 (`last_report_discovery.requests`) |
| 일일 한도 | 원장 `{"day": "2026-12-08", "requests": 14}` = 수집 12 + 탐색 2 → **14/50 (한도 준수)**. `skipped_for_budget` 없음 |
| 받은 행 | 224 = 두쫀쿠 216 (2서비스 × (42 + 66)) + 약과 4 + 피자설기 4. 버터떡·탕후루 0 |
| 신규 | **제품 66** (I1250 66행 + C002 66행). 연결 66건 모두 '두바이쫀득쿠키'로 찾은 core |
| 변경 | **0** (`products_changed` 0, `source_changed` 0, 이력 행 0) |
| 중복 (다시 받았지만 같음) | **46 제품 = 92 원천 행** (두쫀쿠 42, 약과 2, 피자설기 2). 해시가 같아 내용은 쓰지 않고 `last_seen_at`만 갱신 |
| 실패 | 0 (`failed` 없음, 끊긴 회차 0) |
| 손대지 않은 행 | I1250·C002 각 1,591, LEGACY 1,430 |
| Oracle 트랜잭션 | 음식마다 한 트랜잭션으로 커밋. 회차 행 SUCCEEDED. `fs_food_sync.last_success_at` 5개 모두 15:36:23 UTC. 기록(`record_json`) 5개 재계산 |
| 기록·파일 대조 | `--verify-records`: Oracle 기록 = `by_food` 파일 **5/5 같음**. `by_food` 5개가 15:36:44 UTC에 다시 쓰임 |
| 화면 = Oracle | `verify_pd_prod.py`(GET만, 15:40 UTC): **37/37 통과**. 두쫀쿠 화면 108 = 연결 108 = 현황 108, core 95 = 95, derived 13 = 13 |

Oracle 전후 (읽기 전용 추출 10:44:59 UTC → 15:38:47 UTC, `gcp/fs-oracle2/autorun-export-diff.json`)

| 테이블 | 전 | 후 | 차이 |
| --- | ---: | ---: | ---: |
| `fs_collection_runs` | 4 | 5 | +1 (이 회차) |
| `fs_source_rows` | 4,704 | 4,836 | +132 (I1250 66 + C002 66) |
| `fs_source_row_history` | 0 | 0 | 0 |
| `fs_products` | 1,637 | 1,703 | +66 |
| `fs_food_links` | 1,637 | 1,703 | +66 (두쫀쿠 core) |
| `fs_makers` | 414 | 434 | +20 |
| `fs_food_types` | 23 | 24 | +1 |
| `fs_ingredients` | 772 | 786 | +14 (모두 규칙 v2 라벨, 기존 라벨 변경 0) |
| `fs_product_ingredients` | 14,931 | 15,499 | +568 |
| `fs_food_sync` | 5 | 5 | 두쫀쿠 검색어·모드·FULL 시각 갱신. 나머지는 성공 시각과 기록 계산 시각만 |

**중복 방지**
- 독립 확인: mz-cf가 읽기 전용으로 확인했습니다(15:40 UTC, 서버 `audit/dx-fs-dedup-20261207T154022Z/fs_dedup.json`).
  - 두쫀쿠 ACTIVE 연결 108 = 서로 다른 보고번호 108
  - C002·I1250 원천 행 각 108/108 서로 다름
  - 기록 제품 108 = 월별 합 108
- 두 이름의 결과는 겹치지 않았습니다(42 + 66 = 108). 그래서 "두 이름이 같은 제품을 찾는 경우"는 이번 운영 실행에서 일어나지 않았습니다.
- 그 경우는 테스트로 검증되어 있습니다: `test_a_product_both_search_names_return_is_stored_linked_and_counted_once`, SQLite·Oracle 통과. 보고번호가 키라 한 번만 저장·연결됩니다.
- 다시 받은 46개 제품은 새로 쓰지 않았습니다. 다른 음식 4개의 제품·기록 시장 요약은 실행 전과 같습니다(`record_market_equal` true).

**주의할 점**
- 새 66건은 모두 이름 규칙상 core입니다. 2026-12-07 사람 검토 표본(150건)에는 없으므로 매칭 정확도는 검증되지 않았습니다(§29).
- 새 제품의 보고일은 2023-03-24 – 2026-11-20입니다(2025-12 – 2026-04에 55건). '두바이쫀득쿠키 호두맛'(보고 2023-03-24)처럼 이름이 나중에 바뀐 제품이 있을 수 있습니다. 이름은 현재 값입니다.

**다음 예정 실행**
- 같은 날(KST 12-08)의 남은 정시 점검: 수집 요청 없음. 새로 승인된 음식이 있을 때만 그 음식을 FULL 수집합니다.
- 다음 자동 수집: **KST 2026-12-09의 첫 정시 점검**, 즉 2026-12-08 15:00 UTC 이후 첫 점검입니다.
  - 지금 위상이면 15:36 UTC 무렵입니다.
  - 이후 다른 세션의 배포로 재시작되면 위상이 바뀌지만, KST 0시 뒤 첫 점검에서 돈다는 점은 같습니다(최대 약 61분 뒤).
- 주 1회 FULL: 버터떡·약과·탕후루·피자설기는 마지막 FULL이 2026-12-07 09:20 UTC이므로 **KST 12-15 실행**부터입니다(7일 경과).
- 두쫀쿠는 마지막 FULL이 2026-12-07 15:36 UTC이므로 KST 12-15 실행(15:36 UTC 이후일 때) 또는 12-16 실행입니다.

증거: 서버 `/srv/mzfoodtraker/audit/fs-oracle2-autorun-20261207T1538Z/`, 저장소 `gcp/fs-oracle2/autorun-*`.
- 관리 상태 `last_supply`
- 원장
- `--status`, `--verify-records`
- `by_food`
- 전체 추출과 비교
- 화면 대조


**스케줄러 실행과 실제 수집·저장의 구분**
- 스케줄러: 운영 앱 컨테이너의 자동 루프(live-automatic)입니다. 1분마다 tick, 3,600초마다 정비(`maintain`) 다음에 `refresh_supply`를 부릅니다.
  첫 정비는 프로세스 시작 때이고, 이후 "마지막 정비 + 1시간" 뒤 첫 tick 사이에 돌아서 매시간 1–2분씩 늦어집니다.
- 하루 판정: `sync_due`가 KST 날짜로 "오늘 성공 기록이 없는 음식"만 검색합니다. 같은 날 다시 불려도 `NOTHING_DUE`(요청 0)입니다.
- 그래서 "스케줄러가 돌았다"는 증거(`last_maintenance`, `last_supply.day`)와 "실제로 받아 저장했다"는 증거(`fs_collection_runs` 행, 요청 수, 원천 행의 `last_seen_at`, 원장, `by_food` 파일)를 따로 봤습니다.
- 재시작마다 `last_supply`가 비고, 같은 KST 날이면 `NOTHING_DUE`로 끝납니다. 이어서 신규 보고 탐색(`discover_reports`)이 프로세스당 하루 한 번 7일 `CHNG_DT` 창을 읽습니다(요청 몇 건, 같은 원장).
  2026-12-07 원장: 운영자 수집 뒤 40(09:21 UTC, `gcp/load.txt`).
  재시작 4번(09:29, 10:18, 10:26, 10:43 UTC) 뒤 48(10:52 UTC, `gcp/fs-oracle2/deploy-5299ce0.txt`)이 되어 재시작당 2요청이었습니다.
  10:53 재시작 뒤에는 50/50이었습니다(다른 세션 기록). KST 날이 바뀌면 0부터 다시 셉니다.

**재시도와 복구**
- 요청 단위: 네트워크 오류·HTTP 5xx·ERROR-500이면 2회 재시도(3초, 10초)하고, 재시도도 원장에 셉니다. 한도 코드(INFO-300, ERROR-503, INFO-320)를 받으면 그 회차를 멈춥니다.
- 음식 단위: 음식 하나가 한 트랜잭션입니다. 실패한 음식은 이전 데이터를 그대로 두고 `last_error_kind`를 남깁니다. 성공 기록이 없으니 다음 정시 점검·다음 날에 다시 검색합니다.
- 수집 도중 재시작(2차 보완 `811dde6`):
  - 그 회차는 `RUNNING`으로 남습니다. 다음 `sync_due`가 6시간 넘은 `RUNNING` 회차를 `FAILED`(`interrupted`)로 닫습니다.
  - 커밋된 음식은 남고, 나머지 음식은 성공 기록이 없어 다시 검색합니다.
  - 일일 원장은 요청을 보내기 **전에** 한 건씩 기록합니다. 그래서 멈춘 프로세스가 쓴 요청이 한도에서 빠지지 않습니다(이전에는 회차 끝에 한 번 기록).

**테스트 환경에서 본 신규·변경 자동 적재** (운영에 가짜 데이터를 넣지 않음)
- `test_the_next_days_automatic_run_loads_new_and_changed_rows`는 SQLite와 Oracle 테스트 스키마(MZ_TEST) 모두에서 통과합니다.
- 이 테스트는 서버 루프 자체(`refresh_supply`)를 이틀 돌립니다. 둘째 날 새 보고 1건과 바뀐 원재료 표기 1건을 받아 다음을 확인합니다.
  - INCREMENTAL, `CHNG_DT`=마지막 성공 하루 전
  - `trigger_kind=AUTOMATIC`, `products_new=1`, `products_changed=1`
  - 이전 표기는 이력 테이블에 보존
  - `by_food` 복사본 갱신

**재시작이 반복되면 자동 수집이 계속 미뤄지는가** (코드 확인, `execution_runtime.py` 루프, `oracle_rss.refresh_supply`, `public_data.sync_due`, `foodsafety_discovery.run`)

결론: **하루 수집 자체는 미뤄지지 않습니다.** 다만 재시작마다 그날 요청 예산을 조금씩 씁니다.

| 확인 | 동작 | 영향 |
| --- | --- | --- |
| 재시작 직후 | 새 프로세스는 `last_maintenance`가 비어 있어 첫 tick에서 바로 정비 + `refresh_supply`를 부릅니다 | 재시작은 수집을 미루지 않고 오히려 즉시 점검을 일으킵니다. KST 날이 바뀐 뒤의 재시작이면 그 자리에서 그날 수집이 시작됩니다 |
| 정시 위상 | 점검 간격은 "마지막 점검 + 3,600초"라 재시작 시각으로 위상이 옮겨집니다 | 그날 수집은 KST 0시 뒤 첫 점검(최대 약 61분 뒤)에 돕니다. 재시작이 이 시간을 늘리지는 않습니다 |
| 수집 도중 재시작 | 실행 중 표시(`RUNNING`)가 새 수집을 막지 않습니다(잠금 없음). 커밋된 음식은 남고, 나머지는 새 프로세스의 첫 점검이 다시 검색합니다. 6시간 뒤 기록만 `FAILED`(`interrupted`)로 닫힙니다 | 미뤄지지 않음. 다만 커밋 전 음식의 요청은 다시 씁니다(원장에는 모두 기록) |
| 같은 날 재시작마다 신규 보고 탐색 | "하루 한 번"이 메모리 상태라 프로세스마다 다시 돌고, 1회 최대 3요청을 씁니다. 12-07: 재시작 4번에 원장 40 → 48(재시작당 2요청), 다섯 번째 뒤 50/50 | 같은 날 재시작이 잦으면 남은 예산이 줄어, **그날 승인된 새 음식의 당일 수집과 실패 음식의 당일 재시도가 다음 날로 밀릴 수 있습니다.** 이미 추적 중인 음식의 하루 수집은 KST 날이 바뀔 때 원장이 0이 되고 탐색보다 먼저 돌아서 영향이 없습니다 |
| 새 음식 당일 수집의 "오늘 시도함" 표시 | 메모리 상태라 재시작 뒤 같은 음식을 다시 FULL로 시도 | 실패가 반복되는 새 음식이 재시작마다 FULL 요청을 쓸 수 있음(한도 안) |

이번 작업에서는 고치지 않았습니다. 후속 과제는 §29 F1–F2입니다.

## 21. 수집 범위: 1,637건이 뜻하는 것 (요청 §3)

**1,637은 "승인된 유행 음식 5개의 이름으로 검색해 나온 서로 다른 품목제조보고번호의 수"입니다.**
전국 품목제조보고 전체가 아니고, "약과류 제품 전체"도 아닙니다(이름에 '약과'가 없는 약과 제품은 검색되지 않습니다).
기준은 운영 MZ_APP 읽기 전용 추출(2026-12-07 10:25 UTC, `analysis/scope.json`)입니다.

| 항목 | 값 |
| --- | --- |
| 원천 전체 규모 (제공처 total_count, 조건 없음) | I1250 1,091,148행 / C002 1,091,032행 |
| 대상 음식 (ACTIVE 승인 음식) | 5개: 두쫀쿠, 버터떡, 약과, 탕후루, 피자설기 |
| 서로 다른 제품 (`fs_products`) | 1,637 |
| 원천 행 (`fs_source_rows`) | I1250 1,637 · C002 1,637 · LEGACY 1,430 (이전 파일 캐시, 지우지 않고 보관) |
| I1250·C002 모두 있는 제품 | 1,637 (I1250만 0, C002만 0) |
| 제품 × 원재료 행 (`fs_product_ingredients`) | 14,931 (제품당 1–27개, 중앙값 9) |
| 고유 원재료 표기 (`fs_ingredients`) | 772 |
| 두 음식 이상에 연결된 제품 | 0 (현재 5개 음식의 검색어가 겹치지 않음) |
| 원본 이력 (`fs_source_row_history`) | 0행: 적재 이후 원문이 바뀐 행이 아직 없음 |

음식별 단계 건수 (검색어 → 제공처 총건수 → 받은 행 → 정제·결합 → 원재료 분해 → 연결):

| 음식 | 검색어 | 제공처 총건수 I1250 / C002 | 저장 행 중 검색어 포함 I1250 / C002 | 결합 제품 | 원재료 원문·분해 | 연결 core / derived |
| --- | --- | --- | --- | ---: | ---: | --- |
| 두쫀쿠 | 두쫀쿠 | 42 / 42 | 42 / 42 | 42 | 42 / 42 | 29 / 13 |
| 버터떡 | 버터떡 | 168 / 168 | 168 / 168 | 168 | 168 / 168 | 152 / 16 |
| 약과 | 약과 | 1,205 / 1,205 | 1,205 / 1,205 | 1,205 | 1,205 / 1,205 | 1,011 / 194 |
| 탕후루 | 탕후루 | 141 / 141 | 141 / 141 | 141 | 141 / 141 | 114 / 27 |
| 피자설기 | 피자설기 | 81 / 81 | 81 / 81 | 81 | 81 / 81 | 81 / 0 |
| **합계** | | 1,637 / 1,637 | 1,637 / 1,637 | **1,637** | 1,637 / 1,637 | 1,387 / 250 |

- **누락 페이지 0**: 음식 5개 × 서비스 2개 모두 "저장 행 중 검색어를 포함한 행 = 제공처 총건수"입니다.
- **페이지 방식**: 1회 1,000행(시작·끝 번호), 제공처 total_count에 닿을 때까지 반복, 검색어당 상한 20,000행. 약과는 서비스마다 2페이지입니다.
- **1,000행 결함**: 고쳐졌습니다. 이전 일일 갱신은 1페이지만 받아 약과가 1,000건에서 잘렸고, 지금은 1,205건으로 제공처 총건수와 같습니다.
- **검색어 변경**: 2026-12-07 09:35 UTC에 두쫀쿠 별칭 '두바이쫀득쿠키'(match:ko)가 등록되었습니다. 위 표는 그 전 수집 기준입니다. 12-08 자동 실행부터 두쫀쿠는 이름 2개로 FULL 검색합니다(§20).

**"두 데이터셋이 있음" ≠ "원재료 정보가 완전함"**
- 1,637건 모두 C002 행과 비어 있지 않은 `RAWMTRL_NM`이 있습니다. `RAWMTRL_ORDNO` 개수와 분해 결과도 1,637/1,637 맞고, 괄호 짝이 안 맞는 원문은 0건입니다.
- 그래도 C002는 **원재료 이름을 표시 순서대로 나열한 것뿐**입니다. 함량·배합비는 없습니다.
- 681개 제품에 '과자', '곡류가공품', '기타가공품' 같은 식품유형 이름의 묶음 표기(`COMPOSITE_LABEL`)가 있습니다. 하위 원재료는 괄호 안에 있거나(괄호 상세가 있는 조각 928개) 아예 없습니다.
- 따라서 "원재료 완전성"은 "등록된 원재료 목록을 빠짐없이 받아 원문 그대로 보존했다"까지만 뜻합니다. 실제 배합 전체를 안다는 뜻이 아닙니다.

**전체 수집을 하지 않는 근거**

| 기준 | 전체 수집 시 | 판단 |
| --- | --- | --- |
| 규모·요청 | 2서비스 × 109만 행 ÷ 1,000행 ≈ 2,183요청. 하루 한도 50요청으로 약 44일, 이후 갱신도 같은 비용 | 한도 초과 |
| 저장 | 현재 1,637제품에 fs_* 20.4 MB(제품당 약 12 KB, 이력·인덱스 포함) → 109만 제품이면 약 13 GB | MZ_APP 할당량 4,096 MB 초과 |
| 가치 | 화면과 분석은 승인 음식의 제품화 신호만 씀. 승인 음식과 무관한 제품은 어느 화면도 읽지 않음 | 근거 없음 |

결론: 이름 검색 범위를 유지합니다. 범위는 음식·별칭 승인으로 넓어집니다(§22). 전국 기준선(예: 식품유형별 월 신고 수)이 필요해지면 행을 저장하지 말고 제공처 total_count 조회(1요청)로 집계만 받는 방법을 권합니다. 이번에는 구현하지 않았습니다.

## 22. 새 유행 음식의 연동 (요청 §4)

흐름: 발견(다른 세션) → 승인(관리자 승인 또는 트렌드 브리지 LLM 자동 승인) → `food_entities` ACTIVE + 별칭 → `approved_foods()`가 ACTIVE 음식과 모든 범위의 ACTIVE 별칭을 읽음 → 식품안전나라 FULL 검색(과거 신고 전체) → Oracle `fs_*` → `record_json` → 앱 API·화면 → 다음 날부터 증분(INCREMENTAL), 7일마다 FULL.

발견·승인 로직은 고치지 않았습니다(다른 세션 담당). 연동에서 빠져 있던 부분만 보완했습니다(`811dde6`).

| 확인 항목 | 결과 | 근거 |
| --- | --- | --- |
| 관리자 수동 조치 | **필요 없음** (승인만 하면 됨) | 관리자 승인과 LLM 자동 승인이 같은 음식 서비스(`FoodService`)를 거쳐 ACTIVE 음식을 만듦 |
| 승인 직후 최초 수집 | **개선**: 이전에는 다음 KST 날 첫 정시 점검(최대 하루 이상 대기) → 이제 **다음 정시 점검(최대 약 1시간)** | `OracleExecutionController.supply_new_foods`. 그날 수집이 끝난 뒤 승인된, `fs_food_sync` 행이 없는 음식만 FULL로 한 번 검색. 같은 일일 한도 안에서만 하고, 모자라면 다음 날 자동 수집 |
| 별칭 사용 | 사용함 | 모든 범위의 ACTIVE 별칭이 검색어가 됨(예: match:ko '두바이쫀득쿠키'). 검색어가 바뀌면 다음 실행이 FULL |
| 최초 수집의 과거 범위 | 제한 없음 | FULL = 모든 검색어 × 모든 페이지. 보고일 제한이 없어 1976년 신고까지 들어옴(약과 실측) |
| 기존 제품 재사용·중복 방지 | 재사용 | PK (service, report_no)와 해시. 테스트: 새 음식 '꿀약과'가 약과 제품을 찾아도 `fs_products`·`fs_source_rows` 수가 그대로이고 연결만 1건 추가 |
| 한 제품을 여러 음식이 공유 | 가능 | 연결 PK (food_id, report_no). 테스트: 같은 제품에 연결 2건. 운영 현재 0건 |
| 증분 대상 자동 포함 | 포함 | 첫 성공 뒤 `fs_food_sync`가 생기고, 다음 날 INCREMENTAL (테스트) |
| 추적 종료 시 데이터 | 보존 | RETIRED·MERGED 음식은 더 검색하지 않지만 제품·연결·기록은 지우지 않음 (테스트). 추적만 해지(REVOKE)하면 음식은 ACTIVE로 남아 계속 검색됨(승인 ≠ 추적, 하루 2–4요청) |
| LLM 자동 승인과 호환 | 같은 경로 | 자동 승인도 같은 서비스로 ACTIVE 음식을 만듦. 운영은 현재 SHADOW·`AUTO_APPROVAL_ENABLED=false`라 자동 승인이 실제로 일어나지 않음 |
| 수집 도중 서버 재시작 | 복구 | 음식 하나가 한 트랜잭션이라 반쯤 쓴 음식이 없음. 끊긴 회차는 6시간 뒤 다음 실행이 `FAILED`(`interrupted`)로 닫고, 성공 기록이 없는 음식은 다시 검색. 일일 원장은 요청을 보내기 전에 한 건씩 기록 |

검증 위치: 운영에는 이번 감사 동안 새로 승인된 음식이 없습니다. 운영에 가짜 음식을 넣지 않았습니다. 대신 같은 코드를 SQLite와 Oracle 테스트 스키마(MZ_TEST)에서 검증했습니다.
- `test_a_food_approved_after_the_days_run_is_collected_at_the_next_hourly_pass`
- `test_an_interrupted_run_is_closed_and_its_foods_are_searched_again`
- `test_the_ledger_counts_a_request_before_it_is_sent`

세 테스트는 모두 해당 기능을 끄면 실패합니다(변이 검사 3/3).

## 23. 매칭 품질: 정의와 측정 (요청 §5)

**판정자 한계**: 라벨은 Claude 한 명이 붙였습니다. 아래 수치는 모두 **Claude 판정과의 일치도**이고, 정답 대비 정확도가 아닙니다. 사람 검증 정확도는 아직 **측정되지 않았습니다**.

정의
- 라벨: S = 그 음식 자체(변형 포함, 예: 찹쌀약과), R = 그 음식의 맛·형태를 딴 다른 제품(예: 약과맛 쿠키), U = 이름에 글자만 들어간 무관 제품(예: 곤약과…).
- 규칙 출력: core / derived / other (`foodsafety.match_kind`).
- **core 정의**: 제품명(괄호·공백 제거)에 검색어가 있고, 그 뒤에 '맛·향·스타일' 같은 수식어나 다른 제품 형태 명사(쿠키·분말·믹스 등)가 없고, 식품유형이 향료·소스·세트 같은 재료형이 아닌 제품.
- 양성 = 라벨 S, 양성 예측 = core. TP = core∧S, FP = core∧(R or U), FN = (derived or other)∧S, TN = (derived or other)∧(R or U).
- 정밀도 = TP/(TP+FP), 재현율 = TP/(TP+FN), F1 = 2PR/(P+R).

**0.883 → 0.955 계산식** (분리 표본 150건, 같은 표본):
- v1: core 120건 = S 106 + R 11 + U 3 → 106/120 = **0.883**
- v2: core 111건 = S 106 + R 3 + U 2 → 106/111 = **0.955**

표본
- 모집단: 5개 음식의 1,637개 연결 제품. 층 = 음식 × v1 분류.
- 설계 표본 237건 (seed 20261207, 층화): v2 규칙을 이 표본으로 만들었습니다. 그래서 v2가 이 표본에서 1.000인 것은 성능 근거가 아닙니다.
- 분리 표본 150건 (seed 424242): 약과 core 40·derived 30, 탕후루·버터떡 core 각 30, 피자설기 core 20. 설계 표본과 겹치지 않고, 규칙 수정에 쓰지 않았고, v2 확정 후 한 번 채점했습니다.

| 분리 표본 150건 | TP | FP | FN | TN | 정밀도 (95% Wilson) | 재현율 | F1 |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| v1 | 106 | 14 | 0 | 30 | 0.883 (0.814–0.929) | 1.000 | 0.938 |
| v2 | 106 | 5 | 0 | 39 | **0.955 (0.899–0.981)** | 1.000 | **0.977** |

| 음식별 (분리 표본) | n | v1 P / R / F1 | v2 P / R / F1 |
| --- | ---: | --- | --- |
| 버터떡 | 30 | 0.833 / 1.000 / 0.909 | 0.962 / 1.000 / 0.981 |
| 약과 | 70 | 0.925 / 1.000 / 0.961 | 0.925 / 1.000 / 0.961 |
| 탕후루 | 30 | 0.800 / 1.000 / 0.889 | 0.960 / 1.000 / 0.980 |
| 피자설기 | 20 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| 두쫀쿠 | 0 | 측정 불가 (42건 전부 설계 표본에 사용) | 측정 불가 |

- **모집단 가중 추정**: 층마다 모집단/표본 비율로 가중하면 v2 정밀도 **0.936**, 재현율 1.000, F1 0.967입니다. 대상은 표본이 덮는 층의 1,560개 제품입니다. 약과 core 층(1,024개)의 오분류 3건 무게가 크기 때문에 표본 단순 값보다 낮습니다.
- 표본이 없는 층(두쫀쿠 42, 버터떡·탕후루 derived 각 10, 약과 v1 other 15)은 추정하지 않았습니다.
- 그 밖의 비율: derived 정밀도(라벨 R) v1 30/30, v2 38/39. 무관(U)이 연결된 수 3/150(두 버전 같음). 연결 정밀도(S·R / 연결) 0.980.

측정하지 않은 것과 이유
- **진짜 재현율**: 이름에 검색어가 없는 그 음식의 제품(예: 약과를 '한과'로 신고)은 애초에 검색되지 않습니다. 이를 알려면 109만 건 등록부에 라벨을 붙여야 합니다. 위 재현율 1.000은 "검색된 제품 안에서 S를 core로 잡은 비율"일 뿐입니다.
- **판정자 간 일치도**: 판정자가 1명이라 계산할 수 없습니다.
- **매칭 점수**: 규칙 기반이라 점수가 없습니다. 검토표에는 "해당 없음"으로 두고, 대신 규칙 근거 문장을 넣었습니다.

남은 오분류 6건(v2):
- core인데 R: 약과 통밀 크리스피, 오늘좋은 추억의 약과도나스, 버터떡 먼치킨
- core인데 U: 곤약과 곡물을 품은 새싹 쫀드기, 탕후루소녀 디카페인콜드브루
- derived인데 U: 달콤버터떡볶이분말

이 6건을 고치려면 규칙을 더 바꿔야 합니다. 그러면 분리 표본이 설계에 쓰이게 되므로 새 분리 표본이 필요합니다. 이번에는 바꾸지 않았습니다.

**사람 검토 자료** (`matching/`)
- `review_holdout.csv`(UTF-8 BOM, 엑셀용)와 `review_holdout.html`: 150건 전부.
- 열: 검토 구분, 음식명, 제품명, 식품 유형, 제조업체, 품목제조보고번호, 원재료, 기존 매칭 결과(v1), 개선된 매칭 결과(v2), 매칭 근거, 매칭 점수(해당 없음), Claude 판정, 사람 판정 입력란, 메모.
- 검토 구분: **오분류 의심 6** (v2가 Claude 판정과 다름) / **애매 8** (v1→v2로 바뀐 제품: 믹스·분말·베이스·휘낭시에 생지) / 일반 136.
- 사람 판정을 채우면 `python -X utf8 reports/foodsafety-oracle-2026-12-07/matching/review.py <export> --human <채운 csv>`로 사람 기준 정밀도·재현율과 Claude 일치율을 다시 계산합니다.
- 자동 판정 정확도(Claude 일치도)는 위 표입니다. **사람 검증 정확도는 이 검토 뒤에만 나옵니다.**

## 24. 시계열 분석 가능성 (요청 §6)

날짜 열(운영 1,637제품, `analysis/timeseries.json`):

| 열 | 의미 | 결측 | 가장 이른 값 | 가장 늦은 값 | 비고 |
| --- | --- | ---: | --- | --- | --- |
| I1250 `PRMS_DT` | 품목제조 보고(허가·신고) 일자 | 0 | 1976-02-25 | 2026-12-05 | **출시일 아님** |
| C002 `PRMS_DT` | 같은 값 | 0 | 1976-02-25 | 2026-12-05 | I1250과 1,637/1,637 같음 |
| I1250 `LAST_UPDT_DTM` | 등록 정보 최종 수정일 | 0 | 2016-07-06 | 2026-12-07 | C002 `CHNG_DT`와 1,637/1,637 같음 |
| C002 `CHNG_DT` | 변경일자 (증분 조건) | 0 | 2016-07-06 | 2026-12-07 | 특정 날짜에 몰림: 2026-07-01 132건, 2024-01-17 43건, 2016-07-06 32건 → 일괄 행정 수정일. 배합 변경일로 볼 수 없음 |
| 등록일 | 제공처에 별도 열 없음 | — | — | — | 보고일(`PRMS_DT`)이 유일한 시점 |
| `first_seen_at` / `last_seen_at` | 우리가 처음·마지막으로 받은 시각 | 0 | 2026-12-07 | 2026-12-07 | 수집 시작일 |

연도별 보고 건수(1,637제품): 2019 36 · 2020 30 · 2021 45 · 2022 59 · 2023 326 · 2024 224 · 2025 188 · 2026 487 (2018년까지 242).

**현재 상태 데이터인지 이력 데이터인지**: **현재 상태**입니다.
- 제공처는 보고번호마다 최신 행 하나만 줍니다. 과거 버전을 받을 방법이 없습니다.
- 이력은 우리 수집 시작(2026-12-07)부터 `fs_source_row_history`에 쌓입니다(현재 0행).
- 과거 원재료 구성 변경 여부를 따로 확인했습니다. 이전 파일 캐시(2026-12-06 기록, 1,430제품)와 현재 C002 원문을 비교하면 1,430/1,430 같습니다. 그 사이 바뀐 배합은 없었고, 그 전의 변경은 알 수 없습니다.

계산 가능한 지표 (core 제품 기준; 값은 `analysis/timeseries.json`)

| # | 지표 | 가능 여부 | 예 |
| --- | --- | --- | --- |
| 1 | 음식별 월별 품목제조보고 수 | 가능 | 버터떡 2026-03 83건, 2026-04 38건 / 피자설기 2026-10 39건 / 두쫀쿠 2026-02 11건 / 탕후루 2023년 54건 후 감소 |
| 2 | 누적 고유 제품 수 | 가능 (보고일 기준, 현재 남은 제품만) | 약과 2019년 말 271 → 2026년 1,011 / 탕후루 2022년 6 → 2023년 60 → 114 / 버터떡 2025년 5 → 152 |
| 3 | 신규 제조사 수 | 가능 (음식 안에서 그 제조사의 첫 보고 월) | 버터떡 2026년 77곳, 피자설기 41곳, 두쫀쿠 15곳, 탕후루 2023년 13곳 |
| 4 | 식품유형 변화 | 가능 | 버터떡 2026: 빵류 103·과자 31·떡류 10 / 탕후루: 과.채가공품 / 피자설기: 떡류 80 |
| 5 | 원재료별 제품 수 | 가능 (사용 제품 수, 함량 아님) | 약과: 밀가루 903, 물엿 865, 설탕 662 / 피자설기: 소금 68, 멥쌀 58, 치즈 56 |
| 6 | 원재료 시계열 | **제한적**: 보고 연도별로 셀 수는 있지만, 원재료는 현재 구성이라 "그 해에 쓴 재료"가 아님 | 약과 밀가루 2023 135 · 2024 138 · 2025 116 · 2026 153 |
| 7 | 제조사 성장 | 가능 (제조사별 누적 보고 수) | 두쫀쿠 파파브레드 12/29, 약과 호정식품 64/1,011 |
| 8 | 검색 관심과 비교 | **측정 불가** | NAVER 검색 지수는 화면 요청 때만 조회하고 저장하지 않습니다(`analytics_service` 명시). 트렌드 파이프라인의 검색 시계열 테이블(`tr_series_points`)은 운영에 0행입니다(읽기 전용 확인). 비교하려면 같은 기간·월 단위로 검색 지수를 저장해야 합니다. 지수는 요청 범위 안의 상대값이라 월 보고 수와 같은 축에 놓을 수 없습니다 |

해석 제한과 편향
- 보고일은 **출시일이 아니고**, 보고 건수는 **판매량이 아닙니다**. 하나의 보고로 여러 해 팔 수도 있고, 보고만 하고 팔지 않을 수도 있습니다.
- **생존 편향**: I1250 `PRODUCTION`(생산 종료 여부)이 1,637건 모두 '아니오'입니다. 종료된 제품이 검색에서 빠지는지 표시만 안 되는지 알 수 없습니다. 보고가 취소·삭제된 제품은 보이지 않습니다. 그래서 과거 연도의 건수는 "지금 남아 있는 보고"의 수이고, 과거로 갈수록 적게 셉니다.
- **과거 상태 복원 불가**: 이름·식품유형·원재료 모두 현재 값입니다. 2023년 제품의 2023년 원재료는 알 수 없습니다.
- `LAST_UPDT_DTM`/`CHNG_DT`는 일괄 행정 수정이 섞여 있어(1,637건 중 658건이 보고 연도보다 뒤 해에 수정) 제품 변경 시점으로 쓰지 않습니다.
- 이름 검색 범위의 편향: 이름에 음식명이 없는 제품은 빠집니다(§21).

## 25. 원재료 정규화 검증 (요청 §7)

방식은 그대로입니다: 원문 보존 + 표기 단위 저장 + 별도 분류 라벨. 기준은 운영 추출(`analysis/ingredients.json`)이고, 모든 항목을 프로그램으로 전수 확인했습니다.

| 확인 | 결과 |
| --- | --- |
| 원문 보존: `fs_products.raw_materials_text` = C002 `RAWMTRL_NM` | 1,637/1,637 같음 |
| 조각 원문: `raw_segment`를 원문에서 다시 분해한 결과와 비교 | 1,637/1,637 제품 같음 (공백 포함 그대로) |
| 표시 순서: position 1..n, `order_no` = `RAWMTRL_ORDNO` | 1,637/1,637, 1,637/1,637 |
| 정규화 이름 = NFC + 공백 제거만 | 14,931/14,931 |
| 분류 라벨(kind·rule_group)을 현재 규칙으로 다시 계산 | v1 772/772 같음(배포 전) → v2 772/772 같음(배포·`--rebuild` 후) |
| 고유 수 (전 → 후) | 원문 조각 774 → 정규화 772 → 괄호 밖 이름 729 → 묶음 라벨 568 (v1 569) |
| 여러 표기가 한 이름으로 합쳐진 경우 | 2건뿐, **모두 공백 차이**: '물 엿'·'물엿', '채종유(유채유 또는 카놀라유)'·'채종유(유채유또는카놀라유)' |
| 분류 (v2) | INGREDIENT 636 · ADDITIVE 113 · WATER 2(정제수, 먹는물) · COMPOSITE_LABEL 21(과자·곡류가공품 등 식품유형 이름). v1은 638 · 111 |
| 복합원재료 | 괄호 안 하위 원재료는 `detail_text`로 따로 두고 이름에 섞지 않음 (괄호 상세가 있는 조각 928개) |
| 한 라벨에 같은 원재료가 두 번 | 240개 제품. 제품별 집계는 보고번호를 한 번만 셈(`count(DISTINCT report_no)`) |

**잘못된 묶음 라벨 4건을 찾아 고쳤습니다** (`db71047`, 규칙 v2). 표기 자체는 합쳐지지 않았지만, 묶음 라벨(`rule_group`)이 부분 문자열 때문에 틀렸습니다.

| 표기 | v1 라벨 | v2 라벨 | 영향 제품 |
| --- | --- | --- | --- |
| 메밀가루 | 밀가루 | 메밀 | 약과 core 2 (두 제품 모두 진짜 밀가루도 있어 제품 수는 변화 없음) |
| 메밀볶음 | 메밀볶음 | 메밀 | — (같은 재료로 묶음) |
| 면류첨가알칼리제 | 면류(카다이프 추정) | 첨가물 | 약과 derived 3 |
| 합성향료(4-Hydroxy-2,5-dimethyl-3(2H)-furanone) | '합성향료-furanone)' (괄호 처리 오류) | 첨가물(향료) | 약과 derived 5 |

- 원인: `canonical_ingredient`가 부분 문자열로 묶고(`'밀가루' in '메밀가루'`), 괄호 정규식이 중첩 괄호의 안쪽 ')'에서 멈췄습니다.
- 수정: 안쪽 괄호부터 모두 지우고, '…알칼리제'는 첨가물로, '메밀'을 밀가루 규칙보다 먼저 둡니다.
- 운영 반영: `--rebuild`에 원재료 라벨 재계산을 넣었습니다. API 호출 없이 772개 중 바뀐 4개 라벨과 규칙 버전만 고칩니다. 표기·조각·순서는 그대로입니다.
- v2로 다시 계산하면 772개 중 위 4개만 바뀝니다(768/772 그대로).

그대로 둔 판단(근거 있음, 검토 권장):
- '코코아약과'→카카오, '아몬드약과'→아몬드: 모둠 제품('과줄 약과(중)·(대)')에 든 약과 한 종류가 원재료로 적힌 것. 이름상 코코아·아몬드를 쓴 약과라 라벨을 유지했습니다. 실제 함유 여부는 C002로 확인할 수 없습니다.
- 'CH-40혼합제제'→'CH-40': 상품명 표기라 성분을 확인할 수 없습니다. 추측해서 첨가물로 바꾸지 않았습니다.

**사용 횟수 ≠ 함량**: 원재료 지표는 "그 원재료를 라벨에 적은 제품 수"입니다. C002에는 배합비가 없고, 우리도 추정하지 않습니다.

## 26. 최종 테스트 (요청 §8)

통합 기준: main에서 다른 세션 커밋(mz-6b 트렌드, mz-cf 화면·문서)과 이 작업을 함께 검증했습니다.
배포 순서는 a02a2c6(mz-6b) → **5299ce0(이 작업)** → 8e2955d(mz-cf, 화면·문서) → 555e0de(mz-6b, 트렌드 자동 승인 관문 2개, 12:35 UTC)입니다.
운영 서버 체크아웃은 그 뒤 문서 커밋 a5bc4ea로 재시작 없이 당겨졌습니다. **실행 중인 백엔드는 555e0de 빌드**입니다.

**테스트 대상 코드와 운영 코드의 관계** (전체 SHA가 문서·화면 커밋 때문에 달라서 구분합니다)

| 비교 | 결과 |
| --- | --- |
| 식품안전나라 모듈 (`public_data*`, `foodsafety*`, `public_supply`, `oracle_rss`, `execution_runtime`, `deploy/vm/public_data.sh`) 5299ce0 ↔ 555e0de | **차이 없음** (`git diff` 빈 결과) |
| 백엔드·테스트 전체 5299ce0 ↔ 4d18641 | 차이 없음 (그 사이 커밋은 화면·문서만) |
| 백엔드 전체 4d18641 ↔ 555e0de | 트렌드 3개 파일(`trend_pipeline.py`, `trend_settings.py`, `food_lexicon.py` 주석)과 `tests/test_trend_pipeline.py`만 다름 |
| 555e0de ↔ origin/main a5bc4ea 코드 (`food_trends`, `deploy`, `tests`, `frontend`) | 차이 없음 (a5bc4ea는 문서만) |
| 운영 실행 백엔드 = 전체 회귀를 돌린 코드 | **예: 555e0de에서 Oracle 포함 전체 회귀를 직접 다시 돌림** (아래 첫 행) |

| 구분 | 대상 | 결과 |
| --- | --- | --- |
| 전체 회귀 + Oracle 테스트 스키마(MZ_TEST) | **555e0de (지금 운영 백엔드)** | **975건 실행, 실패 0, 오류 0**. 건너뜀 23: kiwipiepy 미설치 22(mz-6b가 새로 넣은 자동 승인 관문 테스트 2개 포함. 이 2개는 kiwipiepy가 있는 mz-6b 환경의 555e0de 실행에서 통과했다고 mz-6b가 보고함: 오프라인 769건 실행, 실패 0, 오류 0, 건너뜀 229), POSIX 심볼릭 링크 1. 발견 998 = 실행 975 + 건너뜀 23. 외부 접속 시도 0, 운영 DB 차단. 별도 작업 트리 `D:/mz-wt-fs-final` |
| 전체 회귀 + Oracle 테스트 스키마(MZ_TEST) | 5299ce0 (이 작업 배포 코드) | **975건, 실패 0, 오류 0**. 건너뜀 21: kiwipiepy 미설치 20, POSIX 심볼릭 링크 1. 외부 접속 시도 0, 운영 DB 차단 |
| 전체 오프라인 회귀 | 49012d2 (main `db71047`과 코드·테스트 동일, 리베이스 전 커밋) | 748건, 실패 0, 오류 0 (외부 의존 246 건너뜀) |
| 전체 오프라인 회귀 | 통합 main 4d18641 | 749건, 실패 0, 오류 0 (외부 의존 247 건너뜀) |
| Oracle 테스트 스키마 대상 모듈 | `test_public_data`·`test_oracle_rss`·`test_public_supply`·`test_foodsafety`·`test_foodsafety_discovery` (49012d2 = `db71047`) | 126/126, 건너뜀 0 |
| 변이 검사 (새 기능을 끄면 테스트가 실패하는지) | 정시 수집, 끊긴 회차 정리, 요청 전 원장 기록 | 3/3 검출 |
| 증분·중복 제거 | `test_incremental_sync_asks_for_changed_rows_only`, `test_a_rerun_writes_nothing_new`, `test_a_changed_row_keeps_its_previous_version`, `test_a_product_both_search_names_return_is_stored_linked_and_counted_once`(mz-cf) | 통과 (SQLite·Oracle) |
| 자동 실행 | `test_the_automatic_loop_syncs_into_the_store_and_mirrors_the_files`, `test_the_next_days_automatic_run_loads_new_and_changed_rows` + 운영 자동 실행(§20) | 통과 / 운영 첫 자동 실행 성공, 2026-12-08 00:36 KST |
| 신규 음식 연동 | `test_a_food_approved_after_the_days_run_is_collected_at_the_next_hourly_pass` | 통과 (SQLite·Oracle) |
| API 정상·오류 응답 | 운영 내부 포트, 배포 직후 | 없는 제품 404 `PRODUCT_NOT_FOUND`, 잘못된 `match` 400, `limit=0` 400, 없는 음식 분석 404 `FOOD_NOT_FOUND`, 현황 200. **500 재발 없음** |
| 운영 공개 점검 `check_public.py` | 8e2955d (mz-cf), 555e0de (mz-6b) | 각 배포 세션이 실행: 43/43, 43/43. 이 작업 범위 축소(사용자 지시)로 다시 돌리지 않음 |
| 화면 = Oracle (`verify_pd_prod.py`, GET만) | 자동 실행 후 | **37/37 통과** (15:40 UTC, 555e0de). 음식 5개 화면 수 = Oracle 연결 = 현황, core·derived·월별 합, 제품 상세 C002 원재료, 없는 보고번호 404 |
| 운영 브라우저 `browser-check` real | 8e2955d (mz-cf) | 44/44 (mz-cf 실행). 식품안전나라 코드는 그 뒤 바뀌지 않아 다시 돌리지 않음. 이후 화면 변경은 각 담당 세션이 검증 |
| 운영 반응형 `responsive-check` real | 8e2955d (mz-cf) | 26/26 (mz-cf 실행). 1차의 실패 5건("검색 관심" 문구)은 담당 세션(mz-6b) 수정 `a02a2c6` 배포 후 사라짐. 이 작업에서 고치지 않음 |
| 재시작 후 데이터 유지 | 10:19·10:27·10:43·10:54 UTC 재배포 4회 사이의 읽기 전용 추출 비교 | 원천 행 4,704·제품 1,637·연결 1,637·원재료 14,931 그대로. 바뀐 것은 의도한 라벨 4개와 REBUILD 회차 1행뿐 |
| 배포 권한 | `update.sh`를 gjgjs로 `sg docker` 실행, sudo 없음 | 배포 후 root 소유 파일 0, 체크아웃 깨끗함 |

## 27. 팀원 작업과 추가 작업 (누적)

| 영역 | 팀원(100justin, `ee2b01b`·`f3c4c79`) | 1차 추가 (FS-ORACLE-1, `6436d95`…`99041fd`) | 2차 추가 (FS-ORACLE-2, `811dde6`·`db71047`·`5299ce0`) |
| --- | --- | --- | --- |
| 수집 | I1250·C002 호출, 보고번호 결합, 결과 없음 처리 | 전 페이지 수집(1,000행 결함 수정), `CHNG_DT` 증분, 주 1회 FULL, 일일 한도 공유 | 당일 승인 음식의 정시 수집, 끊긴 회차 정리, 요청 전 원장 기록 |
| 저장 | 파일 캐시(7개 항목 요약) | Oracle `fs_*` 10개 테이블, 원문·해시·버전·이력, 이전 캐시 이관 | 원재료 라벨 재계산(`--rebuild`) |
| 연결 | 이름 규칙(core/derived) | 평가 표본 2개, fs-match-v2 | 지표 정의·가중 추정·사람 검토표 150건 |
| 원재료 | 동의어 사전 통합 | 표기 단위 저장 + 별도 라벨 | 잘못된 라벨 4건 수정(규칙 v2), 전수 검증 |
| 분석 | 월별 신고·원재료 빈도 | `/public-data/*` 분석 API | 시계열 7종 가능성·편향 정리, 날짜 열 검증 |
| 앱·화면 | `/public-supply` 1개, Mock | 7개 경로, 제품 시트 원재료 | — |
| 운영 | — | GCP 적재·검증, 500 수정 | 자동 실행 검증, 재배포, 최종 회귀 |
| 테스트 | 오프라인 24개 | SQLite+Oracle 흐름 테스트 | 신규 음식·중단 복구·원장·라벨 테스트 (변이 검사 포함) |

다른 세션의 작업(발견·자동 승인 로직, 트렌드 화면 문구, Explore, 별칭 등록)은 고치지 않았습니다. 배포 순서만 맞췄습니다.

## 28. 측정 결과 정리 (최종 요청 2)

이 절은 §21–§25에서 이미 측정한 값을 다시 모은 것입니다. 감사를 다시 하지 않았습니다.
기준은 운영 MZ_APP 읽기 전용 추출(배포·`--rebuild` 후, 2026-12-07 10:44:59 UTC)입니다. 자동 실행 뒤 바뀐 값은 §20에 따로 적었습니다.

### 28.1 음식별 규모와 원천·정제 건수

| 음식 | 제공처 총건수 I1250 / C002 | 저장 원천 행 I1250 / C002 | 정제 제품 (`fs_products`) | 원재료 원문 / 분해 | 연결 core / derived | 업체 (core / 연결 전체) |
| --- | --- | --- | ---: | --- | --- | --- |
| 약과 | 1,205 / 1,205 | 1,205 / 1,205 | 1,205 | 1,205 / 1,205 | 1,011 / 194 | 168 / 258 |
| 버터떡 | 168 / 168 | 168 / 168 | 168 | 168 / 168 | 152 / 16 | 80 / 90 |
| 탕후루 | 141 / 141 | 141 / 141 | 141 | 141 / 141 | 114 / 27 | 23 / 36 |
| 피자설기 | 81 / 81 | 81 / 81 | 81 | 81 / 81 | 81 / 0 | 42 / 42 |
| 두쫀쿠 | 42 / 42 | 42 / 42 | 42 | 42 / 42 | 29 / 13 | 16 / 28 |
| **합계** | 1,637 / 1,637 | 1,637 / 1,637 (+ LEGACY 1,430 보관) | **1,637** | 1,637 / 1,637 | 1,387 / 250 | 414 (전체) |

- 정제 후 테이블 건수:
  - 업체 414
  - 식품유형 23
  - 원재료 표기 772
  - 제품 × 원재료 14,931 (제품당 1–27개, 중앙값 9)
- 원천 전체 규모(조건 없는 total_count): I1250 1,091,148 · C002 1,091,032. 우리는 승인 음식 이름 검색 결과만 저장합니다(§21).

### 28.2 데이터셋 결합률

| 항목 | 값 |
| --- | --- |
| I1250·C002가 모두 있는 제품 | **1,637 / 1,637 (100%)**, 결합 키 `PRDLST_REPORT_NO` |
| I1250만 / C002만 | 0 / 0 |
| 보고일(`PRMS_DT`)이 두 서비스에서 같음 | 1,637 / 1,637 |
| I1250 `LAST_UPDT_DTM` = C002 `CHNG_DT` | 1,637 / 1,637 |
| 원재료 원문(`RAWMTRL_NM`) 있음 | 1,637 / 1,637 |
| `RAWMTRL_ORDNO` 개수 = 분해 조각 수 | 1,637 / 1,637 |
| 누락 페이지 (저장 행 중 검색어 포함 행 = 제공처 총건수) | 0 (5개 음식 × 2개 서비스 모두 일치) |

### 28.3 수집 가능한 과거 범위

- FULL 검색에는 보고일 제한이 없습니다. 운영 1,637건의 보고일은 **1976-02-25 – 2026-12-05**입니다.
- 결측은 0이고, 형식은 모두 `YYYYMMDD`입니다.
- 제공처는 보고번호마다 **현재 행 하나**만 줍니다. 과거 버전(이전 이름·원재료)은 받을 수 없습니다.
- 우리 이력은 2026-12-07 수집 시작부터 `fs_source_row_history`에 쌓입니다.
- 이전 파일 캐시(2026-12-06, 1,430제품)와 현재 C002 원재료 원문은 1,430/1,430 같습니다.

### 28.4 연도·월 분포 (core 제품, 보고일 기준)

| 연도 | 약과 | 탕후루 | 버터떡 | 피자설기 | 두쫀쿠 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2018년까지 | 238 | 0 | 0 | 0 | 0 |
| 2019 | 33 | 1 | 1 | 0 | 0 |
| 2020 | 28 | 0 | 0 | 1 | 0 |
| 2021 | 43 | 2 | 0 | 0 | 0 |
| 2022 | 53 | 3 | 0 | 0 | 0 |
| 2023 | 147 | 54 | 1 | 0 | 0 |
| 2024 | 167 | 25 | 2 | 0 | 0 |
| 2025 | 129 | 17 | 1 | 0 | 1 |
| 2026 (12-07까지) | 173 | 12 | 147 | 80 | 28 |
| **core 합계** | 1,011 | 114 | 152 | 81 | 29 |

| 월 (core) | 약과 | 탕후루 | 버터떡 | 피자설기 | 두쫀쿠 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2025-01 | 4 | | | | |
| 2025-02 | 5 | | 1 | | |
| 2025-03 | 10 | | | | |
| 2025-04 | 11 | 4 | | | |
| 2025-05 | 14 | 3 | | | |
| 2025-06 | 12 | 1 | | | |
| 2025-07 | 10 | | | | |
| 2025-08 | 11 | | | | |
| 2025-09 | 8 | 5 | | | |
| 2025-10 | 4 | | | | |
| 2025-11 | 25 | | | | |
| 2025-12 | 15 | 4 | | | 1 |
| 2026-01 | 12 | | | | 8 |
| 2026-02 | 4 | 1 | | | 11 |
| 2026-03 | 14 | 1 | **83** | | 3 |
| 2026-04 | 12 | 4 | 38 | | 3 |
| 2026-05 | 7 | | 9 | 2 | 1 |
| 2026-06 | 10 | 1 | 9 | 1 | |
| 2026-07 | 34 | | 3 | 2 | 1 |
| 2026-08 | 24 | 5 | 2 | 4 | |
| 2026-09 | 20 | | 1 | 12 | |
| 2026-10 | 15 | | 1 | **39** | 1 |
| 2026-11 | 16 | | 1 | 17 | |
| 2026-12 (7일까지) | 5 | | | 3 | |

빈칸은 0건입니다. 1976년부터의 전체 월별 값은 `analysis/timeseries.json`과 API `/public-data/foods/{id}/analysis`에 있습니다.
값은 보고 건수이고, 판매량이 아닙니다.

### 28.5 원재료 정규화 전·후

| 단계 | 고유 수 |
| --- | ---: |
| 원문 조각 (`raw_segment`) | 774 |
| 정규화 표기 (NFC + 공백 제거, `fs_ingredients`) | 772 |
| 괄호 밖 이름 (`base_name`) | 729 |
| 묶음 라벨 (`rule_group`, 규칙 v2) | 568 (v1 569) |

| 분류 | v1 | v2 |
| --- | ---: | ---: |
| INGREDIENT | 638 | 636 |
| ADDITIVE | 111 | 113 |
| WATER | 2 | 2 |
| COMPOSITE_LABEL | 21 | 21 |

- 합쳐진 표기는 2건뿐이고, 둘 다 공백 차이입니다('물 엿'·'물엿' 등).
- 잘못된 묶음 라벨 4건을 고쳤습니다(메밀가루 → 메밀, 메밀볶음 → 메밀, 면류첨가알칼리제 → 첨가물, 합성향료(…furanone) → 첨가물). 원문·조각·순서는 그대로입니다(§25).
- 운영 화면 영향: 약과 "첫 원재료 밀가루" 346 → 344 (비율 0.342 → 0.340). 나머지 지표는 같습니다.

### 28.6 매칭 지표 (Claude 판정 기준, 사람 검증 전)

| 지표 | 계산식 | v1 | v2 |
| --- | --- | --- | --- |
| core 정밀도 | TP / (TP + FP) | 106/120 = 0.883 | **106/111 = 0.955** (95% Wilson 0.899–0.981) |
| core 재현율 (검색된 제품 안에서) | TP / (TP + FN) | 106/106 = 1.000 | 106/106 = 1.000 |
| F1 | 2PR / (P + R) | 0.938 | 0.977 |
| 모집단 가중 정밀도 (층별 모집단/표본 가중) | Σ w·TP / Σ w·(TP+FP) | — | 0.936 (F1 0.967) |
| 무관 제품이 연결된 비율 | U / 150 | 3/150 | 3/150 |

- 이 수치는 모두 **Claude 1인 판정과의 일치도**입니다. 사람이 검증한 정확도가 아니므로 독립 검증된 정확도로 쓰지 않습니다.
- 사람 검토 파일 150건:
  - `reports/foodsafety-oracle-2026-12-07/matching/review_holdout.csv` (UTF-8 BOM, 엑셀)
  - 같은 폴더의 `review_holdout.html`
  - 오분류 의심 6건 · 애매 8건 · 일반 136건
- 사람 판정을 채운 뒤 `matching/review.py --human <csv>`로 다시 계산합니다(§23).

### 28.7 서비스에서 쓸 수 있는 분석 지표

| 지표 | 단위·기준 | API |
| --- | --- | --- |
| 월별 품목제조보고 수 | 건, core 또는 연결 전체 | `/public-data/foods/{id}/analysis` `monthly[].products`, `/foods/{id}/public-supply` `monthly_permits` |
| 누적 보고 수 | 건, 보고일 기준 (현재 남은 보고) | 위 월별 값의 누적 |
| 월별·신규·누적 업체 | 곳 | `monthly[].makers`, `new_makers`, `cumulative_makers` |
| 연도 × 식품유형 | 건 | `food_types_by_year` |
| 원재료 사용 제품 수·비율 | 건, 사용 제품 비율 (함량 아님) | `top_ingredients`, `/public-data/ingredients?food_id=` |
| 연도별 원재료 비율 | 비율, 현재 라벨 기준 (제한적) | `ingredients_by_year` |
| 첫 표시 원재료 분포 | 건, core | `market.main_ingredients` |
| 원재료 동시 기재 | 건, core, 상위 12개 재료 | `market.ingredient_pairs` |
| 업체 분포·집중도 (HHI) | 신고 건수 기준 | `market.makers`, `/public-data/makers?food_id=` |
| 식품유형·업종 비율 | 건, 연결 전체 | `market.food_types`, `market.industries`, `/public-data/food-types?food_id=` |
| 데이터 최신성 | UTC 시각 | `/public-data/status`, `last_success_at` |

### 28.8 제공할 수 없는 지표와 이유

| 지표 | 이유 |
| --- | --- |
| 판매량·매출·소비량·시장 점유율 | 원천에 없습니다. **품목제조보고 건수, 제조업체 수, 원재료 사용 품목 수는 판매량·소비량이 아닙니다** |
| 배합비·함량·원재료 사용량 | C002는 원재료 이름과 순서만 줍니다. 추정하지 않습니다 |
| 실제 출시일·단종일 | 보고일만 있습니다. 생산 종료 값은 1,637건 모두 '아니오'입니다 |
| 과거 시점 원재료 구성 | 제공처가 현재 행만 줍니다 |
| 음식의 전체 제품 수 (진짜 재현율) | 이름에 음식명이 없는 제품은 검색되지 않습니다 |
| 사람 검증 매칭 정확도 | 사람 판정이 아직 없습니다 |
| 판정자 간 일치도 | 판정자가 1명입니다 |
| 검색 관심과 제품화 시차 | 검색 시계열이 저장되지 않습니다(NAVER는 요청 때만 조회, `tr_series_points` 운영 0행) |
| 전국 기준선 | 전체를 수집하지 않습니다(하루 50요청 한도·저장 용량, §21) |

데이터 시각화 세션용 인계서는 [HANDOVER_VISUALIZATION.md](HANDOVER_VISUALIZATION.md)입니다.
- 테이블·ERD·조인
- API 명세와 실제 응답 예시
- 음식별 범위
- 지표의 단위와 집계 방법
- 해석 주의
- 새 음식 승인 후 흐름

## 29. 남은 일과 다른 세션 작업

### 29.1 해결되지 않은 항목

| # | 항목 | 상태 | 다음 조치 |
| --- | --- | --- | --- |
| 1 | 사람 검증 매칭 정확도 | **측정 안 됨**. Claude 판정 일치도만 있음 | 사람이 `matching/review_holdout.csv`의 "사람 판정"을 채움 → `review.py --human`으로 재계산 |
| 2 | 알려진 v2 오분류 6건 (약과 통밀 크리스피, 약과도나스, 버터떡 먼치킨, 곤약과…쫀드기, 탕후루소녀 디카페인콜드브루, 달콤버터떡볶이분말) | 그대로 둠 | 사람 검토 뒤 규칙 v3. 고치면 새 분리 표본이 필요 |
| 3 | 새 승인 음식의 운영 연동 | 테스트(SQLite·MZ_TEST)로만 검증. 운영에 새 승인 음식이 없었음 | 첫 승인 때 `/public-data/status`의 `foods[]`와 `runs[]`로 확인 |
| 4 | 검색 관심과 보고 건수 비교 | 측정 불가 (`tr_series_points` 0행, NAVER는 저장 안 함) | 트렌드 담당 세션이 월 단위 검색 지수를 저장할 때 다시 검토 |
| 5 | 'CH-40혼합제제', '코코아약과'·'아몬드약과' 라벨 | 근거 부족으로 유지 | 사람 검토 |
| 6 | 전국 기준선(식품유형별 전체 신고 수) | 구현 안 함 | 필요하면 total_count 조회만 하는 별도 설계 |
| 7 | `origin/feat/foodsafety-oracle-int` 브랜치 | 281719c에 멈춤 (main에는 리베이스한 같은 내용 `811dde6`). 강제 push 금지라 그대로 둠 | 필요 없으면 소유자가 삭제 |
| 8 | 운영 자동 승인 | SHADOW, `AUTO_APPROVAL_ENABLED=false` (소유자 결정 대기) | 이 작업 범위 밖 |
| 9 | 두쫀쿠 새 66건('두바이쫀득쿠키')의 매칭 | 사람 검토 표본에 없음. 미검증 (규칙상 모두 core) | 사람 검토 때 표본에 추가 |
| 10 | 두 검색어가 같은 제품을 찾는 경우 | 운영에서 아직 일어나지 않음(두쫀쿠 두 이름 결과가 겹치지 않음). 테스트로만 검증 | 처음 일어날 때 `/public-data/status`의 연결 수 = 보고번호 수 확인 |
### 29.3 후속 과제 (이번 작업에서 구현하지 않음)

| # | 과제 | 근거 |
| --- | --- | --- |
| F1 | 신규 보고 탐색의 "오늘 실행함"을 원장 파일이나 Oracle에 저장해, 같은 날 재시작 때 다시 돌지 않게 하기 | 재시작마다 최대 3요청을 씀 (§20, 12-07: 재시작 5번에 원장 40 → 50) |
| F2 | 새 음식 당일 수집의 "오늘 시도함"을 저장하기 | 재시작 뒤 같은 새 음식을 다시 FULL로 시도 (§20) |
| F3 | 사람 검증 매칭 정확도 측정과 규칙 v3 (새 분리 표본 포함) | §23, 29.1의 1·2 |
| F4 | 검색 관심 월 시계열 저장 (트렌드 담당과 협의) | §24 지표 8 |
| F5 | 요청 수를 서비스별(I1250·C002)로 회차 기록에 남기기 | 지금은 검색어별 총건수와 페이지 규칙에서 계산해야 함 (§20) |

### 29.2 다른 세션의 작업 (이 작업과 함께 main·운영에 있음, 고치지 않음)

| 세션 | 커밋 | 내용 | 이 작업과의 관계 |
| --- | --- | --- | --- |
| 트렌드 (mz-6b) | `80cbdb4`, `a02a2c6`, `0607f28`, `4d18641` | LLM 프롬프트 v3, '검색어 트렌드' 문구, 트렌드 보고서, 운영 판정 기록 | `a02a2c6`가 1차 반응형 실패 5건("검색 관심" 문구)을 없앰. 배포 순서 a02a2c6 → 5299ce0 |
| 화면·검증 (mz-cf) | `bbc9c38`, `1cde236`, `2fd17db`, `a81c633`, `630677e`, `cc15685`, `66dcd61`, `63983f1`, `13c2ba4`, `8e2955d`, `60a6d04` | Google Trends 질의 계획, public-data 블록, HHI 이름, '아니오' 표기, Explore 도우미, 월 축 고르게, 규칙 v2 후 화면 값 재확인, 후속 보고서 | 규칙 v2 재계산 뒤 화면 값(약과 밀가루 346 → 344)을 독립으로 다시 확인. 12-08 자동 실행 뒤 두쫀쿠 중복 제거를 따로 확인 예정 |
| 별칭·운영 (mz-dx) | 운영 작업 (이 기간 main 커밋 없음) | 두쫀쿠 별칭 '두바이쫀득쿠키'(match:ko) 등록(09:35 UTC), 운영 재배포(10:18·10:26·10:53 UTC, 서버 기록 `status-*-dx.json`) | 별칭 때문에 12-08 두쫀쿠가 FULL(이름 2개)로 검색됨 |

발견·자동 승인 로직, 트렌드 화면 문구, 반응형 결함은 각 담당 세션이 고쳤습니다. 이 작업은 고치지 않고 통합 결과만 검증했습니다.

## 30. 커밋·Push·SHA와 증거 위치

| 위치 | SHA | 비고 |
| --- | --- | --- |
| 로컬 작업 트리 (`D:\mz-wt-fsora-int`) | 이 보고서 커밋 (Push 직후 origin/main과 같음) | 이 보고서 커밋 |
| origin/main | 이 보고서 커밋. 부모 `e0e3d7f` (Push 시점 origin/main) | fast-forward push, 강제 push 없음 |
| GCP 운영 서버 체크아웃 | 체크아웃 a5bc4ea (문서). **실행 중인 백엔드는 555e0de 빌드** (2026-12-07 15:40 UTC 기준) | 식품안전나라 모듈은 5299ce0, 555e0de, `e0e3d7f`, 이 커밋에서 모두 같습니다. 백엔드 전체로는 main이 mz-cf의 배포 전 Google Trends 코드(6fb969b, e0e3d7f)만큼 앞서 있고, 그 배포는 16:30 UTC 이후 mz-cf가 합니다. 이 보고서 커밋은 문서만이라 서버에 반영할 필요가 없습니다 |
| 이 작업의 코드 커밋 (2차) | `811dde6`, `db71047`, `5299ce0` | 1차: `6436d95` … `99041fd` (§17) |

테스트별 커밋:
- 전체 회귀 + MZ_TEST:
  - `555e0de`: 운영 실행 백엔드, 975건·실패 0·오류 0
  - `5299ce0`: 이 작업 배포 코드, 975건·실패 0·오류 0
- 오프라인: `49012d2`(= `db71047`), `4d18641`
- 운영 점검: §26의 각 행

증거
- 저장소 `gcp/fs-oracle2/`:
  - 배포 로그 `deploy-5299ce0.txt`, `--rebuild` 결과, 오류 응답, 배포 전후 상태
  - 추출 비교(`export-diff-*.json`)
  - 자동 실행 증거(`autorun-*`)
  - 검색 시계열 확인(`trend-series.json`)
  - 이번에 쓴 읽기 전용 스크립트(`fs16_*`, `verify_pd_prod.py`, `wait_autorun.py`, `fetch_examples.py`)
- 서버:
  - `/srv/mzfoodtraker/audit/fs-oracle2-20261207T1025Z/` (배포 전 추출)
  - `fs-oracle2-deploy-20261207T1052Z/` (배포·rebuild)
  - `fs-oracle2-autorun-20261207T1538Z/` (자동 실행 후)
- 롤백: `deploy/vm/update.sh a02a2c6`. 롤백해도 저장된 v2 라벨은 그대로 남고, 이전 코드도 그 라벨을 읽을 수 있습니다. 데이터는 지우지 않습니다.
