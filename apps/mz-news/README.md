# MZ제조기 · 앱 공통 UI와 백엔드

현재 폴더의 로컬 실행: Python 3.9 이상에서 `python3 account_server.py --port 8118`, 다음 주소를 엽니다. <http://127.0.0.1:8118/>

- 팀 데이터: 기존 공개 API로 메뉴, 기간별 관측, 신고 제품, 원재료를 조회합니다. 팀 운영 Oracle에 쓰지 않습니다.
- 앱 상태: SQLite에 계정·세션·이메일 작업·기사 스크랩·비교 메모를 저장합니다. 기존 로컬 계정 DB는 유지합니다. HTTPS 공개 모드에서는 별도 DB와 발신 SMTP 설정이 필요합니다.
- 출시 설정: `deploy/README.md` / 역할별 비판 리뷰·브라우저 검증: `RELEASE.md`. 현재 폴더는 앱이 연결할 백엔드와 공통 UI 소스이며 APK 또는 IPA가 아닙니다.

## 이 브랜치에서 달라진 것

- 기존 팀 서버의 배포 코드나 데이터 적재를 수정하지 않고 독립 경로에 앱을 추가했습니다. Android는 `android/README.md` 참고.
- 1면과 메뉴 기사가 같은 주간 순위 데이터를 사용합니다. 기사 목록은 빨간 ▼ 하락, 파란 ▲ 상승, — 변화 없음. 관측 조건 차이로 전주와 비교할 수 없는 항목은 별도 표기합니다.
- 사진과 지도 핀의 출처: 피자설기·탕후루·약과 이미지는 메뉴를 설명하는 연출 이미지입니다. 지도는 OpenStreetMap, 지도 UI는 Leaflet입니다. Pretendard 글꼴의 라이선스는 `public/assets/Pretendard-OFL.txt`에 포함했습니다.
- APK, 빌드 도구, 서명 키, 메일 설정, 사용자 DB와 대화 링크는 이 브랜치에 넣지 않았습니다.

## 팀 공유용 SQLite 파일

`seed/mz-sample.db`는 실제 계정·비밀번호 해시·세션·저장 기록이 없는 초기 DB입니다. 복사본에서 실행하세요.

```sh
cp -n seed/mz-sample.db mz-local.db
python3 account_server.py --port 8118 --db mz-local.db
```

각자 로컬에서 가입한 계정과 스크랩은 복사본에만 저장됩니다. GitHub에 같은 초기 DB를 올리는 일은 팀의 계정 데이터를 실시간으로 공유하는 것과 다릅니다. 실제 회원 DB와 SQLite의 `-wal`, `-shm` 파일은 커밋하지 않습니다.
