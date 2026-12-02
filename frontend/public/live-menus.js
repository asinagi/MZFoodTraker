/* Live app-API data for the mobile app (index.html only): home list, search and menu detail.
   Home/search: GET /api/v1/foods. Detail: /foods/{id}, /timeline, /metrics, /public-supply.
   A failed request shows its error and a retry; it is never replaced by example numbers.
   Social-media observations and 식품안전나라 신고 건수 are shown separately and never added together. */
(() => {
  "use strict";
  if (!document.body.classList.contains("mobile-app")) return;
  const app = window.MZApp, core = window.MZDataCore;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  const kindText = (k) => core.codeLabel("kind", k).text;
  const coverageText = (c) => core.codeLabel("coverage", c).text;
  const availabilityText = (s) => s.availability_reason || core.codeLabel("availability", s.availability).text;
  const PERIODS = {"7d": "7일", "30d": "30일", "90d": "90일 · 주 단위"};
  const state = {meta: null, homeSeq: 0, searchSeq: 0, detailSeq: 0, period: "7d", cursor: null, homeFoods: [], detail: {}};
  const plainName = (name) => String(name || "").replace(/^\[MOCK\]\s*/, "");
  const when = (iso) => core.formatKst(iso);  // KST "12월 1일 16:17" (FE-P1-04)
  core.bindCharts(document);

  async function get(path) {
    if (!core.validEndpoint(path)) throw Error("허용되지 않은 조회입니다.");
    let response, body;
    try {
      response = await fetch(path, {credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(10000)});
    } catch (error) {
      throw core.networkError("frontend/serve.py --api-port 8020(실제) 또는 8030(Mock)으로 실행했는지 확인 · " + (error?.message || error));
    }
    try { body = await response.json(); } catch {
      console.warn("[MZ] JSON이 아닌 응답:", path, response.status, "(frontend/serve.py로 실행했는지 확인)");
      throw Error("서버 응답을 읽지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
    if (!response.ok || body.error) throw core.apiError(response.status, body);
    if (!body.data || !body.meta) throw Error("서버 응답 형식이 예상과 달라요. 잠시 후 다시 시도해 주세요.");
    state.meta = body.meta;
    return body;
  }
  const modeLine = (meta) => esc(core.modeLabel(meta)) + " · 응답 " + esc(when(meta?.generated_at)) + (meta?.notice ? " · " + esc(meta.notice) : "");
  // FE-P1-09: one mode line. Mock keeps a badge you cannot miss; the response time and notice live in the 자료 출처 sheet.
  const modeBadge = (meta) => core.modeLabel(meta).startsWith("Mock")
    ? '<span class="live-mock-badge">Mock · 가상 데이터</span> 실제 유행 분석 결과가 아니에요'
    : esc(core.modeLabel(meta));
  const errorBlock = (error, retry) => '<div class="block-state live-error" role="alert"' + (error.code ? ' title="' + esc(error.code) + '"' : "") + "><p>" + esc(error.message) + "</p>"
    + (retry ? '<button type="button" data-live-retry="' + esc(retry) + '">다시 불러오기</button>' : "") + "</div>";

  function register(food) {
    app.registerMenu(food.food_id, {
      name: food.canonical_name, photo: "", description: kindText(food.entity_kind),
      keywords: [food.canonical_name, ...(food.aliases || [])].join(" "), food,
    });
  }
  function card(food) {
    return '<a class="menu-card live-card" href="#" data-open-detail="' + esc(food.food_id) + '"><div class="menu-picture live-picture" aria-hidden="true"><span>'
      + esc(plainName(food.canonical_name).slice(0, 1)) + "</span><small>" + esc(kindText(food.entity_kind)) + "</small></div>"
      + '<h3 class="menu-card-title">' + esc(food.canonical_name) + '<svg class="icon small"><use href="#i-next"></use></svg></h3>'
      + '<p class="menu-card-sub">마지막 관측 ' + esc(when(food.last_observed_at)) + "</p></a>";
  }

  // ---- home
  const grid = document.querySelector("#phone-home .menu-grid");
  const homeHead = document.querySelector("#phone-home .home-menu .section-head");
  homeHead.insertAdjacentHTML("afterend", '<p class="live-mode" id="live-home-mode" role="status">음식 목록을 불러오는 중…</p>');
  document.querySelector("#phone-home .home-menu").insertAdjacentHTML("beforebegin",
    '<section class="home-trending pad" id="live-trending" aria-live="polite"><div class="section-head"><div class="section-title"><h2>지금 뜨는 음식</h2></div></div>'
    + '<div id="live-trending-body"><p class="loading-caption">관측 순위를 불러오는 중…</p></div></section>');
  grid.insertAdjacentHTML("afterend", '<button type="button" class="secondary-button live-more" id="live-home-more" hidden>음식 더 보기</button>');
  document.querySelector("#phone-home .catalog-source").innerHTML = "<summary>자료 안내</summary><p>메뉴 목록은 데이터 서버에 승인된 음식입니다. "
    + "사진 자료가 없어 이름 카드로 표시합니다. 상세 화면에서 출처별 관측 기록과 식품안전나라 신고 제품을 따로 확인할 수 있어요. 데이터 모드와 응답 시각은 목록 위에 표시됩니다.</p>";
  async function loadHome(more = false) {
    const seq = ++state.homeSeq;
    if (!more) { grid.innerHTML = '<p class="loading-caption">음식 목록을 불러오는 중…</p>'; state.homeFoods = []; }
    try {
      const qs = new URLSearchParams({limit: "20", sort: "-last_observed_at"});
      if (more && state.cursor) qs.set("cursor", state.cursor);
      const body = await get("/api/v1/foods?" + qs);
      if (seq !== state.homeSeq) return;
      body.data.items.forEach(register);
      state.homeFoods = state.homeFoods.concat(body.data.items);
      state.cursor = body.page?.next_cursor || null;
      $("live-home-more").hidden = !state.cursor;
      $("live-home-mode").innerHTML = modeLine(body.meta) + " · 승인 음식 " + esc(body.page?.total_items ?? "?") + "개 중 " + state.homeFoods.length + "개 표시 (최근 관측순)";
      grid.innerHTML = state.homeFoods.length ? state.homeFoods.map(card).join("") : '<p class="empty-data">승인된 음식이 아직 없어요.</p>';
      app.renderGlobal();
      if (!more) loadTrending(state.homeFoods);
    } catch (error) {
      if (seq !== state.homeSeq) return;
      $("live-trending-body").innerHTML = '<p class="empty-data">음식 목록을 불러오지 못해 순위를 만들 수 없어요.</p>';
      $("live-home-mode").textContent = "음식 목록을 불러오지 못했어요. 예시 메뉴로 대신 보여주지 않습니다.";
      grid.innerHTML = errorBlock(error, "home");
      $("live-home-more").hidden = true;
    }
  }
  $("live-home-more").onclick = () => loadHome(true);

  // ---- "지금 뜨는 음식": Instagram observations only (one source, never summed with others).
  // 1) the 7-day ranking when foods were observed on every day of the week; 2) otherwise each food's latest observed day.
  const trendRow = (rank, food, main, sub) => '<button class="search-result live-trend" data-open-detail="' + esc(food.food_id) + '"><span class="menu-initial live-rank" aria-hidden="true">'
    + rank + "</span><span><strong>" + esc(food.canonical_name) + "</strong><small>" + main + "</small><small>" + sub + "</small></span>"
    + '<svg class="icon"><use href="#i-next"></use></svg></button>';
  async function loadTrending(foods) {
    const body = $("live-trending-body"), seq = state.homeSeq;
    try {
      const ranking = await get("/api/v1/trends/rankings?" + new URLSearchParams({source: "instagram_graph", period: "7d", limit: "10"}));
      if (seq !== state.homeSeq) return;
      const basis = ranking.data.basis;
      if (ranking.data.items.length) {
        ranking.data.items.forEach((i) => register({...i.food, aliases: []}));
        body.innerHTML = '<p class="live-mode">Instagram 게시물 수 · 7일 순위 (' + esc(basis.period.start_date) + " ~ " + esc(basis.period.end_date) + ") · " + modeLine(ranking.meta) + "</p>"
          + ranking.data.items.map((i) => trendRow(i.rank, i.food, "게시물 " + esc(i.current.value) + "건 · " + esc(coverageText(i.current.coverage)),
            i.change.state === "COMPARABLE" ? "이전 7일 대비 " + (i.change.absolute > 0 ? "+" : "") + esc(i.change.absolute) : "이전 기간과 비교 불가")).join("")
          + '<p class="hint">확인된 게시물 수 기준이며 판매량이 아니에요. 다른 출처와 합산하지 않습니다.</p>';
        return;
      }
      const end = core.serverToday(ranking.meta);
      const settled = await Promise.allSettled(foods.slice(0, 20).map((food) =>
        get("/api/v1/foods/" + encodeURIComponent(food.food_id) + "/timeline?" + new URLSearchParams({period: "7d", source: "instagram_graph", end_date: end}))
          .then((t) => ({food, series: t.data.series.find((x) => x.source_code === "instagram_graph")}))));
      if (seq !== state.homeSeq) return;
      const failed = settled.filter((x) => x.status === "rejected");
      if (failed.length === settled.length && settled.length) throw failed[0].reason;
      const list = core.latestObserved(settled.filter((x) => x.status === "fulfilled").map((x) => x.value));
      const why = "7일 순위는 음식마다 7일 연속 관측이 있어야 만들어져요(지금은 " + esc(ranking.data.excluded.insufficient_coverage) + "개 관측 부족, "
        + esc(ranking.data.excluded.not_observed) + "개 미관측).";
      // FE-P1-10: not a ranking. No rank numbers, newest observed day first; capped values say "이상", today's run is apart.
      const amount = (v, lowerBound) => esc(v) + (lowerBound ? "건 이상" : "건");
      body.innerHTML = list.length
        ? '<p class="live-mode">Instagram 게시물 수 · 음식별 최근 관측일 기준 (7일 순위 아님) · 최근 관측일순 · ' + modeLine(ranking.meta) + "</p>"
          + list.map((x) => trendRow('<svg class="icon tiny"><use href="#i-doc"></use></svg>', x.food,
            x.date ? esc(x.date.slice(5).replace("-", "/")) + " 관측 게시물 " + amount(x.value, x.lowerBound) : "완결된 관측일 없음",
            (x.date ? esc(coverageText(x.coverage)) : "")
            + (x.inProgress ? (x.date ? " · " : "") + "오늘 수집 중 (지금까지 " + amount(x.inProgress.value, x.inProgress.lowerBound) + ")" : ""))).join("")
          + '<p class="hint">' + why + " 음식마다 관측 범위가 달라 값끼리 순위를 매기지 않아요. “이상”은 수집 쪽수 상한에 걸려 실제보다 작을 수 있다는 뜻이에요. 판매량이 아니며 다른 출처와 합산하지 않습니다.</p>"
        : '<p class="empty-data">최근 7일 동안 수집된 Instagram 관측이 없어요. 가짜 순위를 대신 보여주지 않습니다.</p><p class="hint">' + why + " 수집은 관리자가 승인해 실행합니다.</p>";
    } catch (error) {
      if (seq === state.homeSeq) body.innerHTML = errorBlock(error, "trending");
    }
  }

  // ---- per-source collection status (GET /sources/status): last successful run, window runs, why a source is not stored
  document.querySelector("#phone-home .catalog-source").insertAdjacentHTML("afterend",
    '<details class="catalog-source pad live-status" id="live-status"><summary>출처별 수집 상태</summary><div id="live-status-body"><p class="loading-caption">불러오는 중…</p></div></details>');
  async function loadStatus() {
    const body = $("live-status-body");
    try {
      const res = await get("/api/v1/sources/status");
      const d = res.data, w = d.window;
      body.innerHTML = '<p class="live-mode">' + modeLine(res.meta) + " · 최근 수집 반영 " + esc(when(d.data_through)) + "</p><ul class=\"live-status-list\">"
        + d.sources.map((s) => "<li><strong>" + esc(s.source_name) + "</strong> "
          + (s.availability !== "INCLUDED" ? "· " + esc(availabilityText(s))
            : "· 마지막 성공 수집 " + esc(when(s.last_successful_run_at)) + " · 최근 " + esc(w.days) + "일 실행 "
              + esc(s.window_stats?.runs_successful ?? 0) + "/" + esc(s.window_stats?.runs_total ?? 0) + "회 성공")
          + "</li>").join("") + "</ul><p class=\"hint\">수집 주기와 출처는 운영자가 정해요. 마지막 성공 수집 시각으로 자료가 얼마나 최근인지 확인하세요.</p>";
    } catch (error) {
      body.innerHTML = errorBlock(error, "status");
    }
  }

  // ---- search
  const searchErrorTitle = $("search-error").querySelector("h2").textContent;
  function searchError(title, message, retry) {
    $("search-loading").hidden = true; $("search-error").hidden = false;
    $("search-error").querySelector("h2").textContent = title;
    const retryButton = $("search-error").querySelector("[data-search-retry]");
    if (retryButton) retryButton.hidden = !retry;
    let detail = $("search-error").querySelector(".live-error-detail");
    if (!detail) { detail = document.createElement("p"); detail.className = "live-error-detail"; $("search-error").querySelector("h2").after(detail); }
    detail.textContent = message;
  }
  async function search(raw) {
    const seq = ++state.searchSeq;
    $("search-loading").hidden = false; $("search-error").hidden = true; $("search-results").hidden = true; $("search-empty").hidden = true;
    const checked = core.searchQuery(raw), query = checked.query;  // FE-P1-05: checked here, never sent to the API as 120 characters
    if (!checked.ok) { searchError("검색어가 너무 길어요", checked.message + " 지금 " + Array.from(query).length + "자예요.", false); return; }
    state.searchQuery = query; state.searchItems = []; state.searchCursor = null;
    await searchPage(seq, query, null);
  }
  // FE-P2-06: the count is the server's total; when it is larger than one page, "더 보기" follows next_cursor (nothing is hidden silently)
  const resultRow = (f) => '<button class="search-result" data-open-detail="' + esc(f.food_id) + '"><span class="menu-initial" aria-hidden="true">' + esc(plainName(f.canonical_name).slice(0, 1))
    + "</span><span><strong>" + esc(f.canonical_name) + "</strong><small>" + esc(kindText(f.entity_kind))
    + (f.match ? " · " + esc(f.match.matched_text || "") : "") + "</small></span>" + '<svg class="icon"><use href="#i-next"></use></svg></button>';
  async function searchPage(seq, query, cursor) {
    try {
      const qs = new URLSearchParams({limit: "50"});
      if (query) qs.set("q", query);
      if (cursor) qs.set("cursor", cursor);
      const body = await get("/api/v1/foods?" + qs);
      if (seq !== state.searchSeq) return;
      const items = body.data.items;
      items.forEach(register);
      state.searchItems = state.searchItems.concat(items);
      state.searchCursor = body.page?.next_cursor || null;
      const total = body.page?.total_items ?? state.searchItems.length;
      $("search-loading").hidden = true; $("search-results").hidden = false;
      $("search-count").textContent = (query ? "“" + query + "” 검색 결과 " : "승인된 음식 ") + total + "개"
        + (state.searchItems.length < total ? " 중 " + state.searchItems.length + "개 표시" : "");
      $("search-result-list").innerHTML = '<p class="live-mode">' + modeLine(body.meta) + " · 대표명·승인 별칭 기준</p>" + state.searchItems.map(resultRow).join("")
        + (state.searchCursor ? '<button type="button" class="secondary-button live-more" id="live-search-more">검색 결과 더 보기</button>' : "");
      if ($("live-search-more")) $("live-search-more").onclick = (e) => { e.target.disabled = true; e.target.textContent = "불러오는 중…"; searchPage(seq, query, state.searchCursor); };
      $("search-empty").hidden = state.searchItems.length !== 0; $("search-empty-query").textContent = query;
    } catch (error) {
      if (seq !== state.searchSeq) return;
      searchError(searchErrorTitle, error.message, true);
    }
  }

  // ---- detail
  function placeholder(id, name) { app.registerMenu(id, {name: name || "불러오는 중…", photo: "", description: "", keywords: ""}); }
  function renderDetail(id) {
    const seq = ++state.detailSeq;
    state.detail = {id, food: null, timeline: null, metrics: null, supply: null, meta: null};
    // FE-P1-09: name, one mode line (Mock badge kept), then the latest value of each source; aliases folded, sources in the sheet
    document.querySelector("#phone-detail .menu-heading").innerHTML = '<div class="eyebrow" id="live-kind">음식</div><h1 id="detail-menu-name">' + esc(app.menuName(id))
      + '</h1><p class="live-mode" id="live-detail-mode">불러오는 중…</p><div class="live-summary" id="live-summary" aria-live="polite"><p class="loading-caption">최근 관측을 불러오는 중…</p></div>'
      + '<details class="live-aliases-wrap"><summary id="live-aliases-summary">검색 별칭</summary><p class="live-aliases" id="live-aliases"></p></details>';
    $("interest").innerHTML = '<div class="section-head"><div class="section-title"><span class="round-icon" aria-hidden="true"><svg class="icon"><use href="#i-doc"></use></svg></span><h2>출처별 관측 기록</h2></div>'
      + '<label class="live-period"><span class="sr-only">기간</span><select id="live-period">' + Object.entries(PERIODS).map(([k, v]) => '<option value="' + k + '"' + (k === state.period ? " selected" : "") + ">" + v + "</option>").join("") + "</select></label></div>"
      + '<p class="hint">확인된 고유 콘텐츠 수(게시물·트렌드 항목)입니다. 관심의 단서이며 판매량이 아니에요. 0은 관측 결과 0건, —는 미관측입니다. 공공데이터 신고 제품과 합산하지 않아요.</p><div id="live-observations" aria-live="polite"><p class="loading-caption">관측 기록을 불러오는 중…</p></div>'
      + '<button class="source-link" data-source="" style="width:100%"><span><svg class="icon tiny"><use href="#i-info"></use></svg>자료 출처 · 조회 조건</span><svg class="icon"><use href="#i-next"></use></svg></button>';
    $("products").innerHTML = '<div class="section-head"><div class="section-title"><span class="round-icon" aria-hidden="true"><svg class="icon"><use href="#i-box"></use></svg></span><h2>공공데이터 신고 제품 <span class="count" id="product-count"></span></h2></div></div>'
      + '<p class="hint">식품안전나라 품목제조보고에 신고된 제품이에요. 신고 건수는 판매량·생산량이 아니며, 관측 기록과 합산하지 않아요.</p><div id="live-supply" aria-live="polite"><p class="loading-caption">공공데이터를 불러오는 중…</p></div>'
      + '<div class="live-unsupported" role="note"><strong>제품별 원재료 상세 비교 · 앱 API 미지원</strong><p>현재 public-supply 응답에는 제품별 원재료 원문이 없어 두 제품을 원재료로 비교할 수 없어요. '
      + '위의 “제품 자료로 후보 비교하기”에서 식품안전나라 JSON 파일을 열면 비교할 수 있어요(파일은 서버로 보내지 않아요).</p></div>';
    $("live-period").onchange = (e) => { state.period = e.target.value; loadObservations(id, ++state.detailSeq); };
    document.getElementById("live-extra")?.remove();
    $("products").insertAdjacentHTML("afterend", '<div id="live-extra"><div class="section-divider"></div>'
      + '<section class="product-section" id="live-videos"><div class="section-head"><div class="section-title"><h2>최근 YouTube 영상</h2></div></div>'
      + '<p class="hint">음식 이름으로 검색된 영상이에요. 조회수·좋아요는 영상마다 YouTube가 준 값 그대로이며 합산하지 않아요.</p><div id="live-videos-body"><p class="loading-caption">불러오는 중…</p></div></section>'
      + '<div class="section-divider"></div><section class="product-section" id="live-naver"><div class="section-head"><div class="section-title"><h2>NAVER 검색어 트렌드</h2></div></div>'
      + '<p class="hint">누를 때만 NAVER에 조회하고 결과는 저장하지 않아요. 상대값(기간 최댓값=100)이며 검색량이 아니에요.</p>'
      + '<div class="data-controls"><label class="live-period"><span class="sr-only">기간</span><select id="live-naver-period"><option value="7d">7일</option><option value="30d" selected>30일</option><option value="90d">90일</option></select></label>'
      + '<button type="button" id="live-naver-go" class="secondary-button">조회하기</button></div><div id="live-naver-body"></div></section></div>');
    $("live-naver-go").onclick = () => loadNaver(id);
    loadVideos(id);
    loadFood(id, seq);
    loadObservations(id, seq);
    loadSupply(id, seq);
  }
  const current = (id, seq) => seq === state.detailSeq && state.detail.id === id;
  async function loadFood(id, seq) {
    try {
      const body = await get("/api/v1/foods/" + encodeURIComponent(id));
      if (state.detail.id !== id) return; // another menu was opened meanwhile
      const food = body.data;
      if (food.food_id !== id) { // merged ID: the API answers with the target food; show and route to it
        register({...food, aliases: food.aliases.map((a) => a.text)});
        app.openDetail(food.food_id, {preserveOrigin: true});
        return;
      }
      register({...food, aliases: food.aliases.map((a) => a.text)});
      state.detail.food = food; state.detail.meta = body.meta;
      $("detail-menu-name").textContent = food.canonical_name;
      $("live-kind").textContent = kindText(food.entity_kind);
      document.querySelector("#phone-detail .menu-heading").dataset.foodId = food.food_id;  // for tests and support; not shown
      $("live-detail-mode").innerHTML = modeBadge(body.meta);
      $("live-aliases-summary").textContent = "검색 별칭 " + food.aliases.length + "개";
      $("live-aliases").textContent = food.aliases.map((a) => a.text).join(" · ") || "없음";
      app.renderGlobal();
    } catch (error) {
      if (state.detail.id !== id) return;
      $("live-detail-mode").innerHTML = errorBlock(error, "detail");
      if ($("live-summary")) $("live-summary").innerHTML = "";
      if (error.code === "FOOD_NOT_FOUND") $("detail-menu-name").textContent = "음식을 찾을 수 없어요";
    }
  }
  async function loadObservations(id, seq) {
    const box = () => $("live-observations");
    const period = state.period;
    box().innerHTML = '<p class="loading-caption">관측 기록을 불러오는 중…</p>';
    const enc = encodeURIComponent(id);
    let end; // the API's today, so today's collection is included and the mock's fixed clock is respected
    try { if (!state.meta) await get("/api/v1/health"); end = core.serverToday(state.meta); }
    catch (error) { if (current(id, seq) && box()) box().innerHTML = errorBlock(error, "observations"); return; }
    const [timeline, metrics] = await Promise.allSettled([
      get("/api/v1/foods/" + enc + "/timeline?" + new URLSearchParams({period, granularity: period === "90d" ? "week" : "day", end_date: end})),
      get("/api/v1/foods/" + enc + "/metrics?" + new URLSearchParams({period})),
    ]);
    if (!current(id, seq) || !box()) return;
    if (timeline.status === "rejected") { box().innerHTML = errorBlock(timeline.reason, "observations"); return; }
    state.detail.timeline = timeline.value;
    state.detail.metrics = metrics.status === "fulfilled" ? metrics.value : null;
    const data = timeline.value.data;
    const metricBy = {};
    (state.detail.metrics?.data.sources || []).forEach((s) => { metricBy[s.source_code] = s; });
    box().innerHTML = '<p class="live-mode">' + esc(data.period.start_date) + " ~ " + esc(data.period.end_date) + " · 한국 시간 기준</p>"
      + (metrics.status === "rejected" ? '<p class="data-error">기간 통계를 불러오지 못했어요: ' + esc(metrics.reason.message) + "</p>" : "")
      + data.series.map((series) => sourceCard(series, metricBy[series.source_code])).join("");
    renderSummary(id);
  }
  // FE-P1-09: first-screen summary. Each source on its own line (never summed): its latest observed point in this period.
  function renderSummary(id) {
    const d = state.detail, box = $("live-summary");
    if (d.id !== id || !box) return;
    const rows = (d.timeline?.data.series || []).map((s) => {
      if (s.availability !== "INCLUDED") return '<li class="is-off" title="' + esc(availabilityText(s)) + '"><span>' + esc(s.source_name) + "</span><strong>제공 안 함</strong></li>";
      const seen = s.points.filter((p) => core.pointValue(p) !== null), last = seen[seen.length - 1];
      return "<li><span>" + esc(s.source_name) + "</span>" + (last
        ? "<strong>" + esc(s.metric.item_label) + " " + esc(core.pointValue(last)) + (last.coverage === "COMPLETE" ? "건" : "건 이상") + "</strong><small>"
          + esc(last.start_date.slice(5).replace("-", "/")) + " 관측" + (last.complete ? "" : " · 진행 중") + "</small>"
        : "<strong>미관측</strong><small>" + esc(PERIODS[state.period]) + " 동안 관측 없음</small>") + "</li>";
    });
    const sv = d.supply?.view;
    if (sv) rows.push("<li><span>공공데이터 신고 제품</span>" + (sv.collected
      ? "<strong>" + esc(sv.counts.products) + (sv.capped ? "건 이상" : "건") + "</strong><small>판매량 아님</small>" : "<strong>조회 전</strong><small>0건과 다름</small>") + "</li>");
    box.innerHTML = rows.length ? '<p class="live-summary-title">최근 관측 요약 · 출처별 따로 표시</p><ul class="live-summary-list">' + rows.join("") + "</ul>" : "";
  }
  function sourceCard(series, metricSource) {
    let html = '<article class="live-source-card"><header><h3>' + esc(series.source_name) + "</h3>";
    if (series.availability !== "INCLUDED")
      return html + '<span class="source-mode">제공 안 함</span></header><p class="hint" title="' + esc(series.availability) + '">' + esc(availabilityText(series)) + "</p></article>";
    const metric = metricSource?.metrics?.[0];
    const view = metric ? core.metricView(metric) : null;
    html += '<span class="source-mode">' + esc(series.metric.item_label) + "</span></header>";
    if (view) html += '<p class="live-metric"><strong>' + esc(view.label) + "</strong> 기간 전체 고유 " + esc(series.metric.item_label)
      + ' <small title="' + esc(view.changeRaw) + '">· ' + esc(view.coverageLabel) + (view.observedDays != null ? " · 관측일 " + esc(view.observedDays) : "") + " · " + esc(view.change) + "</small></p>";
    const points = series.points, weekly = state.period === "90d";
    html += core.chartHtml(points.map((p) => {
      const v = core.pointValue(p), day = p.start_date.slice(5);
      const amount = v === null ? core.pointLabel(p) : v + (p.coverage === "COMPLETE" || v === 0 ? "건" : "건 이상");
      return {date: day, full: weekly ? p.start_date + " ~ " + p.end_date : p.start_date, value: v, text: core.pointLabel(p), progress: p.complete === false,
        tip: (weekly ? day + " 주" : day) + " · " + amount + (p.complete === false ? " (진행 중)" : "") + (v !== null && p.coverage !== "COMPLETE" && v !== 0 ? " · " + coverageText(p.coverage) : "")};
    }), {label: series.source_name + " " + PERIODS[state.period] + " 관측 막대그래프. 값이 없는 칸은 미관측"});
    const missing = points.filter((p) => core.pointValue(p) === null).length, zero = points.filter((p) => core.pointValue(p) === 0).length;
    return html + '<p class="hint">관측 0건 ' + zero + "칸 · 미관측 " + missing + "칸" + (metricSource?.last_observed_at ? " · 마지막 관측 " + esc(when(metricSource.last_observed_at)) : "") + "</p></article>";
  }
  async function loadSupply(id, seq) {
    const box = () => $("live-supply");
    try {
      const body = await get("/api/v1/foods/" + encodeURIComponent(id) + "/public-supply");
      if (state.detail.id !== id || !box()) return;
      const view = core.supplyView(body.data);
      state.detail.supply = {view, meta: body.meta};
      const meta = '<dl class="live-provenance"><div><dt>제공기관</dt><dd>' + esc(view.provider) + "</dd></div><div><dt>데이터</dt><dd>" + esc(view.datasets.join(" · ") || "미기재")
        + " (I1250 품목제조보고, C002 원재료)</dd></div><div><dt>조회일</dt><dd>" + esc(view.fetchedAt ? when(view.fetchedAt) : "조회 전") + "</dd></div><div><dt>데이터 모드</dt><dd>" + esc(view.originLabel) + "</dd></div></dl>";
      const notes = view.notes.length ? '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' + view.notes.map((n) => "<li>" + esc(n) + "</li>").join("") + "</ul></details>" : "";
      if (!view.collected) {
        $("product-count").textContent = "";
        renderSummary(id);
        box().innerHTML = '<p class="empty-data">' + esc(view.summary) + "</p>" + meta
          + '<p class="hint">공공데이터 조회는 운영자가 승인해 실행해요. 이 화면은 저장된 기록만 읽어요.</p>' + notes;
        return;
      }
      const c = view.counts;
      renderSummary(id);
      $("product-count").textContent = String(c.products); // total reported products; the list below shows only the latest few
      box().innerHTML = '<p class="supply-count"><strong>' + esc(c.products) + (view.capped ? "건 이상" : "건") + "</strong> <small>" + esc(view.countLabel) + (view.capped ? " · 조회 상한(1,000건)에 도달해 실제 신고 제품은 더 많을 수 있어요" : "") + "</small></p>"
        + "<p>" + esc(view.summary) + " · 원재료 기재 " + esc(c.with_raw_materials) + "건 · 허가(신고)일 " + esc(view.range[0] || "?") + " ~ " + esc(view.range[1] || "?") + "</p>" + meta
        // every reported month, fitted to the width with the latest month labelled (a scrolling strip opened on 1976 and hid 2026)
        + (view.months.length ? '<h3 class="live-sub">월별 신고 건수 <small>(' + esc(view.months[0].month) + " ~ " + esc(view.months[view.months.length - 1].month) + ", 신고가 있는 " + view.months.length + "개월)</small></h3>"
          + core.chartHtml(view.months.map((m) => ({date: m.month.slice(2), full: m.month, value: m.products, text: String(m.products), tip: m.month + " · 신고 " + m.products + "건"})),
            {className: "supply-months", label: "월별 신고 건수 " + view.months.length + "개월. 신고가 없는 달은 빠져 있음", height: 70}) : "")
        + (view.ingredients.length ? '<h3 class="live-sub">자주 기재된 원재료 <small>(' + esc(view.basis) + ")</small></h3><ul class=\"live-ingredients\">" + view.ingredients.map((i) =>
          "<li><strong>" + esc(i.name) + "</strong> " + esc(i.products) + "개 제품 · " + esc(i.share) + (i.estimated ? " · 식품유형으로 추정" : "") + "</li>").join("") + "</ul>" : "")
        + '<h3 class="live-sub">최근 신고 제품</h3><div class="product-list">' + view.products.map((p, i) => {
          const key = "ps:" + id + ":" + (p.report_no || "row" + i);
          app.registerProduct(key, {
            name: p.name, maker: p.maker, type: p.food_type, report_no: p.report_no, source: view.provider + " I1250 · 조회 " + (view.fetchedAt || "?"),
            ingredients: "제품별 원재료 원문은 현재 앱 API에서 제공하지 않아요. 제품 자료 화면에서 식품안전나라 JSON 파일로 확인할 수 있어요.",
            date: (p.permitted_on || "미기재") + " (허가·신고일, 출시일과 다를 수 있음)",
            hint: "식품안전나라 I1250 품목제조보고 · 품목보고번호 " + esc(p.report_no || "미제공") + "<br>조회 " + esc(when(view.fetchedAt)) + " · " + esc(view.originLabel)
              + "<br>신고된 제품이며 판매·구매 가능 여부를 뜻하지 않아요.",
          });
          return '<button class="product-row" data-product="' + esc(key) + '"><span class="product-icon"><svg class="icon"><use href="#i-box"></use></svg></span><span class="product-copy"><strong>'
            + esc(p.name || "제품명 미제공") + "</strong><span>" + esc(p.maker || "제조사 미기재") + " · " + esc(p.food_type || "유형 미기재") + " · " + (p.match === "core" ? "음식 자체·변형 후보" : "파생 제품 후보") + "</span></span>"
            + '<svg class="icon"><use href="#i-next"></use></svg></button>';
        }).join("") + "</div>" + notes;
    } catch (error) {
      if (state.detail.id !== id || !box()) return;
      $("product-count").textContent = "";
      box().innerHTML = errorBlock(error, "supply");
    }
  }

  // ---- YouTube: recent videos of this food's own search, values exactly as the API returned them (no sum, no ranking)
  const count = (n) => (typeof n === "number" ? n.toLocaleString("ko-KR") : "비공개");
  // provider.origin "mock" (older answers without origin: meta.data_mode) = the Mock server's synthetic answer, marked in the header
  const isMock = (body) => { const o = body?.data?.provider?.origin; return o ? o === "mock" : body?.meta?.data_mode === "mock"; };
  const originBadge = (body) => (isMock(body) ? '<span class="live-mock-badge">Mock · 가상 데이터</span> ' : "");
  async function loadVideos(id) {
    const box = () => $("live-videos-body");
    try {
      const body = await get("/api/v1/foods/" + encodeURIComponent(id) + "/videos?limit=6");
      if (state.detail.id !== id || !box()) return;
      const d = body.data;
      const links = '<p class="hint">' + esc(d.provider.attribution) + ' <a href="' + esc(d.provider.terms_url) + '" target="_blank" rel="noopener noreferrer">YouTube 이용약관</a> · '
        + '<a href="' + esc(d.provider.privacy_url) + '" target="_blank" rel="noopener noreferrer">Google 개인정보처리방침</a></p>';
      if (d.state !== "AVAILABLE") {
        box().innerHTML = originBadge(body) + '<p class="empty-data">아직 이 음식의 YouTube 검색 결과가 없어요. 0개라는 뜻이 아니에요.</p>' + links;
        return;
      }
      box().innerHTML = '<p class="live-mode">' + originBadge(body) + 'YouTube · 조회 시각 ' + esc(when(d.fetched_at)) + " · 보관 중 " + esc(d.total_held) + "개 중 최근 " + esc(d.items.length) + "개</p>"
        + '<div class="live-videos">' + d.items.map((v) =>
          '<a class="live-video" href="' + esc(v.video_url) + '" target="_blank" rel="noopener noreferrer">'
          + (v.thumbnail_url ? '<img src="' + esc(v.thumbnail_url) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : "")
          + "<span><strong>" + esc(v.title) + "</strong><small>" + esc(v.channel_title) + " · " + esc((v.published_at || "").slice(0, 10))
          + "</small><small>조회수 " + count(v.view_count) + " · 좋아요 " + count(v.like_count) + "</small></span></a>").join("") + "</div>"
        + '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' + d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") + "</ul></details>" + links;
    } catch (error) {
      if (state.detail.id === id && box()) box().innerHTML = errorBlock(error, "videos");
    }
  }

  // ---- NAVER: only when the user presses the button; the server keeps no response
  async function loadNaver(id) {
    const box = $("live-naver-body"), button = $("live-naver-go"), period = $("live-naver-period").value;
    button.disabled = true;
    box.innerHTML = '<p class="loading-caption">NAVER에 조회하는 중…</p>';
    try {
      const body = await get("/api/v1/foods/" + encodeURIComponent(id) + "/search-interest?" + new URLSearchParams({period}));
      if (state.detail.id !== id) return;
      const d = body.data;
      box.innerHTML = '<p class="live-mode">' + originBadge(body) + esc(d.period.start_date) + " ~ " + esc(d.period.end_date)
        + (isMock(body) ? " · 가상 응답 · NAVER에 조회하지 않음" : " · 조회 시각 " + esc(when(d.queried_at)))
        + " · 검색어 " + esc(d.keywords.join(", ")) + " · 오늘 " + esc(d.budget.used_today) + "/" + esc(d.budget.daily_limit) + "회</p>"
        + core.chartHtml(d.points.map((p) => {
          const v = typeof p.ratio === "number" && Number.isFinite(p.ratio) ? p.ratio : null;
          return {date: p.date.slice(5), full: p.date, value: v, text: v === null ? "—" : String(Math.round(v)),
            tip: p.date.slice(5) + " · " + (v === null ? "값 없음" : String(v) + " (상대값, 최댓값 100)")};  // the API value exactly
        }), {className: "naver-chart", label: "NAVER 검색어 트렌드 상대값 " + d.points.length + "일, 이 기간 최댓값 100", height: 90})
        + "<ul class=\"live-ingredients\">" + d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") + "</ul>";
    } catch (error) {
      if (state.detail.id === id) box.innerHTML = errorBlock(error, null);
    } finally {
      setTimeout(() => { if ($("live-naver-go")) $("live-naver-go").disabled = false; }, 10000);  // the server refuses repeats for 10 s anyway
    }
  }

  function sourceSheet(id) {
    const d = state.detail.id === id ? state.detail : {};
    const series = d.timeline?.data.series || [];
    const supply = d.supply?.view;
    return {title: "자료 출처와 조회 조건", html:
      "<p><strong>이 음식</strong><br>" + esc(d.food ? d.food.canonical_name + " · " + kindText(d.food.entity_kind) : "불러오는 중") + "<br><small>음식 ID " + esc(id) + "</small></p>"
      + (d.meta?.notice ? "<p>" + esc(d.meta.notice) + "</p>" : "")
      + "<p><strong>관측 기록 (데이터 서버)</strong><br>" + esc(d.timeline ? core.modeLabel(d.timeline.meta) : "아직 불러오지 않음") + "<br>응답 시각 " + esc(when(d.timeline?.meta.generated_at))
      + " · 기간 " + esc(d.timeline ? d.timeline.data.period.start_date + " ~ " + d.timeline.data.period.end_date + " (" + d.timeline.data.period.timezone + ")" : "-") + "</p><ul>"
      + series.map((s) => "<li>" + esc(s.source_name) + ": " + esc(s.availability === "INCLUDED" ? "포함 · " + s.metric.item_label + " 고유 수" : availabilityText(s)) + "</li>").join("") + "</ul>"
      + "<p><strong>공공데이터 (식품안전나라)</strong><br>" + (supply ? esc(supply.provider) + " · " + esc(supply.datasets.join(", ")) + " · 조회일 " + esc(supply.fetchedAt ? when(supply.fetchedAt) : "조회 전") + " · " + esc(supply.originLabel) : "아직 불러오지 않음") + "</p>"
      + "<p>관측 기록(관심의 단서)과 품목제조보고 신고 건수는 서로 다른 지표라 합산하지 않아요. 신고 건수는 판매량·생산량이 아니에요.</p>"};
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-live-retry]");
    if (!b) return;
    const what = b.dataset.liveRetry, id = state.detail.id;
    if (what === "home") loadHome();
    else if (what === "status") loadStatus();
    else if (what === "trending") loadTrending(state.homeFoods);
    else if (id && what === "videos") loadVideos(id);
    else if (id && what === "detail") renderDetail(id);
    else if (id && what === "observations") loadObservations(id, state.detailSeq);
    else if (id && what === "supply") loadSupply(id, state.detailSeq);
  });
  window.MZLive = {enabled: true, placeholder, renderDetail, search, sourceSheet, reloadHome: () => loadHome()};
  loadHome();
  loadStatus();
})();
