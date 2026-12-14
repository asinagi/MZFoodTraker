# MZ제조기 · 시연판 소스 전달본
2026-12-15 (KST) 기준. 새로고침해서 보는 8120 로컬 시연판의 소스를 묶었습니다. 기존 팀 서비스의 main이나 운영 서버를 덮어쓰는 배포본은 아닙니다.

## 맥 / PC에서 바로 실행
Python 3.9 이상이 필요합니다. 별도 Python 패키지는 필요하지 않습니다.

- macOS: 이 폴더에서 `Start-MZ.command`를 열거나 터미널에서 `bash Start-MZ.command`를 실행합니다.
- Windows: `Start-MZ-Windows.bat`를 열거나 이 폴더에서 `py -3 run_demo.py`를 실행합니다.
- 기본 포트는 8120입니다. 이미 사용 중이면 다음 빈 포트에서 브라우저를 엽니다. 고정하고 싶다면 `python3 run_demo.py --port 8120`. 이 컴퓨터에서만 접속할 수 있으니 팀원은 각자 실행합니다.

처음 실행하면 `runtime/mz-local.db`와 키가 빈 `public/kakao-local-config.js`가 생깁니다. 기존 키 파일은 건드리지 않습니다. Git에서 받은 버전에는 데모 계정이 없으므로 회원가입 화면에서 로컬 테스트 계정(15자 이상 비밀번호)을 만드세요. `seed/mz-sample.db`는 선택 사항인 빈 스키마입니다. 기존 개인 DB, 계정, 세션, 키는 들어있지 않습니다.

## 카카오맵 Store 켜기
1. 카카오 개발자 앱에서 카카오맵을 활성화하고 JavaScript SDK 도메인에 실행 주소(예: http://127.0.0.1:8120)를 등록합니다. 포트가 다르면 그 주소도 등록합니다.
2. public/kakao-local-config.js의 빈 문자열에 **본인 팀의 JavaScript 키**를 넣고 새로고침합니다. 같은 이름의 .example.js에서 빈 설정을 다시 복사할 수 있습니다. REST 키/어드민 키는 넣지 마세요. 이 파일은 Git과 APK에서 제외됩니다.
3. Store에서 군산대 중심 1.5km의 카페·음식점을 분류별로 최대 10곳 조회합니다. 목록과 핀이 연결되고, 길찾기는 카카오맵으로 이동합니다. 키가 없거나 지도 SDK를 불러오지 못하면 검증해 둔 학교 주변 장소와 예비 지도를 표시합니다. 거리는 직선거리이며 영업·판매·재고를 보장하지 않습니다. 위치 권한은 요청하지 않습니다.

## 구성
- **Home**: 서비스 안내와 News·Store·Scrap 바로가기.
- **News**: TOP 5 사진 슬라이드, 자동/수동 수평 전환, 기사 목록·증감, 등록 제품과 원재료 비교. 모션 감소 설정 존중.
- **Scrap**: 사진 왼쪽·제목 오른쪽의 전폭 저장 기사, 제품 비교 메모.
- **계정**: 회원가입·로그인, 현재 비밀번호 확인 후 변경, 로그아웃, 별도 삭제 화면. 새 비밀번호를 저장하면 기존 다른 로그인 세션을 종료합니다.
- public/: 웹 화면, 이미지와 폰트, 카카오 연동·예비 지도.
- account_server.py / serve.py: 로컬 SQLite 계정·세션·스크랩, 팀 공개 HTTPS 메뉴 데이터 조회. 데이터 서버 자체와 원본 데이터베이스는 이 ZIP에 포함되지 않습니다. 공개 메뉴·제품과 지도는 인터넷이 필요합니다.
- android/: Java/WebView 소스와 수업용 빌드 절차(Android APK나 서명키는 미포함). USB 계정 모드는 포트 8118을 쓰므로 Android README를 참고해 별도로 실행하세요. 8120의 최신 웹 시연 결과가 설치형 기기에서 검증된 것은 아닙니다.
- deploy/: 선택용 Docker/Caddy/SMTP 설정 예제. 운영 배포용 HTTPS/SMTP/키/DB 값은 포함하지 않았습니다. Docker는 로컬 지도 설정을 이미지에 넣지 않으므로 운영에서 지도를 쓰려면 설정 파일을 /app/public/kakao-local-config.js에 읽기 전용으로 제공하고 운영 도메인을 등록하세요.
- test_accounts.py, tests/: 계정 흐름 및 순위 증감 테스트. 공개 웹 화면의 실제 카카오 응답은 8120 시연판에서 별도로 확인했습니다.

## 테스트
    python3 -m unittest -v test_accounts
    node --test tests/test_rank_badges.mjs

지도 개발 문서: https://apis.map.kakao.com/web/guide/
