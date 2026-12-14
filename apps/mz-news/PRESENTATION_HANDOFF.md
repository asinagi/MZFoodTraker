# 발표용 프론트엔드 인계 (frontend-presentation-polish)

- 브랜치: `frontend-presentation-polish`. main `3df106a`에서 만들었고 main에는 병합하지 않았습니다.
- 백엔드, Oracle DB, 수집 파이프라인, 유행 판정 알고리즘은 바꾸지 않았습니다. 바뀐 것은 화면 파일뿐입니다.

## 변경 파일

| 파일 | 내용 |
|---|---|
| `apps/mz-news/public/studio.js` | 문구 정리(순위 변동 추이, 순위 변동, TOP10 진입 일수, 날짜별 순위), 목록 배지(현재 순위·순위 변화 / TOP10 진입 일수), 캐러셀 번호 1..n과 두 목록 구분선, 순위 자료만 있는 메뉴의 기사 화면, 데이터 출처 한 줄 |
| `apps/mz-news/public/app-polish.css` | 사진 없는 목록 행의 같은 크기 틀, 캐러셀 구분선, 출처 글씨 |
| `apps/mz-news/PRESENTATION_HANDOFF.md` | 이 문서 |

이미 main에 있는 파일도 함께 필요합니다: `apps/mz-news/public/presentation/mukping_snapshot_2026-12-15.json` (순위 스냅숏, 2026-12-15 수집).

## 가져오기

```bash
git fetch origin
git switch frontend-presentation-polish
# 또는 내 브랜치에 화면 파일만 가져오기
git checkout origin/frontend-presentation-polish -- apps/mz-news/public/ apps/mz-news/PRESENTATION_HANDOFF.md
```

## 실행

Python 3.9 이상, 별도 패키지 없음.

```bash
cd apps/mz-news
py -3 run_demo.py            # Windows (macOS: bash Start-MZ.command) → http://127.0.0.1:8120/#articles
# 계정 기능 없이 화면만 볼 때
python serve.py --port 8088 --api-port 8030   # → http://127.0.0.1:8088/studio.html#articles
```

- 순위 목록과 순위 그래프는 `public/presentation/` 의 JSON 파일을 읽습니다.
- 음식 기사의 Instagram 관측과 식품안전나라 등록 제품은 팀 공개 API(`https://34-64-236-178.sslip.io`, 읽기 전용)에서 가져옵니다. 인터넷 연결이 필요합니다.
- 주소에 `?live=1`을 붙이면(예: `studio.html?live=1#articles`) 서비스 자체 판정(trend-v2.3) 목록을 보여 줍니다.

## 목록 기준 (발표 모드)

- 지금 뜨는: 현재 순위에 새로 들어오거나(NEW) 오른(▲) 메뉴, 또는 직전 기간에는 TOP10에 없다가 최근 기간에 든 메뉴.
- 꾸준한 인기: 직전·최근 기간 모두 기록된 날의 절반 이상 TOP10에 든 메뉴.
- 목록 왼쪽 번호는 목록 안의 순서이고, 배지의 "현재 n위"는 원래 순위입니다.
- 순위는 게시물 수나 판매량으로 바꾸지 않습니다. 기록이 없는 날은 그래프에서 비워 둡니다.

## 확인 결과 (2026-12-15, 로컬 serve.py, 데스크톱 1280px·모바일 390px)

- Home, News, 음식 기사(자체 관측 있는 메뉴 / 순위 자료만 있는 메뉴), Store, Scrap, 검색을 열어 확인했습니다.
- 가로 넘침, 깨진 이미지, 빈 링크, 내부 코드 노출은 없었습니다. 목록 배지 위치는 모든 행에서 같았습니다.
- 캐러셀 번호는 1–9로 나오고, 누르면 해당 기사로 이동합니다.
- 브라우저 콘솔의 `studio-api/session` 404는 계정 서버 없이 실행할 때 나는 것으로, 화면은 이 기기 저장 모드로 동작합니다(운영과 같음).
