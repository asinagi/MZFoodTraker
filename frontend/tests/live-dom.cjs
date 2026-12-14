/* Live B8 screens (live-menus.js) in jsdom: node tests/live-dom.cjs (requires jsdom).
   The fake fetch answers with docs/app-api/examples (synthetic Mock responses); no server, no real data. */
const {JSDOM, VirtualConsole} = require("jsdom");
const fs = require("node:fs"), path = require("node:path"), assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../public"), examples = path.resolve(__dirname, "../../docs/app-api/examples");
const ex = (name) => JSON.parse(fs.readFileSync(path.join(examples, name + ".json"), "utf8"));
const errors = [], calls = [];

function fakeApi(url, mode) {
  const u = new URL(url, "http://localhost"), p = u.pathname, q = u.searchParams;
  calls.push(p + u.search);
  if (mode === "down") throw new TypeError("Failed to fetch");
  const reply = (doc) => ({ok: doc.status < 400, status: doc.status, json: async () => structuredClone(doc.response)});
  if (p === "/api/v1/foods") {
    const doc = structuredClone(ex("foods-list"));
    const norm = (s) => s.replace(/\s/g, "").toLowerCase();
    if (q.get("q")) doc.response.data.items = doc.response.data.items.filter((f) => [f.canonical_name, ...f.aliases].some((a) => norm(a).includes(norm(q.get("q")))));
    doc.response.page.total_items = doc.response.data.items.length;
    if (mode === "paged" && q.get("limit") === "50") {  // FE-P2-06: pretend the server holds more than one page
      const all = doc.response.data.items, cut = q.get("cursor") === "PAGE2" ? 3 : 0;
      doc.response.data.items = cut ? all.slice(3) : all.slice(0, 3);
      doc.response.page = {...doc.response.page, total_items: all.length, next_cursor: cut ? null : "PAGE2"};
    }
    return reply(doc);
  }
  if (p === "/api/v1/health") return reply(ex("health"));
  if (p === "/api/v1/sources/status") return reply(ex("sources-status"));
  if (p === "/api/v1/trends/rankings") {
    const doc = ex("rankings-instagram-7d");
    if (mode === "sparse") { doc.response.data.items = []; doc.response.data.excluded = {insufficient_coverage: 2, not_observed: 6, zero_value: 0}; }
    return reply(doc);
  }
  // trend routes: app_mock answers 503 DATA_UNAVAILABLE not_available_in_mock (no Mock trend data); mode "trend" stands in for
  // a deployed trend worker (trend-v2.0 TOP snapshot and a food's v2 evaluation). Candidate routes left the public API
  // (2026-12-14, F06/F08): the screens must never ask for them.
  if (p === "/api/v1/trends/top" || /^\/api\/v1\/foods\/[^/]+\/trend$/.test(p)) {
    const meta = ex("health").response.meta;
    if (mode !== "trend") return {ok: false, status: 503, json: async () => ({meta, error: {code: "DATA_UNAVAILABLE", message: "데이터 저장소를 사용할 수 없습니다.",
      details: [{parameter: null, reason: "not_available_in_mock", allowed: null}]}})};
    if (p === "/api/v1/trends/top") return {ok: true, status: 200, json: async () => ({meta, data: structuredClone(TOP)})};
    const parts = {trend_score: null, popularity: 72.4, growth: 81.0, acceleration: null, diffusion: 63.2, recency: 90.1, persistence: 55.0, market_expansion: null, discovery_score: null};
    const link = {source_code: "press_kfoodtimes", outlet: "한국외식신문", published_at: "2026-11-02T01:00:00Z", url: "https://example.invalid/a1"};
    return {ok: true, status: 200, json: async () => ({meta, data: {food: {food_id: "FOOD_MOCK_DUJJONKU", canonical_name: "[MOCK] 두쫀쿠", entity_kind: "PRODUCT"},
      state: "SCORED", calculated_at: "2026-11-03T00:00:00Z", algorithm_version: "trend-score-v1", components: parts, evidence_confidence: "MEDIUM",
      lifecycle: {state: "RISING", since: "2026-11-01T00:00:00Z", previous_state: "NEW"},
      basis: {growth_basis: "instagram_graph", growth_bound: "EXACT", diffusion_sources: ["instagram_graph", "press"], press_outlets: 1, last_mention_at: "2026-11-02T01:00:00Z",
        missing_components: ["acceleration"]},
      history: [{calculated_at: "2026-11-02T18:00:00Z", trend_score: null, popularity: 70, growth: 80, lifecycle_state: "RISING"}],
      search_backfill: [{job_kind: "TS_90D", status: "WAITING_PROVIDER", finished_at: null}], press_links: [link], notes: [], v2: structuredClone(V2_FOOD)}})};
  }
  if (p.startsWith("/api/v1/trends/candidates/") || p === "/api/v1/trends/lists") return reply(ex("error-route-not-found"));
  const traits = p.match(/^\/api\/v1\/foods\/([^/]+)\/(instagram-insights|trends-explore|search-trends)$/);
  if (traits) {  // the Mock examples: 두쫀쿠 has both, every other food answers NOT_COLLECTED
    const [, fid, kind] = traits, base = kind === "instagram-insights" ? "food-instagram-insights" : kind === "search-trends" ? "food-search-trends" : "food-trends-explore";
    if (fid === "FOOD_GONE") return reply(ex("error-food-not-found"));
    return reply(ex(fid === "FOOD_MOCK_DUJJONKU" ? base : base + "-not-collected"));
  }
  const product = p.match(/^\/api\/v1\/public-data\/products\/([0-9]+)$/);   // FS-ORACLE-1: one product's C002 ingredients
  if (product) return reply(ex(product[1] === "9999000001001" ? "public-data-product" : "error-product-not-found"));
  const extra = p.match(/^\/api\/v1\/foods\/([^/]+)\/(videos|search-interest)$/);
  if (extra) {
    const [, fid, kind] = extra, food = {food_id: fid, canonical_name: "[MOCK] 두쫀쿠", entity_kind: "PRODUCT"};
    const meta = ex("health").response.meta;
    if (kind === "videos") return {ok: true, status: 200, json: async () => ({meta, data: {food, state: "AVAILABLE", fetched_at: "2026-11-03T02:00:00Z",
      provider: {name: "YouTube", attribution: "YouTube Data API로 조회한 공개 영상 정보입니다.", terms_url: "https://www.youtube.com/t/terms", privacy_url: "https://policies.google.com/privacy", origin: "mock"},
      retention_days: 29, total_held: 2, notes: ["조회수·좋아요는 영상마다 YouTube API가 준 값 그대로이며, 합산하거나 순위·점수로 쓰지 않습니다."],
      items: [{video_id: "v1", title: "[TEST] 두쫀쿠 만들기", channel_title: "테스트 채널", published_at: "2026-11-02T01:00:00Z", thumbnail_url: null,
               view_count: 1200, like_count: null, video_url: "https://www.youtube.com/watch?v=v1", refreshed_at: "2026-11-03T02:00:00Z"}]}})};
    return {ok: true, status: 200, json: async () => ({meta, data: {food, period: {start_date: "2026-10-27", end_date: "2026-11-02", days: 7, timezone: "Asia/Seoul"},
      keywords: ["[MOCK] 두쫀쿠"], queried_at: "2026-11-03T02:00:00Z", scale: "RELATIVE_0_100_WITHIN_REQUEST",
      points: [{date: "2026-11-01", ratio: 40}, {date: "2026-11-02", ratio: 100}], budget: {daily_limit: 100, used_today: 1},
      provider: {name: "NAVER", stored: false, origin: "live_api"}, notes: ["상대값이며 검색량이 아닙니다."]}})};
  }
  const m = p.match(/^\/api\/v1\/foods\/([^/]+)(?:\/(timeline|metrics|public-supply))?$/);
  if (!m) return reply(ex("error-route-not-found"));
  const [, id, sub] = m;
  if (id === "FOOD_GONE") return reply(ex("error-food-not-found"));
  const known = ex("foods-list").response.data.items.find((f) => f.food_id === id);
  if (!known) return reply(ex("error-food-not-found"));
  const ref = {food_id: id, canonical_name: known.canonical_name, entity_kind: known.entity_kind};
  if (!sub) { const d = ex("food-detail"); Object.assign(d.response.data, ref, {aliases: known.aliases.map((text) => ({text, scope: "food:ko"}))}); return reply(d); }
  if (sub === "timeline") {
    const d = ex(id === "FOOD_MOCK_HEUGIMJA" ? "food-timeline-not-observed" : q.get("period") === "30d" ? "food-timeline-30d" : "food-timeline-7d");
    d.response.data.food = ref; return reply(d);
  }
  if (sub === "metrics") { const d = ex("food-metrics-7d"); d.response.data.food = ref; return reply(d); }
  if (id === "FOOD_MOCK_DUJJONKU" && mode === "allactive") {  // like the real rows: every product 아니오, all pages read (1,205 > 1,000)
    const d = ex("food-public-supply"), k = d.response.data;
    k.counts.products = k.market.products = 1205;
    k.market.production = {active: 1205, ended: 0, unknown: 0}; k.market.truncated = false;
    k.monthly_permits = [{month: "2026-06", products: 2}, {month: "2026-08", products: 15}, {month: "2026-10", products: 7}];  // months without a report are absent
    d.response.data.fetched_at = "2026-10-31T16:30:00Z";  // 2026-11-01 01:30 KST: October is complete, no bar in progress
    return reply(d);
  }
  if (id === "FOOD_MOCK_DUJJONKU" && mode === "longspan") {  // reports since 2001, like 약과 since 1976
    const d = ex("food-public-supply");
    d.response.data.monthly_permits = [{month: "2001-03", products: 1}, {month: "2024-02", products: 2}, {month: "2025-06", products: 3}, {month: "2026-10", products: 7}];
    d.response.data.fetched_at = "2026-10-31T14:30:00Z";  // 2026-10-31 23:30 KST: October is still open
    return reply(d);
  }
  if (id === "FOOD_MOCK_DUJJONKU") return reply(ex("food-public-supply"));
  const d = ex("food-public-supply-not-collected"); d.response.data.food = ref; return reply(d);
}

// trend mode (synthetic, [MOCK] names only): one TOP snapshot of trend-v2.0 — one rising food (EMPTY would also be valid),
// seven sustained foods (more than the five shown first), a sparkline with an unread day (null) — and one food's v2 days
const spark = (vals) => vals.map((v, i) => ({date: "2026-10-" + String(27 + i).padStart(2, "0"), value: v, state: v === null ? "LIMITED" : "COMPLETE"}));
const topItem = (rank, food_id, name, extra = {}) => ({rank, previous_rank: null, rank_change: null, movement: "NEW", food_id, name,
  public_status: "SUSTAINED", lifecycle: "ACTIVE", components: {popularity: 80 - rank, growth: 50, acceleration: null, diffusion: null, recency: 90, sustain: 70},
  posts_7d: 300 - rank * 20, posts_7d_estimated: false, recent_72h: 120, previous_72h: 100, growth_rate: 0.2, sparkline: spark([40, 41, 39, 44, 42, 45, 43]), ...extra});
const TOP = {policy_version: "trend-v2.0", snapshot_id: "SNAP_TEST", calculated_at: "2026-11-03T01:10:00Z", as_of_date: "2026-11-02", previous_as_of_date: "2026-11-01",
  foods_evaluated: 8, notes: [],
  rising: {status: "OK", ranked_by: "detection", basis: "", items: [topItem(1, "FOOD_MOCK_MALATANG", "[MOCK] 마라탕",
    {public_status: "RISING", recent_72h: 60, previous_72h: 20, growth_rate: 2.0, posts_7d: 90, sparkline: spark([3, 5, null, 12, 20, 25, 30])})]},
  sustained: {status: "OK", ranked_by: "popularity", basis: "", items: [
    topItem(1, "FOOD_MOCK_DUJJONKU", "[MOCK] 두쫀쿠", {previous_rank: 3, rank_change: 2, movement: "UP", posts_7d: 1234}),
    topItem(2, "FOOD_MOCK_BUTTERTTEOK", "[MOCK] 버터떡", {previous_rank: 1, rank_change: -1, movement: "DOWN"}),
    topItem(3, "FOOD_MOCK_YAKGWA", "[MOCK] 약과", {previous_rank: 3, rank_change: 0, movement: "SAME", previous_72h: 0, growth_rate: null}),
    topItem(4, "FOOD_MOCK_JJAPJJONKU", "[MOCK] 짭쫀쿠", {posts_7d_estimated: true}),
    topItem(5, "FOOD_MOCK_TANGHULU", "[MOCK] 탕후루"),
    topItem(6, "FOOD_MOCK_PISTACHIO", "[MOCK] 피스타치오 크림"),
    topItem(7, "FOOD_MOCK_HEUGIMJA", "[MOCK] 흑임자 라떼")]}};
// the food's last 10 evaluated days: 10-29 LIMITED (read in part: a gap, not 3) and 10-31 NOT_OBSERVED (null)
const V2_DAYS = [[24, "COMPLETE", 40], [25, "COMPLETE", 44], [26, "COMPLETE", 41], [27, "COMPLETE", 50], [28, "COMPLETE", 52], [29, "LIMITED", 3],
  [30, "COMPLETE", 55], [31, "NOT_OBSERVED", null], [32, "COMPLETE", 61], [33, "COMPLETE", 66]].map(([n, state, posts]) => ({
  date: n <= 31 ? "2026-10-" + n : "2026-11-0" + (n - 31), state, posts, popularity: posts === null ? null : 60 + n / 10,
  detection: posts === null ? null : 50 + n / 10, tracking: null, public_status: "SUSTAINED"}));
const V2_FOOD = {policy_version: "trend-v2.0", state: "EVALUATED", as_of_date: "2026-11-02", components: {popularity: 63.3, growth: 61.0, acceleration: null, diffusion: null, recency: 90, sustain: 70},
  missing: ["acceleration", "diffusion"], public_status: "SUSTAINED", lifecycle: "ACTIVE", lifecycle_since: "2026-10-24T15:00:00Z", sustained: true, episode_no: 1,
  posts_7d: 390, recent_72h: 182, previous_72h: 146, growth_rate: 0.25, days: V2_DAYS};

// mode "database" / "database-unseen": the food detail answers as the deployed server does (data_mode database, live_api), with
// or without freshness.last_observed_at (the detail's "최근 업데이트" line carries that time, or is left out)
async function databaseMeta(url, mode, res) {
  if (!mode.startsWith("database") || !/^\/api\/v1\/foods\/[^/?]+$/.test(url)) return res;
  const body = await res.json();
  body.meta = {...body.meta, data_mode: "database", observation_origin: "live_api"};
  if (body.data) body.data.freshness = {last_observed_at: mode === "database" ? "2026-11-03T02:01:00Z" : null, reprocessing_pending: false};
  return {ok: res.ok, status: res.status, json: async () => body};
}

async function boot(hash, {mode = "ok", storage = {}} = {}) {
  const vc = new VirtualConsole(); vc.on("jsdomError", (e) => errors.push(e.message));
  const dom = new JSDOM(fs.readFileSync(path.join(root, "index.html"), "utf8"), {
    url: "http://localhost/" + hash, runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.HTMLElement.prototype.scrollTo = function () {};
      w.fetch = async (url) => String(url).startsWith("/api/") ? databaseMeta(String(url), mode, fakeApi(String(url), mode.startsWith("database") ? "ok" : mode))
        : {ok: true, status: 200, json: async () => JSON.parse(fs.readFileSync(path.join(root, String(url)), "utf8"))};
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, v);
    },
  });
  for (const script of dom.window.document.querySelectorAll("script")) {
    if (script.type && !["text/javascript", "application/javascript", "module"].includes(script.type)) continue;
    dom.window.eval(script.src ? fs.readFileSync(path.join(root, new URL(script.src).pathname), "utf8") : script.textContent);
  }
  return dom;
}
// expected "최근 12개월 신고" from the example rows, computed apart from the screen code (12 calendar months up to the KST month)
function core12(months, generatedAt) {
  const t = new Date(Date.parse(generatedAt) + 9 * 3600 * 1000), y = t.getUTCFullYear(), m = t.getUTCMonth() + 1;
  const keys = new Set(Array.from({length: 12}, (_, i) => { const dt = new Date(Date.UTC(y, m - 1 - i, 1)); return dt.toISOString().slice(0, 7); }));
  return months.filter((x) => keys.has(x.month)).reduce((s, x) => s + x.products, 0);
}
async function until(check, label) {
  for (let i = 0; i < 100; i++) { try { if (check()) return; } catch {} await new Promise((r) => setTimeout(r, 20)); }
  throw new Error("timed out: " + label);
}
async function route(w, hash) { w.location.hash = hash; await new Promise((r) => setTimeout(r, 30)); }

(async () => {
  const legacy = JSON.stringify({signedIn: true, records: {
    butter: {product: "dough", status: "active", next: "구매처 확인하기", memo: "기존 시안 메모"},
    "bad key!": {kept: "as is"},
  }});
  const dataReviews = JSON.stringify({"api:FOOD_OLD": {name: "이전 데이터 검토", memo: "보존"}});
  let dom = await boot("#/home", {storage: {"mz-maker:mobile-demo:v1": legacy, "mz-maker:data-reviews:v1": dataReviews}});
  let w = dom.window, d = w.document;

  // 1. home = B8 list, not the two hardcoded prototype menus
  await until(() => d.querySelectorAll("#phone-home .menu-grid [data-open-detail]").length === 8, "home list");
  assert.equal(d.querySelector('#phone-home .menu-grid [data-open-detail="butter"]'), null);
  assert.match(d.getElementById("live-home-mode").textContent, /Mock/);
  assert.ok(calls.some((c) => c.startsWith("/api/v1/foods?") && c.includes("sort=-last_observed_at")));
  await until(() => d.querySelectorAll("#live-status .live-status-list li").length === 4, "source status");
  // 1b. trend-v2.0 (2026-12-14, F06/F07): three tabs; 유행 음식 holds exactly the two public lists of /trends/top. Mock has no
  //     trend data (503): both lists say so, nothing is ranked by post count, no candidate section, no candidate route asked
  assert.deepEqual([...d.querySelectorAll("#home-cat-tabs [role=tab]")].map((b) => b.textContent), ["유행 음식", "시장·연관 분석", "전체 메뉴"]);
  assert.equal(d.querySelector("#home-cat-tabs [aria-selected=true]").dataset.homeTab, "trending");
  assert.ok(!d.getElementById("home-panel-trending").hidden && d.getElementById("home-panel-charts").hidden && d.getElementById("home-panel-all").hidden);
  await until(() => ["top-rising-body", "top-sustained-body"].every((id) => /이 데이터 모드에서는 유행 목록을 제공하지 않아요/.test(d.getElementById(id).textContent)), "no lists in Mock");
  assert.equal(d.querySelectorAll("#home-panel-trending section").length, 2, "exactly two public lists");
  assert.deepEqual([...d.querySelectorAll("#home-panel-trending section h2")].map((h) => h.textContent), ["지금 뜨는 음식", "유행이 지속되는 음식"]);
  assert.equal(d.querySelectorAll(".top-row").length, 0, "nothing ranked without the trend worker");
  for (const gone of ["live-popular", "live-trending", "live-new", "live-tracked", "live-popular-candidates", "live-rank-change"]) assert.equal(d.getElementById(gone), null, gone + " left the public home");
  assert.ok(calls.includes("/api/v1/trends/top"));
  // tabs: arrow keys and Home/End move the selection and the panel with it (WAI-ARIA tabs)
  d.getElementById("home-tab-trending").dispatchEvent(new w.KeyboardEvent("keydown", {key: "ArrowRight", bubbles: true}));
  assert.equal(d.querySelector("#home-cat-tabs [aria-selected=true]").dataset.homeTab, "charts");
  assert.ok(d.getElementById("home-panel-trending").hidden && !d.getElementById("home-panel-charts").hidden);
  assert.equal(d.activeElement, d.getElementById("home-tab-charts"), "focus follows the selection");
  d.getElementById("home-tab-charts").dispatchEvent(new w.KeyboardEvent("keydown", {key: "End", bubbles: true}));
  assert.ok(!d.getElementById("home-panel-all").hidden && d.getElementById("home-tab-all").tabIndex === 0 && d.getElementById("home-tab-trending").tabIndex === -1);
  d.getElementById("home-tab-charts").click();
  assert.match(d.getElementById("live-market-map").textContent, /관심도와 제품 수/);
  assert.match(d.getElementById("live-market-map").textContent, /세로: 등록 제품 수/);
  assert.match(d.getElementById("live-status").textContent, /마지막 성공 수집/);
  assert.match(d.getElementById("live-status").textContent, /저장하지 않으므로/);
  // 1c. redesign: 최근 동향 KPI tiles (included sources only), hidden slots, and the two charts below the fold behind a button
  //     where the browser cannot observe visibility (jsdom)
  const statusDoc = ex("sources-status").response.data;
  assert.equal(d.querySelectorAll("#live-home-kpis .viz-tile").length, statusDoc.sources.filter((x) => x.availability === "INCLUDED").length);
  const ranked = ex("rankings-instagram-7d").response.data.items;
  const lazyBefore = calls.length;
  assert.ok(d.querySelector("#live-market-map [data-lazy-go]") && d.querySelector("#live-food-network [data-lazy-go]"), "no request until asked");
  assert.equal(calls.length, lazyBefore);
  d.querySelector("#live-market-map [data-lazy-go]").click();
  await until(() => !/불러오는 중/.test(d.querySelector("#live-market-map .lazy-body").textContent), "market map");
  assert.equal(calls.filter((c) => /\/public-supply$/.test(c)).length >= ranked.length, true);
  assert.match(d.getElementById("live-market-map").textContent, /두 개 이상이어야|공공데이터 조회 전이라 뺀 음식/);
  d.querySelector("#live-food-network [data-lazy-go]").click();
  await until(() => !/불러오는 중/.test(d.querySelector("#live-food-network .lazy-body").textContent), "food network");
  assert.match(d.getElementById("live-food-network").textContent, /함께 확인된 승인 음식이 없어요/, "the mock has no co-occurring foods: said, not drawn");

  // 2. FOOD_ID route -> detail with all four sources, observed 0 kept as 0
  d.querySelector('[data-open-detail="FOOD_MOCK_DUJJONKU"]').click();
  assert.equal(w.location.hash, "#/menus/FOOD_MOCK_DUJJONKU");
  await until(() => d.querySelectorAll("#interest .live-source-card").length === 4, "sources");
  await until(() => d.querySelector("#live-supply .supply-count"), "supply");
  const rss = d.querySelectorAll("#interest .live-source-card")[0];
  assert.ok([...rss.querySelectorAll(".live-column strong")].some((s) => s.textContent === "0"), "observed zero shown as 0");
  assert.equal(d.querySelector("#interest svg.chart"), null, "the fake example chart is gone");
  assert.match(d.querySelector("#interest").textContent, /YouTube/);
  assert.match(d.querySelector("#interest").textContent, /판매량이 아니에요/);
  assert.equal(d.getElementById("detail-menu-name").textContent, "[MOCK] 두쫀쿠");
  assert.match(d.getElementById("live-detail-mode").textContent, /Mock/);

  // 3. public supply: separate section, provider/date/mode, counts never called sales
  const supply = d.getElementById("live-supply").textContent;
  // frontend redesign (79200ad): the "not sales" wording sits in the section hint above the count, not in the count line
  assert.match(supply, /24/); assert.match(d.getElementById("products").textContent, /판매량·생산량이 아닌/); assert.match(supply, /식품안전나라/);
  assert.match(supply, /11월 3일 \d\d:\d\d/); assert.ok(!/UTC/.test(supply), "KST, no UTC (FE-P1-04)"); assert.match(supply, /가상 데이터/);
  assert.ok(!/(\d{2,})개 제품 \(1\d\d%\)/.test(supply), "maker shares never exceed the whole");
  assert.ok(!d.getElementById("interest").contains(d.getElementById("live-supply")), "not merged into observations");
  // frontend redesign (79200ad): two reported products can be compared side by side here (the old "아직 없어요" note is gone);
  // a product without a report_no cannot be picked, and the button waits for exactly two
  assert.ok(d.getElementById("live-compare-btn").disabled, "compare waits for two picks");
  assert.equal(d.querySelectorAll("#live-supply [data-pick-compare]").length, d.querySelectorAll("#live-supply [data-product]").length);
  assert.equal(d.getElementById("product-count").textContent, "24", "badge = total reported products, not the 5 listed");
  // monthly reports: every month in one fitted chart, the latest month labelled (not a strip opened on the oldest month)
  const months = ex("food-public-supply").response.data.monthly_permits;
  const supplyChart = d.querySelector("#live-supply .supply-months[data-chart]");
  assert.equal(d.querySelectorAll("#live-supply strong strong, #live-supply strong .live-chart").length, 0, "the count's <strong> is closed (it used to swallow the section)");
  assert.equal(supplyChart.querySelectorAll(".live-column").length, months.length);
  assert.ok(![...supplyChart.querySelectorAll(".live-column")].at(-1).querySelector("span").classList.contains("label-hidden"), "latest month labelled");
  assert.match(supplyChart.querySelector(".chart-readout").textContent, new RegExp("최근 " + months.at(-1).month));
  assert.match(supplyChart.previousElementSibling.textContent, /^월별 등록 건수 \(\d{4}-\d\d ~ \d{4}-\d\d, \d+개월 · 등록 없는 달은 0\)$/);
  assert.ok(calls.includes("/api/v1/foods/FOOD_MOCK_DUJJONKU/public-supply"));
  // 3a. redesign: 시장 제품화 (KPI tiles, cumulative step area, makers treemap that sums to the whole, types, production),
  //     연관 관계 (ingredient network, frequency with "함량 아님", food hashtags), 최근 동향 KPIs and the posting-time heatmap
  const market = ex("food-public-supply").response.data.market;
  assert.equal(d.querySelectorAll("#products .viz-tile").length, 3);
  // production bars (the Mock has one '예'): labelled by the provider's value, never as 생산 중; HHI named by its basis
  const prodBars = [...d.querySelectorAll("#live-supply .viz-bars")].find((b) => /생산종료여부/.test(b.getAttribute("aria-label")));
  assert.ok(prodBars && /종료 표시 없음\('아니오'\)/.test(prodBars.textContent) && /생산 종료\('예'\)/.test(prodBars.textContent));
  assert.ok(!/생산 중(?!이라는)/.test(d.getElementById("products").textContent), "'아니오' is never shown as 생산 중");
  assert.match(d.getElementById("live-supply").textContent, /등록 제품 수 기준 제조업체 집중도/);
  assert.equal(d.querySelectorAll("#live-supply .viz-cumulative .viz-col").length, months.length, "one cumulative point per month from the first to the last");
  assert.match(d.querySelector("#live-supply .viz-cumulative .chart-readout").textContent, new RegExp("누적 " + market.products + "건"));
  assert.ok(d.querySelector("#products .viz-tiles.is-odd"), "three tiles: the last one may take the whole row (container query)");
  const tm = [...d.querySelectorAll("#live-supply .viz-tm")];
  const unnamed = tm.filter((x) => !x.querySelector("span")).length;
  assert.equal(d.querySelector("#live-supply .viz-treemap .chart-readout").textContent, unnamed ? "이름이 없는 작은 칸 " + unnamed + "개는 누르면 이름과 값이 보여요." : "");
  assert.equal(tm.length, market.makers.top.length + (market.makers.top.reduce((s, x) => s + x.products, 0) < market.products ? 1 : 0));
  assert.ok(Math.abs(tm.reduce((s, x) => s + parseFloat(x.style.width) * parseFloat(x.style.height), 0) - 10000) < 1, "treemap blocks fill the whole area");
  await until(() => d.querySelector("#live-ingredient-net .viz-network"), "ingredient network");
  assert.equal(d.querySelectorAll("#live-ingredient-net .viz-edge").length, market.ingredient_pairs.length);
  // a name with a parenthesis breaks before it onto a second line; the part before it is never what gets cut
  const paren = [...d.querySelectorAll("#live-ingredient-net text")].filter((t) => t.querySelector("tspan"));
  assert.ok(paren.length >= 1, "the mock's 면류(카다이프 추정)/캔디류(마시멜로 추정) wrap");
  for (const t of paren) assert.ok(!t.firstChild.textContent.includes("…") && t.querySelector("tspan").textContent.startsWith("("), t.textContent);
  assert.match(d.getElementById("relations").textContent, /함량 아님/);
  assert.ok(!d.getElementById("interest").contains(d.getElementById("relations")) && !d.getElementById("products").contains(d.getElementById("relations")));
  await until(() => d.querySelector("#live-ig-insights .viz-heat"), "posting-time heatmap");
  assert.equal(d.querySelectorAll("#live-ig-insights .viz-heat-cell").length, 7 * 24);
  const insights = ex("food-instagram-insights").response.data;
  assert.equal(d.querySelectorAll("#live-ig-insights .viz-bars li").length, insights.media_types.length);
  assert.equal(d.querySelectorAll("#live-cotags .viz-bars li").length, insights.co_tags.items.length);
  // frontend redesign (79200ad): the note is shorter (no excluded-tag count); it still says food tags only and the 30-day caption deletion
  assert.match(d.getElementById("live-cotags").textContent, /음식 이름 해시태그만 보여주고, 원문 캡션은 30일 뒤 지워져요/);
  const firstCell = d.querySelector("#live-ig-insights .viz-heat-cell");
  firstCell.dispatchEvent(new w.Event("pointerover", {bubbles: true}));
  assert.match(d.querySelector("#live-ig-insights .viz-heat .chart-readout").textContent, /^월 0시 · \d+건$/);
  assert.ok(d.querySelectorAll("#live-kpis .viz-tile").length >= 1, "a KPI tile per included source");
  assert.equal(d.querySelectorAll("#interest .live-source-card").length, 4, "the per-source charts stay under the tiles");
  await until(() => d.querySelector("#live-explore-body .live-explore-card"), "explore file");
  assert.match(d.getElementById("live-explore-body").textContent, /이 파일의 가장 높은 지점 = 100/);
  assert.match(d.getElementById("live-explore-body").textContent, /조회일 2026-11-02/);
  for (const slot of ["slot-score-breakdown", "slot-lifecycle", "slot-backfilled-interest"]) assert.ok(d.getElementById(slot)?.hidden, slot + " is left empty and hidden");
  // 3a'. Google 트렌드 분석 (GT-PIPELINE-1): tabs over one request at a time; the estimate is apart; comparisons only within a request
  await until(() => d.querySelector("#live-gt-body [role=tablist]"), "search-trends tabs");
  const gt = ex("food-search-trends").response.data, gtBody = () => d.getElementById("live-gt-body");
  assert.deepEqual([...d.querySelectorAll("#live-gt-body [role=tab]")].map((b) => b.textContent), ["장기 추세", "연관 검색어", "비교", "지역"]);
  assert.equal(d.querySelector("#live-gt-body [aria-selected=true]").dataset.gtTab, "long");
  assert.equal(d.getElementById("live-gt-period").value, "12m", "the 12-month panel opens first when there is one");
  const p12 = gt.long_term.find((p) => p.period_code === "12m");
  assert.match(gtBody().textContent, new RegExp("지금 단계" + p12.analysis.lifecycle_label));
  assert.ok(gtBody().querySelector(".viz-area .viz-overlay") && gtBody().querySelector(".viz-area .viz-mark"), "moving average and peak drawn on the one axis");
  assert.match(gtBody().textContent, /이 조회의 가장 높은 지점 = 100/);
  assert.match(gtBody().textContent, /Data source: Google Trends/);
  const periodSelect = d.getElementById("live-gt-period");
  periodSelect.value = "90d";
  periodSelect.dispatchEvent(new w.Event("change", {bubbles: true}));
  assert.equal(d.querySelectorAll("#live-gt-body .viz-area .live-column").length, gt.long_term.find((p) => p.period_code === "90d").points.length);
  d.querySelector('#live-gt-body [data-gt-tab="related"]').click();
  assert.equal(d.querySelector("#live-gt-body [aria-selected=true]").dataset.gtTab, "related");
  assert.equal(d.querySelectorAll("#live-gt-body .viz-network .viz-node").length, gt.network.length + 1, "this food plus each named food");
  assert.match(gtBody().textContent, /운영자가 승인 절차로 따로/);
  d.querySelector('#live-gt-body [data-gt-tab="compare"]').click();
  assert.equal(d.querySelectorAll("#live-gt-body .live-explore-card").length, gt.comparisons.length, "one card per several-food request");
  assert.ok(gtBody().querySelector(".viz-treemap") && gtBody().querySelector(".viz-quadrant"), "treemap and interest x growth");
  d.querySelector('#live-gt-body [data-gt-tab="compare"]').dispatchEvent(new w.KeyboardEvent("keydown", {key: "ArrowRight", bubbles: true}));
  assert.equal(d.querySelector("#live-gt-body [aria-selected=true]").dataset.gtTab, "regions", "arrow keys move between tabs");
  assert.equal(d.querySelectorAll("#live-gt-body .viz-bars li").length, gt.regions.reduce((s, r) => s + r.regions.length, 0));

  // 3b. YouTube list: link to YouTube, values as given, attribution; NAVER is NOT called until the button
  await until(() => d.querySelector("#live-videos .live-video"), "videos");
  assert.equal(d.querySelector("#live-videos .live-video").getAttribute("href"), "https://www.youtube.com/watch?v=v1");
  assert.match(d.getElementById("live-videos").textContent, /조회수 1,200 · 좋아요 비공개/);
  assert.match(d.getElementById("live-videos").textContent, /YouTube 이용약관/);
  assert.match(d.querySelector("#live-videos .live-mode").textContent, /^Mock · 가상 데이터 YouTube · 조회 시각/, "a mock answer is marked in the header");
  assert.equal(calls.filter((c) => c.includes("/search-interest")).length, 0, "no NAVER call when the screen opens");
  d.getElementById("live-naver-go").click();
  await until(() => d.querySelectorAll("#live-naver .live-column").length === 2, "naver chart");
  assert.equal(calls.filter((c) => c.includes("/search-interest")).length, 1);
  assert.ok(calls.some((c) => c === "/api/v1/foods/FOOD_MOCK_DUJJONKU/search-interest?period=30d"), "no filter sent when none is chosen");
  assert.ok(d.getElementById("live-naver-go").disabled, "button waits before another request");
  assert.match(d.getElementById("live-naver").textContent, /검색량이 아닙니다/);
  // FE-P1-08: the NAVER chart fits (grid of n columns), the readout shows the API value exactly
  assert.equal(d.querySelectorAll("#live-naver [data-chart] .live-column").length, 2);
  assert.match(d.querySelector("#live-naver .chart-readout").textContent, /최근 11-02 · 100 \(상대값/);
  d.querySelector("#live-naver [data-chart] .live-column").click();
  assert.match(d.querySelector("#live-naver .chart-readout").textContent, /^11-01 · 40 \(상대값/);
  assert.ok(!d.querySelector("#live-naver .live-mock-badge") && /조회 시각/.test(d.querySelector("#live-naver .live-mode").textContent), "a live answer has no mock badge");
  assert.ok(!/실제 조회/.test(d.getElementById("live-detail")?.textContent || d.body.textContent), "no \"실제 조회\" wording");
  assert.ok(!calls.some((c) => c.includes("/metrics?") && c.includes("end_date")), "period statistics use the API default end");

  // 4. product sheet: report_no is the product identifier; its C002 ingredients load from /public-data/products/{report_no}
  d.querySelector("#live-supply [data-product]").click();
  assert.match(d.querySelector(".product-sheet .hint").textContent, /품목보고번호 9999000001001/);
  await until(() => /C002 원재료 5개/.test(d.getElementById("product-ingredients").textContent), "product ingredients");
  assert.match(d.getElementById("product-ingredients").textContent, /^카다이프, 피스타치오스프레드\(피스타치오, 설탕\), 마시멜로/);
  assert.ok(calls.includes("/api/v1/public-data/products/9999000001001"));
  d.querySelectorAll("#live-supply [data-product]")[1].click();                   // a product the server DB does not hold yet
  await until(() => /아직 없어요/.test(d.getElementById("product-ingredients").textContent), "product not in the DB");
  d.querySelector("#live-supply [data-product]").click();                         // cached: no second request
  assert.equal(calls.filter((c) => c === "/api/v1/public-data/products/9999000001001").length, 1);
  assert.match(d.getElementById("product-ingredients").textContent, /C002 원재료 5개/);

  // 5. save the candidate: snapshot keeps report_no separate from FOOD_ID; old records survive
  d.querySelector("[data-save-product]").click();
  let stored = JSON.parse(w.localStorage.getItem("mz-maker:mobile-demo:v1")).records;
  assert.equal(stored.FOOD_MOCK_DUJJONKU.food_id, "FOOD_MOCK_DUJJONKU");
  assert.equal(stored.FOOD_MOCK_DUJJONKU.productInfo.report_no, "9999000001001");
  assert.equal(stored.butter.memo, "기존 시안 메모");
  assert.deepEqual(stored["bad key!"], {kept: "as is"});
  assert.equal(w.localStorage.getItem("mz-maker:data-reviews:v1"), dataReviews);

  // 6. source sheet explains both sources and that they are not added up
  d.querySelector("#interest [data-source]").click();
  assert.match(d.getElementById("source-content").textContent, /합산하지 않아요/);
  assert.match(d.getElementById("source-content").textContent, /I1250/);

  // 6b. frontend redesign (79200ad): pick two reported products, compare them from GET /public-data/products/{report_no}
  //     (C002 labels in order, reported_on / last_updated_on); a third pick is refused; a product the DB lacks is said so
  const picks = d.querySelectorAll("#live-supply [data-pick-compare]");
  for (const cb of [picks[0], picks[1]]) { cb.checked = true; cb.dispatchEvent(new w.Event("change", {bubbles: true})); }
  assert.equal(d.getElementById("live-compare-btn").disabled, false);
  picks[2].checked = true; picks[2].dispatchEvent(new w.Event("change", {bubbles: true}));
  assert.equal(picks[2].checked, false, "at most two");
  d.getElementById("live-compare-btn").click();
  await until(() => d.querySelector("#source-content .product-matrix"), "live comparison");
  const matrix = d.querySelector("#source-content .product-matrix").textContent;
  assert.match(matrix, /카다이프/); assert.match(matrix, /가상제과/); assert.match(matrix, /과자/);
  assert.match(matrix, /보고일 2026-10-20/); assert.match(matrix, /변경일 2026-10-20/, "last_updated_on is the API's change date");
  assert.match(matrix, /아직 없는 품목보고번호/, "a product the server DB lacks is said, not left blank");

  // 7. not collected is not zero; not observed is "—"
  await route(w, "#/menus/FOOD_MOCK_HEUGIMJA");
  await until(() => d.querySelector("#live-supply .empty-data"), "not collected");
  assert.match(d.getElementById("live-supply").textContent, /0건과 다릅니다/);
  assert.equal(d.getElementById("product-count").textContent, "");
  await until(() => d.querySelectorAll("#interest .live-source-card").length === 4, "not-observed sources");
  assert.ok(d.querySelector("#interest .missing-mark"), "unobserved day shown as —");

  // 8. saved list shows the live record with its stored name; legacy record still opens the prototype
  await route(w, "#/reviews");
  assert.match(d.getElementById("saved-list").textContent, /\[MOCK\] 두쫀쿠/);
  assert.match(d.getElementById("saved-list").textContent, /버터떡/);
  await route(w, "#/menus/butter");
  assert.ok(d.querySelector("#interest svg.chart"), "legacy prototype detail restored");
  assert.equal(d.getElementById("detail-menu-name").textContent, "버터떡");

  // 9. unknown FOOD_ID -> not found message, no fallback menu
  await route(w, "#/menus/FOOD_GONE");
  await until(() => /찾을 수 없어요/.test(d.getElementById("detail-menu-name").textContent), "not found");
  assert.equal(d.querySelector("#live-detail-mode .live-error").title, "FOOD_NOT_FOUND", "code kept in a title, not in the sentence (FE-P1-05)");
  assert.ok(!/[A-Z_]{6,}/.test(d.getElementById("live-detail-mode").textContent));

  // 10. search uses the API
  await route(w, "#/search?q=두바이");
  await until(() => d.querySelectorAll("#search-result-list .search-result").length === 1, "search");
  assert.match(d.getElementById("search-count").textContent, /검색 결과 1개/);
  assert.ok(calls.some((c) => c.startsWith("/api/v1/foods?") && decodeURIComponent(c).includes("q=두바이")));

  // 11. sign-in is labelled as a prototype
  assert.match(d.querySelector("#phone-login .app-demo-note").textContent, /실제 인증이 아닙니다/);
  await new Promise((r) => setTimeout(r, 80));  // the redesign's DOM taggers run on animation frames
  for (const note of d.querySelectorAll("#phone-login .app-demo-note, #phone-verify .app-demo-note"))
    assert.notEqual(note.style.display, "none", "the prototype note (and the verify screen's demo code) stays visible");
  assert.match(d.querySelector("#phone-verify .app-demo-note").textContent, /체험 확인 코드/);
  dom.window.close();

  // 11b. no food has a full week yet (the 7-day ranking is empty): the market chart says it has too few foods, never pads
  dom = await boot("#/home", {mode: "sparse"}); w = dom.window; d = w.document;
  await until(() => d.querySelectorAll("#phone-home .menu-grid [data-open-detail]").length === 8, "home list (sparse)");
  d.querySelector("#live-market-map [data-lazy-go]").click();
  await until(() => !/불러오는 중/.test(d.querySelector("#live-market-map .lazy-body").textContent), "market map (sparse)");
  assert.equal(d.querySelectorAll("#live-market-map .viz-dot, #live-market-map circle").length, 0, "no points without a 7-day value");
  // end_date comes from the API clock (examples: generated_at 2026-11-03), never the device date (the mock answers 400 to later dates)
  assert.ok(!calls.some((c) => c.includes("end_date=") && !c.includes("end_date=2026-11-03")), "every end_date is the API date");
  d.querySelector("#phone-home .menu-grid [data-open-detail]").click();
  assert.match(w.location.hash, /^#\/menus\/FOOD_MOCK_/);
  await until(() => d.querySelectorAll("#interest .live-source-card").length === 4 && !/불러오는 중/.test(d.getElementById("live-supply").textContent) && d.getElementById("live-aliases").textContent, "detail from the list");
  // "이 메뉴의 관측 기록 보기" from an API food reads the app API, not the bundled Mock example files
  d.querySelector("[data-app-observations]").click();
  await until(() => d.querySelector("[data-food-index]"), "observations pane from an API food");
  assert.equal(d.getElementById("api-source").value, "local");
  assert.ok(calls.some((c) => c.startsWith("/api/v1/foods?") && c.includes("q=")), "pane searched through the API");
  dom.window.close();

  // 12. API down: errors and retry, never example menus or example numbers
  dom = await boot("#/home", {mode: "down"}); w = dom.window; d = w.document;
  await until(() => d.querySelector("#phone-home .menu-grid .live-error"), "home error");
  assert.equal(d.querySelectorAll("#phone-home .menu-grid .menu-card").length, 0);
  assert.match(d.getElementById("live-home-mode").textContent, /예시 메뉴로 대신 보여주지 않습니다/);
  assert.ok(d.querySelector('[data-live-retry="home"]'));
  await until(() => d.querySelector('#live-status [data-live-retry="status"]'), "status error");
  assert.equal(d.querySelectorAll(".top-row").length, 0);
  await until(() => d.querySelector('#top-rising [data-live-retry="top"]') && d.querySelector('#top-sustained [data-live-retry="top"]'), "top lists error");
  await route(w, "#/menus/FOOD_MOCK_DUJJONKU");
  await until(() => d.querySelector("#live-observations .live-error") && d.querySelector("#live-supply .live-error"), "detail errors");
  assert.equal(d.querySelector("#interest svg.chart"), null);
  assert.equal(d.querySelectorAll("#interest .live-column").length, 0);
  await route(w, "#/search?q=두쫀쿠");
  await until(() => !d.getElementById("search-error").hidden, "search error");
  assert.match(d.querySelector("#search-error .live-error-detail").textContent, /연결하지 못했어요/);
  dom.window.close();

  // 13. FE-P1 regressions
  const savedRecords = JSON.stringify({signedIn: true, records: {FOOD_MOCK_DUJJONKU: {status: "active", name: "[MOCK] 두쫀쿠", food_id: "FOOD_MOCK_DUJJONKU", memo: "내 메모", next: null, product: null}}});
  const evidence = JSON.stringify({
    "api:FOOD_MOCK_DUJJONKU": {name: "[MOCK] 두쫀쿠", kind: "음식", origin: "Mock · 가상 관측 데이터", food_id: "FOOD_MOCK_DUJJONKU",
      evidence: {source: "instagram_graph", period: {start_date: "2026-10-28", end_date: "2026-11-03"}}, status: "검토 중"},
    "product:abc:R1:FOOD_MOCK_DUJJONKU": {name: "두쫀쿠 생지", kind: "제품", report_no: "R1", menu: {food_id: "FOOD_MOCK_DUJJONKU", name: "[MOCK] 두쫀쿠"}, reason: "같은 메뉴", status: "검토 중"},
    "api:FOOD_OTHER": {name: "다른 음식", kind: "음식", food_id: "FOOD_OTHER"}});
  // FE-P1-01: a design-preview address builds demo records in memory and never writes them over the saved ones
  for (const preview of ["?session=member", "?session=new", "?state=empty", "?state=resume", "?error=edit", "?sheet=save"]) {
    dom = await boot(preview + "#/reviews", {storage: {"mz-maker:mobile-demo:v1": savedRecords, "mz-maker:data-reviews:v1": evidence}}); w = dom.window; d = w.document;
    await until(() => d.getElementById("preview-notice"), "preview notice " + preview);
    await until(() => d.querySelector("#phone-home .menu-grid [data-open-detail]") && d.querySelector("#live-status .live-status-list") && d.querySelector("#top-rising-body .empty-data"), "loaded " + preview);
    assert.equal(w.localStorage.getItem("mz-maker:mobile-demo:v1"), savedRecords, "saved records untouched by " + preview);
    dom.window.close();
  }
  // FE-P1-07: the review screen shows the evidence saved for the same food_id (read-only; both stores unchanged)
  dom = await boot("#/reviews", {storage: {"mz-maker:mobile-demo:v1": savedRecords, "mz-maker:data-reviews:v1": evidence}}); w = dom.window; d = w.document;
  await until(() => d.querySelector('#saved-list [data-resume="FOOD_MOCK_DUJJONKU"]'), "saved live food");
  d.querySelector('#saved-list [data-resume="FOOD_MOCK_DUJJONKU"]').click();
  await until(() => d.getElementById("resume-evidence"), "linked evidence");
  const linked = d.getElementById("resume-evidence").textContent;
  assert.match(linked, /2개/); assert.match(linked, /관측 스냅숏 · Instagram/); assert.ok(!/instagram_graph/.test(linked), "source name, not the code"); assert.match(linked, /제품 후보 · 두쫀쿠 생지/); assert.match(linked, /같은 메뉴/);
  assert.ok(!/다른 음식/.test(linked));
  assert.equal(d.querySelector("#resume-evidence a").getAttribute("href"), "#/evidence-reviews");
  assert.equal(w.localStorage.getItem("mz-maker:data-reviews:v1"), evidence, "evidence store not migrated or changed");
  assert.match(w.localStorage.getItem("mz-maker:mobile-demo:v1"), /내 메모/);
  // FE-P1-03/04/06/09: detail first screen = name, one Mock badge, per-source summary; no codes, no UTC, no internal names
  await route(w, "#/menus/FOOD_MOCK_DUJJONKU");
  await until(() => d.querySelectorAll("#live-summary li").length === 6 && d.querySelector("#live-detail-mode .live-mock-badge"), "summary");
  assert.match(d.querySelector("#live-summary li").textContent, /^추적 기간\d+일째(2026년 )?5월 1일 서비스에 등록$/, "how long the food has been followed (15:00Z is the next KST day)");
  assert.match(d.getElementById("live-summary").textContent, /Instagram/); assert.match(d.getElementById("live-summary").textContent, /공공데이터 등록 제품24건/);
  assert.equal(d.getElementById("live-kind").textContent, "제품", "the FOOD_ID moved to the sources sheet");
  for (const sel of ["#phone-detail .menu-heading", "#interest", "#live-videos", "#live-naver", ".section-tabs"]) {
    const text = d.querySelector(sel).textContent;
    assert.ok(!/UTC|B8|검색 관심/.test(text), sel + ": " + text.match(/UTC|B8|검색 관심/));
    assert.ok(!/[A-Z][A-Z_]{5,}/.test(text.replace(/\[MOCK\]/g, "")), sel + " shows a code: " + text.match(/[A-Z][A-Z_]{5,}/));
  }
  assert.match(d.querySelector(".section-tabs").textContent, /최근 동향.*장기 추세.*시장 제품화.*연관 관계.*확인할 것/s);
  assert.deepEqual([...d.querySelectorAll(".section-tabs a")].map((a) => a.dataset.anchor).filter((x) => !d.getElementById(x)), [], "every tab has its section");
  // FE-P1-08: 30 days = 30 columns in one grid, sparse date labels, the latest date labelled, a readout
  d.getElementById("live-period").value = "30d"; d.getElementById("live-period").dispatchEvent(new w.Event("change"));
  await until(() => d.querySelectorAll("#interest .live-source-card")[1]?.querySelectorAll(".live-column").length === 30, "30 days");
  const chart = d.querySelectorAll("#interest .live-source-card")[1].querySelector("[data-chart]");
  assert.match(chart.getAttribute("style"), /--n:30/);
  const dateLabels = [...chart.querySelectorAll(".live-column > span")].filter((x) => !x.classList.contains("label-hidden"));
  assert.ok(dateLabels.length <= 7 && dateLabels.at(-1) === chart.querySelector(".live-column:last-child > span"), "sparse labels, latest kept");
  assert.equal(chart.nextElementSibling.querySelectorAll("tbody tr").length, 30, "every value in the table");
  chart.dispatchEvent(new w.KeyboardEvent("keydown", {key: "Home", bubbles: true}));
  assert.equal(chart.querySelector(".chart-readout").textContent, chart.querySelector(".live-column").dataset.tip, "Home = the first day");
  // FE-P1-05: 120 characters are refused on the page (no API call); the message names the limit, not a code
  const before = calls.length;
  await route(w, "#/search?q=" + "가".repeat(120));
  await until(() => !d.getElementById("search-error").hidden, "too long");
  assert.match(d.getElementById("search-error").textContent, /100자까지/);
  assert.ok(!calls.slice(before).some((c) => c.includes("q=" + encodeURIComponent("가".repeat(101)))), "never sent");
  assert.ok(!/INVALID_PARAMETER|serve\.py|8020|8030/.test(d.getElementById("search-error").textContent));
  assert.equal(d.getElementById("search-query").maxLength, 100);
  dom.window.close();

  // FE-P2-06: more results than one page -> "n개 중 m개 표시" and a "더 보기" that follows next_cursor
  dom = await boot("#/search", {mode: "paged"}); w = dom.window; d = w.document;
  await until(() => d.querySelectorAll("#search-result-list .search-result").length === 3, "first page");
  assert.match(d.getElementById("search-count").textContent, /음식 8개 중 3개 표시/);
  d.getElementById("live-search-more").click();
  await until(() => d.querySelectorAll("#search-result-list .search-result").length === 8, "second page");
  assert.equal(d.getElementById("live-search-more"), null, "no more pages");
  assert.equal(d.getElementById("search-count").textContent, "음식 8개");
  assert.ok(calls.some((c) => c.includes("cursor=PAGE2")));
  await until(() => d.querySelector("#live-status .live-status-list") && d.querySelector("#top-rising-body .empty-data, #top-rising-body .live-error")
    && d.querySelector("#top-sustained-body .empty-data, #top-sustained-body .live-error"), "settled");
  dom.window.close();

  // trend-v2.0 (2026-12-14, F06/F07): with the trend worker the home shows the two lists of one TOP snapshot: verified foods
  // only, at most 10, five first, rank movement in words for screen readers, a 7-day sparkline whose unread day is a gap.
  // Candidates are admin-only: an old candidate address lands on 유행 음식 with a notice and never asks a candidate route.
  dom = await boot("#/home", {mode: "trend"}); w = dom.window; d = w.document;
  await until(() => d.querySelectorAll("#top-sustained-body .top-row").length === 7 && d.querySelectorAll("#top-rising-body .top-row").length === 1, "top lists");
  const sus = d.getElementById("top-sustained-body"), ris = d.getElementById("top-rising-body");
  assert.equal(sus.querySelectorAll(".top-row:not([hidden])").length, 5, "five shown first");
  const moreBtn = sus.querySelector("[data-top-more]");
  assert.equal(moreBtn.textContent, "TOP 7 모두 보기");
  moreBtn.click();
  assert.equal(sus.querySelectorAll(".top-row:not([hidden])").length, 7);
  assert.equal(moreBtn.getAttribute("aria-expanded"), "true");
  moreBtn.click();
  assert.equal(sus.querySelectorAll(".top-row:not([hidden])").length, 5, "folds back");
  assert.equal(ris.querySelector("[data-top-more]"), null, "no toggle for one row");
  const rows = [...sus.querySelectorAll(".top-row")];
  assert.deepEqual(rows.map((r) => r.querySelector(".top-rank").textContent), ["1", "2", "3", "4", "5", "6", "7"]);
  assert.match(rows[0].textContent, /\[MOCK\] 두쫀쿠▲22계단 상승최근 7일 1,234건 · 최근 3일 \+20%/);
  assert.match(rows[1].textContent, /▼11계단 하락/);
  assert.match(rows[2].textContent, /순위 그대로.*변화 확인 중/s, "no previous 3 days: no rate");
  assert.match(rows[3].textContent, /\(추정\)/);
  assert.match(rows[4].textContent, /새로 진입/);
  assert.match(ris.textContent, /\[MOCK\] 마라탕새로 진입최근 3일 \+200% · 최근 7일 90건/, "rising leads with the change");
  const gapPath = ris.querySelector(".top-spark path").getAttribute("d");
  assert.equal((gapPath.match(/M/g) || []).length, 2, "the unread day breaks the sparkline");
  assert.match(ris.querySelector(".top-spark").getAttribute("aria-label"), /최근 7일 일별 게시물 추이/);
  const listed = [...d.querySelectorAll(".top-item")].map((b) => b.dataset.openDetail);
  assert.equal(new Set(listed).size, listed.length, "a food is in one list only");
  assert.ok(listed.every((id) => /^FOOD_/.test(id)), "verified foods only");
  assert.match(d.getElementById("top-basis").textContent, /^11월 2일 기준 · SNS 관심도 · 직접 언급\(Instagram\) · 최근 업데이트 /);
  // the data guide opens as a dialog on the home screen (design audit F1): the route and the detail sheet are untouched
  const hashBefore = w.location.hash;
  d.getElementById("top-info").click();
  const guide = d.getElementById("top-info-dialog");
  assert.ok(guide && guide.hasAttribute("open"), "the guide dialog is open");
  assert.equal(guide.getAttribute("aria-labelledby"), "top-info-title");
  assert.match(guide.textContent, /7일 1,000건 = 100점/);
  assert.match(guide.textContent, /두 목록에 같은 음식이 동시에 나오지 않아요/);
  assert.match(guide.textContent, /상승 점수/);
  assert.ok(!/탐지 점수/.test(guide.textContent), "no internal term");
  assert.equal(w.location.hash, hashBefore, "the route is unchanged");
  assert.ok(!/7일 1,000건/.test(d.getElementById("source-content").textContent), "not the detail sheet");
  guide.querySelector("[data-close-dialog]").click();
  assert.ok(!guide.hasAttribute("open"), "closed");
  assert.equal(d.activeElement, d.getElementById("top-info"), "focus back on the button");
  // an old public candidate address: home, 유행 음식 tab, a notice; no candidate request
  await route(w, "#/menus/TERM_TEST_FRUITMOCHI");
  await until(() => w.location.hash === "#/home", "candidate address redirected");
  assert.match(d.querySelector("#phone-home .toast").textContent, /후보 정보는 공개하지 않아요/);
  assert.equal(d.querySelector("#home-cat-tabs [aria-selected=true]").dataset.homeTab, "trending");
  assert.ok(!calls.some((c) => c.startsWith("/api/v1/trends/candidates") || c.startsWith("/api/v1/trends/lists")), "no candidate route asked");
  // the detail hero: the 7-day number, its basis, the change, the main chart (gaps kept, latest point, table fallback, keyboard)
  sus.querySelector('[data-open-detail="FOOD_MOCK_DUJJONKU"]').click();
  assert.equal(w.location.hash, "#/menus/FOOD_MOCK_DUJJONKU");
  assert.ok(!d.getElementById("phone-detail").classList.contains("is-candidate"), "a food detail keeps save and products");
  await until(() => d.querySelector("#v2-hero .hero-plot"), "detail hero");
  const hero = d.getElementById("v2-hero");
  assert.equal(hero.querySelector(".hero-status").textContent, "유행 지속");
  assert.equal(hero.querySelector(".hero-value").textContent, "390");
  assert.equal(hero.querySelector(".hero-label").textContent, "최근 7일 게시물 · 11월 2일 기준");
  assert.equal(hero.querySelector(".hero-change").textContent, "최근 3일 +25% · 그 앞 3일 대비");
  assert.deepEqual([...hero.querySelectorAll("[data-hero-span]")].map((b) => b.textContent), ["7일", "10일"], "only spans the data has");
  assert.equal(hero.querySelector('[data-hero-span="10"]').getAttribute("aria-checked"), "true");
  assert.equal(hero.querySelector(".hero-chart-title").textContent, "SNS 관심도 · 직접 언급 · 일별 게시물");
  const plot = hero.querySelector(".hero-plot");
  assert.match(plot.getAttribute("aria-label"), /게시물 수 최근 10일, 마지막 11월 2일 66건, 최고 66건, 값이 없는 날 2일/, "a LIMITED day and an unobserved day are gaps, not 3 or 0");
  assert.equal((hero.querySelector(".hero-line").getAttribute("d").match(/M/g) || []).length, 3, "two gaps: three line pieces");
  assert.ok(hero.querySelector(".hero-gap-note"));
  const cells = [...hero.querySelectorAll(".hero-table tbody tr")].map((tr) => tr.lastElementChild.textContent);
  assert.equal(cells.length, 10);
  assert.deepEqual([cells[5], cells[7], cells[9]], ["—", "—", "66건"]);
  assert.equal(hero.querySelector(".hero-readout").textContent, "11월 2일 · 66건", "the latest value first");
  plot.dispatchEvent(new w.KeyboardEvent("keydown", {key: "ArrowLeft", bubbles: true}));
  assert.equal(hero.querySelector(".hero-readout").textContent, "11월 1일 · 61건");
  plot.dispatchEvent(new w.KeyboardEvent("keydown", {key: "ArrowLeft", bubbles: true}));
  assert.equal(hero.querySelector(".hero-readout").textContent, "10월 31일 · 값 없음(하루 전체를 읽지 못함)");
  hero.querySelector('[data-hero-metric="popularity"]').click();
  assert.equal(hero.querySelector('[data-hero-metric="popularity"]').getAttribute("aria-checked"), "true");
  assert.match(hero.querySelector(".hero-chart-title").textContent, /^인기도\(0~100/);
  hero.querySelector('[data-hero-span="7"]').click();
  assert.equal(hero.querySelectorAll(".hero-table tbody tr").length, 7);
  assert.ok(!/NaN|undefined/.test(hero.innerHTML), "no broken values");
  await until(() => !d.getElementById("slot-score-breakdown").hidden && !d.getElementById("slot-backfilled-interest").hidden, "trend detail");
  // one judgement on the public detail (design audit F2): no old trend-score tiles, no second "인기도", the v2 lifecycle
  const score = d.getElementById("slot-score-breakdown").textContent;
  assert.match(score, /^언론 관심/);
  assert.match(score, /한국외식신문/);
  assert.ok(!/유행 점수|인기도72|계산 안 함/.test(score), "no old score tiles");
  const life = d.getElementById("slot-lifecycle").textContent;
  assert.match(life, /관심 흐름관심이 이어지는 중 · .*부터/);
  assert.ok(!/상승 중|성장률 81/.test(life), "no old lifecycle");
  assert.deepEqual([...new Set([...d.querySelectorAll("#phone-detail .viz-tile-label")].filter((x) => !x.closest("#products")).map((x) => x.closest("[id]").id))].sort(),
    ["gt-panel", "live-kpis"], "tiles only for observation counts and the Google Trends file panel, none for the old score");
  assert.equal(hero.querySelector(".hero-chart-title").tagName, "H2", "the chart title follows the H1 (audit F20)");
  assert.ok(!hero.querySelector('[role="img"] .hero-readout'), "the readout is outside role=img (audit F8)");
  assert.match(d.getElementById("slot-backfilled-interest").textContent, /최근 90일 · 자동 제공처 승인 대기/);
  dom.window.close();

  // 식품안전나라 rows as the real data gives them: all 생산종료여부 아니오 -> said in words, no 100% bar and no tile repeating the
  // count; 1,205 rows with market.truncated false -> the full count, not "1,205건 이상"
  dom = await boot("#/menus/FOOD_MOCK_DUJJONKU", {mode: "allactive"}); w = dom.window; d = w.document;
  await until(() => d.querySelector("#live-supply .supply-count"), "supply (all active)");
  const allActive = d.getElementById("live-supply");
  assert.equal(allActive.querySelector(".supply-count strong").textContent, "1,205건");
  assert.ok(!/조회 상한/.test(allActive.textContent), "not called capped");
  assert.match(allActive.textContent, /1,205건 모두 생산종료여부가 '아니오'/);
  assert.equal([...allActive.querySelectorAll(".viz-bars")].filter((b) => /생산종료여부/.test(b.getAttribute("aria-label") || b.textContent)).length, 0, "no single-value production bars");
  assert.match(allActive.textContent, /지금 생산·판매 중임을 확인한 값이 아니에요/);
  assert.ok(!/생산 중(?!이라는)/.test(d.getElementById("products").textContent), "'아니오' is never shown as 생산 중");
  assert.match(allActive.textContent, /등록 제품 수 기준 제조업체 집중도\(HHI\) 0\.\d{3}/);
  const tileLabels = [...d.querySelectorAll("#products .viz-tile .viz-tile-label")].map((x) => x.textContent);
  assert.deepEqual(tileLabels, ["관련 등록 제품", "제조업체", "최근 12개월 신고"]);
  const recent = core12(ex("food-public-supply").response.data.monthly_permits, ex("health").response.meta.generated_at);  // same 24 in 06..10
  assert.match(d.querySelectorAll("#products .viz-tile")[2].textContent, new RegExp("최근 12개월 신고" + recent + "건"));
  // 월별 신고 건수: one bar per calendar month, a month without a report is a 0 bar (not dropped, not a missing mark)
  const gapChart = allActive.querySelector(".supply-months[data-chart]");
  assert.deepEqual([...gapChart.querySelectorAll(".live-column")].map((c) => c.dataset.tip), ["2026-06 · 신고 2건", "2026-07 · 신고 0건", "2026-08 · 신고 15건", "2026-09 · 신고 0건", "2026-10 · 신고 7건"]);
  assert.equal(gapChart.querySelectorAll(".is-missing").length, 0);
  assert.equal(gapChart.querySelectorAll(".in-progress").length, 0, "16:30 UTC on 10-31 is November in KST: October is complete");
  assert.equal(gapChart.previousElementSibling.textContent, "월별 등록 건수 (2026-06 ~ 2026-10, 5개월 · 등록 없는 달은 0)");
  assert.equal(allActive.querySelectorAll(".viz-cumulative .viz-col").length, 5, "same span as 누적 제품화");
  dom.window.close();

  // a span over 48 months: 누적 제품화 by year, 월별 신고 건수 the last 24 months up to the last reported month (zeros kept)
  dom = await boot("#/menus/FOOD_MOCK_DUJJONKU", {mode: "longspan"}); w = dom.window; d = w.document;
  await until(() => d.querySelector("#live-supply .supply-months"), "supply (long span)");
  const longBox = d.getElementById("live-supply"), longChart = longBox.querySelector(".supply-months[data-chart]");
  assert.equal(longChart.previousElementSibling.textContent, "월별 등록 건수 (최근 24개월: 2024-11 ~ 2026-10 · 등록 없는 달은 0)");
  const longTips = [...longChart.querySelectorAll(".live-column")].map((c) => c.dataset.tip);
  assert.equal(longTips.length, 24);
  assert.deepEqual([longTips[0], longTips[7], longTips[23]], ["2024-11 · 신고 0건", "2025-06 · 신고 3건", "2026-10 · 신고 7건 (31일 조회까지, 진행 중)"]);
  assert.deepEqual([...longChart.querySelectorAll(".in-progress")].map((c) => c.dataset.i), ["23"], "only the month of the lookup (KST) is open");
  assert.match(longBox.textContent, /2001년부터의 전체 흐름은 위 누적 제품화에서 볼 수 있어요/);
  assert.equal(longBox.querySelectorAll(".viz-cumulative .viz-col").length, 2026 - 2001 + 1, "누적 제품화 by year, 2001..2026");
  dom.window.close();

  // deployed server (data_mode database): "최근 업데이트" always with this food's last observation time, never a bare label
  dom = await boot("#/menus/FOOD_MOCK_DUJJONKU", {mode: "database"}); w = dom.window; d = w.document;
  await until(() => d.getElementById("detail-menu-name").textContent === "[MOCK] 두쫀쿠", "detail (database)");
  assert.equal(d.getElementById("live-detail-mode").textContent, "최근 업데이트 11월 3일 11:01");
  dom.window.close();
  dom = await boot("#/menus/FOOD_MOCK_DUJJONKU", {mode: "database-unseen"}); w = dom.window; d = w.document;
  await until(() => d.getElementById("detail-menu-name").textContent === "[MOCK] 두쫀쿠", "detail (database, never observed)");
  assert.equal(d.getElementById("live-detail-mode").textContent, "", "no time, no label");
  dom.window.close();

  assert.deepEqual(errors, []);
  console.log(JSON.stringify({checks: 12, homeList: "B8", foodIdRoute: "pass", nullVsZero: "pass", notCollectedVsZero: "pass",
    supplySeparate: "pass", reportNoSeparate: "pass", legacyStorage: "preserved", apiDown: "errors, no example data", pageErrors: errors}));
})().catch((e) => { console.error(e); process.exitCode = 1; });
