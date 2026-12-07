# Google 트렌드 Explore CSV 받기·올리기 체크리스트

승인된 음식 5개(두쫀쿠·버터떡·약과·탕후루·피자설기) 전부를 덮는 조회 22개, 받을 파일 37개(선택 2개 더하면 39개)입니다. 조회 조건이 이미 들어간 링크를 관리자 화면이 행마다 보여 줍니다. 받은 파일을 그 행에 올리면 서버가 검색어·기간·파일 종류를 확인하고 이름을 정리해 저장합니다.

## 왜 자동으로 받지 않나

- `trends.google.com/robots.txt`가 모든 자동 접근에 `Disallow: /trends/explore?`를 겁니다(2026-12-07 다시 확인). Google 서비스 약관은 robots.txt를 어기는 자동 접근을 금지합니다.
- 그래서 Playwright, 브라우저 MCP, Claude in Chrome 같은 도구로 Explore 화면을 열거나 내려받기를 누르지 않습니다. CAPTCHA 우회나 접근 제한 회피도 하지 않습니다. 이 세션에는 브라우저 연결 도구도 없습니다.
- 사람이 자기 브라우저에서 링크를 열고 내려받기를 누르는 것은 정상 사용입니다. 그 뒤 정리·검증·저장은 관리자 화면이 맡습니다.
- 서버 자동 수집은 지금처럼 GCP에서만 돕니다. 이 CSV는 별도 수동 가져오기입니다. 유료 서비스는 쓰지 않습니다.

## 비교 그룹 설계

| 행 종류 | 내용 | 읽는 법 |
| --- | --- | --- |
| 비교 그룹 (`group1-12m`, `group1-5y`) | 5개 음식을 한 요청에 넣음 | 음식끼리 비교되는 곳은 이 파일 안뿐입니다. 0~100은 이 요청의 최고점 기준입니다 |
| 저검색량 비교 (`low1-12m`) | 비교 그룹 12개월 파일에서 대부분 0이나 `<1`로 눌리거나 최고점이 10 이하인 음식이 둘 이상이면 계획에 자동으로 생깁니다 | 눌린 음식끼리만 다시 비교한 새 요청입니다. 비교 그룹 값과 잇거나 섞지 않습니다 |
| 단독 (`solo-…`) | 음식 하나, 30일·90일·12개월·5년 | 음식마다 자기 최고점이 100인 별도 척도입니다. 모양(오르내림)만 보고 다른 음식·다른 기간과 수치로 비교하지 않습니다 |

검색어는 대표명과 승인 별칭을 OR(`+`)로 묶습니다. 예: `두쫀쿠 + 두바이쫀득쿠키`. 아래 링크는 `두바이쫀득쿠키` 별칭 등록 뒤 기준입니다. 별칭이 바뀌면 검색어도 바뀌므로 **관리자 화면의 링크가 기준**입니다. 등록 전에 받은 두쫀쿠 파일은 검색어가 달라 거절됩니다.

## 도우미로 하기 (권장)

main(`630677e` 이후)을 받은 checkout에서 실행합니다. 관리자 계정은 `app.env`에서 읽고 화면에 내지 않습니다.

```
python deploy/vm/trends_explore_guide.py --env "D:\mz 제조기\data\deploy-gcp\app.env"          # 남은 행을 차례로
python deploy/vm/trends_explore_guide.py --env "D:\mz 제조기\data\deploy-gcp\app.env" --list   # 계획과 상태만 보기
```

1. 도우미가 행과 받을 파일을 보여 줍니다. Enter를 누르면 기본 브라우저에 그 행의 Explore 링크가 열립니다.
2. 열린 화면에서 안내된 카드의 내려받기(↓)를 누릅니다(행마다 1~4번).
3. 도우미가 내려받기 폴더에 새로 생긴 CSV를 그 행으로 올리고 결과를 보여 줍니다. 다 받았으면 Enter로 다음 행으로 갑니다.
4. `s`는 그 행 건너뛰기, `q`는 끝내기입니다. 다시 실행하면 남은 행부터 합니다.

도우미는 Google에 요청하지 않고 페이지를 읽거나 클릭하지 않습니다. 링크를 여는 것과 내려받기를 누르는 것은 사람이 하고, 도우미는 저장된 파일만 다룹니다. 아래 "한 행 처리 방법"은 도우미 없이 관리자 화면에서 하는 방법입니다.

## 한 행 처리 방법

1. 관리자 화면(`/admin/`) → "Google 트렌드 Explore CSV 가져오기" → 조회 계획 표에서 행의 **Google 트렌드에서 열기**를 누릅니다(새 탭). Google 로그인은 필요 없습니다.
2. 열린 Explore 화면의 각 카드 오른쪽 위 내려받기(↓) 버튼을 누릅니다.

   | 카드 | 기본 파일 이름 | 받는 행 |
   | --- | --- | --- |
   | 시간 흐름에 따른 관심도 | `multiTimeline.csv` | 모든 행 |
   | 하위 지역별 관심도 (비교 그룹에서는 하위 지역별 비교) | `geoMap.csv` | 단독 12개월(필수), 비교 그룹(선택) |
   | 관련 주제 | `relatedEntities.csv` | 단독 12개월 |
   | 관련 검색어 | `relatedQueries.csv` | 단독 12개월 |

   비교 그룹의 관련 주제·검색어는 검색어별로 나뉘어 있어 받지 않습니다(계획이 거절합니다). 카드에 "데이터가 부족합니다"가 뜨면 그 파일은 건너뜁니다.
3. 관리 화면의 같은 행에서 파일 선택 칸에 받은 파일들을 **한 번에 여러 개** 고르고 **가져오기**를 누릅니다. 행 아래에 파일마다 결과가 나옵니다(예: `multiTimeline.csv: 시간별 관심도 53행 → GT_solo-3007c29a-12m_KR_TS_20261208.csv`).
4. 표 위의 **조회일**은 내려받은 날(한국 시간)입니다. 기본값은 오늘입니다.

주의:

- 파일을 Excel 등으로 열어 다시 저장하지 마세요. 받은 그대로 올립니다. UTF-16·EUC-KR로 바뀐 파일도 읽지만, 글자가 깨진 파일은 거절합니다.
- 파일 이름은 바꾸지 않아도 됩니다. 보관용으로 바꾸려면 `GT_<계획 ID>_KR_<TS|GEO|RQ|RT>_<YYYYMMDD>.csv`를 쓰세요. 관련 주제(RT)와 관련 검색어(RQ)는 내용 모양이 같아 이름으로 구분하므로, 바꿀 때 RT·RQ를 꼭 지켜 주세요.
- 차트가 안 뜨거나 오류(요청이 많다는 안내 등)가 나오면 잠시 뒤 다시 엽니다. CAPTCHA가 나오면 사람이 직접 풀거나 그날은 멈춥니다.

## 올리는 순서

1. `group1-12m`의 시간별 관심도를 **먼저** 올립니다. 결과 줄과 계획 표의 "눌린 검색어"를 봅니다. 눌린 음식이 둘 이상이면 `low1-12m` 행이 새로 생깁니다.
2. `group1-5y`
3. `low1-12m`(생긴 경우)
4. 음식마다 단독 30일 → 90일 → 12개월(파일 4개) → 5년

1번만 순서가 중요하고 나머지는 어떤 순서여도 됩니다. 같은 행·같은 종류·같은 조회일 파일은 한 번만 받습니다. 바꾸려면 아래 목록에서 지운 뒤 다시 올립니다.

## 거절될 때

| 사유 | 뜻 | 할 일 |
| --- | --- | --- |
| `term_mismatch` | 파일 머리글의 검색어가 계획과 다름 | 그 행의 링크로 다시 열어 받기(별칭 변경 전 파일인지 확인) |
| `period_mismatch` | 기간·단위가 계획과 다름(예: 12개월 파일을 30일 행에) | 맞는 행에 올리기 |
| `kind_not_planned` | 그 행이 받지 않는 종류(예: 비교 그룹에 관련 검색어) | 단독 12개월 행에 올리기 |
| `already_imported` | 같은 행·종류·조회일 파일이 이미 있음 | 바꾸려면 목록에서 삭제 후 다시 |
| `duplicate` | 같은 파일·같은 조건을 이미 가져옴 | 없음 |
| `encoding` | 글자가 깨짐 | Explore에서 다시 받아 그대로 올리기 |
| `unknown_format`·`empty` | Explore CSV가 아님 | 파일 확인 |
| `retrieved_before_data` | 조회일이 데이터 마지막 날보다 이름 | 조회일 확인 |
| `unknown_plan` | 계획이 바뀜(음식·별칭 변경) | 화면 새로 고침 |

## 체크리스트

| ☐ | # | 행 | 계획 ID | 검색어 | 받을 파일 | 링크 |
| --- | --- | --- | --- | --- | --- | --- |
| ☐ | 1 | 비교 그룹 1 · 지난 12개월 | `group1-12m` | 두쫀쿠 + 두바이쫀득쿠키 , 버터떡 , 약과 , 탕후루 , 피자설기 | 시간별 관심도, 지역별 관심도(선택) | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4,%EB%B2%84%ED%84%B0%EB%96%A1,%EC%95%BD%EA%B3%BC,%ED%83%95%ED%9B%84%EB%A3%A8,%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |
| ☐ | 2 | 비교 그룹 1 · 지난 5년 | `group1-5y` | 두쫀쿠 + 두바이쫀득쿠키 , 버터떡 , 약과 , 탕후루 , 피자설기 | 시간별 관심도, 지역별 관심도(선택) | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4,%EB%B2%84%ED%84%B0%EB%96%A1,%EC%95%BD%EA%B3%BC,%ED%83%95%ED%9B%84%EB%A3%A8,%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |
| ☐ | – | 저검색량 비교 · 지난 12개월 | `low1-12m` | 1번 결과에 따라 관리자 화면에 생김 | 시간별 관심도 | 관리자 화면 |
| ☐ | 3 | 두쫀쿠 · 지난 30일 | `solo-3007c29a-30d` | 두쫀쿠 + 두바이쫀득쿠키 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%201-m&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4&hl=ko) |
| ☐ | 4 | 두쫀쿠 · 지난 90일 | `solo-3007c29a-90d` | 두쫀쿠 + 두바이쫀득쿠키 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%203-m&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4&hl=ko) |
| ☐ | 5 | 두쫀쿠 · 지난 12개월 | `solo-3007c29a-12m` | 두쫀쿠 + 두바이쫀득쿠키 | 시간별, 지역별, 연관 검색어, 연관 주제 | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4&hl=ko) |
| ☐ | 6 | 두쫀쿠 · 지난 5년 | `solo-3007c29a-5y` | 두쫀쿠 + 두바이쫀득쿠키 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%EB%91%90%EC%AB%80%EC%BF%A0%20%2B%20%EB%91%90%EB%B0%94%EC%9D%B4%EC%AB%80%EB%93%9D%EC%BF%A0%ED%82%A4&hl=ko) |
| ☐ | 7 | 버터떡 · 지난 30일 | `solo-713c8ca5-30d` | 버터떡 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%201-m&geo=KR&q=%EB%B2%84%ED%84%B0%EB%96%A1&hl=ko) |
| ☐ | 8 | 버터떡 · 지난 90일 | `solo-713c8ca5-90d` | 버터떡 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%203-m&geo=KR&q=%EB%B2%84%ED%84%B0%EB%96%A1&hl=ko) |
| ☐ | 9 | 버터떡 · 지난 12개월 | `solo-713c8ca5-12m` | 버터떡 | 시간별, 지역별, 연관 검색어, 연관 주제 | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%EB%B2%84%ED%84%B0%EB%96%A1&hl=ko) |
| ☐ | 10 | 버터떡 · 지난 5년 | `solo-713c8ca5-5y` | 버터떡 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%EB%B2%84%ED%84%B0%EB%96%A1&hl=ko) |
| ☐ | 11 | 약과 · 지난 30일 | `solo-49438d4a-30d` | 약과 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%201-m&geo=KR&q=%EC%95%BD%EA%B3%BC&hl=ko) |
| ☐ | 12 | 약과 · 지난 90일 | `solo-49438d4a-90d` | 약과 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%203-m&geo=KR&q=%EC%95%BD%EA%B3%BC&hl=ko) |
| ☐ | 13 | 약과 · 지난 12개월 | `solo-49438d4a-12m` | 약과 | 시간별, 지역별, 연관 검색어, 연관 주제 | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%EC%95%BD%EA%B3%BC&hl=ko) |
| ☐ | 14 | 약과 · 지난 5년 | `solo-49438d4a-5y` | 약과 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%EC%95%BD%EA%B3%BC&hl=ko) |
| ☐ | 15 | 탕후루 · 지난 30일 | `solo-fb843114-30d` | 탕후루 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%201-m&geo=KR&q=%ED%83%95%ED%9B%84%EB%A3%A8&hl=ko) |
| ☐ | 16 | 탕후루 · 지난 90일 | `solo-fb843114-90d` | 탕후루 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%203-m&geo=KR&q=%ED%83%95%ED%9B%84%EB%A3%A8&hl=ko) |
| ☐ | 17 | 탕후루 · 지난 12개월 | `solo-fb843114-12m` | 탕후루 | 시간별, 지역별, 연관 검색어, 연관 주제 | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%ED%83%95%ED%9B%84%EB%A3%A8&hl=ko) |
| ☐ | 18 | 탕후루 · 지난 5년 | `solo-fb843114-5y` | 탕후루 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%ED%83%95%ED%9B%84%EB%A3%A8&hl=ko) |
| ☐ | 19 | 피자설기 · 지난 30일 | `solo-8a50b4db-30d` | 피자설기 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%201-m&geo=KR&q=%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |
| ☐ | 20 | 피자설기 · 지난 90일 | `solo-8a50b4db-90d` | 피자설기 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%203-m&geo=KR&q=%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |
| ☐ | 21 | 피자설기 · 지난 12개월 | `solo-8a50b4db-12m` | 피자설기 | 시간별, 지역별, 연관 검색어, 연관 주제 | [열기](https://trends.google.com/trends/explore?date=today%2012-m&geo=KR&q=%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |
| ☐ | 22 | 피자설기 · 지난 5년 | `solo-8a50b4db-5y` | 피자설기 | 시간별 관심도 | [열기](https://trends.google.com/trends/explore?date=today%205-y&geo=KR&q=%ED%94%BC%EC%9E%90%EC%84%A4%EA%B8%B0&hl=ko) |

## 다 올린 뒤

관리자 화면 표 제목이 "조회 계획 22/22행 완료"(저검색량 행이 생기면 23/23)가 되면 알려 주세요. 다음을 확인합니다.

- 가져온 건수와 행별 연결
- 검색어별 0·`<1`·빈 칸 비율과 "눌린 검색어" 경고
- 앱 상세 화면 "장기 추세"의 가져오기별 그래프(가져오기마다 따로 그리고, 서로 잇지 않음)
- 트렌드 점수 계산이 가져온 시계열을 읽는지

같은 행을 다른 날 다시 받으면 새 가져오기로 따로 쌓입니다. 주기는 정해 두지 않았습니다. 30일·90일은 주 1회, 12개월·5년은 월 1회 정도면 충분합니다.
