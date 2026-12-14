# MZ제조기 · Android 수업 시연판
Java Activity + Android System WebView. 브라우저 바로가기나 Play Store 출시판이 아닌 설치형 하이브리드 APK입니다. Android 8(API 26) 이상, 최신 Android System WebView 및 인터넷 연결이 필요합니다. iOS에는 설치할 수 없습니다.

### 설치와 실행
본 저장소에는 APK가 포함되지 않습니다. 소스에서 직접 생성한 수업용 APK를 사용하세요. 개인용 실습기기에서 Android SDK Platform Tools의 adb를 쓸 경우:
1. USB 디버깅을 켜고 본인 Mac만 승인한 뒤 `adb devices`로 대상 기기를 확인합니다.
2. `adb install -r MZFood-class.apk` 실행 후 앱 아이콘으로 엽니다.
3. 첫 화면 ‘공개 자료’는 앱에 내장된 화면을 사용합니다. 순위·메뉴·제품·원재료는 팀의 공개 HTTPS API를 읽습니다. 데이터 서버나 인터넷이 끊기면 실시간 자료는 조회할 수 없습니다. 앱 내장 화면은 카카오 키를 포함하지 않아 예비 지도와 군산대 주변 선정 지점을 이용합니다. USB로 연결한 웹 서버에서 카카오 키와 주소가 설정돼 있으면 그 서버의 Store를 사용합니다. 이 빌드는 위치 권한을 요청하지 않습니다.
4. 로그인·스크랩·비교 메모는 별도의 Mac 계정 서버가 필요합니다. 상위 폴더(`apps/mz-news`)에서 `python3 account_server.py --port 8118`로 먼저 실행합니다. 이미 실행 중이라면 중복 실행하지 않습니다. Mac에서 `adb reverse tcp:8118 tcp:8118`을 실행하고 앱 오른쪽 위 **서버 연결 → USB로 연결한 서버 열기 → 연결**을 누릅니다. 이 모드에서는 Mac의 실제 페이지와 계정 API를 같은 출처로 사용합니다. 실습용 정보만 사용하세요. Mac에 TCP 포트를 외부 공개할 필요가 없습니다.
5. 실습 후 앱에서 로그아웃하고 `adb reverse --remove tcp:8118` 실행 후 기기의 USB 디버깅을 해제합니다.

### 개발
macOS + JDK 17 + Python 3.9 이상 + 기본 zip/curl 기반. 프로젝트 폴더에서 `bash tools.sh`로 고정 버전 도구 약 200MB를 내려받아 SHA-256을 확인한 뒤 `bash build.sh`로 APK를 생성합니다. Android Studio나 SDK 전역 설치가 필요하지 않습니다. AAPT2, D8, apksig는 Google Maven, 컴파일용 Android 15 프레임워크는 Robolectric Maven Central을 사용합니다. 프레임워크 JAR은 APK에 포함하지 않습니다.
- 상위 폴더의 `public/`을 빌드 때 읽습니다. `prepare.py`가 `studio.html`을 Android 엔트리로 복사하고 공개 자료 모드의 계정 화면을 분리합니다. USB 연결 후에는 Mac 웹 원본을 사용합니다.
- src/kr/mzfood/app/MainActivity.java: 앱 진입, 뒤로가기, 지도 외부 링크, 공개 조회, USB 모드 전환.
- tools/debug.p12는 재빌드 시 로컬에서 생성됩니다. 서명키는 배포물에 포함하지 않습니다. 다른 키로 재빌드한 앱은 기존 앱 위에 덮어쓸 수 없습니다.
- 빌드에서 검증하는 항목: APK v2/v3 서명, 리소스 정렬과 매니페스트. 웹 파일은 별도로 문법 및 기능을 점검합니다. 실제 안드로이드 기기의 설치·인터넷 조회·지도·로그인·저장 동작은 별도 검증 필요.
- 정식 출시 전: USB용 로컬 HTTP 예외를 제거하고 팀 소유 HTTPS 계정 서버로 통합, 배포용 앱 ID·키·AAB 및 스토어 정책·개인정보 처리·이미지/폰트 라이선스 점검 필요.
