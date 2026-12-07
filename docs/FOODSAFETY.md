# 식품안전나라 공공데이터 연동

유행 음식의 **공급 쪽 정보**를 식약처 공공데이터로 보강합니다.

- 1단계 `food_trends/foodsafety.py`: 음식 이름으로 조회·정제·분석하는 독립 모듈
- 2단계 `food_trends/public_supply.py`: 승인된 음식(FOOD_ID)과 별칭에 연결하고 앱 API `GET /api/v1/foods/{food_id}/public-supply`로 제공
- 3단계 `food_trends/public_data.py` (FS-ORACLE-1): I1250·C002 원본 행·제품·제조사·식품유형·원재료·음식 연결을 운영 Oracle(`MZ_APP`)의
  `fs_*` 테이블에 저장하고 `/api/v1/public-data/*`로 제공. 아래 [3단계](#3단계-oracle-저장-fs-oracle-1) 참고

1·2단계는 DB를 읽기만 합니다. 3단계의 `fs_*` 테이블은 핵심 스키마(TARGET_SCHEMA_VERSION 10)와 따로 버전을 관리하며(`fs_schema_migrations`),
운영자가 명시적으로 `--migrate`를 실행할 때만 만들어집니다.

| 파일 | 역할 |
| --- | --- |
| `food_trends/foodsafety.py` | 조회·분석·캐시·CLI |
| `tests/test_foodsafety.py` | 오프라인 테스트 13개 (2026-11-09 실제 응답 일부를 고정 데이터로 사용) |

## 사용하는 공공데이터

| 서비스ID | 이름 | 쓰는 항목 |
| --- | --- | --- |
| `I1250` | 식품(첨가물)품목제조보고 | 제품명, 제조사, 식품유형, 허가(신고)일, 용도 |
| `C002` | 식품(첨가물)품목제조보고(원재료) | 제품별 원재료 목록 |

두 데이터는 품목보고번호(`PRDLST_REPORT_NO`)로 연결합니다.

## 설정

`.env`에 인증키를 추가합니다 (`.env`는 git 제외 대상이라 커밋되지 않습니다).

```
FOODSAFETY_I1250_KEY=품목제조보고_인증키
FOODSAFETY_C002_KEY=원재료_인증키
# 키가 하나뿐이면 대신 FOODSAFETY_API_KEY= 하나만 넣어도 됩니다.
```

## 실행

```bash
# 요약 출력 (공급 추이, 핵심 원재료, 최근 제품)
python -m food_trends.foodsafety 두쫀쿠 --alias 두바이쫀득쿠키

# 전체 JSON
python -m food_trends.foodsafety 약과 --json

# 캐시 무시하고 다시 조회
python -m food_trends.foodsafety 약과 --refresh

# 음식 분석 + 핵심 재료 상위 3개의 공급업체까지
python -m food_trends.foodsafety 두쫀쿠 --alias 두바이쫀득쿠키 --suppliers 3

# 재료 하나의 제품·공급업체만 조회
python -m food_trends.foodsafety 피스타치오 --ingredient
python -m food_trends.foodsafety 카다이프 --ingredient
```

- 결과는 `data/foodsafety/*.json`에 캐시되고, 같은 조회는 API를 다시 부르지 않습니다.
- 1회 요청 1,000건, 검색어당 기본 최대 5,000건(`--max-rows`로 조정).

## 결과 항목

| 항목 | 의미 |
| --- | --- |
| `counts.products` | 별칭 검색 결과를 품목보고번호로 중복 제거한 제품 수 |
| `counts.core` / `derived` | 음식명 뒤에 맛·색·포장 표현만 오면 `core`(그 음식 자체·변형, 예: `두바이쫀득쿠키 말차`, `6개입`), 케이크·스프레드·키트·`~맛`·`~향`·`~스타일`이 오면 `derived`(그 음식 맛의 다른 제품, 예: `두쫀쿠케익`, `하루단백바 두쫀쿠맛`). **이름 규칙 기반 추정**이며 2026-11-09 두쫀쿠 108건 기준으로 맞춤. |
| `monthly_permits` | 월별 허가(신고) 건수 = **공급 추이**. SNS 관심도 추이와 겹쳐 보면 진입 시점 판단 근거가 됩니다. |
| `top_ingredients` | core 제품 기준 원재료 빈도. `share`는 그 재료를 쓴 제품 비율이며 **함량이 아닙니다**. |
| `products` | 제품 목록(최신순): 제품명, 제조사, 식품유형, 허가일, 원재료 |

## 재료별 제품·공급업체 (`--ingredient`, `--suppliers N`)

재료명으로 품목제조보고(I1250)를 검색해 **재료로 쓰는 제품**과 그 **제조사(공급업체)**를 정리합니다.

- 재료용 판단(추정, 2026-11-10 피스타치오 실제 결과로 조정):
  - 제외: 쿠키·케이크·카스텔라·샌드·파운드·단백·프로틴 등 완제품 표현, `피스타치오향`·`피스타치오맛`(향료·맛 변형),
    완제품 식품유형(빵류·과자·떡류·캔디류 등)인데 페이스트·스프레드·분말 같은 확실한 재료 형태가 아닌 것
  - 포함: 재료 그 자체(`피스타치오`, `세척탈각피스타치오`, `구운가염피스타치오`), 용도에 원료·제과·제빵·업소용,
    이름에 페이스트·분태·분말·스프레드·컴파운드·코팅 등 형태어
  - 브랜드명만 붙은 원물(`세튼 피스타치오`)처럼 놓치는 경우가 있음
- 검색어당 기본 최대 5,000건 조회. 전체 건수보다 적게 조회하면 요약에 `※ 전체 N건 중 M건만 조회함` 표시.
- `--suppliers N`은 핵심 재료 상위 N개를 자동 조회합니다(`INGREDIENT_SEARCH_TERMS`).
  - 검색어 변환: `면류(카다이프 추정)` → `카다이프`, `카카오` → `카카오분말`+`코코아분말`
    (`카카오`만 쓰면 색소·그래놀라·음료가 섞임)
  - 건너뜀: 설탕·소금·물엿·식물성 기름·견과류·밀가루·계란·초콜릿(너무 흔해 소스·향료 결과로 넘침),
    버터·분유(축산물이라 이 데이터에 거의 없음), 마가린
  - 두쫀쿠 기준으로는 카카오 → 카다이프 → 피스타치오가 자동 조회됨
- 향료·착색료·혼합제제·복합조미식품 유형은 재료용에서 제외합니다.
- 결과는 `data/foodsafety/ingredient-*.json`에 캐시됩니다.
- **가격·온라인 판매처는 공공데이터에 없습니다.** 다음 단계에서 네이버 쇼핑 검색 API로 보강 예정.

## 원재료 정리 규칙

- 괄호 내용 제거: `콩기름(대두유)` → `콩기름` (괄호 안 쉼표로 쪼개지 않음)
- 제외: 정제수, 식품첨가물, 과자류, 캔디류, 곡류가공품 등 묶음 표기와 화학명 첨가물(`D-소르비톨`, `~나트륨`, `~산`)
- 동의어 통합: 중력분·박력분·소맥분 → 밀가루, 코코아·카카오 → 카카오, 화이트컴파운드·초콜릿 → 초콜릿, 가공버터 → 버터, 채종유·대두유·해바라기유 등 → 식물성 기름, 땅콩 또는 견과류가공품 → 견과류, 건면·숙면·면류 → 면류(카다이프 추정) 등
- 식품유형 묶음 표기(당류가공품, 과자, 기타농산가공품, 식용유지류 등)는 재료가 아니므로 제외
  (`INGREDIENT_SYNONYMS`, `INGREDIENT_STOPWORDS`에서 수정)

## 한계

- 이름 **포함** 검색이라 다른 음식이 섞일 수 있습니다(`derived`로 표시만 하고 제외하지 않음).
- 허가(신고)일은 실제 출시일과 다를 수 있습니다.
- 품목제조보고 대상 제품만 나옵니다. 매장에서 직접 만들어 파는 메뉴(즉석판매)는 대부분 포함되지 않습니다.

## 2단계: FOOD_ID 연결과 앱 API

```bash
# 승인된 음식 전체 (B8과 같은 저장소를 읽기 전용으로 엶)
python -m food_trends.public_supply --store sqlite --database data/trends.sqlite3
python -m food_trends.public_supply --store oracle-production
# 한 음식만, 캐시 무시
python -m food_trends.public_supply --store oracle-production --food FOOD_... --refresh
```

- 음식 목록: `FoodAnalytics.foods()` (B8 음식 목록과 같은 기준: 승인된 활성 음식, 활성 별칭). 병합된 음식은 대상 음식으로만 조회.
- 저장: `data/foodsafety/by_food/<FOOD_ID>.json` (git 제외). 음식 하나가 실패해도 나머지는 계속하고, 실패 목록은 출력에 남김.
- 앱 API: `python -m food_trends.app_api ...`가 위 폴더를 읽기만 함(`--public-supply-dir`로 변경). 외부 호출 없음.
  - `state=NOT_COLLECTED`: 아직 sync하지 않은 음식 (0건과 다름)
  - 기록 파일이 깨졌거나 버전·음식이 맞지 않으면 503 `DATA_UNAVAILABLE` (미수집과 구분, 다시 sync하면 복구)
  - `recent_products[].report_no`: 품목보고번호(제품 식별자, FOOD_ID와 다름)
  - 병합된 이전 음식 ID로 요청하면 대상 음식의 기록을 반환
  - 음식 상세(`/foods/{food_id}`) 응답은 바꾸지 않고 하위 경로를 추가함 (1.x 규칙: 추가만)
- Mock 서버: `FOOD_MOCK_DUJJONKU`·`FOOD_MOCK_YAKGWA`에 가상 값(`[MOCK]` 표시), 나머지는 NOT_COLLECTED.
  예시: `docs/app-api/examples/food-public-supply*.json`
- 테스트: `tests/test_public_supply.py` (11개, 외부 접속 없음)

## 3단계: Oracle 저장 (FS-ORACLE-1)

| 테이블 | 키 | 내용 |
| --- | --- | --- |
| `fs_schema_migrations` | version | 이 테이블 묶음의 스키마 버전(1)·체크섬 |
| `fs_collection_runs` | run_id | 수집·이관·재계산 회차(LEGACY_IMPORT·SYNC·REBUILD), 요청 수, 신규·변경 제품 수, 상태 |
| `fs_source_rows` | (service, report_no) | 제공처 응답 행 원본 JSON(I1250·C002) 또는 이전 캐시 요약(LEGACY), 해시·버전 |
| `fs_source_row_history` | (service, report_no, version_no) | 내용이 바뀐 행의 이전 버전 (덮어쓰지 않음) |
| `fs_products` | report_no | 품목제조보고번호 기준 제품 한 건(I1250 우선, 원재료는 C002) |
| `fs_makers` | maker_id = `LCNS_`+인허가번호 | 제조사 (인허가번호 UNIQUE) |
| `fs_food_types` | food_type_id | 식품유형(PRDLST_DCNM, 이름 UNIQUE) |
| `fs_ingredients` | ingredient_id | 정규화 원재료 표기(공백 제거·NFC). 서로 다른 표기를 합치지 않음 |
| `fs_product_ingredients` | (report_no, position) | 제품별 원재료 표시 순서·원문 조각·C002 순번 |
| `fs_food_links` | (food_id, report_no) | 승인 음식 ↔ 제품 연결: 찾은 검색어, `match_kind`(core·derived·other), `match_version`, ACTIVE·REVOKED |
| `fs_food_sync` | food_id | 음식별 마지막 시도·성공·전체 검색 시각, 제공처 총건수, 앱 기록(`record_json`, 파일 기록과 같은 형식) |

운영 서버(GCP)에서는 `deploy/vm/public_data.sh`로 실행합니다(일회성 컨테이너, 운영 승인 파일은 컨테이너 안에서만 생성).

```bash
deploy/vm/public_data.sh --migrate                          # fs_* 테이블 생성 (명시적, 다시 실행해도 그대로)
deploy/vm/public_data.sh --import-legacy /data/foodsafety   # 이전 캐시 파일 이관 (API 호출 없음)
deploy/vm/public_data.sh --sync --full --max-requests 30    # 전체 재검색 (공유 일일 한도 원장에 함께 기록)
deploy/vm/public_data.sh --verify-records /data/foodsafety/by_food   # Oracle 기록과 파일 기록 비교 (읽기 전용)
deploy/vm/public_data.sh --status                           # 건수·음식별 수집 상태·최근 회차 (읽기 전용)
deploy/vm/public_data.sh --rebuild                          # 원재료 분류 라벨·연결 분류·기록 재계산 (API 호출 없음; 규칙 버전이 바뀐 배포 뒤 실행)
```

- **자동 수집**: 서버의 자동 루프(`oracle_rss.refresh_supply`, live-automatic 모드에서만)가 하루 한 번(KST) `sync_due`를 실행합니다.
  `fs_*` 테이블이 없으면 이전처럼 파일 갱신(`daily_refresh`)을 하고, 생긴 뒤에는 Oracle에 저장한 다음 파일(`by_food/*.json`)을 Oracle 기록으로 다시 씁니다(복사본).
  하루 요청 한도(기본 50, `FOODSAFETY_DAILY_LIMIT`)는 원장 파일(`FOODSAFETY_LEDGER`) 하나를 신규 제품 탐색(`foodsafety_discovery`)과 함께 씁니다.
  원장은 요청을 보내기 **전에** 한 건씩 기록하므로, 수집 도중 프로세스가 멈춰도 이미 보낸 요청이 한도에서 빠지지 않습니다.
  로컬 PC는 수집하지 않습니다(운영 서버만).
- **당일 승인된 음식**: 그날 자동 수집이 끝난 뒤 승인된 음식(관리자 승인이나 트렌드 브리지 자동 승인; 둘 다 같은 음식 서비스를 거쳐 `ACTIVE` 음식이 됨)은
  아직 `fs_food_sync` 행이 없습니다. 다음 정시 점검(1시간마다)이 그 음식만 FULL로 한 번 검색합니다(모든 검색어·모든 페이지, 그래서 과거 품목제조보고도 함께).
  같은 일일 한도 안에서만 하고, 한도가 모자라거나 실패하면 다음 날 자동 수집에서 검색합니다. 이미 저장된 제품은 다시 쓰지 않고 연결만 추가합니다
  (한 제품이 여러 음식에 연결될 수 있음). 결과는 `last_supply.new_food_runs`에 남습니다. 관리자 수동 조치는 필요 없습니다.
- **중단된 회차**: 수집 중 서버가 재시작되면 그 회차는 `RUNNING`으로 남습니다. 다음 `sync_due`가 6시간 넘은 `RUNNING` 회차를
  `FAILED`(`error_kind='interrupted'`)로 닫고, 그 회차에서 성공하지 못한 음식은 성공 기록이 없으므로 다시 검색합니다(음식 하나는 한 트랜잭션이라 반쯤 쓴 음식은 없음).
- **추적 종료**: 음식이 `RETIRED`/`MERGED`가 되면 더 검색하지 않지만, 그때까지 저장한 제품·연결·기록은 지우지 않습니다.
  추적만 해지(REVOKE)한 음식은 음식 자체가 `ACTIVE`로 남아 계속 검색합니다.
- **증분 수집**: 제공처는 `CHNG_DT`(변경일자) 조건을 지원하지만 기간이 7일을 넘으면 거부합니다(ERROR-303). 그래서 음식마다 최근 성공 하루 전부터
  `PRDLST_NM`+`CHNG_DT`로 바뀐 행만 받고(INCREMENTAL), 7일마다 또는 검색어가 바뀌면 전체 재검색(FULL)을 합니다. 삭제된 제품은 FULL에서만 알 수 있어
  그때 보이지 않은 연결을 REVOKED로 바꿉니다(행은 지우지 않음).
- **재실행 안전**: 같은 행은 해시가 같으면 다시 쓰지 않고, 바뀐 행은 이전 버전을 이력 테이블로 옮깁니다. 음식 하나는 한 트랜잭션이라 실패한 음식은 이전 상태를 유지합니다.
- **연결 분류(fs-match-v2)**: `foodsafety.match_kind(제품명, 검색어, 식품유형)`. 제품명 규칙 추정이므로 화면에 "추정"임을 알립니다.
  표본 평가는 `reports/foodsafety-oracle-2026-12-07/matching/`에 있습니다.
- 앱 API는 `fs_food_sync.record_json`을 읽고(마이그레이션 전에는 파일), `/api/v1/public-data/*`는 읽기 전용 트랜잭션으로 조회만 합니다(`docs/app-api/README.md`).
- 테스트: `tests/test_public_data.py` (SQLite 대역 + Oracle 테스트 스키마 `OraclePublicData`, 끝나면 `fs_*` 테이블 삭제)

## 다음 단계 후보 (팀 합의 필요)

1. ~~파일 기록 대신 Oracle 테이블로 저장~~ → 3단계에서 구현
2. 승인·별칭 변경 시 즉시 sync (새로 승인된 음식은 다음 정시 점검에서 검색함; 기존 음식의 별칭 변경은 다음 날 자동 수집에서 FULL로 다시 검색)
3. 재료별 가격·판매처: 네이버 쇼핑 검색 API (공공데이터 아님, 가격은 저장하지 않고 조회 시 사용)
4. 핵심 원재료를 근거로 AI 기본 레시피 생성
