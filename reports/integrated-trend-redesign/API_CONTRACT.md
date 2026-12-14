# API 계약 — 공개/관리자 분리 (F06, F08) — 2026-12-14

OpenAPI: `docs/app-api/openapi.yaml`, `docs/app-api/openapi.json` (`python -m food_trends.app_contract --docs docs/app-api`로 생성, 테스트 `tests/test_app_contract.py`가 파일과 코드의 일치를 검사). 앱 개발자 안내: `docs/app-api/README.md` §3-1.

## 1. 역할과 접근

| 역할 | 서버에서의 구분 | 읽을 수 있는 것 | 바꿀 수 있는 것 |
|---|---|---|---|
| 비로그인 | 공개 앱 API(`/api/v1/*`, GET만) | 승인 음식, 공개 유행 목록 두 개, 음식 상세 | 없음 |
| 일반 회원 | 앱의 로그인은 프로토타입이다(기기 localStorage, 서버 계정 없음). 서버 권한은 비로그인과 같다 | 비로그인과 같음 + 내 기기의 내 검토 기록 | 내 기기의 내 검토 기록만 |
| 관리자 | 관리 서버(운영: 게이트웨이 `/admin/` Basic 인증, 로컬: 127.0.0.1). 변경 POST는 프로세스별 관리 토큰(`X-MZ-Admin-Token`, 페이지 meta에만 있음)과 로컬 Host 검사 | 후보 이름·근거·판정, 날짜별 점수, 설정과 이력 | 승인·거절, 생애주기 수동 변경, 설정 변경·되돌리기 |

화면에서 숨기는 것으로 끝내지 않는다. 후보 정보는 공개 앱 API에 경로 자체가 없다.

## 2. 공개 API

### `GET /api/v1/trends/top` (신규)

| 파라미터 | 값 |
|---|---|
| `limit` | 1~10, 기본 10. 다른 값은 `400 INVALID_PARAMETER`(`invalid_format`/`out_of_range`) |

응답 `data`:

| 필드 | 뜻 |
|---|---|
| `policy_version` | `trend-v2.0` |
| `snapshot_id`, `calculated_at` | 목록을 만든 스냅숏. 아직 없으면 `null` |
| `as_of_date` | 평가한 KST 날짜(끝난 날) |
| `previous_as_of_date` | 순위 이동 비교 기준 날짜 |
| `foods_evaluated` | 평가한 승인 음식 수 |
| `rising`, `sustained` | 목록 두 개: `status`(`OK`·`EMPTY`·`INSUFFICIENT_DATA`), `ranked_by`(`detection`·`popularity`), `basis`(정의 한 줄), `items[]` |
| `notes` | 해석 주의 문구 |

`items[]`: `rank`, `previous_rank`, `rank_change`(+ = 상승), `movement`(`UP`·`DOWN`·`SAME`·`NEW`), `food_id`, `name`, `public_status`, `lifecycle`, `components`(popularity·growth·acceleration·diffusion·recency·sustain·detection·tracking, 0~100 또는 `null`), `posts_7d`, `posts_7d_estimated`, `recent_72h`, `previous_72h`, `growth_rate`(그 앞 3일이 0이면 `null`), `sparkline[]`(최근 7일 `date`, `value`(하루를 다 읽지 못하면 `null`), `state`).

정렬: rising은 D 내림차순(동점 P, food_id), sustained는 P 내림차순(동점 T, food_id). 같은 음식은 두 목록에 동시에 없다. 목록마다 최대 10개, 채우지 않는다. 빈 목록은 `status`로 이유를 구분한다.

상태 코드: Mock 서버 `503 DATA_UNAVAILABLE`(`not_available_in_mock`), 트렌드 스키마 준비 전 `503`(`schema_not_ready`).

### `GET /api/v1/foods/{food_id}/trend` (필드 추가)

기존 응답에 `v2`가 붙는다: `policy_version`, `state`(`EVALUATED`·`NOT_EVALUATED`), `as_of_date`, `components`, `missing`, `public_status`, `lifecycle`, `lifecycle_since`, `sustained`, `episode_no`, `posts_7d`, `recent_72h`, `previous_72h`, `growth_rate`, `days[]`(최근 90일, 화면의 7/30/90일 전환용: `date`, `state` COMPLETE·LIMITED·NOT_OBSERVED, `posts`(LIMITED면 하한), `popularity`, `detection`, `tracking`, `public_status`). 목록과 상세는 같은 `tr_food_days` 평가를 읽는다.

### 바뀐 경로

| 경로 | 이전 | 지금 |
|---|---|---|
| `GET /api/v1/trends/lists?type=` | 승인 음식 6종 + 후보 5종 | 승인 음식 6종만(`popular`, `rising`, `trend`, `sustained`, `resurgent`, `market`), **deprecated**. 후보 유형은 `400 INVALID_PARAMETER`(`unsupported_value`) |
| `GET /api/v1/trends/candidates/{candidate_id}` | 후보 상세 | 경로 삭제: `404 ROUTE_NOT_FOUND` |
| 프론트엔드 프록시 허용 목록(`frontend/serve.py`, `data-core.js validEndpoint`) | `trends/(rankings|lists|candidates/…)` | `trends/(rankings|lists|top)`. 후보 경로는 프록시도 거부 |
| 공개 화면 `#/menus/TERM_…` | 후보 상세 화면 | 요청 없이 `#/home`의 "유행 음식" 탭으로 보내고 "후보 정보는 공개하지 않아요." 안내 |

검색(`/foods?q=`)과 연관 그래프(`instagram-insights co_foods`), 시장 차트는 기존 계약대로 승인 음식만 다룬다(변경 없음). 배포 후 운영 응답에서 후보 이름이 없는지 확인한다(DEPLOYMENT.md).

## 3. 관리자 API (`/api/trend-admin/*`, 관리 서버)

| 메서드·경로 | 내용 |
|---|---|
| `GET v2` | 정책 버전, v2 설정 4종, 음식별 상태(검증·생애주기·공개·지속·에피소드·주기·마지막 완결일·그날 관측·7일·P~T·단기 D·게이트·결측·revision), 최신 TOP 스냅숏, 최근 전이 100건, 설정 이력, 활성 후보 임시 추적(CANDIDATE/PROVISIONAL) |
| `GET v2/foods/{food_id}` | 상태, 날짜별 평가 전체, 에피소드, 이벤트 200건. 평가 기록 없으면 404 |
| `GET candidate-lists?type=&limit=` | 후보 목록 5종과 이전 승인 음식 목록(공개 API에서 옮김). `limit` 1~100, 숫자가 아니면 400 |
| `GET candidate/{term_id}` | 후보 상세(이전 공개 경로와 같은 내용). 최근 30일 목록에 없던 후보는 404 |
| `POST setting` | `{key, value, actor_ref, reason}`. 서버 검사 실패 시 400, 저장 안 함 |
| `POST setting_rollback` | `{event_id, actor_ref, reason}`. 그 변경의 이전 값으로 새 revision |
| `POST v2_lifecycle` | `{food_id, lifecycle(ACTIVE·COOLING·DORMANT), expected_revision, actor_ref, reason}`. 같은 상태 400, revision 불일치 409, 없는 음식 404 |
| 기존 `approve`·`reject`·`revoke`·`undo_merge`·`override`·`requeue` | 변경 없음 |

모든 POST는 처리자·사유가 필요하고 `tr_events`에 남는다. 관리 화면: `static/trend_v2_admin.js`(관리 페이지 "유행 판정 v2" 패널).

## 4. 운영 응답 예시

`GET https://34-64-236-178.sslip.io/api/v1/trends/top`, 2026-12-14 18:17Z(배포 `59e37ab` 뒤 첫 스냅숏). 승인 음식만 있으며 비밀정보는 없다. `items`는 첫 항목만 옮겼다.

```json
{
  "meta": {"api_version": "1.0.0", "data_mode": "database", "observation_origin": "live_api",
           "generated_at": "2026-12-14T18:17:50Z", "timezone": "Asia/Seoul", "notice": null},
  "data": {
    "policy_version": "trend-v2.0", "snapshot_id": "TRTOP_3f65c5980ad947bcacf56bfc5f707e31",
    "calculated_at": "2026-12-14T17:42:37Z", "as_of_date": "2026-12-13", "previous_as_of_date": null, "foods_evaluated": 5,
    "rising": {"status": "EMPTY", "ranked_by": "detection", "items": [], "basis": "지금 뜨는 음식: … 최대 10개, 채우지 않음"},
    "sustained": {"status": "OK", "ranked_by": "popularity", "basis": "유행이 지속되는 음식: … 최대 10개", "items": [
      {"rank": 1, "previous_rank": null, "rank_change": null, "movement": "NEW",
       "food_id": "FOOD_3007c29a43654e0fb9571c2a2c8c1c86", "name": "두쫀쿠", "public_status": "SUSTAINED", "lifecycle": "ACTIVE",
       "components": {"popularity": 86.4, "growth": 49.2, "acceleration": 42.7, "diffusion": 33.0, "recency": 98.6, "sustain": 100.0,
                      "detection": 56.7, "tracking": 77.2},
       "posts_7d": 390.0, "posts_7d_estimated": false, "recent_72h": 170, "previous_72h": 172, "growth_rate": -0.0,
       "sparkline": [{"date": "2026-12-07", "value": 48, "state": "COMPLETE"}, "… 12-08 52, 12-09 58, 12-10 62, 12-11 61, 12-12 54 …",
                     {"date": "2026-12-13", "value": 55, "state": "COMPLETE"}]}
    ]},
    "notes": ["게시물 수는 서비스가 그 음식 해시태그를 직접 검색해 읽은 Instagram 게시물(…)이며 전체 게시물 수가 아닙니다.", "…"]
  }
}
```

- 손 계산 대조: 7일 48+52+58+62+61+54+55 = 390, 최근 3일 61+54+55 = 170, 그 앞 3일 52+58+62 = 172. 같은 날들의 `tr_food_days.posts`를 원천 SQL(`COUNT(DISTINCT)`)과 대조한 결과는 DEPLOYMENT.md §2-3에 있다.
- 지속 목록은 두쫀쿠·피자설기·버터떡 3개다(10개 미만, 채우지 않음). 급상승은 `EMPTY`(평가는 했으나 관문을 넘은 음식 없음).
- `movement: "NEW"`: 서비스의 첫 스냅숏이라 비교할 이전 스냅숏이 없어 세 음식 모두 NEW로 나왔다(`previous_as_of_date: null`). 12-14가 확정되는 21:00Z 뒤 다음 스냅숏부터는 이 스냅숏과 비교한다.
- 삭제·제한한 경로의 운영 응답: `GET /api/v1/trends/candidates/TERM_X` 404, `lists?type=new_candidates`·`candidate_rising`·`candidate_popular` 400, 공개 쪽 `/api/trend-admin/*` 404, `/admin/` 401(Basic 인증).
