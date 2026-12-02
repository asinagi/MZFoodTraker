# MZFoodTraker 최종 제출 전 종합 감사 보고서 (2026-12-03)

대학 과제 결과보고서·발표 자료의 근거 문서다. 운영 환경(GCP)의 실제 상태와 운영 DB 실측값을 기준으로 썼고, Mock·테스트 결과는 그렇게 표시했다. 실제로 검증하지 못한 항목은 "미검증"·"기록 없음"으로 따로 적었다.

| 함께 보는 문서 | 내용 |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 시스템 구성·수집·정제·발견 흐름, Oracle ERD, API, 화면, GCP 배포, 장애 처리 (§7) |
| [DATA_CATALOG.md](DATA_CATALOG.md) | 원천 데이터 6종 카탈로그 (§4) |
| [CLEANING.md](CLEANING.md) | 정제·정규화 전후 수치와 매핑, 신규 음식 발견 검증 (§5·§6) |
| [FE_P2_AUDIT.md](FE_P2_AUDIT.md) | 남은 프론트엔드 항목 감사와 수정 (§2) |
| [gcp/REPORT.md](gcp/REPORT.md) | GCP 운영 감사·관리자 화면·승인 흐름 (§3·§6·§8, 배포 세션 작성) |
| [captures/user/](captures/user/) | 사용자 화면 실제 데이터 캡처 (§8) |

## 1. 개발 과정 (2026-10-27 ~ 12-03, 커밋 161개(이 보고서 직전 기준))

| 기간 | 단계 | 결과 | 근거 |
| --- | --- | --- | --- |
| 10-26~27 | 기획·통합 감사, A1~A5 | 저장소 시작(10-27), 음식 개체·별칭·승인 이력, 공통 추적 대상·예약, 출처 봉투(Source Envelope) | `reports/integrated-audit-2026-10-26`, `development-a1-a3`, `a4-a5` |
| 10-27~28 | B1~B5 | 요청 계획·할당량, 신뢰성 있는 실행(B3: Outbox·임대·재시도), 공통 적재·품질 규칙(B4), 음식 중심 관측(B5: 검색 근거·정확 별칭 언급·지표) | `development-b1-b2`, `b3`, `b4-b5` |
| 11-02~04 | B6~B8, Oracle 런타임 | Oracle/SQLite 같은 명세 DDL, 이관·대조, Oracle 실행 연결, 모바일 앱용 읽기 전용 API(B8) | `development-b6-b7`, `oracle-runtime-1/2`, `b8-app-api` |
| 11-05~07 | Oracle 운영 전환 | 백엔드 완성, 실연결, 작성자 철회·인계, 운영 스키마 `MZ_APP`로 전환(11-07, SQLite 데이터 이관·거부 0) | `development-oracle-*-2026-11-0x` |
| 11-13 | 전체 개발 감사 | 기획 의도와 구현 대조, 수집 4종 감사 | `project-development-audit-2026-11-13` |
| 11-30~12-01 | 통합·안정화·자동 수집 | PR 통합, 모바일 프론트 실데이터 연결, 자동 수집 승인·가동(12-01), 발견 v1, YouTube 영상·NAVER 즉석 조회 화면 | `development-pr1-pr2-integration`, `final-stabilization`, `auto-collection` |
| 12-01~02 | 발견 품질·운영 전환 | 식별/유행 판단 분리(발견 v2), 식품안전나라 신규 신고 발견, NAVER 뉴스·블로그·카페 후보 확인, MZ_TEST 잠금, **GCP 운영 전환(12-01 18:41Z)**, 프론트 P1 결함 9건 | `development-discovery-quality`, `operations-2026-12-02`, `frontend-p1-2026-12-02` |
| 12-02~03 | 최종 감사·동결 | FE-P2 감사, 공공데이터 월별 그래프·태그 오류, 식품안전나라 KST 갱신 결함 수정, 데이터 감사 스크립트, 이 보고서 | 이 폴더 |

기획과 달라진 점: 쇼핑인사이트는 추가하지 않기로 결정(12-03). NAVER 지수·검색 결과는 약관상 저장하지 않고 즉석 조회만 한다. YouTube는 영상별 표시만 하고 음식 지표로 쓰지 않는다. 별도 "카테고리 탐색 화면"은 기획 문서에 없었고, 음식 유형(요리·제품·재료·음식 개념) 분류로 구현되어 있다.

## 2. 완료된 기능

| 영역 | 기능 | 운영 검증 |
| --- | --- | --- |
| 수집 | Google 트렌드 RSS 30분, Instagram 1시간(3쪽), YouTube 6시간, 식품안전나라 하루 1회, 신규 신고 발견, 보존 정리 1시간 | GCP 24시간: RSS 48/48, Instagram 576회 모두 200, YouTube 40회 모두 200 |
| 즉석 조회 | NAVER 검색어 트렌드(사용자 버튼), NAVER 뉴스·블로그·카페(관리자 버튼), 저장 없음 | 실제 HTTP 200 (12-01~03) |
| 정제 | 출처 봉투·인증정보 차단, 품질 규칙 16종, 중복 제거, 결측 상태, 보존 만료 | FAIL 0, 중복 RSS 64.8%·Instagram 92.2%·YouTube 60.0% 제거 |
| 정규화·연결 | FOOD_ID, 대표명·별칭(NFC·공백), 정확 별칭 연결, 별칭 승인 시 재연결, 식품안전나라 품목보고번호 연결 | 연결 295, 재연결 116 |
| 발견·승인 | 발견 v2(식별·유행 분리), RSS 분류, 신고 음식명, 관리자 승인·별칭 연결·거절, 승인 후 추적 시작 | 후보 34개 대기, 복구본에서 승인 흐름 시연 |
| 분석 | 일·주 추이, 기간 값·증감(완전 관측일 때만), Instagram 7일 순위/최근 관측 목록, 출처별 수집 상태 | 공개 API 10개 경로 |
| 화면 | 모바일 웹 홈·검색·상세·내 검토·자료 화면, 관리자 화면 | 실제 데이터 반응형 26/26, 화면 점검 44/44(12-02) |
| 운영 | GCP VM 3컨테이너, HTTPS, 관리자 인증·잠금, 백업·복구 훈련, 일일 지표, 공개 점검 스크립트 | [gcp/REPORT.md](gcp/REPORT.md) |

## 3. 실제 데이터 수집량 (운영 DB, 2026-12-02 16:32Z)

| 출처 | 요청 [원천] | 응답 레코드 [원천] | 적재 레코드 [DB] | 고유 항목 [DB] | 비고 |
| --- | ---: | ---: | ---: | ---: | --- |
| Google 트렌드 RSS | 66 | 660 | 660 | 232 (+이전 370) | 11-07부터 |
| Instagram | 795 (+상태 미기록 2) | 6,029 | 5,051 | 394 (+이전 185) | 7일 고유 해시태그 5/28 |
| YouTube | 76 | 3,522 | 1,761 | 705 | 29일 보존 |
| NAVER DataLab | 2 (자동 시절) + 즉석 조회 | — | 저장 0 | 0 | 정책상 저장 금지 |
| NAVER 뉴스·블로그·카페 | 관리자 확인 시 | — | 저장 0 | 0 | 정책상 저장 금지 |
| 식품안전나라 | 하루 50회 한도 안 (12-02 원장 22회) | 음식 5개 | 파일 5개 | 제품 42~1,000 | JSON 파일 |

DB 전체: 52개 테이블. 백업 기준 69,830행(12-02 02:22Z), Oracle 볼륨 4.656 GB. 일별 요청·성공률은 [../operations-2026-12-02/EVIDENCE.md](../operations-2026-12-02/EVIDENCE.md).

## 4. 정제 전후 변화

[CLEANING.md §1](CLEANING.md#1-한눈에-보는-정제-전후-oracle-운영-이후-live_api-2026-11-07--12-02) 표가 기준이다. 요약: 적재 레코드 RSS 660·Instagram 5,051·YouTube 1,761 → 검증 탈락 0 → 고유 항목 232·394·705(중복 428·4,657·1,056 합침) → RSS 602개 중 600개 비음식 분류 → Instagram 정확 별칭 연결 게시물 284(활성). 품질 경고(WARN)는 버리지 않고 표시: 상한 165, 선택 필드 없음 1,293.

## 5. 데이터 정규화·연결 구조

`source_items`(출처+외부 키) → `item_snapshots`(본문 해시) → `run_items`(회차 등장) → `item_query_matches`(검색 근거) → `food_mentions`(승인 별칭 정확 일치) → `food_entities`(FOOD_ID) ← `food_aliases`. 지표는 `metric_observations`(음식×출처×실행, coverage). 식품안전나라는 품목보고번호로 I1250·C002를 합친 음식별 JSON. 그림·ERD는 [ARCHITECTURE.md §3·§5](ARCHITECTURE.md).

## 6. 발견·추적 알고리즘의 실제 동작

[CLEANING.md §11](CLEANING.md#11-신규-음식-발견-알고리즘-검증-6). 최근 자동 실행(12-02 17:01Z): 게시물 256, 해시태그 856, 필터 탈락 856(게시물 수 부족 526 등), 새 후보 0. 누적 후보 Instagram 33·RSS 1 모두 검토 대기, 운영 DB 관리자 판정 0. 정답 데이터가 없어 정확도·재현율은 계산하지 않았다. 승인 음식 5개는 모두 Instagram·YouTube 추적 중.

## 7. 테스트 결과 (최종 코드 `aed8518`, origin/main `02906ea` 병합 포함)

| 테스트 | 결과 |
| --- | --- |
| 전체 Oracle 회귀 (MZ_TEST, 잠금) | **839개 / 실패 0 / 오류 0**, 건너뜀 1(배포 테스트의 POSIX 심볼릭 링크, Windows에서 불가) — [요약](regression/oracle-test-summary.json) |
| 전체 오프라인 회귀 | **641개 / 실패 0 / 오류 0**, 건너뜀 199(Oracle 전용) — [요약](regression/offline-test-summary.json) |
| 프론트 단위 `data-core` / 프록시 `test_server` | 37/37 / 17/17 |
| DOM `live-dom` / `product-dom` | 통과(FE-P1·FE-P2-06·월별 그래프 회귀 포함) / 12검사 |
| API 계약 (`app_contract --check`), Mock B8 점검 | 최신 / 통과 |
| 데이터 감사 스크립트 `test_data_audit` | 통과(SELECT만·본문 미출력 검사) |
| 실제 브라우저(배포 후 운영 실데이터) | 배포 `6463108` 운영 화면(GET만): 반응형 **26/26**(320·360·390·430·1280px, 가로 스크롤·콘솔 오류·400 이상 0) [결과](real-browser/responsive-result.json), 폭별 화면 점검 실제 모드 **44/44** [결과](real-browser/browser-check-result.json) |

## 8. GCP 운영 상태

[gcp/REPORT.md](gcp/REPORT.md) 요약:
- **접속:** https://34-64-236-178.sslip.io (Caddy HTTPS, Let's Encrypt)
- **컨테이너:** caddy·app·oracle, 재시작 0회
- **수집기:** live-automatic, 출처 4개, running, 일시 중지 아님
- **Oracle:** 볼륨 영속(4.656 GB), NOARCHIVELOG
- **백업:**
  - 매일 18:30 UTC Data Pump 덤프와 스냅숏을 같은 SCN으로, SHA256 기록, 7세트 보관
  - 디스크 스냅숏 19:00 UTC, 7일 보관
  - 복구 훈련에서 52개 테이블 69,830행이 완전 일치
  - 재설치 후 첫 예약 실행(12-02 18:30:01Z): Data Pump 1분 10초·ORA 오류 0, 덤프와 무결성 스냅숏 같은 SCN 2508127(52개 테이블 103,169행), 파일 3개 SHA256 일치, 6세트 보관
- **재시작 복구:** 배포 재시작과 DB 60초 정지 훈련 모두 자동 복구
- **인증정보:** Instagram 토큰 만료 2027-01-29(데이터 접근 2027-02-28), YouTube·NAVER 키는 만료 개념 없음
- **중복 수집 방지:** PC 표시 파일과 서버 출처별 단독 작성자
- **보안:**
  - 공개 포트 80·443뿐, SSH는 IAP 대역만, Oracle·관리 포트는 내부망
  - 관리자 화면은 Basic 인증과 잠금, 비밀정보는 서버 `/etc/mzfoodtraker`에만 둠
- **반영 후 확인 (배포 `6463108`, 2026-12-02 18:16Z, 배포 세션):**
  - 공개 점검 `check_public.py` 34/34, 수집기 configured·running, 일시 중지 아님, 마지막 점검 18:16:29Z
  - Instagram 마지막 성공 18:00:16Z, RSS 18:13:40Z, 차단 0, 컨테이너 3개 healthy
  - 식품안전나라 KST 갱신 수정이 운영에서 동작: KST 12-03분 5개 음식 모두 갱신, 실패 0, 하루 50회 중 10회. 화면 조회일 "12월 3일 03:15"
  - 프론트: 월별 신고 그래프가 약과 203개월 전체를 화면에 맞춰 보여 줌([캡처](captures/user/07-public-supply.png), 수정 전 [user-before](captures/user-before/07-public-supply.png)), 검색 "더 보기" 코드 배포 확인

## 9. 현재 비용과 예상 비용

| 항목 | 내용 |
| --- | --- |
| 외부 API | 모두 무료 한도 안: Instagram Graph(무료), YouTube(하루 10,000단위 무료, 오늘 검색 5/40), NAVER API HUB(한시적 무료, 검색 하루 25,000·데이터랩 월 50,000), 식품안전나라(공공데이터), Google RSS(공개). **추가 과금 0** |
| GCP | 무료 등급이 아니라 **무료 체험 크레딧**(₩403,070, 2027-03-02 만료)으로 운영. e2-standard-2·100GB·고정 IP·스냅숏 기준 14일 약 ₩56,000 **[추정, 공개 단가 계산]**. 예산 알림 ₩50,000. 실제 청구 누계는 콘솔에서만 볼 수 있어 **기록 없음** |
| 크레딧 이후 | 같은 구성 월 약 ₩120,000 수준 **[추정, 위 14일 추정의 비례]**. 과제 종료 후 VM 중지·스냅숏만 보관 등으로 줄일 수 있음(결정 필요) |

## 10. 남은 결함과 시스템 한계

| 구분 | 내용 |
| --- | --- |
| 데이터 한계 | Instagram은 음식당 3쪽 상한이라 값 대부분이 하한(LIMITED, 화면 "n건 이상"). YouTube "음식 이름" 검색에 동음이의 영상이 섞임(예: 약과 ↔ "약 과"). 식품안전나라 약과는 조회 상한 1,000건. NAVER 값은 요청마다 상대값이라 누적·비교 불가 |
| 발견 | 운영 DB에서 자동 후보 판정 0건 → 실제 정확도 미검증. 실행별 발견 수치는 메모리에 최근 1회만(이력 없음). 직전 7일 관측이 쌓이기 전(12-08 이전)에는 유행 판단 대부분 INSUFFICIENT_DATA |
| 화면 | FE-P2 디자인·코드 정리(태블릿 배치, CSS 정리, 공통 모듈, 시안 코드 분리, 사진, 애니메이션, 스크린리더 실사용 점검, 테스트 한 명령 실행) 미완. 두 검토 저장소는 읽기 연결만 |
| 관리 화면 | Oracle 백엔드에서 옛 Instagram·NAVER·YouTube 패널은 의도된 "서비스 미연결"(503). 실행 상태 API의 `live_enabled`·`automatic_enabled`가 항상 false로 나옴(화면은 이 값을 쓰지 않음) |
| 미구현 | 실제 회원가입·로그인(시안), 서버 측 검토 저장·기기 동기화, 제품별 원재료 비교 API, 신규 발견 후보의 사용자 화면 노출, 쇼핑인사이트(추가 안 함) |
| 운영 | GCP 비용은 크레딧 만료(2027-03-02) 후 유료. 백업은 같은 VM 디스크와 스냅숏(외부 보관 없음) |
| 검증 못 한 것 | 실제 청구 금액, 스크린리더 실사용, 실데이터에서 NAVER 그래프 자동 점검(버튼 1회 캡처만), 자동 발견 후보의 운영 판정 결과 |

## 11. 접속 방법

| 대상 | 방법 |
| --- | --- |
| 사용자 | https://34-64-236-178.sslip.io (모바일 웹, 로그인 불필요. 데스크톱에서는 가운데 모바일 화면) |
| 관리자 | https://34-64-236-178.sslip.io/admin/ — HTTP Basic 인증(계정·비밀번호는 서버 `/etc/mzfoodtraker/app.env`, 소유자 보관). 15분 안 5회 실패 시 잠금 |
| 서버 | `gcloud compute ssh mzfoodtraker --zone asia-northeast3-a --project mzfoodtraker-5622 --tunnel-through-iap` → `cd /srv/mzfoodtraker/repo`, 배포 `deploy/vm/update.sh`, 감사 `sg docker -c 'bash deploy/vm/audit_gcp.sh'`, 지표 `deploy/vm/metrics.sh` |
| 로컬(개발 PC) | `scripts\ops\start-all.ps1`(조회만, 수집은 클라우드에서만). Mock: `python -m food_trends.app_mock` + `python frontend/serve.py --api-port 8030` |

## 12. 최종 커밋 SHA

| 구분 | SHA |
| --- | --- |
| 최종 코드(전체 회귀 통과: Oracle 839/0/0, 오프라인 641/0/0) | `aed8518` |
| 운영 서버에서 실행 중인 코드 | `6463108` (= 위 코드 + 배포 세션 병합, 2026-12-02 18:16Z 배포) |
| 배포 세션의 GCP 감사 문서 | `d6be10f` (문서만) |
| `main` = `origin/main` 최종 | 이 보고서를 마무리하는 문서 전용 커밋(바로 위 `d6be10f`의 다음). 서버 작업 트리도 재시작 없이 같은 SHA로 맞춤 |

## 13. 발표 자료용 증거 파일

| 용도 | 파일 |
| --- | --- |
| 사용자 화면(실제 데이터, 390px) | `captures/user/01-home.png`(홈), `02-trending.png`(지금 뜨는 음식), `04-search.png`(검색), `05-detail-first.png`(상세 첫 화면), `06-observations-7d/30d.png`(관측 추이), `07-public-supply.png`(식품안전나라), `08-youtube.png`(영상), `09-naver.png`(NAVER 검색어 트렌드, 버튼 1회), `10-source-status.png`(수집 상태), `11-desktop-detail.png`(데스크톱), `captures.json`(화면별 설명) |
| 관리자 화면(운영, GET만) | `gcp/captures/admin-summary.png`, `admin-recent-summary.png`, `admin-execution-overview.png`(자동 수집 상태·예산), `admin-food-registry.png`(발견 후보·승인 음식) |
| 승인 과정(백업 복구본) | `gcp/captures/approval-restored-copy/restore-01~06.png`, `approval-flow.json` |
| Oracle 실제 저장 데이터 | `gcp/server-audit-20261202T163233Z/data_audit.json`(테이블별 집계·필드 형태·외래 키), `db.json`, `oracle.txt` |
| 운영 상태 | `gcp/status-20261202T172913Z.json`, `gcp/server-audit-*/services.txt`, `backups.txt` |
| 일별 지표 | `../operations-2026-12-02/EVIDENCE.md`, `metrics_2026-12-02.json` |
| 수정 전후(프론트) | `../frontend-p1-2026-12-02/before·after·real-before·real-after/`, `captures/user-before/07-public-supply.png` |
| 테스트 | `regression/oracle-test-summary.json`, `regression/offline-test-summary.json`, `../frontend-p1-2026-12-02/` 결과 JSON |

캡처·JSON에는 API 키·비밀번호·토큰이 없다(배포 세션 검사, Instagram 계정 ID는 "MASKED"). Mock 화면은 이 폴더의 캡처에 쓰지 않았다(필요하면 화면 머리글의 "Mock · 가상 데이터" 배지로 구분됨).
