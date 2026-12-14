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
  // TREND-UPGRADE routes: app_mock answers 503 DATA_UNAVAILABLE not_available_in_mock (no Mock trend data); mode "trend"
  // stands in for a deployed trend worker so the slots can be checked
  if (p === "/api/v1/trends/lists" || /^\/api\/v1\/foods\/[^/]+\/trend$/.test(p) || p.startsWith("/api/v1/trends/candidates/")) {
    const meta = ex("health").response.meta;
    if (mode !== "trend") return {ok: false, status: 503, json: async () => ({meta, error: {code: "DATA_UNAVAILABLE", message: "데이터 저장소를 사용할 수 없습니다.",
      details: [{parameter: null, reason: "not_available_in_mock", allowed: null}]}})};
    const parts = {trend_score: null, popularity: 72.4, growth: 81.0, acceleration: null, diffusion: 63.2, recency: 90.1, persistence: 55.0, market_expansion: null, discovery_score: null};
    const link = {source_code: "press_kfoodtimes", outlet: "한국외식신문", published_at: "2026-11-02T01:00:00Z", url: "https://example.invalid/a1"};
    if (p === "/api/v1/trends/lists") {
      const type = q.get("type"), items = type === "rising" ? [{rank: 1, previous_rank: null, rank_change: null, movement: "NEW", subject: "FOOD", food_id: "FOOD_MOCK_DUJJONKU",
        candidate_id: null, name: "[MOCK] 두쫀쿠", score: 81.0, components: parts, evidence_confidence: "MEDIUM", lifecycle_state: "RISING", verified: true, rise: null, timeline: null, links: []}]
        : (CANDIDATE_LISTS[type] || []).map((key, n) => ({rank: n + 1, previous_rank: null, rank_change: null, movement: "NEW", subject: "CANDIDATE", food_id: null,
          ...structuredClone(CANDIDATES[key]), links: key === "BUTTER" ? [link] : []}));
      return {ok: true, status: 200, json: async () => ({meta, data: {type, calculated_at: "2026-11-03T00:00:00Z", algorithm_version: "semantic-rules-v2",
        basis: "테스트 기준 " + type, notes: [], items}})};
    }
    if (p.startsWith("/api/v1/trends/candidates/")) {  // the candidate detail; a name no list held answers 404 like the app API
      const key = Object.keys(CANDIDATES).find((k) => CANDIDATES[k].candidate_id === p.split("/").pop());
      if (!key) return reply(ex("error-food-not-found"));
      const c = structuredClone(CANDIDATES[key]);
      return {ok: true, status: 200, json: async () => ({meta, data: {candidate_id: c.candidate_id, name: c.name, canonical_name: c.name, entity_type: "DISH", candidate_type: "DISH",
        approved: false, calculated_at: "2026-11-03T00:00:00Z", lifecycle_state: c.lifecycle_state, evidence_confidence: "MEDIUM", timeline: c.timeline,
        interest: {popularity: 40.2, momentum: c.rise?.momentum ?? null, mentions_7d: c.rise?.mentions_7d ?? null,
          by_source: [{source: "press", last_7d: 3, previous_7d: 1, change_pct: 200}, {source: "instagram_cotag", last_7d: 16, previous_7d: null, change_pct: null}],
          last_observed_at: c.timeline.last_observed_at, sufficiency: "PARTIAL", rise: c.rise},
        series: [{source: "press", unit: "언론 기사 수", complete: true, daily: [{date: "2026-10-31", count: 0}, {date: "2026-11-01", count: 1}, {date: "2026-11-03", count: 2}]},
          {source: "instagram_cotag", unit: "Instagram 게시물 수", complete: false, daily: [{date: "2026-11-01", count: 4}, {date: "2026-11-02", count: 12}]}],
        active_tracking: c.active_tracking, lists: [{type: "candidate_rising", rank: 1, score: 74, calculated_at: "2026-11-03T00:00:00Z"}],
        links: [link], notes: ["후보는 승인된 음식이 아닙니다."]}})};
    }
    return {ok: true, status: 200, json: async () => ({meta, data: {food: {food_id: "FOOD_MOCK_DUJJONKU", canonical_name: "[MOCK] 두쫀쿠", entity_kind: "PRODUCT"},
      state: "SCORED", calculated_at: "2026-11-03T00:00:00Z", algorithm_version: "trend-score-v1", components: parts, evidence_confidence: "MEDIUM",
      lifecycle: {state: "RISING", since: "2026-11-01T00:00:00Z", previous_state: "NEW"},
      basis: {growth_basis: "instagram_graph", growth_bound: "EXACT", diffusion_sources: ["instagram_graph", "press"], press_outlets: 1, last_mention_at: "2026-11-02T01:00:00Z",
        missing_components: ["acceleration"]},
      history: [{calculated_at: "2026-11-02T18:00:00Z", trend_score: null, popularity: 70, growth: 80, lifecycle_state: "RISING"}],
      search_backfill: [{job_kind: "TS_90D", status: "WAITING_PROVIDER", finished_at: null}], press_links: [link], notes: []}})};
  }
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

// trend mode candidates (synthetic): a confirmed rise, an early signal (no baseline), a steady name, and an old snapshot
// row (rise null) that must never be shown as rising
const tl = (first) => ({first_observed_at: first, discovered_at: "2026-11-01T02:00:00Z", first_rising_at: null, tracking_started_at: null,
  last_observed_at: "2026-11-03T01:00:00Z", age_days: 3});
const CANDIDATES = {
  FRUIT: {candidate_id: "TERM_TEST_FRUITMOCHI", name: "[TEST] 과일모찌", score: 74, lifecycle_state: "RISING", evidence_confidence: "MEDIUM", components: {},
    rise: {status: "RISING", reason: "INCREASE_WITH_EVIDENCE", window: "72h", recent: 14, previous: 5, active_days: 3, change_pct: 180, momentum: 74, mentions_7d: 19, since: "2026-11-02T00:00:00Z"},
    timeline: {...tl("2026-10-31T01:00:00Z"), first_rising_at: "2026-11-02T00:00:00Z"}, active_tracking: null},
  MERINGUE: {candidate_id: "TERM_TEST_MERINGUEROLL", name: "[TEST] 머랭롤", score: 52, lifecycle_state: "NEW", evidence_confidence: "LOW", components: {},
    rise: {status: "EARLY_SIGNAL", reason: "NO_BASELINE", window: "72h", recent: 6, previous: 0, active_days: 2, change_pct: null, momentum: 99, mentions_7d: 6, since: "2026-11-03T00:00:00Z"},
    timeline: {...tl("2026-11-01T05:00:00Z"), tracking_started_at: "2026-11-02T01:00:00Z"},
    active_tracking: {status: "ACTIVE", started_at: "2026-11-02T01:00:00Z", released_at: null, release_reason: null, found_path: "INDEPENDENT", source: "instagram_hashtag_recent_media",
      observation: {posts_24h: 40, posts_72h: 55, posts_7d: 55, daily: [{date: "2026-11-02", posts: 15, complete: false}, {date: "2026-11-03", posts: 40, complete: false}],
        complete_days: 0, observed_hours: 26, searches: 9, failed_searches: 0, last_observed_at: "2026-11-03T02:00:00Z", hashtag_found: true, lower_bound: false, growth: null, sufficiency: "INSUFFICIENT"}}},
  BUTTER: {candidate_id: "TERM_TEST_BUTTERTTEOK", name: "[TEST] 버터떡", score: 77, lifecycle_state: "SUSTAINED", evidence_confidence: "LOW", components: {},
    rise: {status: "STEADY", reason: "SMALL_CHANGE", window: "7d", recent: 12, previous: 11, active_days: 5, change_pct: 9.1, momentum: 53, mentions_7d: 12, since: "2026-11-01T00:00:00Z"},
    timeline: tl("2026-10-30T01:00:00Z"), active_tracking: null},
  DROP: {candidate_id: "TERM_TEST_DROP", name: "[TEST] 초코모찌", score: 55, lifecycle_state: "DECLINING", evidence_confidence: "LOW", components: {},
    rise: {status: "STEADY", reason: "NO_INCREASE", window: "72h", recent: 0, previous: 8, active_days: 0, change_pct: -100, momentum: 20, mentions_7d: 12, since: "2026-11-03T00:00:00Z"},
    timeline: tl("2026-10-30T01:00:00Z"), active_tracking: null},
  WORD: {candidate_id: "TERM_TEST_WORD", name: "[TEST] 커피", score: 40, lifecycle_state: "NEW", evidence_confidence: "LOW", components: {},
    rise: {status: "EARLY_SIGNAL", reason: "NO_BASELINE", window: "24h", recent: 3, previous: 0, active_days: 1, change_pct: null, momentum: 99, mentions_7d: 4, since: "2026-11-03T00:00:00Z"},
    timeline: tl("2026-10-30T01:00:00Z"), active_tracking: null},
  // a tracked name whose own search read two whole 3-day periods: its rise compares them (scope TRACKING, 2026-12-11)
  PAV: {candidate_id: "TERM_TEST_PAVLOVA", name: "[TEST] 파블로바", score: 70, lifecycle_state: "RISING", evidence_confidence: "LOW", components: {},
    rise: {status: "RISING", reason: "INCREASE_WITH_EVIDENCE", window: "72h", recent: 60, previous: 30, active_days: 3, change_pct: 100, momentum: 87.4, mentions_7d: 4,
      since: "2026-11-03T00:00:00Z", scope: "TRACKING", periods: {previous_from: "2026-10-27", previous_to: "2026-10-29", recent_from: "2026-10-30", recent_to: "2026-11-01"}},
    timeline: {...tl("2026-10-25T01:00:00Z"), first_rising_at: "2026-11-03T00:00:00Z", tracking_started_at: "2026-10-26T01:00:00Z"},
    active_tracking: {status: "ACTIVE", started_at: "2026-10-26T01:00:00Z", released_at: null, release_reason: null, found_path: "INDEPENDENT", source: "instagram_hashtag_recent_media",
      observation: {posts_24h: 21, posts_72h: 60, posts_7d: 90, daily: [{date: "2026-10-26", posts: 50, complete: false}, {date: "2026-10-27", posts: 10, complete: true}],
        complete_days: 6, observed_hours: 170, searches: 57, failed_searches: 0, last_observed_at: "2026-11-03T02:00:00Z", hashtag_found: true, lower_bound: false, growth: 55, sufficiency: "SUFFICIENT"}}},
  OLD: {candidate_id: "TERM_TEST_OLDSNAPSHOT", name: "[TEST] 예전기록", score: 99, lifecycle_state: "EMERGING", evidence_confidence: "LOW", components: {}, rise: null,
    timeline: tl("2026-11-02T01:00:00Z"), active_tracking: null},
};
const CANDIDATE_LISTS = {candidate_rising: ["FRUIT", "PAV", "OLD"], candidate_popular: ["BUTTER", "FRUIT", "MERINGUE", "DROP", "WORD"], new_candidates: ["BUTTER", "MERINGUE"], candidate_tracked: ["MERINGUE"]};

async function boot(hash, {mode = "ok", storage = {}} = {}) {
  const vc = new VirtualConsole(); vc.on("jsdomError", (e) => errors.push(e.message));
  const dom = new JSDOM(fs.readFileSync(path.join(root, "index.html"), "utf8"), {
    url: "http://localhost/" + hash, runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.HTMLElement.prototype.scrollIntoView = function () {}; w.HTMLElement.prototype.scrollTo = function () {};
      w.fetch = async (url) => String(url).startsWith("/api/") ? fakeApi(String(url), mode)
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
  // 1b. 인기 음식: the 7-day single-source ranking, with change vs the previous week. It is the current level, never shown as
  //     지금 뜨는 음식: with no trend lists (Mock answers 503) that section says so instead of a post count order (final spec F07)
  await until(() => d.querySelectorAll("#live-popular .live-trend").length === 3, "popular ranking");
  assert.match(d.getElementById("live-popular").textContent, /7일 순위 \(\d{4}-\d\d-\d\d ~ \d{4}-\d\d-\d\d\)/, "the ranking says which 7 days");
  assert.match(d.getElementById("live-popular").textContent, /늘고 있는지와는 다른 질문/, "popular is not rising (final spec F07)");
  assert.match(d.querySelector("#live-popular .live-trend").textContent, /두쫀쿠.*게시물 181건.*\+39/s);
  assert.match(d.getElementById("live-popular").textContent, /합산하지 않습니다/);
  await until(() => /증가 판정을 제공하지 않아요/.test(d.getElementById("live-trending").textContent), "no rise in Mock");
  assert.equal(d.querySelectorAll("#live-trending .live-trend").length, 0, "no post count order as rising");
  assert.ok(d.getElementById("live-new").hidden && d.getElementById("live-tracked").hidden && d.getElementById("live-popular-candidates").hidden, "candidate sections need the trend worker");
  assert.match(d.getElementById("live-status").textContent, /마지막 성공 수집/);
  assert.match(d.getElementById("live-status").textContent, /저장하지 않으므로/);
  // 1c. redesign: 최근 동향 KPI tiles (included sources only), 순위 변화 (previous window from the API), hidden slots,
  //     and the two charts below the fold behind a button where the browser cannot observe visibility (jsdom)
  const statusDoc = ex("sources-status").response.data;
  assert.equal(d.querySelectorAll("#live-home-kpis .viz-tile").length, statusDoc.sources.filter((x) => x.availability === "INCLUDED").length);
  await until(() => d.querySelector("#live-rank-change .viz-slope"), "rank change");
  const ranked = ex("rankings-instagram-7d").response.data.items;
  assert.equal(d.querySelectorAll("#live-rank-change .viz-slope-line").length, ranked.length);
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
  assert.match(supplyChart.previousElementSibling.textContent, /^월별 신고 건수 \(\d{4}-\d\d ~ \d{4}-\d\d, \d+개월 · 신고 없는 달은 0\)$/);
  assert.ok(calls.includes("/api/v1/foods/FOOD_MOCK_DUJJONKU/public-supply"));
  // 3a. redesign: 시장 제품화 (KPI tiles, cumulative step area, makers treemap that sums to the whole, types, production),
  //     연관 관계 (ingredient network, frequency with "함량 아님", food hashtags), 최근 동향 KPIs and the posting-time heatmap
  const market = ex("food-public-supply").response.data.market;
  assert.equal(d.querySelectorAll("#products .viz-tile").length, 3);
  // production bars (the Mock has one '예'): labelled by the provider's value, never as 생산 중; HHI named by its basis
  const prodBars = [...d.querySelectorAll("#live-supply .viz-bars")].find((b) => /생산종료여부/.test(b.getAttribute("aria-label")));
  assert.ok(prodBars && /종료 표시 없음\('아니오'\)/.test(prodBars.textContent) && /생산 종료\('예'\)/.test(prodBars.textContent));
  assert.ok(!/생산 중(?!이라는)/.test(d.getElementById("products").textContent), "'아니오' is never shown as 생산 중");
  assert.match(d.getElementById("live-supply").textContent, /신고 제품 수 기준 제조업체 집중도/);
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

  // 11b. no food has a full week yet: latest observed day per food, said plainly; unobserved foods are left out
  dom = await boot("#/home", {mode: "sparse"}); w = dom.window; d = w.document;
  await until(() => d.querySelectorAll("#live-popular .live-trend").length > 0, "popular fallback");
  assert.match(d.getElementById("live-popular").textContent, /최근 관측일 기준 \(7일 순위 아님\)/);
  assert.match(d.getElementById("live-popular").textContent, /7일 연속 관측/);
  // FE-P1-10: no rank numbers in the fallback list, ordered by the latest observed day, never by value
  assert.ok([...d.querySelectorAll("#live-popular .live-rank")].every((r) => !/\d/.test(r.textContent)), "no rank numbers");
  assert.match(d.getElementById("live-popular").textContent, /최근 관측일순/);
  assert.match(d.getElementById("live-popular").textContent, /순위를 매기지 않아요/);
  assert.equal(d.querySelector('#live-popular [data-open-detail="FOOD_MOCK_HEUGIMJA"]'), null, "not observed is not ranked");
  // end_date comes from the API clock (examples: generated_at 2026-11-03), never the device date (the mock answers 400 to later dates)
  assert.ok(calls.some((c) => c.includes("/timeline?") && c.includes("end_date=2026-11-03")));
  const previousEnd = ex("rankings-instagram-7d").response.data.basis.previous_period.end_date;  // 순위 변화: the API's own previous window
  assert.ok(!calls.some((c) => c.includes("end_date=") && !c.includes("end_date=2026-11-03") && !(c.startsWith("/api/v1/trends/rankings?") && c.includes("end_date=" + previousEnd))), "every end_date is the API date");
  d.querySelector("#live-popular .live-trend").click();
  assert.match(w.location.hash, /^#\/menus\/FOOD_MOCK_/);
  await until(() => d.querySelectorAll("#interest .live-source-card").length === 4 && !/불러오는 중/.test(d.getElementById("live-supply").textContent) && d.getElementById("live-aliases").textContent, "detail from trending");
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
  assert.equal(d.querySelectorAll("#live-trending .live-trend, #live-popular .live-trend").length, 0);
  await until(() => d.querySelector('#live-trending [data-live-retry="trend-lists"]'), "trend lists error");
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
    await until(() => d.querySelector("#phone-home .menu-grid [data-open-detail]") && d.querySelector("#live-status .live-status-list") && d.querySelector("#live-popular .live-trend"), "loaded " + preview);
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
  assert.match(d.querySelector("#live-summary li").textContent, /^추적 기간\d+일째(2026년 )?5월 1일 승인 음식으로 등록$/, "how long the food has been followed (15:00Z is the next KST day)");
  assert.match(d.getElementById("live-summary").textContent, /Instagram/); assert.match(d.getElementById("live-summary").textContent, /공공데이터 신고 제품24건/);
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
  assert.match(d.getElementById("search-count").textContent, /승인된 음식 8개 중 3개 표시/);
  d.getElementById("live-search-more").click();
  await until(() => d.querySelectorAll("#search-result-list .search-result").length === 8, "second page");
  assert.equal(d.getElementById("live-search-more"), null, "no more pages");
  assert.equal(d.getElementById("search-count").textContent, "승인된 음식 8개");
  assert.ok(calls.some((c) => c.includes("cursor=PAGE2")));
  await until(() => d.querySelector("#live-status .live-status-list") && d.querySelector("#live-popular .live-trend, #live-popular .empty-data, #live-popular .live-error")
    && d.querySelector("#live-trending .empty-data, #live-trending .live-error"), "settled");
  dom.window.close();

  // TREND-UPGRADE + final spec F07: with a trend worker the home separates rising (confirmed increase, with its evidence),
  // early signals (no rate), new names, popular names and tracked names; a candidate opens its own detail, never a food's
  dom = await boot("#/home", {mode: "trend"}); w = dom.window; d = w.document;
  await until(() => d.querySelector("#live-trending-body .live-trend") && d.querySelector("#live-tracked-body .live-trend"), "trend sections");
  const rising = d.getElementById("live-trending-body");
  assert.deepEqual([...rising.querySelectorAll(":scope > .live-trend strong")].map((x) => x.textContent.replace(/\s+/g, " ").trim()),
    ["[MOCK] 두쫀쿠 승인 음식", "[TEST] 과일모찌 승인 전 후보", "[TEST] 파블로바 승인 전 후보"], "approved rising first, then confirmed candidates; an early signal is not here");
  assert.match(rising.querySelector('[data-open-detail="TERM_TEST_PAVLOVA"]').textContent,
    /늘어남 확인 · 직접 검색 게시물 최근 3일\(10월 30일~11월 1일\) 60건 · 그 전 3일\(10월 27일~10월 29일\) 30건 \(\+100%\) · 게시물 있는 날 3일/,
    "a rise read from the name's own search says so, with the two periods it compared");
  assert.match(rising.querySelector('[data-open-detail="FOOD_MOCK_DUJJONKU"]').textContent, /성장률 81\/100 \(50=변화 없음/);
  const fruit = rising.querySelector('[data-open-detail="TERM_TEST_FRUITMOCHI"]').textContent;
  assert.match(fruit, /늘어남 확인 · 최근 72시간 14건 · 그 전 72시간 5건 \(\+180%\) · 언급 있는 날 3일/);
  assert.match(fruit, /상승 확인 2일째 \((2026년 )?11월 2일부터\)/);
  assert.match(fruit, /처음 관측 (2026년 )?10월 31일 \(3일 전\)/);
  assert.equal(rising.querySelector('[data-open-detail="TERM_TEST_OLDSNAPSHOT"]'), null, "a row without a rise judgement is never rising");
  const early = [...rising.querySelectorAll(".live-trend")].find((x) => x.dataset.openDetail === "TERM_TEST_MERINGUEROLL");
  assert.ok(early && /비교할 이전 기간 언급이 거의 없어/.test(early.textContent) && !/%/.test(early.textContent), "early signal: reason, counts, no rate");
  assert.match(rising.textContent, /초기 관심 신호/);
  assert.match(rising.querySelector(".live-early").textContent, /아직 증가로 확정하지 않은/, "an early signal is not a confirmed rise");
  assert.equal(rising.querySelector('[data-open-detail="TERM_TEST_WORD"]'), null, "an everyday word on the popular list is no early signal");
  assert.match(d.querySelector('#live-popular-candidates [data-open-detail="TERM_TEST_DROP"]').textContent, /증감: 늘지 않음/, "8 -> 0 is not 비슷한 수준");
  assert.match(d.getElementById("live-new-body").textContent, /\[TEST\] 버터떡.*처음 관측.*이름 발견.*증감: 비슷한 수준/s);
  assert.match(d.getElementById("live-popular-candidates").textContent, /\[TEST\] 버터떡.*최근 7일 언급 12건 · 인기도 77\/100/s);
  assert.match(d.getElementById("live-tracked-body").textContent, /머랭롤.*직접 검색 (2026년 )?11월 2일부터.*최근 24시간 게시물 40건 · 완결 관측일 0일 · 자료 부족/s);
  // a candidate opens its own detail: rise, duration, first observed, per-source days ("—" is no record, never 0), its own search, links
  rising.querySelector('[data-open-detail="TERM_TEST_FRUITMOCHI"]').click();
  assert.equal(w.location.hash, "#/menus/TERM_TEST_FRUITMOCHI");
  await until(() => d.querySelector("#cand-interest .live-source-card"), "candidate detail");
  assert.ok(d.getElementById("phone-detail").classList.contains("is-candidate"), "no save, no products for a candidate");
  assert.equal(d.querySelector("#phone-detail .section-tabs").textContent, "관심 흐름근거");
  assert.match(d.getElementById("live-kind").textContent, /승인 전 후보 · 요리/);
  const sum = d.getElementById("live-summary").textContent;
  assert.match(sum, /늘고 있나요증가 확인/);
  assert.match(sum, /상승 기간2일째/);
  assert.match(sum, /처음 관측(2026년 )?10월 31일3일 전/);
  const cards = d.querySelectorAll("#cand-interest .live-source-card");
  assert.equal(cards.length, 2);
  const tips = (card) => [...card.querySelectorAll(".live-column")].map((c) => c.dataset.tip);
  assert.deepEqual(tips(cards[0]), ["10-31 · 0건", "11-01 · 1건", "11-02 · 수집 안 된 날", "11-03 · 2건 (오늘, 진행 중)"], "press: collected days, an uncollected day is not 0");
  assert.deepEqual(tips(cards[1]), ["10-31 · 기록 없음(0건이거나 관측 안 됨)", "11-01 · 4건", "11-02 · 12건", "11-03 · 기록 없음(0건이거나 관측 안 됨) (오늘, 진행 중)"]);
  assert.match(cards[0].textContent, /3건 10월 28일~오늘 \(날짜 기준 7일\) · 그 전 7일 1건 \(\+200%\)/, "a source's week is by date, not the rolling 7 days of the summary");
  assert.match(sum, /최근 7일 언급\d+건지금부터 거꾸로 7일 · 그 이름이 주제인 언급\(직접 검색 결과 제외\)/);
  assert.match(d.getElementById("cand-interest").textContent, /이 이름은 직접 검색하고 있지 않아요/);
  assert.equal(d.querySelector("#cand-evidence .trend-links a").getAttribute("href"), "https://example.invalid/a1");
  assert.match(d.getElementById("cand-evidence").textContent, /지금 뜨는 음식 · 1위/);
  assert.match(d.getElementById("phone-detail").textContent, /처음 언급된 시각이며 유행의 시작이 아니에요/, "first observed is not the start of a trend");
  await route(w, "#/menus/TERM_TEST_MERINGUEROLL");  // a tracked name: its own search by day, partial days marked
  await until(() => /추적 중/.test(d.getElementById("cand-interest").textContent), "tracked candidate");
  assert.match(d.getElementById("live-summary").textContent, /늘고 있나요초기 신호\(확정 전\)/);
  assert.match(d.getElementById("cand-interest").textContent, /11-03 · 게시물 40건 \(하루 전체를 관측하지 못함\)|최근 24시간 40건/);
  await route(w, "#/menus/TERM_TEST_PAVLOVA");  // its rise from its own search: which scope, which days, the first day left out
  await until(() => /이 이름을 직접 검색한 게시물로 비교했어요/.test(d.getElementById("cand-interest").textContent), "tracking-scope rise");
  assert.match(d.getElementById("live-summary").textContent, /늘고 있나요증가 확인.*직접 검색 게시물 최근 3일/s);
  assert.match(d.getElementById("cand-interest").textContent, /일부만 읽은 검색 첫날은 빼요/);
  await route(w, "#/menus/TERM_TEST_GONE");
  await until(() => /공개 후보 목록에 오른 적이 없는/.test(d.getElementById("live-summary").textContent), "candidate not found");
  await route(w, "#/home");
  d.querySelector('#live-popular [data-open-detail="FOOD_MOCK_DUJJONKU"]').click();
  assert.ok(!d.getElementById("phone-detail").classList.contains("is-candidate"), "a food detail keeps save and products");
  await until(() => !d.getElementById("slot-score-breakdown").hidden && !d.getElementById("slot-backfilled-interest").hidden, "trend detail");
  const score = d.getElementById("slot-score-breakdown").textContent;
  assert.match(score, /유행 점수—/);
  assert.match(score, /계산 안 함: 가속도/);
  assert.match(score, /인기도72/);
  assert.match(d.getElementById("slot-lifecycle").textContent, /상승 중.*이전 새로 등장/s);
  assert.match(d.getElementById("slot-lifecycle").textContent, /증감: 성장률 81\/100 \(50=변화 없음, 최근 7일과 그 앞 23일\)/);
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
  assert.match(allActive.textContent, /신고 제품 수 기준 제조업체 집중도\(HHI\) 0\.\d{3}/);
  const tileLabels = [...d.querySelectorAll("#products .viz-tile .viz-tile-label")].map((x) => x.textContent);
  assert.deepEqual(tileLabels, ["관련 신고 제품", "제조업체", "최근 12개월 신고"]);
  const recent = core12(ex("food-public-supply").response.data.monthly_permits, ex("health").response.meta.generated_at);  // same 24 in 06..10
  assert.match(d.querySelectorAll("#products .viz-tile")[2].textContent, new RegExp("최근 12개월 신고" + recent + "건"));
  // 월별 신고 건수: one bar per calendar month, a month without a report is a 0 bar (not dropped, not a missing mark)
  const gapChart = allActive.querySelector(".supply-months[data-chart]");
  assert.deepEqual([...gapChart.querySelectorAll(".live-column")].map((c) => c.dataset.tip), ["2026-06 · 신고 2건", "2026-07 · 신고 0건", "2026-08 · 신고 15건", "2026-09 · 신고 0건", "2026-10 · 신고 7건"]);
  assert.equal(gapChart.querySelectorAll(".is-missing").length, 0);
  assert.equal(gapChart.querySelectorAll(".in-progress").length, 0, "16:30 UTC on 10-31 is November in KST: October is complete");
  assert.equal(gapChart.previousElementSibling.textContent, "월별 신고 건수 (2026-06 ~ 2026-10, 5개월 · 신고 없는 달은 0)");
  assert.equal(allActive.querySelectorAll(".viz-cumulative .viz-col").length, 5, "same span as 누적 제품화");
  dom.window.close();

  // a span over 48 months: 누적 제품화 by year, 월별 신고 건수 the last 24 months up to the last reported month (zeros kept)
  dom = await boot("#/menus/FOOD_MOCK_DUJJONKU", {mode: "longspan"}); w = dom.window; d = w.document;
  await until(() => d.querySelector("#live-supply .supply-months"), "supply (long span)");
  const longBox = d.getElementById("live-supply"), longChart = longBox.querySelector(".supply-months[data-chart]");
  assert.equal(longChart.previousElementSibling.textContent, "월별 신고 건수 (최근 24개월: 2024-11 ~ 2026-10 · 신고 없는 달은 0)");
  const longTips = [...longChart.querySelectorAll(".live-column")].map((c) => c.dataset.tip);
  assert.equal(longTips.length, 24);
  assert.deepEqual([longTips[0], longTips[7], longTips[23]], ["2024-11 · 신고 0건", "2025-06 · 신고 3건", "2026-10 · 신고 7건 (31일 조회까지, 진행 중)"]);
  assert.deepEqual([...longChart.querySelectorAll(".in-progress")].map((c) => c.dataset.i), ["23"], "only the month of the lookup (KST) is open");
  assert.match(longBox.textContent, /2001년부터의 전체 흐름은 위 누적 제품화에서 볼 수 있어요/);
  assert.equal(longBox.querySelectorAll(".viz-cumulative .viz-col").length, 2026 - 2001 + 1, "누적 제품화 by year, 2001..2026");
  dom.window.close();

  assert.deepEqual(errors, []);
  console.log(JSON.stringify({checks: 12, homeList: "B8", foodIdRoute: "pass", nullVsZero: "pass", notCollectedVsZero: "pass",
    supplySeparate: "pass", reportNoSeparate: "pass", legacyStorage: "preserved", apiDown: "errors, no example data", pageErrors: errors}));
})().catch((e) => { console.error(e); process.exitCode = 1; });
