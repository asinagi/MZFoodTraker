const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const core = require("../public/data-core.js");
const base = {
  food: "테스트 음식",
  products: [
    {
      report_no: "001",
      name: "테스트 제품",
      raw_materials: "밀가루, 버터(우유)",
    },
  ],
};
test("원재료 문자열과 앞자리 0을 보존한다", () => {
  const r = core.validateReport(base);
  assert.equal(r.products[0].raw_materials, "밀가루, 버터(우유)");
  assert.equal(r.products[0].report_no, "001");
});
test("원재료 null을 없는 정보로 보존한다", () =>
  assert.equal(
    core.validateReport({
      food: "a",
      products: [{ report_no: "x", raw_materials: null }],
    }).products[0].raw_materials,
    null,
  ));
test("잘못된 원재료 배열은 조용히 버리지 않고 거부한다", () =>
  assert.throws(() =>
    core.validateReport({
      food: "a",
      products: [{ report_no: "x", raw_materials: [] }],
    }),
  ));
test("중복 품목보고번호는 거부한다", () =>
  assert.throws(() =>
    core.validateReport({
      ...base,
      products: [...base.products, ...base.products],
    }),
  ));
test("숫자 보고번호는 정밀도 손실 방지를 위해 거부한다", () =>
  assert.throws(() =>
    core.validateReport({ food: "a", products: [{ report_no: 123 }] }),
  ));
test("잘못된 파일을 거부한다", () =>
  [null, [], {}, { food: "a", products: null }].forEach((x) =>
    assert.throws(() => core.validateReport(x)),
  ));
test("0과 null을 구별한다", () => {
  assert.equal(core.pointValue({ value: 0, value_state: "OBSERVED" }), 0);
  assert.equal(
    core.pointLabel({ value: null, value_state: "NOT_OBSERVED" }),
    "미관측",
  );
  assert.equal(core.pointValue({ value: null, value_state: "OBSERVED" }), null);
});
test("문자열 숫자와 잘못된 상태는 관측값으로 그리지 않는다", () => {
  assert.equal(core.pointValue({ value: "5", value_state: "OBSERVED" }), null);
  assert.equal(core.pointValue({ value: 5, value_state: "NEW_ENUM" }), null);
});
test("DB에 저장한 mock도 mock으로 표시한다", () =>
  assert.match(
    core.modeLabel({ data_mode: "database", observation_origin: "mock" }),
    /Mock/,
  ));
test("모르는 메타데이터는 실데이터라고 주장하지 않는다", () =>
  assert.equal(core.modeLabel({}), "출처 확인 필요"));
test("FE v2 문구: DB 관측 기록은 최근 업데이트로 표시한다", () =>
  assert.equal(core.modeLabel({ data_mode: "database", observation_origin: "live_api" }), "최근 업데이트"));
test("API 경로에 관리·외부 URL·상위 경로를 허용하지 않는다", () => {
  [
    "https://evil.test",
    "/api/collect",
    "/api/v1/foods/../health",
    "/api/v1/admin",
  ].forEach((x) => assert.equal(core.validEndpoint(x), false));
  assert.equal(
    core.validEndpoint("/api/v1/foods/FOOD_A/timeline?period=7d"),
    true,
  );
});
test("실제 저장소 예시의 모든 미관측 값은 null로 유지된다", () => {
  let count = 0;
  for (const file of fs
    .readdirSync(path.join(__dirname, "../public/fixtures"))
    .filter((x) => x.includes("timeline"))) {
    const r = JSON.parse(
      fs.readFileSync(path.join(__dirname, "../public/fixtures", file)),
    ).response;
    for (const s of r.data.series)
      for (const p of s.points) {
        if (p.value === null) {
          count++;
          assert.equal(core.pointValue(p), null);
        }
        if (p.value === 0 && p.value_state === "OBSERVED")
          assert.equal(core.pointLabel(p), "0");
      }
  }
  assert.ok(count > 0);
});

const ingredientReport = {
  ingredient: '피스타치오', search_term: '피스타치오', source: '식품안전나라 I1250',
  counts: {products: 5, ingredient_use: 2},
  products: [
    {report_no:'TEST_101',name:'[TEST] 피스타치오 페이스트',maker:'가상 제조사',ingredient_use:true,basis:'name',usage:'제과 원료'},
    {report_no:'TEST_102',name:'[TEST] 피스타치오 분말',ingredient_use:true,basis:'usage',usage:'제빵 원료'}
  ]
};
test('재료별 보고서는 원재료 목록을 만들지 않고 후보로 연다',()=>{
  const r=core.validateReport(ingredientReport);
  assert.equal(r.report_kind,'ingredient');assert.equal(r.food,'피스타치오');
  assert.equal(r.products[0].raw_materials,null);
  assert.equal(core.reportSummary(r).warning,null);
  assert.match(core.relationLabel(r.products[0],r),/제품명.*추정/);
});
test('음식 보고서 안의 재료별 보고서도 별도 자료로 유지한다',()=>{
  const r=core.reportChoices({...base,ingredient_suppliers:[ingredientReport]});
  assert.equal(r.length,2);assert.equal(r[0].report_kind,'food');assert.equal(r[1].report_kind,'ingredient');
  assert.equal(r[0].products.length,1);
});
test('비교 자료의 유형·중복 식별자와 검색어 형식 오류를 거부한다',()=>{
  assert.throws(()=>core.reportChoices({...base,ingredient_suppliers:{}}));
  assert.throws(()=>core.validateReport({...base,aliases_searched:'a'}));
  assert.throws(()=>core.validateReport({...base,source:{}}));
  assert.throws(()=>core.validateReport({...ingredientReport,products:[ingredientReport.products[0],ingredientReport.products[0]]}));
});
test('제품 원문 포함 검색은 동의어·함량을 추론하지 않는다',()=>{
  const r=core.validateReport({...base,products:[...base.products,{report_no:'002',raw_materials:'가공유지'},{report_no:'003',raw_materials:null}]});
  const found=core.ingredientEvidence(r,'버터');assert.deepEqual(found.matched,['001']);assert.equal(found.withMaterials,2);
});
test('요약 수치 불일치를 보이고 전체 시장 건수로 사용하지 않는다',()=>{
  const r=core.validateReport({...base,counts:{products:108}});
  assert.equal(core.reportSummary(r).products,1);assert.match(core.reportSummary(r).warning,/다릅니다/);
});
test('합성과 실제 출처 미검증을 구분한다',()=>{
  assert.match(core.reportOrigin(core.validateReport(ingredientReport)),/합성/);
  assert.match(core.reportOrigin(core.validateReport({...base,source:'식품안전나라'})),/원본 대조/);
});
test('관측값·미관측 상태 스냅샷은 원본 변경 이후에도 유지된다',()=>{
  const body={meta:{data_mode:'mock',generated_at:'2026-11-17'},data:{period:{start_date:'2026-11-01',end_date:'2026-11-02'},series:[{source_code:'rss',availability:'INCLUDED',points:[{value:0,value_state:'OBSERVED'},{value:null,value_state:'NOT_OBSERVED'}]}]}};
  const snapshot=core.snapshotEvidence({food_id:'F'},body,'rss');body.data.series[0].points[0].value=99;
  assert.equal(snapshot.series.points[0].value,0);assert.equal(snapshot.series.points[1].value,null);
  assert.throws(()=>core.snapshotEvidence({food_id:'F'},body,'missing'));
});

// ---- live B8 data (live-menus.js helpers)
const example = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, "../../docs/app-api/examples", name + ".json"), "utf8")).response;
test("public-supply 경로는 허용하고 다른 하위 경로·긴 ID는 거부한다", () => {
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/public-supply"), true);
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/metrics?period=30d"), true);
  ["/api/v1/foods/FOOD_A/public-supply/products", "/api/v1/foods/" + "x".repeat(129), "/api/v1/trends/rankings/x", "/api/v1/foods/../admin"]
    .forEach((x) => assert.equal(core.validEndpoint(x), false, x));
});
test("FOOD_ID와 품목보고번호를 구분한다", () => {
  assert.equal(core.validFoodId("FOOD_MOCK_DUJJONKU"), true);
  assert.equal(core.validFoodId("2026001234-56/7"), false);
  assert.equal(core.validFoodId(""), false);
});
test("미수집(NOT_COLLECTED)은 0건으로 표시하지 않는다", () => {
  const v = core.supplyView(example("food-public-supply-not-collected").data);
  assert.equal(v.collected, false);
  assert.equal(v.counts, null);
  assert.match(v.summary, /0건과 다릅니다/);
  assert.equal(v.fetchedAt, null);
});
test("공공데이터 신고 건수에 출처·조회일·데이터 모드를 붙이고 판매량이 아니라고 밝힌다", () => {
  const v = core.supplyView(example("food-public-supply").data);
  assert.equal(v.collected, true);
  assert.equal(v.mock, true);
  assert.match(v.originLabel, /가상/);
  assert.match(v.provider, /식품안전나라/);
  assert.deepEqual(v.datasets, ["I1250", "C002"]);
  assert.ok(v.fetchedAt);
  assert.match(v.countLabel, /판매량·생산량이 아닙니다/);
  const foodId = example("food-public-supply").data.food.food_id;
  assert.ok(v.products.length > 0);
  assert.ok(v.products.every((p) => typeof p.report_no === "string" && p.report_no !== foodId)); // 제품 식별자 ≠ FOOD_ID
  assert.ok(v.ingredients.every((i) => /함량 아님/.test(i.share)));
});
test("실제 0건 신고 기록은 수집됨·0건이다", () => {
  const zero = {...example("food-public-supply").data, counts: {products: 0, core_products: 0, derived_products: 0, with_raw_materials: 0},
    monthly_permits: [], top_ingredients: [], recent_products: []};
  const v = core.supplyView(zero);
  assert.equal(v.collected, true);
  assert.equal(v.counts.products, 0);
});
test("알 수 없는 공공데이터 상태는 조용히 처리하지 않는다", () =>
  assert.throws(() => core.supplyView({state: "SOMETHING"}), /형식/));
test("기간 통계: 미관측은 null, 관측 0은 0", () => {
  const observedZero = core.metricView({current: {value: 0, value_state: "OBSERVED", coverage: "COMPLETE", day_counts: {observed: 7}}, change: {state: "COMPARABLE", absolute: 0}});
  assert.equal(observedZero.value, 0);
  assert.equal(observedZero.label, "0");
  const missing = core.metricView({current: {value: null, value_state: "NOT_OBSERVED", coverage: "NONE", day_counts: {observed: 0}}, change: {state: "NOT_COMPARABLE", reason: "CURRENT_PERIOD_INSUFFICIENT"}});
  assert.equal(missing.value, null);
  assert.equal(missing.label, "미관측");
  assert.match(missing.change, /비교 불가 · 이번 기간 관측이 부족해요/);
  assert.equal(missing.changeRaw, "CURRENT_PERIOD_INSUFFICIENT");
});
test("FE-P1-03: 알려진 코드는 모두 한국어, 모르는 값은 확인 필요(원문 보존)", () => {
  const contract = fs.readFileSync(path.join(__dirname, "../../food_trends/app_contract.py"), "utf8");
  const tuple = (name) => contract.match(new RegExp("^" + name + " = \\(([^)]*)\\)", "m"))[1].match(/'([A-Z_]+)'/g).map((x) => x.slice(1, -1));
  for (const [group, name] of [["coverage", "COVERAGES"], ["changeReason", "CHANGE_REASONS"], ["availability", "AVAILABILITY"], ["valueState", "VALUE_STATES"]])
    for (const code of tuple(name)) {
      const l = core.codeLabel(group, code);
      assert.ok(l.known && !/[A-Z_]{6,}/.test(l.text), group + " " + code + " -> " + l.text);
    }
  for (const code of ["COMPARABLE", "NOT_COMPARABLE"]) assert.ok(core.codeLabel("changeState", code).known);
  assert.deepEqual(core.codeLabel("coverage", "NEW_FUTURE_CODE"), {text: "확인 필요", raw: "NEW_FUTURE_CODE", known: false});
  assert.equal(core.metricView({current: {value_state: "OBSERVED", value: 3, coverage: "LIMITED"}, change: {}}).coverageLabel, "일부 게시물만 집계");
});
test("FE-P1-04: 시각은 KST, 올해가 아니면 연도 표시, 잘못된 값은 기록 없음", () => {
  const now = new Date("2026-12-01T00:00:00Z");
  assert.equal(core.formatKst("2026-12-01T15:30:00Z", now), "12월 2일 00:30");
  assert.equal(core.formatKst("2026-12-01T07:17:00+00:00", now), "12월 1일 16:17");
  assert.equal(core.formatKst("2025-12-31T15:00:00Z", now), "2026년 1월 1일 00:00".replace("2026년 ", "")); // 2026-01-01 KST is this year
  assert.equal(core.formatKst("2025-06-01T00:00:00Z", now), "2025년 6월 1일 09:00");
  for (const bad of [null, "", "not-a-date", undefined]) assert.equal(core.formatKst(bad, now), "기록 없음");
  assert.ok(!/UTC/.test(core.formatKst("2026-11-03T03:00:00Z", now)));
});
test("FE-P1-05: 검색어 100자 제한과 공백만 입력", () => {
  assert.deepEqual(core.searchQuery("  두쫀쿠  "), {ok: true, query: "두쫀쿠"});
  assert.deepEqual(core.searchQuery("   "), {ok: true, query: ""});
  assert.equal(core.searchQuery("가".repeat(100)).ok, true);
  const long = core.searchQuery("가".repeat(120));
  assert.equal(long.ok, false); assert.match(long.message, /100자까지/);
  assert.equal(core.searchQuery("😀".repeat(100)).ok, true); // 100 characters, not UTF-16 units
  const net = core.networkError();
  assert.equal(net.code, "NETWORK"); assert.ok(!/serve\.py|8020|8030|api-port/.test(net.message));
  const bad = core.apiError(400, {error: {code: "INVALID_PARAMETER", message: "요청 파라미터를 확인하세요."}});
  assert.equal(bad.code, "INVALID_PARAMETER"); assert.ok(!/[A-Z_]{6,}/.test(bad.message), bad.message);
});
test("FE-P1-08: 날짜·값 라벨 밀도 (점은 모두 유지, 최근 날짜는 항상 라벨)", () => {
  const series = (n) => Array.from({length: n}, (_, i) => (i % 5 === 3 ? null : i));
  for (const n of [7, 13, 30, 90]) {
    const l = core.chartLabels(series(n));
    assert.ok(l.dates.has(n - 1), n + "일 최근 날짜 라벨");
    assert.ok(l.dates.size <= 7, n + "일 날짜 라벨 " + l.dates.size);
    if (n <= 7) assert.equal(l.values.size, n);
    else assert.ok(l.values.size <= 2 && l.values.size >= 1);
  }
  const html = core.chartHtml(Array.from({length: 90}, (_, i) => ({date: "d" + i, full: "D" + i, value: i === 5 ? null : i, text: String(i), tip: "d" + i + " · " + i})), {label: "x"});
  assert.equal((html.match(/class="live-column/g) || []).length, 90, "90개 점을 모두 그린다");
  assert.equal((html.match(/<tr><td>/g) || []).length, 90, "표에도 90개 모두");
  assert.match(html, /--n:90/); assert.match(html, /최근 d89 · 89/);
  assert.match(core.chartHtml([{date: "a", full: "A", value: 0, text: "0", tip: "a · 0건"}]), /height:2\.0px/, "0은 막대(2px)로 그린다");
  assert.match(core.chartHtml([{date: "a", full: "A", value: null, text: "미관측", tip: "a · 미관측"}]), /missing-mark/, "null은 막대 없이 —");
  const peak = core.chartLabels([1, 9, 2, 3, 4, 5, 6, 7, null]);
  assert.ok(peak.values.has(1) && peak.values.has(7), "최대값과 마지막 관측값");
});
test("API 오류는 코드와 상태를 보존한다", () => {
  const e = core.apiError(404, example("error-food-not-found"));
  assert.equal(e.status, 404);
  assert.equal(e.code, "FOOD_NOT_FOUND");
  assert.ok(!/FOOD_NOT_FOUND/.test(e.message), "코드는 문장에 넣지 않고 error.code에 보존");
  assert.equal(core.apiError(502, {error: {message: "B8 서버에 연결하지 못했습니다."}}).code, null);
});

test("순위 경로를 허용한다", () => assert.equal(core.validEndpoint("/api/v1/trends/rankings?source=instagram_graph&period=7d"), true));
test("trend-v2.0: 공개 TOP 목록은 허용하고 후보 경로는 막는다", () => {
  assert.equal(core.validEndpoint("/api/v1/trends/top"), true);
  assert.equal(core.validEndpoint("/api/v1/trends/candidates/TERM_X"), false);
});
test("FE-P1-10: 대체 목록은 순위가 아니다 — 완결된 최근 관측일순, 상한 값은 이상, 진행 중인 오늘은 따로", () => {
  const pt = (d, v, coverage = "COMPLETE", complete = true, state = "OBSERVED") => ({start_date: d, value: v, value_state: state, coverage, complete});
  const series = (points, availability = "INCLUDED") => ({availability, points});
  const list = core.latestObserved([
    {food: {food_id: "A", canonical_name: "가"}, series: series([pt("2026-11-30", null, "NONE", true, "NOT_OBSERVED"), pt("2026-12-01", 12)])},
    {food: {food_id: "B", canonical_name: "나"}, series: series([pt("2026-11-30", 56, "LIMITED"), pt("2026-12-01", null, "NONE", true, "NOT_OBSERVED")])},
    {food: {food_id: "C", canonical_name: "다"}, series: series([pt("2026-12-01", null, "NONE", true, "NOT_OBSERVED")])},
    {food: {food_id: "D", canonical_name: "라"}, series: series([pt("2026-12-01", 0), pt("2026-12-02", 99, "LIMITED", false)])},
    {food: {food_id: "E", canonical_name: "마"}, series: series([pt("2026-12-01", 99)], "POLICY_BLOCKED")},
    {food: {food_id: "F", canonical_name: "바"}, series: series([pt("2026-12-02", 7, "COMPLETE", false)])},
  ]);
  // newest completed day first, then name; the larger value (B 56) does not move up; F has only today in progress -> last
  assert.deepEqual(list.map((x) => [x.food.food_id, x.value, x.date]), [["A", 12, "2026-12-01"], ["D", 0, "2026-12-01"], ["B", 56, "2026-11-30"], ["F", null, null]]);
  assert.equal(list.find((x) => x.food.food_id === "B").lowerBound, true);
  assert.deepEqual(list.find((x) => x.food.food_id === "D").inProgress, {date: "2026-12-02", value: 99, lowerBound: true});
  assert.deepEqual(list.find((x) => x.food.food_id === "F").inProgress, {date: "2026-12-02", value: 7, lowerBound: false});
});
test("KST 오늘 날짜", () => assert.equal(core.kstToday(new Date("2026-12-01T16:30:00Z")), "2026-12-02"));
test("end_date는 기기 날짜가 아니라 API 시계(meta.generated_at) 기준", () => {
  const device = new Date("2026-12-01T05:00:00Z");
  assert.equal(core.serverToday({generated_at: "2026-11-03T03:00:00Z"}, device), "2026-11-03"); // Mock 고정 시계
  assert.equal(core.serverToday({generated_at: "2026-12-01T15:30:00Z"}, device), "2026-12-02"); // KST 자정 이후
  assert.equal(core.serverToday(null, device), "2026-12-01");
  assert.equal(core.serverToday({generated_at: "not-a-date"}, device), "2026-12-01");
});
test("조회 상한(1,000건)에 걸린 신고 수는 상한으로 표시한다", () => {
  const base = JSON.parse(fs.readFileSync(path.join(__dirname, "../../docs/app-api/examples/food-public-supply.json"), "utf8")).response.data;
  // the record could not compare with the provider total (truncated null): 1,000 rows may be the one-page cap
  assert.equal(core.supplyView({...base, counts: {...base.counts, products: 1000}, market: {...base.market, truncated: null}}).capped, true);
  assert.equal(core.supplyView(base).capped, false);
  // the paged Oracle sync: 1,205 rows and the record says nothing was cut (market.truncated false) -> the full count, no "이상"
  assert.equal(core.supplyView({...base, counts: {...base.counts, products: 1205}, market: {...base.market, truncated: false}}).capped, false);
  assert.equal(core.supplyView({...base, market: {...base.market, truncated: true}}).capped, true);
  assert.equal(core.supplyView({...base, counts: {...base.counts, products: 1000}, market: null}).capped, true, "older record: the one-page rule");
});
test("최근 12개월 신고는 API 날짜의 달까지 12개 달력 월을 센다", () => {
  const months = [{month: "2024-12", products: 9}, {month: "2025-12", products: 1}, {month: "2026-01", products: 2}, {month: "2026-12", products: 4}, {month: "bad", products: 50}];
  assert.deepEqual(core.recentPermits(months, "2026-12-07"), {from: "2026-01", to: "2026-12", products: 6});
  assert.deepEqual(core.recentPermits(months, "2026-03-01"), {from: "2025-04", to: "2026-03", products: 3});
  assert.equal(core.recentPermits(months, null), null);
  assert.deepEqual(core.recentPermits([], "2026-12-07"), {from: "2026-01", to: "2026-12", products: 0});
});
test("NAVER 실패 사유는 저장소 장애가 아니라 사유별 안내로 보인다", () => {
  const e = core.apiError(503, {error: {code: "DATA_UNAVAILABLE", message: "x", details: [{field: null, reason: "naver_daily_budget"}]}});
  assert.match(e.message, /한도/); assert.equal(e.reason, "naver_daily_budget");
  assert.match(core.apiError(503, {error: {code: "DATA_UNAVAILABLE", details: [{reason: "storage_unavailable"}]}}).message, /저장소/);
});
test("새 상세 경로(Instagram 게시물 특성, Google 트렌드 Explore)를 허용하고 비슷한 경로는 거부한다", () => {
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/instagram-insights"), true);
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/trends-explore"), true);
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/search-trends"), true);
  assert.equal(core.validEndpoint("/api/v1/foods/FOOD_A/search-trends/x"), false);
  ["/api/v1/foods/FOOD_A/instagram-insights/x", "/api/v1/foods/FOOD_A/trends-explore-admin", "/api/trends-explore", "/api/trends-explore/import"]
    .forEach((x) => assert.equal(core.validEndpoint(x), false, x));
});
test("식품안전나라 DB 경로(/api/v1/public-data)를 허용하고 비슷한 경로는 거부한다", () => {
  ["/api/v1/public-data/products?food_id=FOOD_A&match=core", "/api/v1/public-data/products/20200280351531", "/api/v1/public-data/ingredients",
   "/api/v1/public-data/makers", "/api/v1/public-data/food-types", "/api/v1/public-data/status", "/api/v1/public-data/foods/FOOD_A/analysis"]
    .forEach((x) => assert.equal(core.validEndpoint(x), true, x));
  ["/api/v1/public-data", "/api/v1/public-data/products/12a", "/api/v1/public-data/products/1/x", "/api/v1/public-data/foods/FOOD_A",
   "/api/v1/public-data/admin", "/api/v1/public-data/products/" + "1".repeat(21)]
    .forEach((x) => assert.equal(core.validEndpoint(x), false, x));
});
test("누적 제품화: 신고 없는 달은 0을 더하고(값을 지어내지 않음), 48개월이 넘으면 연말 누적으로 접는다", () => {
  const m = core.cumulativePermits([{month: "2026-03", products: 1}, {month: "2026-01", products: 2}, {month: "bad", products: 9}, {month: "2026-02", products: -1}]);
  const mp = [{key: "2026-01", added: 2, total: 2}, {key: "2026-02", added: 0, total: 2}, {key: "2026-03", added: 1, total: 3}];
  assert.deepEqual(m, {unit: "month", total: 3, points: mp, monthly: mp});
  const y = core.cumulativePermits([{month: "2019-12", products: 1}, {month: "2025-06", products: 4}, {month: "2025-12", products: 1}]);
  assert.equal(y.unit, "year");
  assert.deepEqual(y.points.at(-1), {key: "2025", added: 5, total: 6});
  assert.equal(y.points.length, 7, "2019..2025, every year listed");
  // the monthly span stays for 월별 신고 건수 (its last 24 months are drawn when the span is folded by year)
  assert.equal(y.monthly.length, 6 * 12 + 1, "2019-12..2025-12, every month listed");
  assert.deepEqual(y.monthly.slice(-7).map((p) => p.added), [4, 0, 0, 0, 0, 0, 1]);
  assert.deepEqual(core.cumulativePermits([]), {unit: "month", points: [], total: 0, monthly: []});
});
test("히트맵 단계: 관측 0은 0단계(옅은 색이 아님), 잘못된 값은 null", () => {
  assert.deepEqual([0, 1, 4, 10].map((v) => core.heatStep(v, 10)), [0, 1, 2, 5]);
  assert.equal(core.heatStep(null, 10), null);
  assert.equal(core.heatStep(-1, 10), null);
  assert.equal(core.heatStep(3, 0), 0);
});
test("Google 트렌드 분석은 자료가 있는 첫 탭으로 연다", () => {
  assert.equal(core.gtFirstTab({long_term: [{period_code: "12m"}], related: {}, comparisons: [{}], regions: [{}]}), "long");
  assert.equal(core.gtFirstTab({long_term: [], estimate: null, related: {queries: null, topics: null}, comparisons: [{}], regions: [{}]}), "compare");
  assert.equal(core.gtFirstTab({long_term: [], estimate: null, related: {queries: null, topics: null}, comparisons: [], regions: [{}]}), "regions");
  assert.equal(core.gtFirstTab({long_term: [], estimate: {points: []}, related: {}, comparisons: [], regions: []}), "long");
  assert.equal(core.gtFirstTab({long_term: [], related: {queries: {items: []}}, comparisons: [], regions: []}), "related");
  assert.equal(core.gtFirstTab({}), "long");
});
test("사분면: 같은 자리의 점은 이름표 하나를 함께 쓰고, 이름표끼리 겹치지 않는다", () => {
  require("../public/live-insights.js");
  const viz = globalThis.MZViz;
  // the production comparison of 2026-12-07: 약과 and 탕후루 share (2.0, 0%)
  const pts = [["두쫀쿠", 2.5, 11.1], ["버터떡", 0.88, 16.7], ["약과", 2.0, 0], ["탕후루", 2.0, 0], ["피자설기", 1.0, -42.9]]
    .map(([label, x, y]) => ({label, x, y, tip: label}));
  const svg = viz.quadrant(pts, {xName: "최근 평균", yName: "성장률"});
  const labels = [...svg.matchAll(/<g data-viz-cell[^>]*>(?:(?!<\/g>).)*?<text[^>]*>([^<]*)<\/text><\/g>/g)].map((m) => m[1]);
  assert.deepEqual(labels.sort(), ["두쫀쿠", "버터떡", "약과·탕후루", "피자설기"]);
  assert.equal((svg.match(/data-viz-cell/g) || []).length, 5, "every point keeps its own readout cell");
  const width = (s) => [...s].reduce((w, c) => w + (c.charCodeAt(0) > 0x2e7f ? 11 : 6.2), 0);
  // crowded corner: eight points close together still get labels that do not overlap and stay inside the plot
  const crowd = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => ({x: 300 + (i % 2) * 6, y: 100 + i * 5, label: "음식" + i}));
  const boxes = viz.quadrantLabels(crowd, 340, 212).filter(Boolean).map((b) => ({l: b.x, r: b.x + width(b.text), t: b.y - 10, b: b.y + 2}));
  assert.equal(boxes.length, 8);
  for (const b of boxes) assert.ok(b.l >= 0 && b.r <= 340.5, "inside the plot " + JSON.stringify(b));
  const overlaps = boxes.flatMap((a, i) => boxes.slice(i + 1).filter((c) => a.l < c.r && a.r > c.l && a.t < c.b && a.b > c.t));
  assert.equal(overlaps.length, 0, "no two labels overlap");
});

test("5xx without a known code shows the consumer sentence, not the server's wording (design audit F14)", () => {
  const warn = console.warn;
  console.warn = () => {};
  try {
    const e = core.apiError(502, { error: { message: "B8 서버에 연결하지 못했습니다. 같은 PC의 API 실행 상태를 확인하세요." } });
    assert.equal(e.message, "서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.");
    assert.equal(e.status, 502);
    const v = core.apiError(400, { error: { code: "SOMETHING", message: "검색어를 확인해 주세요." } });
    assert.equal(v.message, "검색어를 확인해 주세요.", "a 4xx keeps the API's own sentence");
  } finally {
    console.warn = warn;
  }
});
