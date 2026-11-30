# MZ제조기 모바일 프론트엔드

기존 static/ 관리 화면 및 food_trends/ 수집·DB 코드는 변경하지 않습니다.

## 실행 (저장소 루트, Windows)
```powershell
# 1) 실제 데이터: 운영 B8 앱 API(읽기 전용, :8020)를 먼저 띄웁니다.
powershell -File scripts\ops\start-oracle.ps1
powershell -File scripts\ops\start-backend.ps1
# 2) 프론트엔드 + 읽기 전용 프록시
.venv\Scripts\python.exe frontend\serve.py --api-port 8020
```
http://127.0.0.1:8088 에서 확인합니다. 가상 데이터로 보려면 `python -m food_trends.app_mock`(:8030)을 띄우고 `--api-port 8030`으로 실행하세요. 화면 상단·상세의 데이터 모드 문구(“DB 관측 기록” 또는 “Mock · 가상 관측 데이터”)로 어느 쪽인지 확인할 수 있습니다.

## 화면별 데이터
| 화면 | 데이터 |
| --- | --- |
| 홈 메뉴 목록 | `GET /api/v1/foods?sort=-last_observed_at` (승인된 음식, 사진 대신 이름 카드) |
| 검색 | `GET /api/v1/foods?q=` (대표명·승인 별칭) |
| 상세 `#/menus/{FOOD_ID}` | `/foods/{id}`, `/timeline`, `/metrics`, `/public-supply` |
| 제품 자료 | 식품안전나라 JSON 파일 가져오기 (제품별 원재료 비교, 파일은 서버로 보내지 않음) |
| 내 검토 | 브라우저 localStorage (`mz-maker:mobile-demo:v1`, `mz-maker:data-reviews:v1`) |

- 조회가 실패하면 오류와 다시 시도만 보여주고 예시 수치로 바꾸지 않습니다.
- `null`(미관측)은 —, 관측 결과 0은 0으로 표시합니다. 공공데이터 `NOT_COLLECTED`는 0건과 다르게 표시합니다.
- SNS 관측 기록과 식품안전나라 신고 건수는 서로 다른 섹션이며 합산하지 않습니다. 신고 건수는 판매량·생산량이 아닙니다.
- 버터떡·두바이 쫀득 쿠키(`butter`, `cookie`)는 화면 시안 메뉴입니다. 홈에서는 빠졌고, 이전에 저장한 검토 기록을 열 때만 시안 화면으로 보입니다.
- 로그인·가입·메일은 시안이며 실제 인증이 아닙니다(계정 생성·비밀번호 저장·전송 없음).

## 검증
```powershell
node --test frontend/tests/data-core.test.cjs
.venv\Scripts\python.exe -B frontend/tests/test_server.py
```
DOM 검증은 jsdom 설치 환경에서 `node frontend/tests/product-dom.cjs`, `node frontend/tests/live-dom.cjs`를 실행합니다(`NODE_PATH`로 저장소 밖의 jsdom을 가리켜도 됩니다).
브라우저 검증 `node frontend/tests/product-flow.cjs`는 Playwright가 필요합니다. Windows에서는 `python3`가 Store 안내 프로그램일 수 있으니 `PYTHON=.venv\Scripts\python.exe`, 설치된 Chrome은 `CHROMIUM_PATH`로 지정하세요.

## 배포와 한계
`python frontend/build_static.py`는 frontend/dist/를 생성합니다. 정적 배포본에는 API 프록시가 없어 목록·상세가 오류 상태로 보입니다(가상 수치로 대체하지 않음). 기존 개인 Sites ID, 배포 자격정보, Git 이력은 이관하지 않습니다. 팀 배포 설정은 합의 후 별도로 연결합니다. 현재 계정은 시안, 검토 저장은 브라우저 로컬이며 B8은 읽기 전용입니다.
서비스 화면과 API의 연결 범위는 SERVICE_FLOW.md를 참고하세요.
