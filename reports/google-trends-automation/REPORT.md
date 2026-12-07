# GT-PIPELINE-1 보고: Google Trends Explore 수집 파이프라인

작성 2026-12-07 · 대상: 프로젝트 소유자와 운영자

## 요약

- trendspyg와 google-trends-browser-fetch를 분석했습니다. 순수 함수(위젯 파서, 기간 분할, 이음 수식)만 MIT 고지와 함께 이식했고, 그 과정에서 결함 11개를 고쳤습니다. 요청·위장·브라우저 자동화 코드는 가져오지 않았습니다([UPSTREAM_ANALYSIS.md](UPSTREAM_ANALYSIS.md)).
- 기존 VM·Docker·Oracle·trend worker 위에 공통 배치 모델, Oracle gt_* 테이블 12개, 중복 제거, 작업 스케줄러, 엄격한 이어 붙이기, 관리 화면, 앱 API·화면을 만들었습니다([INTEGRATION.md](INTEGRATION.md)).
- Google 접근 경로를 경로별로 판단했습니다. robots.txt가 막은 Explore 화면 자동화와 위장하는 trendspyg는 금지, 허용 여부가 불명확한 `/trends/api/*`는 요청하지 않음, 공식 API는 소유자 신청이 필요합니다. 자동 어댑터 4개는 모두 정책 관문에서 거절되고, 실제 입력은 관리자 수동 CSV뿐입니다([COLLECTION_POLICY.md](COLLECTION_POLICY.md)).
- 이음 기준값은 운영 CSV의 모양으로 검증했습니다(창 90일·겹침 30일, 이음새 흔들림 ≤ 0.35). 자동 시험 결과는 [TEST_RESULTS.md](TEST_RESULTS.md)에 있습니다.

## 요구사항별 결과

| 요구 | 결과 |
|---|---|
| 오픈소스 분석·필요 모듈만 이식 | 파서(trendspyg 1.9.0 `9f07b25`), 분할·이음(gtbf `e9f4adb`), MIT 전문 포함 |
| robots.txt·약관 경로별 확인, 불명확·금지 경로 요청 없음 | 경로 7개 판단, Explore 관련 요청 코드 0줄 |
| CAPTCHA·차단·제한·인증 우회 없음 | 429·CAPTCHA·403·로그인 → 회로 열고 정지, 관리자만 닫음, 재시도·우회 없음 |
| 자동 어댑터 기본 비활성·명시적 권한 검증 | 정책 ACTIVE(코드) + 스위치 + 구현 + 회로 + 한도(기본 0) + robots.txt. 권한이 없으면 "연결됨"으로 표시하지 않음 |
| 승인 음식 → 작업 → 어댑터 → 공통 모델 → 품질 → 적재 → Oracle → 분석 API → 화면 | 구현(지금은 작업이 "제공처 대기", CSV가 충족) |
| 메타데이터·원본과 보정 분리·반복 적재 무중복·CSV와 어댑터 겹침 규칙 | 내용 해시·출처 고유, 원본 테이블과 추정 테이블 분리, 최신 수집일 + 방식 우선순위 |
| 이어 붙이기: 엄격, 실패 시 채우지 않음, 추정 표시, 기준 검증 | 실패 코드 9개, 점 0개, "추정치" 분리 표시, 실험 A·B·C |
| 작업 종류(신규·증분·장기·비교·관련·지역)·중복 방지·동시성·재시도·마지막 성공·429 정지 | `gt_jobs` 6종 + 후보 검색어 확인, `job_key` 고유, 임대, 지수 백오프, `last_success_at`, 회로 |
| 관리 화면 | 어댑터·권한, 음식별 범위, 작업, 오류·차단, 적재·중복, 배치 원본 값·추정, 제안 |
| 앱 화면 | 장기 추세(영역 차트·기간·정점·최근 변화·이동평균·생애주기·재유행), 연관 검색어(인기·급상승·네트워크·변화), 비교(같은 조회 안 트리맵·사분면·순위 변화), 지역 |
| 관련 검색어 → 후보, 자동 승인 없음 | 관리자 "후보로 올리기" → 기존 후보 검토 대기열 |
| 기존 수집기 보호, NAVER 제한, 운영·MZ_TEST 분리 | 기존 수집 코드 변경 없음, NAVER 값 미사용, Oracle 시험은 MZ_TEST 잠금 아래에서만 |
| Cloud Run·BigQuery·과금 서비스 없음 | 없음 |

## 버전

| 항목 | 값 |
|---|---|
| 개발 브랜치 | `feat/data-expansion` |
| 기능 커밋 | `3b8f691` (보고서 수치 반영 커밋은 그 뒤) |
| main 병합 | 이 보고서 커밋까지 fast-forward (2026-12-07 14:2x UTC) |
| 운영 배포 | 16:30 UTC 이후(식품안전나라 자동 수집 창이 끝난 뒤) 예정. 배포 뒤 이 줄을 고칩니다 |
| gt 스키마 | v1 (`gt_schema_migrations`) |
| 앱 API | 경로 22개, `GET /api/v1/foods/{food_id}/search-trends` |

## 운영 상태

- 배포해도 자동 수집은 일어나지 않습니다. `GT_JOBS_ENABLED`는 설정하지 않았고, 모든 자동 어댑터가 정책에서 거절됩니다.
- 운영 gt_* 스키마 생성과 기존 CSV 적재(`gt_store --migrate`, `--sync-csv`)는 배포 뒤 다른 세션과 협의해 실행합니다. 실행 전에는 앱의 "Google 트렌드 분석"이 "자료가 아직 없어요"로 나오고, 기존 파일별 Explore 화면은 그대로입니다.

## 소유자가 할 일

1. Google Trends API 알파 테스터 신청: `https://developers.google.com/search/apis/trends`. 승인되면 키를 서버 `app.env`에만 넣고, 이용 조건과 한도를 알려 주세요. 자세한 내용은 [COLLECTION_POLICY.md](COLLECTION_POLICY.md) 5절에 있습니다.
