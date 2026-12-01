# 팀 협업 규칙 (Git·책임 분리)

기준일 2026-12-01. 저장소 https://github.com/asinagi/MZFoodTraker , 기본 브랜치 `main`.

## 1. 역할

| 영역 | 담당 | 주요 경로 |
| --- | --- | --- |
| **백엔드** | 프로젝트 소유자 | `food_trends/`, `static/`(관리 화면), `scripts/`, `tests/`, `docs/app-api/`, `data/`, 루트 설정 파일 |
| **프론트엔드** | 프론트엔드 팀원 | `frontend/` 전체 (`public/`, `tests/`, `serve.py`, `build_static.py`, `README.md`, `SERVICE_FLOW.md`) |
| 공동 | 둘 다 (PR 검토 필수) | `docs/handoff/` |

백엔드 담당이 하는 일: 외부 데이터 수집, Oracle DB, 정제·정규화, 음식 발견·추적 알고리즘, 앱 API 구현과 오류 수정, 운영 환경, 데이터 정책과 **API 계약(`docs/app-api/`) 변경**.

프론트엔드 담당이 하는 일: 모바일 웹 화면, UI/UX, 반응형 레이아웃, API 데이터 렌더링, 검색·상세·그래프, 사용자 인터랙션, 로딩·오류·빈 상태, 프론트엔드 테스트, 접근성, 프론트엔드 버그 수정.

### 작업 경계 (프론트엔드 팀원)

- `frontend/` 밖의 파일은 수정하지 않는다. 특히 `food_trends/`, `static/`, `tests/`, `scripts/`, `docs/app-api/`.
- `frontend/serve.py`의 프록시 허용 경로(`API_PATH`)와 `public/data-core.js`의 `validEndpoint`는 **앱 API에 실제로 있는 GET 경로만** 허용한다. 경로를 넓히려면 API 변경 요청이 먼저다.
- 운영 Oracle 접속 정보, `.env`, 관리 토큰, 외부 API 키는 받지도 쓰지도 않는다. 프론트엔드 개발은 Mock 서버로 충분하다 ([FRONTEND_HANDOFF.md](FRONTEND_HANDOFF.md)).
- 새 프레임워크·빌드 도구·npm 런타임 의존성을 도입하지 않는다(현재: 빌드 없는 HTML·CSS·JS). 도입이 필요하면 이슈로 먼저 합의한다. 테스트 전용 도구(jsdom, Playwright)는 저장소 밖에 설치해 `NODE_PATH`로 쓴다.

## 2. 브랜치

`main`에서 작업 브랜치를 만든다. 하나의 브랜치 = 하나의 기능 또는 관련된 수정 묶음.

```
frontend/<주제>      예: frontend/mock-date-fix, frontend/responsive-fix, frontend/chart-readability, frontend/ux-polish
backend/<주제>       (백엔드 담당)
docs/<주제>
```

```powershell
git switch main
git pull
git switch -c frontend/chart-readability
# ... 작업 ...
git add frontend/public/live-menus.js frontend/tests/data-core.test.cjs   # 파일을 지정해서 추가 (git add . 지양)
git commit -m "frontend: 30일 그래프 막대 폭과 날짜 라벨 정리 (FE-P1-03)"
git push -u origin frontend/chart-readability
```

- 커밋 메시지 첫 줄에 영역(`frontend:`)과 작업 ID([FRONTEND_TASKS.md](FRONTEND_TASKS.md))를 적는다.
- 오래 걸리는 브랜치는 `git fetch` 후 `git rebase origin/main`(또는 merge)으로 자주 맞춘다. **강제 푸시는 자기 작업 브랜치에서만**, `main`에는 절대 하지 않는다.

## 3. Pull Request

1. GitHub에서 `main` 대상으로 PR을 연다. 제목에 작업 ID.
2. PR 본문에 다음을 적는다.
   - 무엇을 왜 바꿨는지, 관련 작업 ID
   - 변경 파일 목록이 `frontend/` 안인지
   - 실행한 검증과 결과 (아래 4절 명령의 출력 요약)
   - 화면 변경이면 360px·390px·데스크톱 캡처 (Mock 화면은 캡처에 `[MOCK]`과 "Mock · 가상 관측 데이터" 표시가 보이게 둔다)
3. 백엔드 담당이 변경 파일과 검증 결과를 확인하고 `main`에 병합한다. 팀원은 자기 PR을 직접 `main`에 병합하지 않는다.
4. 검토 의견은 같은 브랜치에 커밋을 추가해 반영한다.

PR 하나에 기능 변경과 대규모 파일 이동·서식 정리를 섞지 않는다(검토가 불가능해진다). 파일 분리·이동은 별도 PR.

## 4. 병합 전 필수 검증 (프론트엔드)

```powershell
node --test frontend/tests/data-core.test.cjs
py -3.12 -B frontend/tests/test_server.py
# jsdom 설치 후 (FRONTEND_HANDOFF.md 5절)
node frontend/tests/product-dom.cjs
node frontend/tests/live-dom.cjs
```

화면을 바꿨다면 Mock 환경에서 직접 열어 360px·390px·768px·데스크톱을 확인한다. Playwright가 있으면 `node frontend/tests/product-flow.cjs`.

`main`은 항상 실행 가능해야 한다. 테스트가 실패하는 코드를 `main`에 직접 푸시하지 않는다.

## 5. API 변경 요청

화면에 필요한 데이터가 앱 API에 없으면 프론트엔드에서 가짜 값을 만들지 말고 GitHub 이슈로 요청한다. 제목 `[API 요청] ...`, 본문:

```
화면/작업 ID:
필요한 데이터와 이유:
제안 경로·파라미터:            (예: GET /api/v1/foods/{food_id}/public-supply/products)
제안 응답 예시(JSON):
null/0/미수집을 어떻게 구분할지:
없을 때 화면은 어떻게 동작하는지(임시 처리):
```

백엔드 담당이 정책(출처 약관, 보관 기간)과 계약 호환성(`/api/v1`은 필드 추가만 허용)을 검토해 `docs/app-api/`와 함께 구현한다. 구현 전까지 화면은 "API 미지원"으로 표시한다(현재 제품별 원재료 비교가 이 방식).

이미 알려진 요청 후보는 [FRONTEND_HANDOFF.md](FRONTEND_HANDOFF.md) 7절에 있다.

## 6. 같은 파일 동시 수정

`frontend/public/index.html`(약 120KB, 화면 마크업과 인라인 CSS 3블록), `app.js`, `live-menus.js`는 거의 모든 작업이 건드린다. 두 사람이 동시에 수정해야 하면:

- 착수 전 이슈·메신저로 "어떤 파일의 어떤 부분"을 맡는지 적고 병합 순서를 정한다.
- 먼저 병합되는 PR이 끝난 뒤 다음 브랜치를 `origin/main`으로 rebase하고 충돌을 해결한다. 충돌은 최신 쪽으로 덮어쓰지 말고 두 변경의 의도를 모두 살린다.

## 7. 비밀정보

- `.env`, `data/oracle-prod/*.env`, `data/ops-prod/run/admin-token`, 각종 토큰은 Git·PR·이슈·메신저·스크린샷에 올리지 않는다.
- `.gitignore`가 `*token*.json`, `auth*.json` 같은 이름을 자동으로 제외한다. 문서 파일 이름에도 이런 단어를 쓰지 말고, `git add -f`로 강제 추가하지 않는다.
- 실수로 비밀정보를 커밋했다면 푸시하지 말고 백엔드 담당에게 바로 알린다(푸시했다면 해당 키를 폐기·재발급해야 한다).

## 8. 백엔드 담당의 운영 규칙 (참고)

- 1인 백엔드 작업은 검증 후 직접 커밋·푸시하던 기존 방식을 유지할 수 있다. 단 `frontend/`를 바꾸는 변경은 PR로 올려 팀원이 볼 수 있게 한다.
- 외부 API 실호출, 자동 수집 설정 변경, 운영 DB(`MZ_APP`) 변경, 배포는 각각 소유자 승인 후 수행한다.
- 같은 PC에서 여러 작업 세션이 돌 때는 세션마다 별도 worktree를 쓰고, 공유 작업 트리의 index에 파일을 staged 상태로 남기지 않는다.
