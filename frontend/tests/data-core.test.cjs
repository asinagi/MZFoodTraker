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
  assert.match(missing.change, /비교 불가/);
});
test("API 오류는 코드와 상태를 보존한다", () => {
  const e = core.apiError(404, example("error-food-not-found"));
  assert.equal(e.status, 404);
  assert.equal(e.code, "FOOD_NOT_FOUND");
  assert.match(e.message, /FOOD_NOT_FOUND/);
  assert.equal(core.apiError(502, {error: {message: "B8 서버에 연결하지 못했습니다."}}).code, null);
});

test("순위 경로를 허용한다", () => assert.equal(core.validEndpoint("/api/v1/trends/rankings?source=instagram_graph&period=7d"), true));
test("지금 뜨는 음식: 음식별 최근 관측일 값으로 정렬하고 미관측 음식은 넣지 않는다", () => {
  const pt = (d, v, state = "OBSERVED") => ({start_date: d, value: v, value_state: state, coverage: "LIMITED", complete: false});
  const series = (points, availability = "INCLUDED") => ({availability, points});
  const list = core.latestObserved([
    {food: {food_id: "A"}, series: series([pt("2026-11-30", null, "NOT_OBSERVED"), pt("2026-12-01", 12)])},
    {food: {food_id: "B"}, series: series([pt("2026-11-30", 40), pt("2026-12-01", null, "NOT_OBSERVED")])},
    {food: {food_id: "C"}, series: series([pt("2026-12-01", null, "NOT_OBSERVED")])},
    {food: {food_id: "D"}, series: series([pt("2026-12-01", 0)])},
    {food: {food_id: "E"}, series: series([pt("2026-12-01", 99)], "POLICY_BLOCKED")},
  ]);
  assert.deepEqual(list.map((x) => [x.food.food_id, x.value, x.date]), [["B", 40, "2026-11-30"], ["A", 12, "2026-12-01"], ["D", 0, "2026-12-01"]]);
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
  assert.equal(core.supplyView({...base, counts: {...base.counts, products: 1000}}).capped, true);
  assert.equal(core.supplyView(base).capped, false);
});
test("NAVER 실패 사유는 저장소 장애가 아니라 사유별 안내로 보인다", () => {
  const e = core.apiError(503, {error: {code: "DATA_UNAVAILABLE", message: "x", details: [{field: null, reason: "naver_daily_budget"}]}});
  assert.match(e.message, /한도/); assert.equal(e.reason, "naver_daily_budget");
  assert.match(core.apiError(503, {error: {code: "DATA_UNAVAILABLE", details: [{reason: "storage_unavailable"}]}}).message, /저장소/);
});
