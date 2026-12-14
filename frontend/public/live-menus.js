/* Live app-API data for the mobile app (index.html only): home list, search and menu detail.
   Home/search: GET /api/v1/foods. Detail: /foods/{id}, /timeline, /metrics, /public-supply.
   A failed request shows its error and a retry; it is never replaced by example numbers.
   Social-media observations and 식품안전나라 신고 건수 are shown separately and never added together. */
(() => {
  "use strict";
  if (!document.body.classList.contains("mobile-app")) return;
  const app = window.MZApp,
    core = window.MZDataCore,
    viz = window.MZViz;
  const $ = (id) => document.getElementById(id);
  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  const kindText = (k) => core.codeLabel("kind", k).text;
  const coverageText = (c) => core.codeLabel("coverage", c).text;
  const availabilityText = (s) =>
    s.availability_reason ||
    core.codeLabel("availability", s.availability).text;
  const PERIODS = { "7d": "7일", "30d": "30일", "90d": "90일 · 주 단위" };
  const state = {
    meta: null,
    homeSeq: 0,
    searchSeq: 0,
    detailSeq: 0,
    period: "7d",
    cursor: null,
    homeFoods: [],
    detail: {},
    ingredients: new Map(),
    productDetails: new Map(),
    compareSet: new Set(),
    openProduct: null,
    gt: null,
  };
  const plainName = (name) => String(name || "").replace(/^\[MOCK\]\s*/, "");
  const when = (iso) => core.formatKst(iso); // KST "12월 1일 16:17" (FE-P1-04)
  core.bindCharts(document);
  viz.bind(document);

  // Promise.allSettled with at most `limit` requests in flight: a lazy home section asks about up to
  // ten foods, and a burst of ten connections overflows a small server backlog (seen on the dev server)
  async function settleLimited(list, run, limit = 4) {
    const out = new Array(list.length);
    let next = 0;
    const worker = async () => {
      while (next < list.length) {
        const i = next++;
        try {
          out[i] = { status: "fulfilled", value: await run(list[i]) };
        } catch (reason) {
          out[i] = { status: "rejected", reason };
        }
      }
    };
    await Promise.all(
      Array.from({ length: Math.min(limit, list.length) }, worker),
    );
    return out;
  }
  async function get(path) {
    if (!core.validEndpoint(path)) throw Error("허용되지 않은 조회입니다.");
    let response, body;
    try {
      response = await fetch(path, {
        credentials: "omit",
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
      });
    } catch (error) {
      throw core.networkError(
        "frontend/serve.py --api-port 8020(실제) 또는 8030(Mock)으로 실행했는지 확인 · " +
          (error?.message || error),
      );
    }
    try {
      body = await response.json();
    } catch {
      console.warn(
        "[MZ] JSON이 아닌 응답:",
        path,
        response.status,
        "(frontend/serve.py로 실행했는지 확인)",
      );
      throw Error("서버 응답을 읽지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
    if (!response.ok || body.error) throw core.apiError(response.status, body);
    if (!body.data || !body.meta)
      throw Error(
        "서버 응답 형식이 예상과 달라요. 잠시 후 다시 시도해 주세요.",
      );
    state.meta = body.meta;
    return body;
  }
  const modeLine = (meta) =>
    esc(core.modeLabel(meta)) +
    " · 응답 " +
    esc(when(meta?.generated_at)) +
    (meta?.notice ? " · " + esc(meta.notice) : "");
  // FE-P1-09: one mode line. Mock keeps a badge you cannot miss; the response time and notice live in the 자료 출처 sheet.
  const modeBadge = (meta) =>
    core.modeLabel(meta).startsWith("Mock")
      ? '<span class="live-mock-badge">Mock · 가상 데이터</span> 실제 유행 분석 결과가 아니에요'
      : esc(core.modeLabel(meta));
  const errorBlock = (error, retry) =>
    '<div class="block-state live-error" role="alert"' +
    (error.code ? ' title="' + esc(error.code) + '"' : "") +
    "><p>" +
    esc(error.message) +
    "</p>" +
    (retry
      ? '<button type="button" data-live-retry="' +
        esc(retry) +
        '">다시 불러오기</button>'
      : "") +
    "</div>";

  function register(food) {
    app.registerMenu(food.food_id, {
      name: food.canonical_name,
      photo: "",
      description: kindText(food.entity_kind),
      keywords: [food.canonical_name, ...(food.aliases || [])].join(" "),
      food,
    });
  }
  function card(food) {
    return (
      '<button type="button" class="search-result live-trend" data-open-detail="' +
      esc(food.food_id) +
      '"><span class="menu-initial live-rank" aria-hidden="true">' +
      esc(plainName(food.canonical_name).slice(0, 1)) +
      "</span><span><strong>" +
      esc(food.canonical_name) +
      "</strong><small>" +
      esc(kindText(food.entity_kind)) +
      "</small><small>\ub9c8\uc9c0\ub9c9 \uad00\uce21 " +
      esc(when(food.last_observed_at)) +
      "</small></span>" +
      '<svg class="icon"><use href="#i-next"></use></svg></button>'
    );
  }

  // ---- home
  const grid = document.querySelector("#phone-home .menu-grid");
  const homeHead = document.querySelector(
    "#phone-home .home-menu .section-head",
  );
  homeHead.insertAdjacentHTML(
    "afterend",
    '<p class="live-mode" id="live-home-mode" role="status">음식 목록을 불러오는 중…</p>',
  );
  const lazySection = (id, title, hint) =>
    '<section class="pad home-viz" id="' +
    id +
    '"><div class="section-head"><div class="section-title"><h2>' +
    title +
    "</h2></div></div>" +
    '<p class="hint">' +
    hint +
    '</p><div class="lazy-body" aria-live="polite"><p class="loading-caption">화면에 보이면 불러와요.</p></div></section>';
  // Final spec F07 (2026-12-11): rising, new and popular answer different questions. 지금 뜨는 음식 lists only a confirmed
  // increase (an approved food: growth against an earlier comparable period; a candidate: rise RISING in one constant collection
  // scope), never a post count order; 인기 음식 is the current level, falling foods included; 새로 발견된 음식 is what the
  // service found by itself, which is no trend for being new. A candidate row opens the candidate's own detail.
  const homeSection = (id, title, hint, loading) =>
    '<section class="home-trending pad" id="' +
    id +
    '" aria-live="polite"><div class="section-head"><div class="section-title"><h2>' +
    title +
    "</h2></div></div>" +
    '<p class="hint">' +
    hint +
    '</p><div id="' +
    id +
    '-body"><p class="loading-caption">' +
    loading +
    "</p></div></section>";
  const tabCss =
    "<style>" +
    ".home-cat-tabs{display:flex;gap:18px;padding:6px 18px 0;overflow-x:auto;scrollbar-width:none;border-bottom:1px solid var(--line);margin-bottom:6px}" +
    ".home-cat-tabs::-webkit-scrollbar{display:none}" +
    ".home-cat-tab{position:relative;flex:0 0 auto;padding:10px 2px 11px;border:0;border-bottom:2.5px solid transparent;background:transparent;color:var(--muted);font-size:13px;font-weight:500;cursor:pointer;transition:color .15s,border-color .15s}" +
    ".home-cat-tab.is-active{color:var(--primary,var(--ink));font-weight:700;border-bottom-color:var(--primary,var(--ink))}" +
    "#phone-home .live-sub.unified-sub{font-size:17px;font-weight:700;letter-spacing:-0.3px;color:var(--ink);margin:18px 0 8px}" +
    "</style>";
  const homeMenuEl = document.querySelector("#phone-home .home-menu");
  homeMenuEl.dataset.homePanel = "all";
  homeMenuEl.hidden = true;
  homeMenuEl.insertAdjacentHTML(
    "beforebegin",
    tabCss +
      '<nav class="home-cat-tabs" id="home-cat-tabs" aria-label="\uce74\ud14c\uace0\ub9ac \uc120\ud0dd">' +
      '<button type="button" class="home-cat-tab is-active" data-home-tab="trending">\ub728\ub294\u00b7\uc778\uae30 \uba54\ub274</button>' +
      '<button type="button" class="home-cat-tab" data-home-tab="candidates">\uc2e0\uaddc\u00b7\ucd94\uc801 \ud6c4\ubcf4</button>' +
      '<button type="button" class="home-cat-tab" data-home-tab="charts">\uc2dc\uc7a5\u00b7\uc5f0\uad00 \ucc28\ud2b8</button>' +
      '<button type="button" class="home-cat-tab" data-home-tab="all">\uc804\uccb4 \uba54\ub274</button>' +
      "</nav>" +
      '<div data-home-panel="trending">' +
      homeSection(
        "live-trending",
        "\uc9c0\uae08 \ub728\ub294 \uc74c\uc2dd",
        "\uc774\uc804 \uae30\uac04 \ub300\ube44 \uc5b8\uae09\uc774 \uc2e4\uc81c\ub85c \ub298\uc5b4\ub09c \uc74c\uc2dd\uc774\uc5d0\uc694.",
        "\uc99d\uac00 \uadfc\uac70\ub97c \ubd88\ub7ec\uc624\ub294 \uc911\u2026",
      ) +
      '<section class="home-trending pad" id="live-popular" aria-live="polite"><div class="section-head"><div class="section-title"><h2>\uc778\uae30 \uc74c\uc2dd</h2></div></div>' +
      '<p class="hint">\uc9c0\uae08 \uc5b8\uae09\uc774 \ub9ce\uc740 \uc74c\uc2dd\uc774\uc5d0\uc694. \ub298\uace0 \uc788\ub294\uc9c0\uc640\ub294 \ub2e4\ub978 \uc9c8\ubb38\uc774\ub77c \uc904\uc5b4\ub4dc\ub294 \uc74c\uc2dd\ub3c4 \ub4e4\uc5b4\uac00\uc694.</p>' +
      '<h3 class="live-sub unified-sub">\uc2b9\uc778 \uc74c\uc2dd</h3><p class="hint" style="margin:0 0 10px">Instagram \uac8c\uc2dc\ubb3c \uc218 \uae30\uc900\uc774\uc5d0\uc694.</p><div id="live-popular-body"><p class="loading-caption">\uad00\uce21 \uc21c\uc704\ub97c \ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div>' +
      '<div id="live-popular-candidates" hidden></div></section>' +
      '<section class="pad home-viz" id="live-rank-change"><div class="section-head"><div class="section-title"><h3 class="live-sub unified-sub" style="margin-top:0">\uc21c\uc704 \ubcc0\ud654</h3></div></div>' +
      '<div id="live-rank-change-body" aria-live="polite"><p class="loading-caption">\uc21c\uc704\ub97c \ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></section>' +
      "</div>" +
      '<div data-home-panel="candidates" hidden>' +
      homeSection(
        "live-new",
        "\uc0c8\ub85c \ubc1c\uacac\ub41c \uc74c\uc2dd",
        "\uc218\uc9d1 \uc790\ub8cc\uc5d0\uc11c \uc0c8\ub85c \ud3ec\ucc29\ub41c \uc2b9\uc778 \uc804 \ud6c4\ubcf4 \uc774\ub984\uc774\uc5d0\uc694.",
        "\ubc1c\uacac \ubaa9\ub85d\uc744 \ubd88\ub7ec\uc624\ub294 \uc911\u2026",
      ) +
      homeSection(
        "live-tracked",
        "\uc9c1\uc811 \ucd94\uc801 \uc911\uc778 \ud6c4\ubcf4",
        "\ud574\uc2dc\ud0dc\uadf8\ub97c \uc9c1\uc811 \ucd94\uc801 \uc911\uc778 \uc2b9\uc778 \uc804 \ud6c4\ubcf4\uc774\uc5d0\uc694.",
        "\ucd94\uc801 \ubaa9\ub85d\uc744 \ubd88\ub7ec\uc624\ub294 \uc911\u2026",
      ) +
      "</div>" +
      '<div data-home-panel="charts" hidden>' +
      lazySection(
        "live-market-map",
        "\uad00\uc2ec\uacfc \uc81c\ud488\ud654",
        "\uac00\ub85c: 7\uc77c \uac8c\uc2dc\ubb3c \uc218 \u00b7 \uc138\ub85c: \uc2dd\uc57d\ucc98 \uc2e0\uace0 \uc81c\ud488 \uc218 (\uc911\uc559\uac12 \uae30\uc900)",
      ) +
      lazySection(
        "live-food-network",
        "\ud568\uaed8 \ud655\uc778\ub418\ub294 \uc74c\uc2dd",
        "\ucd5c\uadfc 30\uc77c \uac19\uc740 \uac8c\uc2dc\ubb3c\uc5d0 \ud568\uaed8 \ub098\uc628 \uc2b9\uc778 \uc74c\uc2dd \uc5f0\uacb0\ub3c4\uc5d0\uc694.",
      ) +
      "</div>",
  );
  document.querySelector("#phone-home .catalog-source").insertAdjacentHTML(
    "beforebegin",
    '<style>#live-home-overview{margin:14px 20px 0;padding:14px 0 0;border-top:1px solid var(--line);font-size:13px;color:var(--muted)}#live-home-overview summary{cursor:pointer;font-weight:500;color:var(--muted)}</style><details class="pad" id="live-home-overview"><summary>\ucd5c\uadfc \ub3d9\ud5a5 (\uc218\uc9d1 \ud604\ud669)</summary><div id="live-home-kpis" aria-live="polite" style="margin-top:10px"><p class="loading-caption">\uc218\uc9d1 \uc0c1\ud0dc\ub97c \ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></details>',
  );
  document.getElementById("home-cat-tabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-home-tab]");
    if (!btn) return;
    const target = btn.dataset.homeTab;
    document.querySelectorAll("#home-cat-tabs [data-home-tab]").forEach((b) => {
      b.classList.toggle("is-active", b.dataset.homeTab === target);
    });
    document.querySelectorAll("#phone-home [data-home-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.homePanel !== target;
    });
  });
  grid.insertAdjacentHTML(
    "afterend",
    '<button type="button" class="secondary-button live-more" id="live-home-more" hidden>음식 더 보기</button>',
  );
  document.querySelector("#phone-home .catalog-source").innerHTML =
    "<summary>자료 안내</summary><p>메뉴 목록은 데이터 서버에 승인된 음식입니다. " +
    "사진 자료가 없어 이름 카드로 표시합니다. 상세 화면에서 출처별 관측 기록과 식품안전나라 신고 제품을 따로 확인할 수 있어요. 데이터 모드와 응답 시각은 목록 위에 표시됩니다.</p>";
  async function loadHome(more = false) {
    const seq = ++state.homeSeq;
    if (!more) {
      grid.innerHTML =
        '<p class="loading-caption">음식 목록을 불러오는 중…</p>';
      state.homeFoods = [];
    }
    try {
      const qs = new URLSearchParams({
        limit: "20",
        sort: "-last_observed_at",
      });
      if (more && state.cursor) qs.set("cursor", state.cursor);
      const body = await get("/api/v1/foods?" + qs);
      if (seq !== state.homeSeq) return;
      body.data.items.forEach(register);
      state.homeFoods = state.homeFoods.concat(body.data.items);
      state.cursor = body.page?.next_cursor || null;
      $("live-home-more").hidden = !state.cursor;
      // redesign: no mode line over real DB data; a Mock or unknown answer still says so (FE-P1-12)
      $("live-home-mode").innerHTML = core.modeLabel(body.meta).startsWith("DB ") ? "" : modeBadge(body.meta);
      grid.innerHTML = state.homeFoods.length
        ? state.homeFoods.map(card).join("")
        : '<p class="empty-data">승인된 음식이 아직 없어요.</p>';
      app.renderGlobal();
      if (!more) {
        state.rankingReady = loadTrending(state.homeFoods);
        lazy("live-market-map", loadMarketMap);
        lazy("live-food-network", loadFoodNetwork);
        loadTrendLists(seq);
      }
    } catch (error) {
      if (seq !== state.homeSeq) return;
      $("live-popular-body").innerHTML =
        '<p class="empty-data">음식 목록을 불러오지 못해 순위를 만들 수 없어요.</p>';
      loadTrendLists(seq); // the trend lists do not depend on the food list
      $("live-home-mode").textContent =
        "음식 목록을 불러오지 못했어요. 예시 메뉴로 대신 보여주지 않습니다.";
      grid.innerHTML = errorBlock(error, "home");
      $("live-home-more").hidden = true;
    }
  }
  $("live-home-more").onclick = () => loadHome(true);

  // ---- 인기 음식 · 승인 음식: Instagram observations only (one source, never summed with others). The current level, not a
  // rise: 1) the 7-day ranking when foods were observed on every day of the week; 2) otherwise each food's latest observed day.
  const trendRow = (rank, food, main, sub, tag = "") =>
    '<button class="search-result live-trend" data-open-detail="' +
    esc(food.food_id) +
    '"><span class="menu-initial live-rank" aria-hidden="true">' +
    rank +
    "</span><span><strong>" +
    esc(food.canonical_name) +
    tag +
    "</strong><small>" +
    main +
    "</small>" +
    (sub ? "<small>" + sub + "</small>" : "") +
    "</span>" +
    '<svg class="icon"><use href="#i-next"></use></svg></button>';
  async function loadTrending(foods) {
    const body = $("live-popular-body"),
      seq = state.homeSeq;
    try {
      const ranking = await get(
        "/api/v1/trends/rankings?" +
          new URLSearchParams({
            source: "instagram_graph",
            period: "7d",
            limit: "10",
          }),
      );
      if (seq !== state.homeSeq) return;
      const basis = ranking.data.basis;
      if (ranking.data.items.length) {
        loadRankChange(ranking, seq);
        ranking.data.items.forEach((i) => register({ ...i.food, aliases: [] }));
        body.innerHTML =
          ranking.data.items
            .map((i) =>
              trendRow(
                i.rank,
                i.food,
                "게시물 " +
                  esc(i.current.value) +
                  "건 · " +
                  esc(coverageText(i.current.coverage)),
                i.change.state === "COMPARABLE"
                  ? "이전 7일 대비 " +
                      (i.change.absolute > 0 ? "+" : "") +
                      esc(i.change.absolute)
                  : "이전 기간과 비교 불가",
              ),
            )
            .join("") +
          '<p class="hint">7일 순위 (' +
          esc(basis.period.start_date) +
          " ~ " +
          esc(basis.period.end_date) +
          ") · 확인된 게시물 수 기준이며 판매량이 아니에요. 다른 출처와 합산하지 않습니다." +
          (core.modeLabel(ranking.meta).startsWith("DB ") ? "" : " " + modeBadge(ranking.meta)) +
          "</p>";
        return ranking.data.items;
      }
      $("live-rank-change-body").innerHTML =
        '<p class="empty-data">7일 순위가 없어 순위 변화를 그리지 않아요. 음식마다 7일 연속 관측이 쌓이면 보여요.</p>';
      const end = core.serverToday(ranking.meta);
      const settled = await Promise.allSettled(
        foods.slice(0, 20).map((food) =>
          get(
            "/api/v1/foods/" +
              encodeURIComponent(food.food_id) +
              "/timeline?" +
              new URLSearchParams({
                period: "7d",
                source: "instagram_graph",
                end_date: end,
              }),
          ).then((t) => ({
            food,
            series: t.data.series.find(
              (x) => x.source_code === "instagram_graph",
            ),
          })),
        ),
      );
      if (seq !== state.homeSeq) return;
      const failed = settled.filter((x) => x.status === "rejected");
      if (failed.length === settled.length && settled.length)
        throw failed[0].reason;
      const list = core.latestObserved(
        settled.filter((x) => x.status === "fulfilled").map((x) => x.value),
      );
      const why =
        "7일 순위는 음식마다 7일 연속 관측이 있어야 만들어져요(지금은 " +
        esc(ranking.data.excluded.insufficient_coverage) +
        "개 관측 부족, " +
        esc(ranking.data.excluded.not_observed) +
        "개 미관측).";
      // FE-P1-10: not a ranking. No rank numbers, newest observed day first; capped values say "이상", today's run is apart.
      const amount = (v, lowerBound) =>
        esc(v) + (lowerBound ? "건 이상" : "건");
      body.innerHTML = list.length
        ? '<p class="live-mode">Instagram 게시물 수 · 음식별 최근 관측일 기준 (7일 순위 아님) · 최근 관측일순 · ' +
          modeLine(ranking.meta) +
          "</p>" +
          list
            .map((x) =>
              trendRow(
                '<svg class="icon tiny"><use href="#i-doc"></use></svg>',
                x.food,
                x.date
                  ? esc(x.date.slice(5).replace("-", "/")) +
                      " 관측 게시물 " +
                      amount(x.value, x.lowerBound)
                  : "완결된 관측일 없음",
                (x.date ? esc(coverageText(x.coverage)) : "") +
                  (x.inProgress
                    ? (x.date ? " · " : "") +
                      "오늘 수집 중 (지금까지 " +
                      amount(x.inProgress.value, x.inProgress.lowerBound) +
                      ")"
                    : ""),
              ),
            )
            .join("") +
          '<p class="hint">' +
          why +
          " 음식마다 관측 범위가 달라 값끼리 순위를 매기지 않아요. “이상”은 수집 쪽수 상한에 걸려 실제보다 작을 수 있다는 뜻이에요. 판매량이 아니며 다른 출처와 합산하지 않습니다.</p>"
        : '<p class="empty-data">최근 7일 동안 수집된 Instagram 관측이 없어요. 가짜 순위를 대신 보여주지 않습니다.</p><p class="hint">' +
          why +
          " 수집은 관리자가 승인해 실행합니다.</p>";
      return [];
    } catch (error) {
      if (seq === state.homeSeq) {
        body.innerHTML = errorBlock(error, "trending");
        $("live-rank-change-body").innerHTML = "";
      }
      return [];
    }
  }
  // 순위 변화: the same 7-day ranking for the previous window (end_date = its last day); only foods ranked in both are drawn
  async function loadRankChange(ranking, seq) {
    const box = $("live-rank-change-body"),
      prev = ranking.data.basis.previous_period;
    try {
      // the whole previous ranking (API maximum 100), so "new" really means "not ranked before", not "below the top 10"
      const before = await get(
        "/api/v1/trends/rankings?" +
          new URLSearchParams({
            source: "instagram_graph",
            period: "7d",
            limit: "100",
            end_date: prev.end_date,
          }),
      );
      if (seq !== state.homeSeq) return;
      const was = new Map(
        before.data.items.map((i) => [i.food.food_id, i.rank]),
      );
      const both = ranking.data.items.filter((i) => was.has(i.food.food_id)),
        fresh = ranking.data.items.filter((i) => !was.has(i.food.food_id));
      const label = (d) =>
        d.start_date.slice(5).replace("-", "/") +
        "~" +
        d.end_date.slice(5).replace("-", "/");
      box.innerHTML =
        viz.slope(
          both.map((i) => ({
            label: plainName(i.food.canonical_name),
            before: was.get(i.food.food_id),
            after: i.rank,
            tip:
              i.food.canonical_name +
              " · " +
              was.get(i.food.food_id) +
              "위 → " +
              i.rank +
              "위 (게시물 " +
              i.current.value +
              "건)",
          })),
          {
            label: "Instagram 7일 순위 변화",
            beforeName: label(prev),
            afterName: label(ranking.data.basis.period),
            empty: "이전 7일 순위와 겹치는 음식이 없어요.",
          },
        ) +
        (fresh.length
          ? '<p class="hint">이전 7일 순위에 없던 음식: ' +
            fresh.map((i) => esc(i.food.canonical_name)).join(", ") +
            "</p>"
          : "") +
        '';
    } catch (error) {
      if (seq === state.homeSeq) box.innerHTML = errorBlock(error, null);
    }
  }
  // Charts below the fold load when they come into view (or on a button where the browser cannot tell)
  function lazy(id, run) {
    const el = $(id),
      body = el.querySelector(".lazy-body"),
      seq = state.homeSeq;
    delete el.dataset.loaded;
    const go = () => {
      if (el.dataset.loaded || seq !== state.homeSeq) return;
      el.dataset.loaded = "1";
      body.innerHTML = '<p class="loading-caption">불러오는 중…</p>';
      run(body, seq);
    };
    if (typeof IntersectionObserver === "function") {
      body.innerHTML = '<p class="loading-caption">화면에 보이면 불러와요.</p>';
      const io = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            io.disconnect();
            go();
          }
        },
        { rootMargin: "200px" },
      );
      io.observe(el);
    } else {
      body.innerHTML =
        '<button type="button" class="secondary-button" data-lazy-go>불러오기</button>';
      body.querySelector("[data-lazy-go]").onclick = go;
    }
  }
  // 관심과 제품화: foods of the 7-day ranking (comparable observation) against their reported products
  async function loadMarketMap(body, seq) {
    try {
      const items = await state.rankingReady;
      if (seq !== state.homeSeq) return;
      if (!items.length) {
        body.innerHTML =
          '<p class="empty-data">7일 순위가 없어 비교할 가로축 값이 없어요. 관측이 쌓이면 보여요.</p>';
        return;
      }
      const settled = await settleLimited(items, (i) =>
        get(
          "/api/v1/foods/" +
            encodeURIComponent(i.food.food_id) +
            "/public-supply",
        ).then((r) => ({ i, view: core.supplyView(r.data) })),
      );
      if (seq !== state.homeSeq) return;
      const ok = settled
          .filter((x) => x.status === "fulfilled")
          .map((x) => x.value),
        failed = settled.length - ok.length;
      const points = ok
        .filter((x) => x.view.collected)
        .map(({ i, view }) => ({
          label: plainName(i.food.canonical_name),
          x: i.current.value,
          y: view.counts.products,
          tip:
            i.food.canonical_name +
            " · 게시물 " +
            i.current.value +
            (i.current.coverage === "COMPLETE" ? "건" : "건 이상") +
            " · 신고 제품 " +
            view.counts.products +
            (view.capped ? "건 이상" : "건"),
        }));
      const missing = ok
        .filter((x) => !x.view.collected)
        .map((x) => x.i.food.canonical_name);
      body.innerHTML =
        viz.quadrant(points, {
          label: "Instagram 7일 게시물과 신고 제품 수",
          xName: "7일 게시물",
          yName: "신고 제품",
        }) +
        (missing.length
          ? '<p class="hint">공공데이터 조회 전이라 뺀 음식: ' +
            missing.map(esc).join(", ") +
            "</p>"
          : "") +
        (failed
          ? '<p class="data-error">' +
            failed +
            "개 음식의 공공데이터를 불러오지 못했어요.</p>"
          : "");
    } catch (error) {
      if (seq === state.homeSeq) body.innerHTML = errorBlock(error, null);
    }
  }
  // 함께 확인되는 음식: co_foods of each food's Instagram insights (30-day confirmed posts), one line per pair
  async function loadFoodNetwork(body, seq) {
    try {
      const ranked = await state.rankingReady;
      if (seq !== state.homeSeq) return;
      const foods = (
        ranked.length ? ranked.map((i) => i.food) : state.homeFoods
      ).slice(0, 10);
      const settled = await settleLimited(foods, (f) =>
        get(
          "/api/v1/foods/" +
            encodeURIComponent(f.food_id) +
            "/instagram-insights",
        ).then((r) => r.data),
      );
      if (seq !== state.homeSeq) return;
      const data = settled
          .filter((x) => x.status === "fulfilled")
          .map((x) => x.value),
        nodes = new Map(),
        edges = new Map();
      for (const d of data) {
        nodes.set(d.food.food_id, {
          id: d.food.food_id,
          label: plainName(d.food.canonical_name),
          weight: d.window.posts,
          tip:
            d.food.canonical_name +
            " · 확인 게시물 " +
            viz.fmt(d.window.posts) +
            "건",
        });
        for (const c of d.co_foods || []) {
          const key = [d.food.food_id, c.food.food_id].sort().join("|");
          edges.set(key, Math.max(edges.get(key) || 0, c.shared_posts));
          if (!nodes.has(c.food.food_id))
            nodes.set(c.food.food_id, {
              id: c.food.food_id,
              label: plainName(c.food.canonical_name),
              weight: 0,
              tip: c.food.canonical_name,
            });
        }
      }
      const used = new Set([...edges.keys()].flatMap((k) => k.split("|")));
      body.innerHTML =
        viz.network(
          [...nodes.values()].filter((n) => used.has(n.id)),
          [...edges].map(([k, w]) => {
            const [a, b] = k.split("|");
            return { a, b, weight: w, text: w + "건" };
          }),
          {
            label: "같은 게시물에서 함께 확인된 음식 연결",
            hint: "점을 누르면 그 음식의 연결만 진하게 보여요.",
            head: ["음식", "함께 확인된 음식", "게시물"],
            empty:
              "최근 30일 동안 같은 게시물에서 함께 확인된 승인 음식이 없어요.",
          },
        ) +
        (settled.length > data.length
          ? '<p class="data-error">' +
            (settled.length - data.length) +
            "개 음식의 게시물 특성을 불러오지 못했어요.</p>"
          : "");
    } catch (error) {
      if (seq === state.homeSeq) body.innerHTML = errorBlock(error, null);
    }
  }

  // ---- per-source collection status (GET /sources/status): last successful run, window runs, why a source is not stored
  document
    .querySelector("#phone-home .catalog-source")
    .insertAdjacentHTML(
      "afterend",
      '<details class="catalog-source pad live-status" id="live-status"><summary>출처별 수집 상태</summary><div id="live-status-body"><p class="loading-caption">불러오는 중…</p></div></details>',
    );
  async function loadStatus() {
    const body = $("live-status-body");
    try {
      const res = await get("/api/v1/sources/status");
      const d = res.data,
        w = d.window;
      const now = Date.parse(res.meta.generated_at),
        ago = (iso) => {
          const t = Date.parse(iso);
          if (!Number.isFinite(t) || !Number.isFinite(now)) return "기록 없음";
          const m = Math.max(0, Math.round((now - t) / 60000));
          return m < 60
            ? m + "분 전"
            : m < 2880
              ? Math.round(m / 60) + "시간 전"
              : Math.round(m / 1440) + "일 전";
        };
      $("live-home-kpis").innerHTML =
        viz.tiles(
          d.sources
            .filter((s) => s.availability === "INCLUDED")
            .map((s) =>
              viz.tile({
                label: s.source_name + " 마지막 수집",
                value: ago(s.last_successful_run_at),
                sub:
                  "최근 " +
                  w.days +
                  "일 " +
                  (s.window_stats?.runs_successful ?? 0) +
                  "/" +
                  (s.window_stats?.runs_total ?? 0) +
                  "회 성공",
              }),
            ),
        ) +
        '<p class="live-mode">' +
        modeLine(res.meta) +
        "</p>";
      body.innerHTML =
        '<p class="live-mode">' +
        modeLine(res.meta) +
        " · 최근 수집 반영 " +
        esc(when(d.data_through)) +
        '</p><ul class="live-status-list">' +
        d.sources
          .map(
            (s) =>
              "<li><strong>" +
              esc(s.source_name) +
              "</strong> " +
              (s.availability !== "INCLUDED"
                ? "· " + esc(availabilityText(s))
                : "· 마지막 성공 수집 " +
                  esc(when(s.last_successful_run_at)) +
                  " · 최근 " +
                  esc(w.days) +
                  "일 실행 " +
                  esc(s.window_stats?.runs_successful ?? 0) +
                  "/" +
                  esc(s.window_stats?.runs_total ?? 0) +
                  "회 성공") +
              "</li>",
          )
          .join("") +
        '</ul><p class="hint">수집 주기와 출처는 운영자가 정해요. 마지막 성공 수집 시각으로 자료가 얼마나 최근인지 확인하세요.</p>';
    } catch (error) {
      body.innerHTML = errorBlock(error, "status");
      $("live-home-kpis").innerHTML = errorBlock(error, "status");
    }
  }

  // ---- search
  const searchErrorTitle = $("search-error").querySelector("h2").textContent;
  function searchError(title, message, retry) {
    $("search-loading").hidden = true;
    $("search-error").hidden = false;
    $("search-error").querySelector("h2").textContent = title;
    const retryButton = $("search-error").querySelector("[data-search-retry]");
    if (retryButton) retryButton.hidden = !retry;
    let detail = $("search-error").querySelector(".live-error-detail");
    if (!detail) {
      detail = document.createElement("p");
      detail.className = "live-error-detail";
      $("search-error").querySelector("h2").after(detail);
    }
    detail.textContent = message;
  }
  async function search(raw) {
    const seq = ++state.searchSeq;
    $("search-loading").hidden = false;
    $("search-error").hidden = true;
    $("search-results").hidden = true;
    $("search-empty").hidden = true;
    const checked = core.searchQuery(raw),
      query = checked.query; // FE-P1-05: checked here, never sent to the API as 120 characters
    if (!checked.ok) {
      searchError(
        "검색어가 너무 길어요",
        checked.message + " 지금 " + Array.from(query).length + "자예요.",
        false,
      );
      return;
    }
    state.searchQuery = query;
    state.searchItems = [];
    state.searchCursor = null;
    await searchPage(seq, query, null);
  }
  // FE-P2-06: the count is the server's total; when it is larger than one page, "더 보기" follows next_cursor (nothing is hidden silently)
  const resultRow = (f) =>
    '<button class="search-result" data-open-detail="' +
    esc(f.food_id) +
    '"><span class="menu-initial" aria-hidden="true">' +
    esc(plainName(f.canonical_name).slice(0, 1)) +
    "</span><span><strong>" +
    esc(f.canonical_name) +
    "</strong><small>" +
    esc(kindText(f.entity_kind)) +
    (f.match ? " · " + esc(f.match.matched_text || "") : "") +
    "</small></span>" +
    '<svg class="icon"><use href="#i-next"></use></svg></button>';
  async function searchPage(seq, query, cursor) {
    try {
      const qs = new URLSearchParams({ limit: "50" });
      if (query) qs.set("q", query);
      if (cursor) qs.set("cursor", cursor);
      const body = await get("/api/v1/foods?" + qs);
      if (seq !== state.searchSeq) return;
      const items = body.data.items;
      items.forEach(register);
      state.searchItems = state.searchItems.concat(items);
      state.searchCursor = body.page?.next_cursor || null;
      const total = body.page?.total_items ?? state.searchItems.length;
      $("search-loading").hidden = true;
      $("search-results").hidden = false;
      $("search-count").textContent =
        (query ? "“" + query + "” 검색 결과 " : "승인된 음식 ") +
        total +
        "개" +
        (state.searchItems.length < total
          ? " 중 " + state.searchItems.length + "개 표시"
          : "");
      $("search-result-list").innerHTML =
        state.searchItems.map(resultRow).join("") +
        (state.searchCursor
          ? '<button type="button" class="secondary-button live-more" id="live-search-more">검색 결과 더 보기</button>'
          : "");
      if ($("live-search-more"))
        $("live-search-more").onclick = (e) => {
          e.target.disabled = true;
          e.target.textContent = "불러오는 중…";
          searchPage(seq, query, state.searchCursor);
        };
      $("search-empty").hidden = state.searchItems.length !== 0;
      $("search-empty-query").textContent = query;
    } catch (error) {
      if (seq !== state.searchSeq) return;
      searchError(searchErrorTitle, error.message, true);
    }
  }

  // ---- detail
  function placeholder(id, name) {
    app.registerMenu(id, {
      name: name || "불러오는 중…",
      photo: "",
      description: "",
      keywords: "",
    });
  }
  const TABS = [
    ["interest", "최근 동향"],
    ["trend-long", "장기 추세"],
    ["products", "시장 제품화"],
    ["relations", "연관 관계"],
    ["checks", "확인할 것"],
  ];
  const head = (title, icon, extra = "") =>
    '<div class="section-head"><div class="section-title"><span class="round-icon" aria-hidden="true"><svg class="icon"><use href="#i-' +
    icon +
    '"></use></svg></span><h2>' +
    title +
    "</h2></div>" +
    extra +
    "</div>";
  const NAVER_PERIODS = {
    "7d": "7일",
    "30d": "30일",
    "90d": "90일",
    "180d": "180일",
    "365d": "1년",
  };
  const selectHtml = (id, label, options, selected) =>
    '<label class="live-period"><span class="sr-only">' +
    label +
    '</span><select id="' +
    id +
    '" aria-label="' +
    label +
    '">' +
    Object.entries(options)
      .map(
        ([k, v]) =>
          '<option value="' +
          k +
          '"' +
          (k === selected ? " selected" : "") +
          ">" +
          v +
          "</option>",
      )
      .join("") +
    "</select></label>";
  function renderDetail(id) {
    if (CANDIDATE_ID.test(id)) {
      renderCandidate(id);
      return;
    }
    $("phone-detail").classList.remove("is-candidate");
    state.compareSet.clear();
    const seq = ++state.detailSeq;
    state.detail = {
      id,
      food: null,
      timeline: null,
      metrics: null,
      supply: null,
      insights: null,
      meta: null,
    };
    // FE-P1-09: name, one mode line (Mock badge kept), then the latest value of each source; aliases folded, sources in the sheet
    document.querySelector("#phone-detail .menu-heading").innerHTML =
      '<div class="eyebrow" id="live-kind">음식</div><h1 id="detail-menu-name">' +
      esc(app.menuName(id)) +
      '</h1><p class="live-mode" id="live-detail-mode">불러오는 중…</p><div class="live-summary" id="live-summary" aria-live="polite"><p class="loading-caption">최근 관측을 불러오는 중…</p></div>' +
      '<details class="live-aliases-wrap"><summary id="live-aliases-summary">검색 별칭</summary><p class="live-aliases" id="live-aliases"></p></details>' +
      "<!-- slot for feat/trend-upgrade (mz-6b): score breakdown. Stays hidden until that branch fills it. -->" +
      '<section class="trend-slot" id="slot-score-breakdown" data-slot="score-breakdown" hidden></section>';
    const tabsEl = document.querySelector("#phone-detail .section-tabs");
    tabsEl.innerHTML = TABS.map(
      ([anchor, label], idx) =>
        '<a href="#' +
        anchor +
        '" data-anchor="' +
        anchor +
        '" class="' +
        (idx === 0 ? "current" : "") +
        '">' +
        label +
        "</a>",
    ).join("");
    $("interest").innerHTML =
      head(
        "\ucd5c\uadfc \ub3d9\ud5a5",
        "doc",
        selectHtml("live-period", "\uae30\uac04", PERIODS, state.period),
      ) +
      '<p class="hint">\ud655\uc778\ub41c \uace0\uc720 \ucf58\ud150\uce20 \uc218\uc774\uba70 \ud310\ub9e4\ub7c9\uc774 \uc544\ub2c8\uc5d0\uc694. (0: 0\uac74, \u2014: \ubbf8\uad00\uce21)</p>' +
      '<div id="live-kpis" aria-live="polite"></div><div id="live-observations" aria-live="polite"><p class="loading-caption">\uad00\uce21 \uae30\ub85d\uc744 \ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div>' +
      '<div id="live-ig-block"><h3 class="live-sub">Instagram \uac8c\uc2dc\ubb3c \ud2b9\uc131 <small>\ucd5c\uadfc 30\uc77c</small></h3><div id="live-ig-insights" aria-live="polite"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></div>' +
      '<section class="product-section" id="live-videos"><h3 class="live-sub">\ucd5c\uadfc YouTube \uc601\uc0c1</h3>' +
      '<p class="hint">\uc74c\uc2dd \uc774\ub984\uc73c\ub85c \uac80\uc0c9\ub41c \uc601\uc0c1\uc774\uc5d0\uc694.</p><div id="live-videos-body"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></section>' +
      '<button class="source-link" data-source="" style="width:100%"><span><svg class="icon tiny"><use href="#i-info"></use></svg>\uc790\ub8cc \ucd9c\ucc98 \u00b7 \uc870\ud68c \uc870\uac74</span><svg class="icon"><use href="#i-next"></use></svg></button>';
    $("products").innerHTML =
      head(
        '\uc2dc\uc7a5 \uc81c\ud488\ud654 <span class="count" id="product-count"></span>',
        "box",
        '<button type="button" id="live-compare-btn" disabled>\ub450 \uc81c\ud488 \ube44\uad50 (0/2)<svg class="icon tiny"><use href="#i-next"></use></svg></button>',
      ) +
      '<p class="hint">\ud310\ub9e4\ub7c9\u00b7\uc0dd\uc0b0\ub7c9\uc774 \uc544\ub2cc \uc2dd\uc57d\ucc98 \uc2e0\uace0 \uc81c\ud488\uc774\uc5d0\uc694. \ucd5c\ub300 2\uac1c\ub97c \ub2f4\uc544 \ube44\uad50\ud560 \uc218 \uc788\uc5b4\uc694.</p>' +
      '<div id="live-compare-bar" class="live-compare-bar" hidden></div>' +
      '<div id="live-supply" aria-live="polite"><p class="loading-caption">\uacf5\uacf5\ub370\uc774\ud130\ub97c \ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div>';
    $("live-period").onchange = (e) => {
      state.period = e.target.value;
      loadObservations(id, ++state.detailSeq);
    };
    ["live-extra", "live-relations"].forEach((x) =>
      document.getElementById(x)?.remove(),
    );
    $("interest").nextElementSibling.insertAdjacentHTML(
      "afterend",
      '<div id="live-extra"><section class="evidence" id="trend-long">' +
        head("\uc7a5\uae30 \ucd94\uc138", "doc") +
        '<p class="hint">\uac01 \uc870\ud68c\ubcc4 \uc0c1\ub300\uac12(\ucd5c\ub313\uac12=100) \uae30\uc900\uc774\uba70 \uc11c\ub85c \ud569\uc0b0\ud558\uc9c0 \uc54a\uc544\uc694.</p>' +
        '<section class="product-section" id="live-naver"><h3 class="live-sub">NAVER \uac80\uc0c9\uc5b4 \ud2b8\ub80c\ub4dc</h3>' +
        '<p class="hint">\uc870\ud68c \ubc84\ud2bc\uc744 \ub204\ub97c \ub54c\ub9cc \uc2e4\uc2dc\uac04 \uc0c1\ub300\uac12\uc744 \ubd88\ub7ec\uc640\uc694.</p>' +
        '<div class="data-controls live-naver-controls">' +
        selectHtml("live-naver-period", "\uae30\uac04", NAVER_PERIODS, "30d") +
        selectHtml(
          "live-naver-device",
          "\uae30\uae30",
          { "": "\ubaa8\ub4e0 \uae30\uae30", pc: "PC", mo: "\ubaa8\ubc14\uc77c" },
          "",
        ) +
        selectHtml(
          "live-naver-gender",
          "\uc131\ubcc4",
          { "": "\ubaa8\ub4e0 \uc131\ubcc4", f: "\uc5ec\uc131", m: "\ub0a8\uc131" },
          "",
        ) +
        selectHtml(
          "live-naver-age",
          "\uc5f0\ub839",
          {
            "": "\ubaa8\ub4e0 \uc5f0\ub839",
            "10s": "13~18\uc138",
            "20s": "19~29\uc138",
            "30s": "30\ub300",
            "40s": "40\ub300",
            "50s": "50\ub300",
            "60s": "60\uc138+",
          },
          "",
        ) +
        '<button type="button" id="live-naver-go" class="secondary-button">\uc870\ud68c\ud558\uae30</button></div><div id="live-naver-body"></div></section>' +
        '<section class="product-section" id="live-gt"><h3 class="live-sub">Google \ud2b8\ub80c\ub4dc \ubd84\uc11d<br><small>\uc870\ud68c \ud55c \uac74\uc529 \ubd84\uc11d</small></h3><div id="live-gt-body" aria-live="polite"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></section>' +
        '<section class="product-section" id="live-explore"><h3 class="live-sub">Google \ud2b8\ub80c\ub4dc Explore</h3><div id="live-explore-body" aria-live="polite"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div></section>' +
        '<section class="trend-slot" id="slot-lifecycle" data-slot="lifecycle" hidden></section><section class="trend-slot" id="slot-backfilled-interest" data-slot="backfilled-search-interest" hidden></section>' +
        '</section><div class="section-divider"></div></div>',
    );
    $("products").nextElementSibling.insertAdjacentHTML(
      "afterend",
      '<div id="live-relations"><section class="evidence" id="relations">' +
        head("\uc5f0\uad00 \uad00\uacc4", "search") +
        '<p class="hint">\ud568\uaed8 \uc4f0\uc778 \ud574\uc2dc\ud0dc\uadf8\uc640 \uc6d0\uc7ac\ub8cc \uc5f0\uacb0 \uae30\ub85d\uc774\uc5d0\uc694.</p>' +
        '<h3 class="live-sub">\ud568\uaed8 \uc4f0\uc778 \uc74c\uc2dd \ud574\uc2dc\ud0dc\uadf8 <small>Instagram \u00b7 \ucd5c\uadfc 30\uc77c</small></h3><div id="live-cotags" aria-live="polite"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div>' +
        '<h3 class="live-sub">\uc6d0\uc7ac\ub8cc \uc5f0\uacb0 <small>\uc2dd\uc57d\ucc98 \u00b7 \uac19\uc740 \uc81c\ud488 \uae30\uc7ac</small></h3><div id="live-ingredient-net" aria-live="polite"><p class="loading-caption">\ubd88\ub7ec\uc624\ub294 \uc911\u2026</p></div>' +
        '</section><div class="section-divider"></div></div>',
    );
    const applyDetailTab = (anchor) => {
      const panels = {
        interest: [$("interest")],
        "trend-long": [$("live-extra")],
        products: [$("products")],
        relations: [$("live-relations")],
        checks: [$("checks")],
      };
      tabsEl.querySelectorAll("[data-anchor]").forEach((a) => {
        a.classList.toggle("current", a.dataset.anchor === anchor);
      });
      Object.entries(panels).forEach(([k, els]) => {
        els.forEach((el) => {
          if (el) el.hidden = k !== anchor;
        });
      });
    };
    if (!tabsEl.dataset.panelBound) {
      tabsEl.dataset.panelBound = "1";
      tabsEl.addEventListener(
        "click",
        (e) => {
          const link = e.target.closest("[data-anchor]");
          if (!link) return;
          e.preventDefault();
          e.stopImmediatePropagation();
          applyDetailTab(link.dataset.anchor);
        },
        true,
      );
    }
    applyDetailTab("interest");
    requestAnimationFrame(() => {
      if (seq === state.detailSeq && state.detail.id === id) applyDetailTab("interest");
    });
    $("live-naver-go").onclick = () => loadNaver(id);
    loadVideos(id);
    loadFood(id, seq);
    loadObservations(id, seq);
    loadSupply(id, seq);
    loadInsights(id);
    loadSearchTrends(id);
    loadExplore(id);
    loadTrend(id, seq);
  }
  const current = (id, seq) =>
    seq === state.detailSeq && state.detail.id === id;
  async function loadFood(id, seq) {
    try {
      const body = await get("/api/v1/foods/" + encodeURIComponent(id));
      if (state.detail.id !== id) return; // another menu was opened meanwhile
      const food = body.data;
      if (food.food_id !== id) {
        // merged ID: the API answers with the target food; show and route to it
        register({ ...food, aliases: food.aliases.map((a) => a.text) });
        app.openDetail(food.food_id, { preserveOrigin: true });
        return;
      }
      register({ ...food, aliases: food.aliases.map((a) => a.text) });
      state.detail.food = food;
      state.detail.meta = body.meta;
      $("detail-menu-name").textContent = food.canonical_name;
      $("live-kind").textContent = kindText(food.entity_kind);
      document.querySelector("#phone-detail .menu-heading").dataset.foodId =
        food.food_id; // for tests and support; not shown
      $("live-detail-mode").innerHTML = modeBadge(body.meta);
      $("live-aliases-summary").textContent =
        "검색 별칭 " + food.aliases.length + "개";
      $("live-aliases").textContent =
        food.aliases.map((a) => a.text).join(" · ") || "없음";
      if (state.detail.timeline) renderSummary(id);
      app.renderGlobal();
    } catch (error) {
      if (state.detail.id !== id) return;
      $("live-detail-mode").innerHTML = errorBlock(error, "detail");
      if ($("live-summary")) $("live-summary").innerHTML = "";
      if (error.code === "FOOD_NOT_FOUND")
        $("detail-menu-name").textContent = "음식을 찾을 수 없어요";
    }
  }
  async function loadObservations(id, seq) {
    const box = () => $("live-observations");
    const period = state.period;
    box().innerHTML = '<p class="loading-caption">관측 기록을 불러오는 중…</p>';
    const enc = encodeURIComponent(id);
    let end; // the API's today, so today's collection is included and the mock's fixed clock is respected
    try {
      if (!state.meta) await get("/api/v1/health");
      end = core.serverToday(state.meta);
    } catch (error) {
      if (current(id, seq) && box())
        box().innerHTML = errorBlock(error, "observations");
      return;
    }
    const [timeline, metrics] = await Promise.allSettled([
      get(
        "/api/v1/foods/" +
          enc +
          "/timeline?" +
          new URLSearchParams({
            period,
            granularity: period === "90d" ? "week" : "day",
            end_date: end,
          }),
      ),
      get(
        "/api/v1/foods/" + enc + "/metrics?" + new URLSearchParams({ period }),
      ),
    ]);
    if (!current(id, seq) || !box()) return;
    if (timeline.status === "rejected") {
      box().innerHTML = errorBlock(timeline.reason, "observations");
      return;
    }
    state.detail.timeline = timeline.value;
    state.detail.metrics =
      metrics.status === "fulfilled" ? metrics.value : null;
    const data = timeline.value.data;
    const metricBy = {};
    (state.detail.metrics?.data.sources || []).forEach((s) => {
      metricBy[s.source_code] = s;
    });
    const igBlock = $("live-ig-block");
    if (igBlock && box().contains(igBlock)) $("interest").insertBefore(igBlock, box().nextSibling);
    box().innerHTML =
      '<p class="live-mode">' +
      esc(data.period.start_date) +
      " ~ " +
      esc(data.period.end_date) +
      " · 한국 시간 기준</p>" +
      (metrics.status === "rejected"
        ? '<p class="data-error">기간 통계를 불러오지 못했어요: ' +
          esc(metrics.reason.message) +
          "</p>"
        : "") +
      data.series
        .map((series) => sourceCard(series, metricBy[series.source_code]))
        .join("");
    const cards = [...box().querySelectorAll(".live-source-card")];
    const ytCard = cards.find((el) => el.querySelector("h3")?.textContent.trim() === "YouTube");
    const nvCard = cards.find((el) => el.querySelector("h3")?.textContent.trim().startsWith("NAVER"));
    if (ytCard && nvCard && ytCard.compareDocumentPosition(nvCard) & Node.DOCUMENT_POSITION_FOLLOWING) {
      ytCard.insertAdjacentElement("beforebegin", nvCard);
    }
    if (igBlock) {
      const igCard = cards.find(
        (el) => el.querySelector("h3")?.textContent.trim() === "Instagram",
      );
      if (igCard) igCard.insertAdjacentElement("afterend", igBlock);
    }
    renderSummary(id);
    renderKpis(id);
  }
  // 최근 동향 KPI row: one tile per source (never summed): the period's distinct items, the change, and the daily line
  function renderKpis(id) {
    const d = state.detail,
      box = $("live-kpis");
    if (d.id !== id || !box || !d.timeline) return;
    const metricBy = {};
    (d.metrics?.data.sources || []).forEach((s) => {
      metricBy[s.source_code] = s;
    });
    const list = d.timeline.data.series
      .filter((s) => s.availability === "INCLUDED")
      .map((s) => {
        const metric = metricBy[s.source_code]?.metrics?.[0],
          view = metric ? core.metricView(metric) : null;
        return viz.tile({
          label: s.source_name + " · " + PERIODS[state.period].split(" ")[0],
          value: view ? view.label : "—",
          unit: view && view.value !== null ? s.metric.item_label : "",
          sub: view ? view.change : "기간 통계를 불러오지 못했어요",
          spark: s.points.map((p) => core.pointValue(p)),
          sparkLabel:
            s.source_name +
            " " +
            PERIODS[state.period] +
            " 추이. 끊긴 곳은 미관측",
        });
      });
    box.innerHTML = list.length ? viz.tiles(list) : "";
  }
  // FE-P1-09: first-screen summary. Each source on its own line (never summed): its latest observed point in this period.
  function renderSummary(id) {
    const d = state.detail,
      box = $("live-summary");
    if (d.id !== id || !box) return;
    const rows = (d.timeline?.data.series || []).map((s) => {
      if (s.availability !== "INCLUDED")
        return (
          '<li class="is-off" title="' +
          esc(availabilityText(s)) +
          '"><span>' +
          esc(s.source_name) +
          "</span><strong>제공 안 함</strong></li>"
        );
      const seen = s.points.filter((p) => core.pointValue(p) !== null),
        last = seen[seen.length - 1];
      return (
        "<li><span>" +
        esc(s.source_name) +
        "</span>" +
        (last
          ? "<strong>" +
            esc(s.metric.item_label) +
            " " +
            esc(core.pointValue(last)) +
            (last.coverage === "COMPLETE" ? "건" : "건 이상") +
            "</strong><small>" +
            esc(last.start_date.slice(5).replace("-", "/")) +
            " 관측" +
            (last.complete ? "" : " · 진행 중") +
            "</small>"
          : "<strong>미관측</strong><small>" +
            esc(PERIODS[state.period]) +
            " 동안 관측 없음</small>") +
        "</li>"
      );
    });
    // final spec F07 (2026-12-11): how long the service has followed this food (registration as an approved food)
    const days = d.food?.created_at
      ? kstDays(d.food.created_at, state.meta?.generated_at)
      : null;
    if (days !== null)
      rows.unshift(
        "<li><span>추적 기간</span><strong>" +
          (days + 1) +
          "일째</strong><small>" +
          esc(dayText(d.food.created_at)) +
          " 승인 음식으로 등록</small></li>",
      );
    const sv = d.supply?.view;
    if (sv)
      rows.push(
        "<li><span>공공데이터 신고 제품</span>" +
          (sv.collected
            ? "<strong>" +
              esc(sv.counts.products) +
              (sv.capped ? "건 이상" : "건") +
              "</strong><small>판매량 아님</small>"
            : "<strong>조회 전</strong><small>0건과 다름</small>") +
          "</li>",
      );
    box.innerHTML = rows.length
      ? '<p class="live-summary-title">출처별 최근 관측 요약</p><ul class="live-summary-list">' +
        rows.join("") +
        "</ul>"
      : "";
  }
  function sourceCard(series, metricSource) {
    let html =
      '<article class="live-source-card"><header><h3>' +
      esc(series.source_name) +
      "</h3>";
    if (series.availability !== "INCLUDED")
      return (
        html +
        '<span class="source-mode">제공 안 함</span></header><p class="hint" title="' +
        esc(series.availability) +
        '">' +
        esc(availabilityText(series)) +
        "</p></article>"
      );
    const metric = metricSource?.metrics?.[0];
    const view = metric ? core.metricView(metric) : null;
    html +=
      '<span class="source-mode">' +
      esc(series.metric.item_label) +
      "</span></header>";
    if (view)
      html +=
        '<p class="live-metric"><strong>' +
        esc(view.label) +
        "</strong> \uae30\uac04 \uc804\uccb4 \uace0\uc720 " +
        esc(series.metric.item_label) +
        '<br><small title="' +
        esc(view.changeRaw) +
        '">' +
        esc(view.coverageLabel) +
        (view.observedDays != null
          ? " \u00b7 \uad00\uce21\uc77c " + esc(view.observedDays)
          : "") +
        "<br>" +
        esc(view.change) +
        "</small></p>";
    const points = series.points,
      weekly = state.period === "90d";
    html += core.chartHtml(
      points.map((p) => {
        const v = core.pointValue(p),
          day = p.start_date.slice(5);
        const amount =
          v === null
            ? core.pointLabel(p)
            : v + (p.coverage === "COMPLETE" || v === 0 ? "건" : "건 이상");
        return {
          date: day,
          full: weekly ? p.start_date + " ~ " + p.end_date : p.start_date,
          value: v,
          text: core.pointLabel(p),
          progress: p.complete === false,
          tip:
            (weekly ? day + " 주" : day) +
            " · " +
            amount +
            (p.complete === false ? " (진행 중)" : "") +
            (v !== null && p.coverage !== "COMPLETE" && v !== 0
              ? " · " + coverageText(p.coverage)
              : ""),
        };
      }),
      {
        label:
          series.source_name +
          " " +
          PERIODS[state.period] +
          " 관측 막대그래프. 값이 없는 칸은 미관측",
      },
    );
    const missing = points.filter((p) => core.pointValue(p) === null).length;
    const footParts = [];
    if (missing > 0) footParts.push("\ubbf8\uad00\uce21 " + missing + "\uce78");
    if (metricSource?.last_observed_at)
      footParts.push("\ub9c8\uc9c0\ub9c9 \uad00\uce21 " + esc(when(metricSource.last_observed_at)));
    return (
      html +
      (footParts.length ? '<p class="hint">' + footParts.join(" \u00b7 ") + "</p>" : "") +
      "</article>"
    );
  }
  // FS-ORACLE-1: a reported product's C002 ingredients from the server DB, loaded when its sheet opens (one request, then cached).
  const REPORT_NO = /^[0-9]{1,20}$/;
  function ingredientsText(data) {
    if (!data.ingredients.length)
      return "식품안전나라 원재료(C002) 행이 없는 제품이에요. 원재료가 없다는 뜻이 아니라 제공되지 않은 거예요.";
    return (
      data.ingredients.map((x) => x.label).join(", ") +
      " (식품안전나라 C002 원재료 " +
      data.ingredients.length +
      "개, 표시 순서)"
    );
  }
  async function loadProductIngredients(key, entry) {
    state.openProduct = key;
    if (
      !REPORT_NO.test(entry.report_no || "") ||
      state.ingredients.has(entry.report_no)
    )
      return;
    let text;
    try {
      text = ingredientsText(
        (await get("/api/v1/public-data/products/" + entry.report_no)).data,
      );
      state.ingredients.set(entry.report_no, text);
    } catch (error) {
      const reason = error.reason || "";
      text =
        error.code === "PRODUCT_NOT_FOUND"
          ? "이 제품은 서버의 식품안전나라 DB에 아직 없어요(다음 수집 뒤 다시 확인)."
          : /^public_data_not_(ready|configured)$/.test(reason)
            ? "서버의 식품안전나라 DB가 아직 준비되지 않아 제품별 원재료를 보여줄 수 없어요."
            : "제품별 원재료를 불러오지 못했어요 · " + error.message;
    }
    entry.ingredients = text;
    const field = $("product-ingredients");
    if (
      state.openProduct === key &&
      field &&
      $("product-name")?.textContent === (entry.name || "미기재")
    )
      field.textContent = text;
  }
  // 품목보고번호(report_no) 기준 기본 스펙 + 식약처 원재료(C002) 조회 및 캐시
  async function fetchProductSpec(item) {
    const rno = item.report_no;
    if (!REPORT_NO.test(rno || "")) {
      return {
        ...item,
        ingredientsList: [],
        c002Status: "MISSING_REPORT_NO",
        c002Note:
          "품목보고번호가 없는 기록이라 식약처 원재료(C002)를 조회할 수 없어요.",
      };
    }
    if (state.productDetails.has(rno)) return state.productDetails.get(rno);

    try {
      const res = await get(
        "/api/v1/public-data/products/" + encodeURIComponent(rno),
      );
      const d = res.data || {};
      const prod = d.product || d;
      const list = Array.isArray(d.ingredients) ? d.ingredients : [];
      const pickText = (v) =>
        v && typeof v === "object"
          ? String(v.name || v.label || v.title || v.value || "").trim()
          : String(v || "").trim();
      const spec = {
        report_no: rno,
        name: pickText(prod.name) || pickText(prod.prdlst_nm) || pickText(item.name) || "\ubbf8\uae30\uc7ac",
        maker: pickText(prod.maker) || pickText(prod.bssh_nm) || pickText(item.maker) || "\ubbf8\uae30\uc7ac",
        food_type:
          pickText(prod.food_type) || pickText(prod.prdlst_dcnm) || pickText(item.food_type) || "\ubbf8\uae30\uc7ac",
        // API fields (docs/app-api PublicDataProductDetail): reported_on = 품목제조 보고일, last_updated_on = 제공처 최종 수정일
        permitted_on: prod.reported_on || item.permitted_on || null,
        changed_on: prod.last_updated_on || item.changed_on || null,
        match: item.match || null,
        ingredientsList: list,
        c002Status: list.length ? "AVAILABLE" : "EMPTY",
        c002Note: list.length
          ? "식품안전나라 C002 원재료 " + list.length + "개 (표시 순서)"
          : "식품안전나라 원재료(C002) 행이 없는 제품이에요. 원재료가 없다는 뜻이 아니라 제공되지 않은 거예요.",
      };
      state.productDetails.set(rno, spec);
      state.ingredients.set(rno, ingredientsText({ ingredients: list }));
      return spec;
    } catch (error) {
      const reason = error.reason || "";
      const note =
        error.code === "PRODUCT_NOT_FOUND"
          ? "서버의 식품안전나라 DB에 아직 없는 품목보고번호예요."
          : /^public_data_not_(ready|configured)$/.test(reason)
            ? "서버의 식품안전나라 DB가 아직 준비되지 않아 원재료를 불러올 수 없어요."
            : "원재료(C002)를 불러오지 못했어요 · " + error.message;
      return {
        ...item,
        ingredientsList: [],
        c002Status: "ERROR",
        c002Note: note,
      };
    }
  }
  async function loadSupply(id, seq) {
    const box = () => $("live-supply"),
      net = () => $("live-ingredient-net"),
      entries = {};
    try {
      const body = await get(
        "/api/v1/foods/" + encodeURIComponent(id) + "/public-supply",
      );
      if (state.detail.id !== id || !box()) return;
      const view = core.supplyView(body.data);
      state.detail.supply = { view, meta: body.meta };
      const meta =
        '<dl class="live-provenance"><div><dt>제공기관</dt><dd>' +
        esc(view.provider) +
        "</dd></div><div><dt>데이터</dt><dd>" +
        esc(view.datasets.join(" · ") || "미기재") +
        " (I1250 품목제조보고, C002 원재료)</dd></div><div><dt>조회일</dt><dd>" +
        esc(view.fetchedAt ? when(view.fetchedAt) : "조회 전") +
        "</dd></div><div><dt>데이터 모드</dt><dd>" +
        esc(view.originLabel) +
        "</dd></div></dl>";
      const notes = view.notes.length
        ? '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' +
          view.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
          "</ul></details>"
        : "";
      if (!view.collected) {
        $("product-count").textContent = "";
        renderSummary(id);
        box().innerHTML =
          '<p class="empty-data">' +
          esc(view.summary) +
          "</p>" +
          meta +
          '<p class="hint">공공데이터 조회는 운영자가 승인해 실행해요. 이 화면은 저장된 기록만 읽어요.</p>' +
          notes;
        if (net())
          net().innerHTML =
            '<p class="empty-data">공공데이터를 아직 조회하지 않아 원재료 연결이 없어요.</p>';
        return;
      }
      const c = view.counts;
      renderSummary(id);
      $("product-count").textContent = String(c.products); // total reported products; the list below shows only the latest few
      box().innerHTML =
        '<p class="supply-count"><strong>' +
        esc(viz.fmt(c.products)) +
        (view.capped ? "\uac74 \uc774\uc0c1" : "\uac74") +
        "</strong>" +
        (view.capped
          ? ' <small>\uc870\ud68c \uc0c1\ud55c\uc5d0 \uac78\ub824 \uc2e4\uc81c \uc2e0\uace0 \uc81c\ud488\uc740 \ub354 \ub9ce\uc744 \uc218 \uc788\uc5b4\uc694</small>'
          : "") +
        "</p>" +
        '<p class="supply-summary-meta">' +
        esc(view.summary) +
        "<br>\uc6d0\uc7ac\ub8cc \uae30\uc7ac " +
        esc(c.with_raw_materials) +
        "\uac74<br>\ud5c8\uac00(\uc2e0\uace0)\uc77c " +
        esc(view.range[0] || "?") +
        " ~ " +
        esc(view.range[1] || "?") +
        "</p>" +
        meta +
        marketHtml(view, core.serverToday(body.meta)) +
        reportsHtml(view.cumulative, view.fetchedAt) + '<h3 class="live-sub">최근 신고 제품 <small>최대 2개까지 비교 담기 가능</small></h3><div class="product-list">' +
        view.products
          .map((p, i) => {
            const rno = String(p.report_no || "").trim();
            const canCompare = REPORT_NO.test(rno);
            const checked = canCompare && state.compareSet.has(rno);
            const key = "ps:" + id + ":" + (rno || "row" + i);
            app.registerProduct(
              key,
              (entries[key] = {
                name: p.name,
                maker: p.maker,
                type: p.food_type,
                report_no: p.report_no,
                source:
                  view.provider + " I1250 · 조회 " + (view.fetchedAt || "?"),
                ingredients:
                  state.ingredients.get(rno) ||
                  (canCompare
                    ? "원재료를 불러오는 중…"
                    : "품목보고번호가 없는 기록이라 제품별 원재료를 찾을 수 없어요."),
                date:
                  (p.permitted_on || "미기재") +
                  (p.changed_on ? " · 변경 " + p.changed_on : "") +
                  " (허가·신고일, 출시일과 다를 수 있음)",
                hint:
                  "식품안전나라 I1250 품목제조보고 · 품목보고번호 " +
                  esc(rno || "미제공") +
                  "<br>조회 " +
                  esc(when(view.fetchedAt)) +
                  " · " +
                  esc(view.originLabel) +
                  "<br>신고된 제품이며 판매·구매 가능 여부를 뜻하지 않아요.",
              }),
            );
            return (
              '<div class="product-row live-product-item' +
              (checked ? " is-selected" : "") +
              '">' +
              '<button type="button" class="product-row-main" data-product="' +
              esc(key) +
              '" style="display:flex;align-items:center;gap:10px;flex:1;min-width:0;text-align:left">' +
              '<span class="product-icon"><svg class="icon"><use href="#i-box"></use></svg></span>' +
              '<span class="product-copy"><strong>' +
              esc(p.name || "제품명 미제공") +
              "</strong>" +
              "<span>" +
              esc(p.maker || "제조사 미기재") +
              " · " +
              esc(p.food_type || "유형 미기재") +
              " · " +
              (p.match === "core" ? "음식 자체·변형 후보" : "파생 제품 후보") +
              "</span>" +
              '<small style="display:block;color:var(--muted);margin-top:2px">품목보고번호 ' +
              esc(rno || "미제공") +
              (p.permitted_on ? " · 보고일 " + esc(p.permitted_on) : "") +
              "</small></span></button>" +
              '<label class="compare-pick" data-can-pick="' + (canCompare ? "1" : "0") + '" style="display:inline-flex;align-items:center;gap:4px;font-size:12px;white-space:nowrap;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--base);cursor:pointer">' +
              '<input type="checkbox" data-pick-compare="' +
              esc(rno) +
              '"' +
              (checked ? " checked" : "") +
              (!canCompare ? " disabled" : "") +
              ">" +
              "<span>" +
              (canCompare ? "비교 담기" : "번호 없음") +
              "</span></label></div>"
            );
          })
          .join("") +
        "</div>" +
        notes;

      const syncCompareUI = () => {
        const picked = view.products.filter(
          (p) => p.report_no && state.compareSet.has(String(p.report_no).trim()),
        );
        const btn = $("live-compare-btn");
        const bar = $("live-compare-bar");
        const full = picked.length >= 2;
        box().querySelectorAll("[data-pick-compare]").forEach((cb) => {
          const wrap = cb.closest("[data-can-pick]");
          const allowed = !wrap || wrap.dataset.canPick === "1";
          cb.disabled = !allowed || (full && !cb.checked);
          if (wrap) {
            wrap.style.opacity = cb.disabled ? "0.45" : "1";
            wrap.style.cursor = cb.disabled ? "not-allowed" : "pointer";
          }
        });
        if (btn) {
          btn.disabled = picked.length !== 2;
          btn.innerHTML =
            "두 제품 비교 (" +
            picked.length +
            '/2)<svg class="icon tiny"><use href="#i-next"></use></svg>';
        }
        if (bar) {
          bar.hidden = picked.length === 0;
          bar.innerHTML = picked.length
            ? '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;margin:10px 0;border-radius:8px;background:var(--accent-soft);border:1px solid var(--accent-border);font-size:12px">' +
              "<span>선택됨: <strong>" +
              picked.map((x) => esc(x.name)).join("</strong> vs <strong>") +
              "</strong></span>" +
              '<span style="display:flex;gap:6px;flex-shrink:0">' +
              '<button type="button" id="live-compare-clear" style="text-decoration:underline;font-size:12px">비우기</button>' +
              (picked.length === 2
                ? '<button type="button" id="live-compare-run" style="font-weight:600;color:var(--focus);text-decoration:underline;font-size:12px">비교하기 →</button>'
                : "") +
              "</span></div>"
            : "";
          $("live-compare-clear")?.addEventListener("click", () => {
            state.compareSet.clear();
            box()
              .querySelectorAll("[data-pick-compare]")
              .forEach((cb) => {
                cb.checked = false;
                cb.closest(".live-product-item")?.classList.remove(
                  "is-selected",
                );
              });
            syncCompareUI();
          });
          $("live-compare-run")?.addEventListener("click", () =>
            openLiveComparison(id, view, picked),
          );
        }
      };

      box()
        .querySelector(".product-list")
        ?.addEventListener("change", (e) => {
          const cb = e.target.closest("[data-pick-compare]");
          if (!cb) return;
          const rno = String(cb.dataset.pickCompare || "").trim();
          if (cb.checked) {
            if (state.compareSet.size >= 2) {
              cb.checked = false;
              app.notifyDetail?.("비교 후보는 최대 2개까지 선택할 수 있어요.");
              return;
            }
            state.compareSet.add(rno);
          } else {
            state.compareSet.delete(rno);
          }
          cb.closest(".live-product-item")?.classList.toggle(
            "is-selected",
            cb.checked,
          );
          syncCompareUI();
        });

      box()
        .querySelector(".product-list")
        ?.addEventListener("click", (e) => {
          if (e.target.closest(".compare-pick")) return;
          const key = e.target.closest("[data-product]")?.dataset.product;
          if (key && entries[key]) loadProductIngredients(key, entries[key]);
        });

      $("live-compare-btn")?.addEventListener("click", () => {
        const picked = view.products.filter(
          (p) => p.report_no && state.compareSet.has(String(p.report_no).trim()),
        );
        if (picked.length === 2) openLiveComparison(id, view, picked);
      });
      syncCompareUI();
      if (net()) net().innerHTML = ingredientHtml(view);
    } catch (error) {
      if (state.detail.id !== id || !box()) return;
      $("product-count").textContent = "";
      box().innerHTML = errorBlock(error, "supply");
      if (net()) net().innerHTML = errorBlock(error, null);
    }
  }
  async function openLiveComparison(foodId, view, picked) {
    if (picked.length !== 2) return;
    // 1) 조회 중 상태 즉시 표시
    app.compareSheet(
      "두 제품 비교 · 원재료(C002) 대조",
      '<p class="comparison-origin">품목보고번호(report_no) 기준으로 식약처 원재료(C002)를 조회하고 있어요…</p>',
    );

    // 2) 선택된 두 제품의 품목보고번호로 C002 원재료 및 상세 스펙 동시 조회
    const specs = await Promise.all(
      picked.map((item) => fetchProductSpec(item)),
    );

    const formatDates = (s) => {
      const reg = s.permitted_on ? "보고일 " + s.permitted_on : "보고일 미기재";
      const chg = s.changed_on ? "변경일 " + s.changed_on : "변경일 미기재";
      return reg + "\n" + chg;
    };

    const formatIngredients = (s) => {
      if (!s.ingredientsList.length) {
        return (
          '<span style="color:var(--muted)">' + esc(s.c002Note) + "</span>"
        );
      }
      return (
        '<ol style="margin:0;padding-left:16px;font-size:12px;line-height:1.5">' +
        s.ingredientsList
          .map((ing) => "<li>" + esc(ing.label) + "</li>")
          .join("") +
        '</ol><small style="display:block;color:var(--muted);margin-top:6px">' +
        esc(s.c002Note) +
        "</small>"
      );
    };

    const rows = [
      ["품목보고번호", specs.map((s) => esc(s.report_no || "미기재"))],
      ["제조업체", specs.map((s) => esc(s.maker || "미기재"))],
      ["식품유형", specs.map((s) => esc(s.food_type || "미기재"))],
      [
        "보고일 · 변경일",
        specs.map((s) => esc(formatDates(s)).replace(/\n/g, "<br>")),
      ],
      ["\uc2dd\uc57d\ucc98 \uc6d0\uc7ac\ub8cc", specs.map((s) => formatIngredients(s))],
    ];

    const tableHtml =
      '<p class="comparison-origin">' +
      esc(view.provider) +
      "<br>\uc870\ud68c\uc77c " +
      esc(view.fetchedAt ? when(view.fetchedAt) : "\ubbf8\uae30\uc7ac") +
      "<br>" +
      esc(view.originLabel) +
      "</p>" +
      '<table class="product-matrix"><caption class="sr-only">선택한 두 제품의 기본 정보 및 원재료(C002) 대조</caption>' +
      '<thead><tr><th scope="col">항목</th>' +
      specs.map((s) => '<th scope="col">' + esc(s.name) + "</th>").join("") +
      "</tr></thead>" +
      "<tbody>" +
      rows
        .map(
          ([label, cols]) =>
            '<tr><th scope="row">' +
            label +
            "</th>" +
            cols.map((c) => "<td>" + c + "</td>").join("") +
            "</tr>",
        )
        .join("") +
      "</tbody>" +
      "</table>" +
      '<p style="font-size:12px;color:var(--muted);margin-top:12px">원재료(C002)는 신고된 원재료명 목록이며 배합비·조리 순서·현재 판매 여부를 보장하지 않아요.</p>' +
      '<button type="button" class="secondary-button" id="open-in-evidence-workspace" style="margin-top:12px">제품 근거 작업공간에서 이어보기 ↗</button>';

    app.compareSheet("두 제품 비교 · 원재료(C002) 대조", tableHtml);

    // 3) integration.js(#/product-evidence) 비교 화면으로도 바로 이어주기
    document
      .getElementById("open-in-evidence-workspace")
      ?.addEventListener("click", () => {
        app.closeSheets();
        const food = state.detail.food;
        window.MZDataApp?.openWithProducts(
          food
            ? {
                food_id: food.food_id,
                name: food.canonical_name,
                origin: core.modeLabel(state.detail.meta),
                evidence: null,
              }
            : null,
          {
            food: food ? food.canonical_name : app.menuName(foodId),
            source: view.provider + " (I1250 · C002)",
            fetched_at: view.fetchedAt || "",
            products: specs.map((s) => ({
              report_no: s.report_no,
              name: s.name,
              maker: s.maker,
              food_type: s.food_type,
              permitted_on: s.permitted_on || "",
              changed_on: s.changed_on || "",
              match: s.match || "core",
              raw_materials: s.ingredientsList.length
                ? s.ingredientsList.map((x) => x.label).join(", ")
                : null,
              usage: "",
            })),
          },
        );
      });
  }
  // 월별 신고 건수: one bar per calendar month up to the last reported month, a month without a report drawn as 0 (API
  // contract: monthly_permits lists reported months only; dropping the rest made the axis uneven, 8 bars for 11 months).
  // A span over 48 months shows its last 24 months: the whole history is 누적 제품화's (by year there), so the two
  // charts do not repeat one another. Fitted to the width with the latest bar labelled. The month of the lookup (KST) is
  // only counted up to that day: its bar is drawn as in progress.
  function reportsHtml(cum, fetchedAt) {
    const all = cum.monthly || [],
      t = Date.parse(fetchedAt || ""),
      open = Number.isFinite(t) ? core.kstToday(new Date(t)) : null;
    if (!all.length) return "";
    const recent = all.length > 48,
      list = recent ? all.slice(-24) : all,
      n = list.length;
    return (
      '<h3 class="live-sub">월별 신고 건수 <small>(' +
      (recent ? "최근 24개월: " : "") +
      esc(list[0].key) +
      " ~ " +
      esc(list[n - 1].key) +
      (recent ? "" : ", " + n + "개월") +
      " · 신고 없는 달은 0)</small></h3>" +
      core.chartHtml(
        list.map((p) => ({
          date: p.key.slice(2),
          full: p.key,
          value: p.added,
          text: String(p.added),
          progress: open?.slice(0, 7) === p.key,
          tip:
            p.key +
            " · 신고 " +
            p.added +
            "건" +
            (open?.slice(0, 7) === p.key
              ? " (" + Number(open.slice(8)) + "일 조회까지, 진행 중)"
              : ""),
        })),
        {
          className: "supply-months",
          label:
            "월별 신고 건수 " +
            n +
            "개월" +
            (recent ? "(마지막 신고 달까지 최근 24개월)" : "") +
            ". 신고가 없는 달은 0",
          height: 70,
        },
      ) +
      (recent
        ? '<p class="hint">' +
          esc(all[0].key.slice(0, 4)) +
          "년부터의 전체 흐름은 위 누적 제품화에서 볼 수 있어요.</p>"
        : "")
    );
  }
  // 시장 제품화: who reports, which types, still made or not, and how reports piled up. Counts of reported products only.
  function marketHtml(view, today) {
    const m = view.market,
      cum = view.cumulative;
    let html = "";
    if (cum.points.length > 1) {
      const unit = cum.unit === "year" ? "연도" : "월";
      html +=
        '<h3 class="live-sub">누적 제품화 <small>허가(신고)일이 있는 제품 ' +
        esc(cum.total) +
        "건 · " +
        (cum.unit === "year" ? "연말 기준 누적" : "월말 기준 누적") +
        "</small></h3>" +
        viz.area(
          cum.points.map((p) => ({
            label: cum.unit === "year" ? p.key : p.key.slice(2),
            full: p.key,
            value: p.total,
            text: "누적 " + p.total + "건 (+" + p.added + ")",
            tip:
              p.key +
              " · 누적 " +
              p.total +
              "건 (그 " +
              (cum.unit === "year" ? "해" : "달") +
              " +" +
              p.added +
              ")",
          })),
          {
            step: true,
            label: "누적 신고 제품 수 " + cum.points.length + "개 " + unit,
            xName: unit,
            yName: "누적 신고 제품",
            tableTitle: unit + "별 누적 보기",
            className: "viz-cumulative",
          },
        ) +
        '<p class="hint">신고가 없는 ' +
        (cum.unit === "year" ? "해는" : "달은") +
        " 누적값이 그대로예요. 받은 제품 목록으로 센 값이며 판매량이 아니에요" +
        (view.capped ? " · 조회 상한에 걸려 일부만 받았어요" : "") +
        ".</p>";
    }
    if (!m)
      return (
        html +
        '<p class="hint">이 기록은 제조업체·유형·생산 상태 요약을 저장하기 전에 만들어졌어요. 다음 공공데이터 갱신 뒤에 보여요.</p>'
      );
    const p = m.production || {};
    // I1250 생산종료여부 '아니오' only says the report is not marked ended; it never proves the product is made or sold now,
    // so the screen never calls it "생산 중". The real rows are all '아니오': no split to draw, and a tile for it would only
    // repeat the product count, so the third tile shows the last 12 months of reports instead
    const split = (p.ended || 0) + (p.unknown || 0) > 0,
      recent = core.recentPermits(view.months, today);
    html += viz.tiles([
      viz.tile({
        label: "관련 신고 제품",
        value: viz.fmt(m.products),
        unit: "건",
        sub: "음식 자체·파생 후보",
      }),
      viz.tile({
        label: "제조업체",
        value: viz.fmt(m.makers.distinct),
        unit: "곳",
        sub: "상위 3곳이 신고 제품의 " + viz.pct(m.makers.top3_share),
      }),
      recent
        ? viz.tile({
            label: "최근 12개월 신고",
            value: viz.fmt(recent.products),
            unit: "건",
            sub: recent.from + " ~ " + recent.to,
          })
        : viz.tile({
            label: "생산종료 표시 없음",
            value: viz.fmt(p.active),
            unit: "건",
            sub: "'예' " + viz.fmt(p.ended) + " · 미기재 " + viz.fmt(p.unknown),
          }),
    ]);
    const top = m.makers.top || [],
      rest = m.products - top.reduce((s, x) => s + x.products, 0);
    html +=
      '<h3 class="live-sub">제조업체별 신고 제품<br><small>상위 ' +
      top.length +
      "곳" +
      (rest > 0 ? " + 기타" : "") +
      " · 신고 제품 수 기준 제조업체 집중도(HHI) " +
      esc(Number(m.makers.hhi).toFixed(3)) +
      "</small></h3>" +
      viz.treemap(
        top
          .map((x) => ({
            label: x.name,
            value: x.products,
            short: viz.pct(x.share),
            tip:
              x.name +
              " · " +
              x.products +
              "개 제품 (" +
              viz.pct(x.share) +
              ")",
          }))
          .concat(
            rest > 0
              ? [
                  {
                    label: "기타 " + (m.makers.distinct - top.length) + "곳",
                    value: rest,
                    other: true,
                    short: viz.pct(rest / m.products),
                    tip:
                      "기타 " +
                      (m.makers.distinct - top.length) +
                      "곳 · " +
                      rest +
                      "개 제품 (" +
                      viz.pct(rest / m.products) +
                      ")",
                  },
                ]
              : [],
          ),
        {
          label: "제조업체별 신고 제품 수 트리맵",
          head: ["제조업체", "신고 제품"],
        },
      ) +
      '<p class="hint">HHI는 업체마다 신고 제품 수 비율을 제곱해 더한 <strong>신고 제품 수 기준 제조업체 집중도</strong>예요. 0~1이며 1에 가까울수록 소수 업체에 신고가 몰려 있어요. 매출·생산량·판매량 기준이 아니에요.</p>' +
      '<h3 class="live-sub">식품 유형</h3>' +
      viz.bars(
        (m.food_types || []).slice(0, 8).map((t) => ({
          label: t.name,
          value: t.products,
          text: t.products + "개",
          tip:
            t.name + " · " + t.products + "개 제품 (" + viz.pct(t.share) + ")",
        })),
        { label: "식품 유형별 신고 제품 수", head: ["식품 유형", "신고 제품"] },
      ) +
      '<h3 class="live-sub">생산종료여부</h3>' +
      (!split
        ? '<p class="empty-data">받은 신고 제품 ' +
          esc(viz.fmt(p.active)) +
          "건 모두 생산종료여부가 '아니오'로 제공돼 나눠 볼 값이 없어요. '아니오'는 생산 종료로 표시되지 않았다는 뜻일 뿐, 지금 생산·판매 중임을 확인한 값이 아니에요. 생산을 끝낸 제품이 이 목록에 남는지도 확인되지 않았어요.</p>"
        : viz.bars(
            [
              {
                label: "종료 표시 없음('아니오')",
                value: p.active,
                text: viz.fmt(p.active) + "개",
                tip:
                  "생산종료여부 '아니오' · " +
                  viz.fmt(p.active) +
                  "개 제품 (지금 생산 중이라는 확인은 아님)",
              },
              {
                label: "생산 종료('예')",
                value: p.ended,
                text: viz.fmt(p.ended) + "개",
                tip: "생산종료여부 '예' · " + viz.fmt(p.ended) + "개 제품",
              },
              {
                label: "미기재",
                value: p.unknown,
                text: viz.fmt(p.unknown) + "개",
                muted: true,
                tip:
                  "미기재 · " +
                  viz.fmt(p.unknown) +
                  "개 제품 (값이 없거나 이 필드를 보관하기 전 기록)",
              },
            ],
            {
              label: "생산종료여부별 신고 제품 수",
              head: ["생산종료여부", "신고 제품"],
            },
          )) +
      (m.truncated
        ? '<p class="hint">검색어별 제공 총건수가 받은 행보다 많아 일부 제품만 집계했어요.</p>'
        : "");
    return html;
  }
  // 연관 관계 · 원재료: ingredients reported together (lines), how often each is listed, and which comes first on the label
  function ingredientHtml(view) {
    const m = view.market,
      freq = view.ingredients;
    let html = "";
    if (m && (m.ingredient_pairs || []).length) {
      const weight = {};
      freq.forEach((i) => {
        weight[i.name] = i.products;
      });
      const names = [...new Set(m.ingredient_pairs.flatMap((x) => [x.a, x.b]))];
      html +=
        viz.network(
          names.map((n) => ({
            id: n,
            label: n,
            weight:
              weight[n] ??
              m.ingredient_pairs
                .filter((x) => x.a === n || x.b === n)
                .reduce((s, x) => s + x.products, 0),
            tip:
              n +
              (weight[n] != null ? " · " + weight[n] + "개 제품에 기재" : "") +
              " · 연결 " +
              m.ingredient_pairs.filter((x) => x.a === n || x.b === n).length +
              "개",
          })),
          m.ingredient_pairs.map((x) => ({
            a: x.a,
            b: x.b,
            weight: x.products,
            text: x.products + "개 제품 (" + viz.pct(x.share) + ")",
          })),
          {
            label:
              "함께 기재된 원재료 연결 그래프. 선이 굵을수록 함께 기재된 제품이 많음",
            hint: "점을 누르면 그 원재료의 연결만 진하게 보여요.",
            head: ["원재료", "함께 기재된 원재료", "제품 수"],
          },
        ) +
        '<p class="hint">원재료를 적은 제품 ' +
        esc(m.ingredient_products) +
        "개 기준(" +
        (m.ingredient_basis === "core" ? "음식 자체 제품" : "전체 관련 제품") +
        ")이에요. 함량이 아니라 함께 적힌 횟수예요.</p>";
    } else
      html += m
        ? '<p class="empty-data">원재료를 적은 제품이 적어 함께 기재된 원재료 연결을 만들 수 없어요.</p>'
        : '<p class="empty-data">이 기록은 원재료 연결을 저장하기 전에 만들어졌어요. 다음 공공데이터 갱신 뒤에 보여요.</p>';
    if (freq.length)
      html +=
        '<h3 class="live-sub">자주 기재된 원재료 <small>(' +
        esc(view.basis) +
        ")</small></h3>" +
        viz.bars(
          freq.map((i) => ({
            label: i.name + (i.estimated ? " *" : ""),
            value: i.products,
            text: i.products + "개",
            tip:
              i.name +
              " · " +
              i.products +
              "개 제품 · " +
              i.share +
              (i.estimated ? " · 식품유형으로 추정" : ""),
          })),
          { label: "자주 기재된 원재료", head: ["원재료", "기재 제품"] },
        ) +
        '<p class="hint">\ube44\uc728\uc740 \uc6d0\uc7ac\ub8cc\ub97c \uc801\uc740 \uc81c\ud488 \uc911 \uadf8 \uc7ac\ub8cc\uac00 \uc801\ud78c \ube44\uc728\uc774\uc5d0\uc694(\ud568\ub7c9 \uc544\ub2d8).<br>* \ud45c\uc2dc\ub294 \uc2dd\ud488\uc720\ud615\uc73c\ub85c \ucd94\uc815\ud55c \uc774\ub984\uc774\uc5d0\uc694.</p>';
    if (m && (m.main_ingredients || []).length)
      html +=
        '<h3 class="live-sub">첫 번째로 적힌 원재료</h3>' +
        viz.bars(
          m.main_ingredients.map((i) => ({
            label: i.name,
            value: i.products,
            text: i.products + "개",
            tip:
              i.name +
              " · " +
              i.products +
              "개 제품에서 첫 재료 (" +
              viz.pct(i.share) +
              ")",
          })),
          { label: "첫 번째로 적힌 원재료", head: ["원재료", "제품 수"] },
        ) +
        '<p class="hint">\ubb3c\uacfc \ucca8\uac00\ubb3c\uc744 \uc81c\uc678\ud558\uace0 \uc6d0\uc7ac\ub8cc\ub294 \ub9ce\uc774 \ub123\uc740 \uc21c\uc11c\ub85c \uc801\ub294 \ud45c\uc2dc\uae30\uc900\uc5d0 \ub530\ub978 \ud574\uc11d\uc774\uc5d0\uc694. \ud568\ub7c9\uc218\uce58\ub294 \uc81c\uacf5\ud558\uc9c0 \uc54a\uc544\uc694.</p>';
    return html;
  }

  // ---- Instagram post traits (최근 동향) and food hashtags / foods used together (연관 관계): one request, confirmed posts only
  const MEDIA = {
    IMAGE: "사진",
    VIDEO: "동영상(릴스 포함)",
    CAROUSEL_ALBUM: "여러 장(캐러셀)",
  };
  const SAMPLING = {
    COMPLETE: "모든 수집 회차가 끝까지 수집됨",
    LIMITED: "일부 회차는 수집 쪽수 상한까지만 수집(표본)",
    NONE: "완료된 수집 회차 없음",
  };
  async function loadInsights(id) {
    const box = () => $("live-ig-insights"),
      rel = () => $("live-cotags");
    try {
      const body = await get(
        "/api/v1/foods/" + encodeURIComponent(id) + "/instagram-insights",
      );
      if (state.detail.id !== id || !box()) return;
      const d = body.data;
      state.detail.insights = d;
      if (d.state !== "AVAILABLE") {
        const none =
          originBadge(body) +
          '<p class="empty-data">최근 ' +
          esc(d.window.evidence_days) +
          "일 안에 이 음식으로 확인된 Instagram 게시물이 없어요. 수집 전이거나 근거 보관 기간이 지났다는 뜻이며 0건과 달라요.</p>";
        box().innerHTML = none;
        if (rel()) rel().innerHTML = none;
        return;
      }
      const w = d.window,
        t = d.posting_time,
        rows = [...t.weekday_hour].sort((a, b) => a.weekday - b.weekday);
      box().innerHTML =
        '<p class="live-mode">' +
        originBadge(body) +
        "\ud655\uc778 \uac8c\uc2dc\ubb3c " +
        esc(viz.fmt(w.posts)) +
        "\uac74<br>\uc791\uc131\uc77c " +
        esc(w.first_published_on || "?") +
        " ~ " +
        esc(w.last_published_on || "?") +
        "<br>" +
        esc(SAMPLING[d.sampling.state] || "\uc218\uc9d1 \uc0c1\ud0dc \ud655\uc778 \ud544\uc694") +
        "</p>" +
        '<h4 class="live-sub4">게시물 유형</h4>' +
        viz.bars(
          d.media_types.map((m) => ({
            label: MEDIA[m.media_type] || "기타",
            value: m.posts,
            text: viz.pct(m.share),
            tip:
              (MEDIA[m.media_type] || "기타") +
              " · " +
              viz.fmt(m.posts) +
              "건 (" +
              viz.pct(m.share) +
              ")",
          })),
          { label: "게시물 유형별 비율", head: ["유형", "게시물"] },
        ) +
        '<h4 class="live-sub4">작성 요일·시간 <small>한국 시간 · 게시물 ' +
        esc(viz.fmt(t.posts_with_time)) +
        "건</small></h4>" +
        viz.heatmap(
          rows.map((r) => ({
            label: viz.WEEKDAYS[r.weekday] || "?",
            cells: r.hours,
          })),
          {
            label: "요일과 시간대별 작성 게시물 수 히트맵",
            colLabel: (c) => c + "시",
            colTick: (c) => (c % 6 === 0 ? String(c) : ""),
            valueText: (v) => viz.fmt(v) + "건",
          },
        ) +
        viz.table(
          "요일·시간 합계 보기",
          ["구분", "게시물"],
          t.by_weekday
            .map((v, i) => [viz.WEEKDAYS[i] + "요일", viz.fmt(v) + "건"])
            .concat(t.by_hour.map((v, h) => [h + "시", viz.fmt(v) + "건"])),
        ) +
        '<p class="hint">작성 시각은 게시물이 올라온 시각이며 판매 시간이 아니에요.' +
        (d.sampling.state === "LIMITED"
          ? " 상한에 걸린 회차가 있어 일부 시간대가 덜 잡혔을 수 있어요."
          : "") +
        "</p>" +
        (d.notes.length
          ? '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' +
            d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
            "</ul></details>"
          : "");
      if (!rel()) return;
      const tags = d.co_tags;
      rel().innerHTML =
        (tags.items.length
          ? viz.bars(
              tags.items.map((x) => {
                const more =
                  (x.variants || []).length > 1
                    ? " 외 " + (x.variants.length - 1) + "개 표기"
                    : "";
                return {
                  label:
                    (x.food ? plainName(x.food.canonical_name) : "#" + x.tag) +
                    more,
                  value: x.posts,
                  text: viz.fmt(x.posts) + "건",
                  foodId: x.food?.food_id,
                  tip:
                    (x.variants || [x.tag]).map((v) => "#" + v).join(", ") +
                    " · " +
                    viz.fmt(x.posts) +
                    "건 (태그가 있는 게시물의 " +
                    viz.pct(x.share) +
                    ")" +
                    (x.food
                      ? " · 승인 음식, 표기가 달라도 게시물은 한 번만 셈"
                      : ""),
                };
              }),
              {
                label: "함께 쓰인 음식 해시태그",
                head: ["해시태그", "게시물"],
              },
            )
          : '<p class="empty-data">' +
            esc(tags.min_posts) +
            "건 이상 함께 쓰인 음식 해시태그가 없어요.</p>") +
        '<p class="hint">\uc74c\uc2dd \uc774\ub984 \ud574\uc2dc\ud0dc\uadf8\ub9cc \ubcf4\uc5ec\uc8fc\uace0, \uc6d0\ubb38 \ucea1\uc158\uc740 30\uc77c \ub4a4 \uc9c0\uc6cc\uc838\uc694.</p>' +
        '<h4 class="live-sub4">같은 게시물에서 확인된 다른 음식</h4>' +
        (d.co_foods.length
          ? viz.bars(
              d.co_foods.map((x) => ({
                label: x.food.canonical_name,
                value: x.shared_posts,
                text: viz.fmt(x.shared_posts) + "건",
                foodId: x.food.food_id,
                tip:
                  x.food.canonical_name +
                  " · 함께 확인된 게시물 " +
                  viz.fmt(x.shared_posts) +
                  "건",
              })),
              {
                label: "같은 게시물에서 확인된 음식",
                head: ["음식", "함께 확인된 게시물"],
              },
            )
          : '<p class="empty-data">같은 게시물에서 함께 확인된 다른 승인 음식이 없어요.</p>');
    } catch (error) {
      if (state.detail.id !== id) return;
      if (box()) box().innerHTML = errorBlock(error, "insights");
      if (rel()) rel().innerHTML = errorBlock(error, null);
    }
  }

  // ---- Google Trends Explore files (장기 추세): one card per file; each file is its own 0-100 scale, never joined
  const NORM = {
    RELATIVE_0_100_MAX_POINT_IN_FILE: "이 파일의 가장 높은 지점 = 100",
    RELATIVE_0_100_TOP_REGION_IN_FILE: "이 파일의 가장 높은 지역 = 100",
    TOP_RELATIVE_0_100_RISING_GROWTH_TEXT:
      "인기 = 1위 대비 상대값, 급상승 = 증가율 문구",
  };
  const EXPLORE_KIND = {
    TIME_SERIES: "관심도 변화",
    GEO: "지역별 관심도",
    RELATED_QUERIES: "관련 검색어",
    RELATED_TOPICS: "관련 주제",
  };
  const PROPERTY = {
    web: "웹 검색",
    images: "이미지 검색",
    news: "뉴스 검색",
    shopping: "Google 쇼핑",
    youtube: "YouTube 검색",
  };
  const exploreText = (v) =>
    v.value_text == null
      ? "데이터 없음"
      : v.value_text === "<1"
        ? "<1 (0보다 크고 1 미만)"
        : v.value_text;
  function exploreCard(item) {
    const q = item.query,
      ts = item.time_series;
    let html =
      '<article class="live-explore-card"><header><h4>' +
      esc(EXPLORE_KIND[item.kind] || "\uac00\uc838\uc628 \ud30c\uc77c") +
      "</h4></header>" +
      '<p class="live-mode">지역 ' +
      esc(q.geo) +
      " · " +
      esc(q.period_label) +
      " · " +
      esc(PROPERTY[q.search_property] || q.search_property) +
      " · 조회일 " +
      esc(q.retrieved_on) +
      (q.category ? " · " + esc(q.category) : "") +
      "<br>기준: " +
      esc(NORM[item.normalization] || "확인 필요") +
      "</p>";
    if (ts) {
      const tick = (at) =>
        ts.resolution === "month"
          ? at.slice(2, 7)
          : ts.resolution === "time"
            ? at.slice(5, 13).replace("T", " ") + "시"
            : at.slice(5);
      html +=
        ts.series
          .map((s) => {
            const small = s.points.filter((p) => p.value_text === "<1").length,
              blank = s.points.filter((p) => p.value_text == null).length;
            return (
              (ts.series.length > 1
                ? '<h5 class="live-sub5">' + esc(s.term) + "</h5>"
                : "") +
              viz.area(
                s.points.map((p) => ({
                  label: tick(p.at),
                  full: p.at,
                  value: p.value,
                  text: exploreText(p),
                  tip: p.at.slice(0, 10) + " · " + exploreText(p),
                })),
                {
                  max: 100,
                  maxLabel: "100",
                  label:
                    s.term +
                    " 상대 관심도 " +
                    s.points.length +
                    "개 지점, 이 파일 안 최고 = 100",
                  xName: "날짜",
                  yName: "상대값",
                  empty: "숫자로 된 값이 없어요.",
                },
              ) +
              (small || blank
                ? '<p class="hint">' +
                  (small
                    ? "“<1” " +
                      small +
                      "개 지점은 정확한 값이 없어 점을 찍지 않았어요. "
                    : "") +
                  (blank ? "빈 칸 " + blank + "개는 데이터 부족이에요." : "") +
                  "</p>"
                : "") +
              (((item.quality && item.quality.terms) || []).some(
                (t) => t.term === s.term && t.low_resolution,
              )
                ? '<p class="data-error">이 파일에서는 값이 대부분 0이나 1 미만이라 오르내림을 읽기 어려워요. 이 음식만 조회한 파일을 함께 보세요.</p>'
                : "")
            );
          })
          .join("") +
        (ts.series.length > 1
          ? '<p class="hint">같은 파일 안의 검색어끼리는 같은 기준이라 비교할 수 있어요. 다른 파일과는 비교하지 않아요.</p>'
          : "");
    } else if (item.geo) {
      html += item.geo.terms
        .map((t, k) => {
          const rows = item.geo.regions
            .map((r) => ({ r, v: r.values[k] || {} }))
            .sort((a, b) => (b.v.value ?? -1) - (a.v.value ?? -1))
            .map(({ r, v }) => ({
              label: r.region,
              value: v.value ?? 0,
              text: v.value_text == null ? "\u2014" : v.value_text,
              muted: v.value == null,
              tip: r.region + " \u00b7 " + exploreText(v),
            }));
          const opts = {
            label: t.term + " \uc9c0\uc5ed\ubcc4 \uc0c1\ub300 \uad00\uc2ec\ub3c4",
            head: ["\uc9c0\uc5ed", "\uc0c1\ub300\uac12"],
          };
          const titleHtml =
            item.geo.terms.length > 1
              ? '<h4 style="font-size:17px;font-weight:700;color:var(--ink);margin:20px 0 8px;padding-top:14px;border-top:1px solid var(--line)">' +
                esc(t.term) +
                "</h4>"
              : "";
          if (rows.length <= 3) return titleHtml + viz.bars(rows, opts);
          const btnLabel = "\uc804\uccb4 \uc9c0\uc5ed \ud655\uc778\ud558\uae30 (" + rows.length + "\uac1c)";
          return (
            titleHtml +
            viz.bars(rows.slice(0, 3), opts) +
            '<div data-extra-geo hidden>' +
            viz.bars(rows.slice(3), opts) +
            "</div>" +
            '<button type="button" class="secondary-button" style="width:100%;margin-top:8px" data-toggle-prev="' +
            esc(btnLabel) +
            '">' +
            esc(btnLabel) +
            "</button>"
          );
        })
        .join("");
    } else {
      for (const section of ["TOP", "RISING"]) {
        const rows = item.related.filter((r) => r.section === section);
        if (!rows.length) continue;
        html +=
          '<h5 class="live-sub5">' +
          (section === "TOP" ? "인기" : "급상승") +
          "</h5>" +
          (section === "TOP"
            ? viz.bars(
                rows.map((r) => ({
                  label: r.label,
                  value: r.value ?? 0,
                  text: r.value_text ?? "—",
                  tip: r.rank + "위 " + r.label + " · " + (r.value_text ?? "—"),
                })),
                {
                  label: "인기 " + EXPLORE_KIND[item.kind],
                  head: ["항목", "상대값"],
                },
              )
            : '<ol class="live-related">' +
              rows
                .map(
                  (r) =>
                    "<li>" +
                    esc(r.label) +
                    " <small>" +
                    esc(r.breakout ? "급등(Breakout)" : r.value_text || "—") +
                    "</small></li>",
                )
                .join("") +
              "</ol>");
      }
    }
    return (
      html +
      (item.note ? '<p class="hint">메모: ' + esc(item.note) + "</p>" : "") +
      "</article>"
    );
  }
  async function loadExplore(id) {
    const box = () => $("live-explore-body");
    try {
      const body = await get(
        "/api/v1/foods/" + encodeURIComponent(id) + "/trends-explore",
      );
      if (state.detail.id !== id || !box()) return;
      const d = body.data;
      const notes = d.notes.length
        ? '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' +
          d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
          "</ul></details>"
        : "";
      if (d.state !== "AVAILABLE") {
        box().innerHTML =
          originBadge(body) +
          '<p class="empty-data">이 음식에 연결해 가져온 Google 트렌드 파일이 없어요.</p><p class="hint">운영자가 Google 트렌드 Explore에서 CSV를 내려받아 관리 화면에서 가져오면 파일별로 보여요. 자동으로 조회하지 않아요.</p>' +
          notes;
        return;
      }
      box().innerHTML =
        '<p class="live-mode">' +
        originBadge(body) +
        "가져온 파일 " +
        esc(d.total_imports) +
        "개" +
        (d.items.length < d.total_imports
          ? " 중 최근 " + esc(d.items.length) + "개"
          : "") +
        " · 파일마다 따로 그려요</p>" +
        d.items.map(exploreCard).join("") +
        notes;
    } catch (error) {
      if (state.detail.id === id && box())
        box().innerHTML = errorBlock(error, "explore");
    }
  }

  // ---- Google 트렌드 분석 (GT-PIPELINE-1): GET /api/v1/foods/{id}/search-trends. Every chart reads ONE Explore request (its own
  //      0-100 scale, one normalization group); the stitched daily series is an estimate drawn apart and labelled; a comparison
  //      only places foods that were in the same request. Nothing is joined across requests here.
  const GT_TABS = [
    ["long", "장기 추세"],
    ["related", "연관 검색어"],
    ["compare", "비교"],
    ["regions", "지역"],
  ];
  const GT_METHOD = {
    MANUAL_CSV: "운영자가 가져온 파일",
    OFFICIAL_API: "Google Trends API",
    TRENDSPYG_HTTP: "자동 수집",
    DIRECT_HTTP: "자동 수집",
    BROWSER: "자동 수집",
  };
  const GT_NORM = {
    MAX_POINT_IN_REQUEST_100: "이 조회의 가장 높은 지점 = 100",
    TOP_REGION_100: "이 조회의 가장 높은 지역 = 100",
    SHARE_ACROSS_TERMS_PER_REGION:
      "지역마다 함께 조회한 검색어끼리 나눈 비중(합 100)",
    TOP_RELATIVE_100_RISING_GROWTH_TEXT:
      "인기 = 1위 대비 상대값, 급상승 = 증가율 문구",
  };
  const GT_UNIT = { DAY: "일", WEEK: "주", MONTH: "개월", HOUR: "시간" };
  const gtSigned = (v, unit = "%") =>
    typeof v === "number"
      ? (v > 0 ? "+" : "") + v.toLocaleString("ko-KR") + unit
      : "—";
  const gtNum = (v) =>
    typeof v === "number" ? viz.fmt(Math.round(v * 10) / 10) : "—"; // means to one decimal
  const gtText = (p) =>
    p.value_text == null
      ? "데이터 없음"
      : p.value_text === "<1"
        ? "<1 (0보다 크고 1 미만)"
        : p.value_text;
  const gtTick = (res, d) =>
    res === "DAY"
      ? d.slice(5)
      : res === "HOUR"
        ? d.slice(5, 13).replace("T", " ") + "시"
        : d.slice(2, 7);
  const gtName = (food, term) => plainName(food ? food.canonical_name : term);
  const gtSource = (b) =>
    '<p class="live-mode">' +
    esc(GT_METHOD[b.method] || b.method) +
    " · 조회일 " +
    esc(b.collected_on) +
    (b.period_start
      ? " · " + esc(b.period_start) + "~" + esc(b.period_end)
      : "") +
    "<br>기준: " +
    esc(GT_NORM[b.normalization] || "확인 필요") +
    (b.quality_state === "LOW_VOLUME"
      ? " · <strong>값이 작아 해석에 주의</strong>"
      : "") +
    "</p>";
  const gtLink = (food, label) =>
    food
      ? '<a href="#" data-open-detail="' +
        esc(food.food_id) +
        '">' +
        esc(label) +
        "</a>"
      : esc(label);

  function gtLong(d, period) {
    const panels = d.long_term;
    if (!panels.length)
      return (
        '<p class="empty-data">이 음식만 넣은 관심도 조회가 아직 없어요.</p>' +
        gtEstimate(d.estimate)
      );
    const p =
        panels.find((x) => x.period_code === period) ||
        panels[panels.length - 1],
      a = p.analysis,
      res = p.batch.resolution || "DAY";
    const ma = new Map((a.moving_average || []).map((m) => [m.date, m.value]));
    const unit = GT_UNIT[res] || "구간",
      peakAt = a.peak ? p.points.findIndex((x) => x.date === a.peak.date) : -1;
    const partial = p.points.filter((x) => x.partial).length,
      small = p.points.filter((x) => x.state === "BELOW_ONE").length;
    const last = a.resurgences[a.resurgences.length - 1];
    let html =
      (panels.length > 1
        ? '<div class="data-controls">' +
          selectHtml(
            "live-gt-period",
            "기간",
            Object.fromEntries(panels.map((x) => [x.period_code, x.label])),
            p.period_code,
          ) +
          "</div>"
        : "") +
      gtSource(p.batch) +
      viz.tiles([
        viz.tile({
          label: "지금 단계",
          value: a.lifecycle_label,
          sub: "관측된 모양이며 예측이 아니에요",
        }),
        viz.tile({
          label: "정점",
          value: a.peak ? viz.fmt(a.peak.value) : "—",
          sub: a.peak
            ? a.peak.date + (a.peak.value >= 100 ? " · 이 조회의 최고점" : "")
            : "값이 없어요",
        }),
        viz.tile({
          label: "최근 변화",
          value: a.recent ? gtSigned(a.recent.change_pct) : "—",
          sub: a.recent
            ? "최근 " +
              a.recent.window_points +
              unit +
              " 평균 " +
              gtNum(a.recent.recent_mean) +
              " · 그 앞 " +
              gtNum(a.recent.previous_mean)
            : "비교할 구간이 부족해요",
        }),
        viz.tile({
          label: "재유행",
          value: a.resurgences.length + "번",
          sub: last
            ? last.trough_date +
              " 저점 → " +
              last.peak_date +
              " 다시 " +
              gtNum(last.peak_value)
            : "한 번 꺼졌다 다시 오른 적이 없어요",
        }),
      ]) +
      viz.area(
        p.points.map((x) => ({
          label: gtTick(res, x.date),
          full: x.date + (x.partial ? " (진행 중)" : ""),
          value: x.value,
          text: gtText(x),
          tip:
            x.date +
            " · " +
            gtText(x) +
            (ma.get(x.date) != null
              ? " · 이동평균 " + gtNum(ma.get(x.date))
              : "") +
            (x.partial ? " · 진행 중이라 분석에서 뺌" : ""),
        })),
        {
          max: 100,
          maxLabel: "100",
          label:
            p.label +
            " 상대 관심도 " +
            p.points.length +
            "개 지점, 이 조회 안 최고 = 100",
          xName: "날짜",
          yName: "상대값",
          overlay: p.points.map((x) => ma.get(x.date) ?? null),
          mark: peakAt >= 0 ? peakAt : undefined,
          key: [
            ["line", "상대 관심도"],
            ["overlay", "이동평균(" + a.ma_window + unit + ")"],
            ["mark", "정점"],
          ],
          empty: "숫자로 된 값이 없어요.",
        },
      ) +
      (small || partial
        ? '<p class="hint">' +
          (small
            ? "“<1” " +
              small +
              "개 지점은 선에서 비워 두고 이동평균에서는 0.5로 셌어요. "
            : "") +
          (partial
            ? "마지막 " +
              partial +
              "개 지점은 아직 진행 중인 구간이라 분석에서 뺐어요."
            : "") +
          "</p>"
        : "") +
      (a.resurgences.length > 1
        ? '<details class="source-guide"><summary>재유행 ' +
          a.resurgences.length +
          "번 모두 보기</summary><ul>" +
          a.resurgences
            .map(
              (r) =>
                "<li>" +
                esc(r.trough_date) +
                " 저점 " +
                esc(gtNum(r.trough_value)) +
                " → " +
                esc(r.peak_date) +
                " " +
                esc(gtNum(r.peak_value)) +
                "</li>",
            )
            .join("") +
          "</ul></details>"
        : "");
    return html + gtEstimate(d.estimate);
  }
  function gtEstimate(e) {
    if (!e) return "";
    const m = e.metrics || {};
    return (
      '<h4 class="live-sub5">장기 일별 추정 <small>추정치 · 원본 값 아님</small></h4><p class="hint">' +
      esc(e.note) +
      "</p>" +
      viz.area(
        e.points.map((x) => ({
          label: x.date.slice(2),
          full: x.date,
          value: x.value,
          text: x.value == null ? "추정 못 함" : viz.fmt(x.value),
          tip:
            x.date +
            " · 추정 " +
            (x.value == null ? "못 함" : viz.fmt(x.value)),
        })),
        {
          label: "장기 일별 추정치 " + e.points.length + "일",
          className: "is-estimate",
          xName: "날짜",
          yName: "추정값",
          tableTitle: "추정값 전체 보기",
        },
      ) +
      '<p class="live-mode">이음 ' +
      esc(m.joins ?? "—") +
      "곳 · 이음새 흔들림 최대 " +
      esc(
        m.worst_dispersion == null
          ? "—"
          : Math.round(m.worst_dispersion * 100) + "%",
      ) +
      " · 주간 기준과 상관 " +
      esc(m.calibration_corr == null ? "—" : m.calibration_corr.toFixed(2)) +
      "</p>"
    );
  }

  function gtRelatedBlock(title, block) {
    if (!block) return "";
    let html =
      '<h4 class="live-sub5">' + esc(title) + "</h4>" + gtSource(block.batch);
    html += block.top.length
      ? viz.bars(
          block.top.map((r) => ({
            label: r.label,
            foodId: r.food?.food_id,
            value: r.value ?? 0,
            text: r.value_text ?? "—",
            tip:
              r.rank +
              "위 " +
              r.label +
              " · " +
              (r.value_text ?? "—") +
              (r.food ? " · 등록된 음식" : ""),
          })),
          { label: "인기 " + title, head: ["항목", "상대값"] },
        )
      : "";
    if (block.rising.length)
      html +=
        '<p class="live-sub5">급상승</p><ol class="live-related">' +
        block.rising
          .map(
            (r) =>
              "<li>" +
              gtLink(r.food, r.label) +
              " <small>" +
              esc(r.breakout ? "급등(Breakout)" : r.value_text || "—") +
              "</small></li>",
          )
          .join("") +
        "</ol>";
    const c = block.changes;
    if (c) {
      const sec = (s) => (s === "TOP" ? "인기" : "급상승");
      const rows = c.new
        .map(
          (x) =>
            "<li>새로 등장 · " +
            sec(x.section) +
            " " +
            x.rank +
            "위 " +
            esc(x.label) +
            "</li>",
        )
        .concat(
          c.moved.map(
            (x) =>
              "<li>순위 이동 · " +
              sec(x.section) +
              " " +
              esc(x.label) +
              " " +
              x.from +
              "위 → " +
              x.to +
              "위</li>",
          ),
        )
        .concat(
          c.dropped.map(
            (x) =>
              "<li>빠짐 · " +
              sec(x.section) +
              " " +
              esc(x.label) +
              " (전에 " +
              x.rank +
              "위)</li>",
          ),
        );
      html +=
        '<details class="source-guide"><summary>지난 조회(' +
        esc(c.compared_collected_on) +
        ") 대비 바뀐 검색어 " +
        rows.length +
        "개</summary>" +
        (rows.length
          ? "<ul>" + rows.join("") + "</ul>"
          : "<p>바뀐 항목이 없어요.</p>") +
        "</details>";
    }
    return html;
  }
  function gtRelated(d) {
    const q = d.related.queries,
      t = d.related.topics;
    if (!q && !t)
      return '<p class="empty-data">관련 검색어 조회가 아직 없어요.</p>';
    const self = d.food,
      top = Math.max(1, ...d.network.map((e) => e.via.length));
    const net = d.network.length
      ? viz.network(
          [
            {
              id: self.food_id,
              label: plainName(self.canonical_name),
              weight: top,
              tip: plainName(self.canonical_name) + " · 이 음식",
            },
          ].concat(
            d.network.map((e) => ({
              id: e.food.food_id,
              label: plainName(e.food.canonical_name),
              weight: e.via.length,
              tip:
                plainName(e.food.canonical_name) +
                " · 관련 검색어 " +
                e.via.join(", ") +
                " (" +
                e.sections
                  .map((s) => (s === "TOP" ? "인기" : "급상승"))
                  .join("·") +
                ")",
            })),
          ),
          d.network.map((e) => ({
            a: self.food_id,
            b: e.food.food_id,
            weight: e.via.length,
            text: e.via.join(", "),
          })),
          {
            label: "관련 검색어로 이어진 등록 음식",
            head: ["음식", "연결된 음식", "관련 검색어"],
            hint: "점을 누르면 어떤 검색어로 이어졌는지 보여요.",
          },
        )
      : '<p class="empty-data">관련 검색어 중 등록된 음식 이름과 같은 것이 없어요.</p>';
    return (
      gtRelatedBlock("관련 검색어", q) +
      gtRelatedBlock("관련 주제", t) +
      '<h4 class="live-sub5">연관 음식 네트워크</h4>' +
      net +
      '<p class="hint">관련 검색어는 화면에만 보여요. 새 음식 후보로 올리는 일은 운영자가 승인 절차로 따로 해요.</p>'
    );
  }

  function gtComparison(c) {
    const ms = c.members,
      named = (m) => gtName(m.food, m.term);
    const low = ms.filter((m) => m.low_volume);
    const quad = ms.filter(
      (m) => m.mean_recent != null && m.growth_pct != null,
    );
    const ranked = ms.filter((m) => m.rank && m.previous_rank);
    return (
      '<article class="live-explore-card"><header><h4>' +
      esc(c.label) +
      " · " +
      ms.length +
      "개 음식을 한 조회에</h4></header>" +
      gtSource(c.batch) +
      '<h5 class="live-sub5">최근 관심도 비중</h5>' +
      viz.treemap(
        ms.map((m) => ({
          label: named(m),
          value: m.mean_recent,
          short: m.share_pct == null ? "" : m.share_pct + "%",
          tip:
            named(m) +
            " · 최근 평균 " +
            gtNum(m.mean_recent) +
            " (" +
            (m.share_pct ?? "—") +
            "%)" +
            (m.low_volume ? " · 값이 작음" : ""),
        })),
        {
          label: c.label + " 최근 관심도 비중",
          head: ["음식", "최근 평균 (비중)"],
          empty: "최근 값이 있는 음식이 없어요.",
        },
      ) +
      '<h5 class="live-sub5">관심도 × 성장</h5>' +
      viz.quadrant(
        quad.map((m) => ({
          label: named(m),
          x: m.mean_recent,
          y: m.growth_pct,
          tip:
            named(m) +
            " · 최근 평균 " +
            gtNum(m.mean_recent) +
            " · 성장 " +
            gtSigned(m.growth_pct),
        })),
        {
          label: "최근 관심도와 성장률",
          xName: "최근 평균",
          yName: "성장률",
          yFmt: (v) => gtSigned(Math.round(v)),
        },
      ) +
      (ranked.length
        ? '<h5 class="live-sub5">순위 변화</h5>' +
          viz.slope(
            ranked.map((m) => ({
              label: named(m),
              before: m.previous_rank,
              after: m.rank,
              tip: named(m) + " · " + m.previous_rank + "위 → " + m.rank + "위",
            })),
            {
              label: "앞 구간과 최근 구간의 순위",
              beforeName: "앞 " + c.window_points + "구간",
              afterName: "최근 " + c.window_points + "구간",
            },
          )
        : "") +
      (low.length
        ? '<p class="data-error">' +
          esc(low.map(named).join(", ")) +
          "은(는) 이 조회에서 값이 대부분 0이나 1 미만이라 오르내림을 읽기 어려워요.</p>"
        : "") +
      '<p class="hint">' +
      esc(c.note) +
      "</p></article>"
    );
  }
  function gtRegions(d) {
    if (!d.regions.length)
      return '<p class="empty-data">\uc9c0\uc5ed\ubcc4 \uad00\uc2ec\ub3c4 \uc870\ud68c\uac00 \uc544\uc9c1 \uc5c6\uc5b4\uc694.</p>';
    return d.regions
      .map((r) => {
        const rows = r.regions.map((x) => ({
          label: x.region,
          value: x.value ?? 0,
          text: x.value_text ?? "\u2014",
          muted: x.value == null,
          tip: x.region + " \u00b7 " + gtText(x),
        }));
        const opts = {
          label: "\uc9c0\uc5ed\ubcc4 \uc0c1\ub300 \uad00\uc2ec\ub3c4",
          head: ["\uc9c0\uc5ed", "\uc0c1\ub300\uac12"],
        };
        const barHtml =
          rows.length <= 3
            ? viz.bars(rows, opts)
            : viz.bars(rows.slice(0, 3), opts) +
              '<details class="source-guide" style="margin-top:6px"><summary>\uc9c0\uc5ed \uc804\uccb4 \ubcf4\uae30 (' +
              rows.length +
              '\uac1c)</summary>' +
              viz.bars(rows.slice(3), opts) +
              "</details>";
        return (
          '<h4 class="live-sub5">' +
          esc(
            r.scope === "SOLO"
              ? "\uc774 \uc74c\uc2dd\ub9cc \uc870\ud68c"
              : "\uc5ec\ub7ec \uc74c\uc2dd\uc744 \ud568\uaed8 \uc870\ud68c \u00b7 " + plainName(r.term),
          ) +
          "</h4>" +
          gtSource(r.batch) +
          barHtml
        );
      })
      .join("");
  }
  function gtRender(id) {
    const d = state.gt.data,
      tab = state.gt.tab,
      box = $("live-gt-body");
    if (!box || state.detail.id !== id) return;
    const body = {
      long: () => gtLong(d, state.gt.period),
      related: () => gtRelated(d),
      compare: () =>
        d.comparisons.length
          ? d.comparisons.map(gtComparison).join("")
          : '<p class="empty-data">이 음식을 다른 음식과 한 조회에 넣은 비교가 아직 없어요.</p>',
      regions: () => gtRegions(d),
    }[tab]();
    box.innerHTML =
      '<div class="gt-tabs" role="tablist" aria-label="Google 트렌드 분석 보기">' +
      GT_TABS.map(
        ([k, t]) =>
          '<button type="button" role="tab" id="gt-tab-' +
          k +
          '" aria-controls="gt-panel" aria-selected="' +
          (k === tab) +
          '" tabindex="' +
          (k === tab ? 0 : -1) +
          '" data-gt-tab="' +
          k +
          '">' +
          t +
          "</button>",
      ).join("") +
      "</div>" +
      '<div id="gt-panel" role="tabpanel" aria-labelledby="gt-tab-' +
      tab +
      '">' +
      body +
      "</div>" +
      '<details class="source-guide"><summary>\ud574\uc11d\ud560 \ub54c \uc8fc\uc758\ud560 \uc810</summary><ul>' +
      d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
      "</ul></details>" +
      '<p class="hint gt-attribution">' +
      esc(d.attribution) +
      "</p>";
    const sel = $("live-gt-period");
    if (sel)
      sel.onchange = (e) => {
        state.gt.period = e.target.value;
        gtRender(id);
        $("live-gt-period")?.focus();
      };
    box.querySelectorAll("[data-gt-tab]").forEach((b) => {
      b.onclick = () => {
        state.gt.tab = b.dataset.gtTab;
        gtRender(id);
        box.querySelector('[data-gt-tab="' + state.gt.tab + '"]')?.focus();
      };
      b.onkeydown = (e) => {
        const i = GT_TABS.findIndex(([k]) => k === b.dataset.gtTab),
          next = {
            ArrowRight: i + 1,
            ArrowLeft: i - 1,
            Home: 0,
            End: GT_TABS.length - 1,
          }[e.key];
        if (next === undefined) return;
        e.preventDefault();
        state.gt.tab = GT_TABS[(next + GT_TABS.length) % GT_TABS.length][0];
        gtRender(id);
        box.querySelector('[data-gt-tab="' + state.gt.tab + '"]')?.focus();
      };
    });
  }
  async function loadSearchTrends(id) {
    const box = () => $("live-gt-body");
    try {
      const body = await get(
        "/api/v1/foods/" + encodeURIComponent(id) + "/search-trends",
      );
      if (state.detail.id !== id || !box()) return;
      const d = body.data;
      if (d.state !== "AVAILABLE") {
        box().innerHTML =
          originBadge(body) +
          '<p class="empty-data">이 음식의 Google 트렌드 분석 자료가 아직 없어요.</p>' +
          '<p class="hint">자동 수집은 Google의 접근 허가가 확인된 경로에서만 켜요. 지금은 운영자가 가져온 Explore 파일로만 채워요.</p>';
        return;
      }
      const periods = d.long_term.map((p) => p.period_code);
      state.gt = {
        data: d,
        tab: core.gtFirstTab(d),
        period: periods.includes("12m") ? "12m" : periods[periods.length - 1],
      };
      gtRender(id);
      if (isMock(body))
        box().insertAdjacentHTML(
          "afterbegin",
          '<p class="live-mode">' + originBadge(body) + "</p>",
        );
    } catch (error) {
      if (state.detail.id === id && box())
        box().innerHTML = errorBlock(error, "search-trends");
    }
  }

  // ---- YouTube: recent videos of this food's own search, values exactly as the API returned them (no sum, no ranking)
  const count = (n) =>
    typeof n === "number" ? n.toLocaleString("ko-KR") : "비공개";
  // provider.origin "mock" (older answers without origin: meta.data_mode) = the Mock server's synthetic answer, marked in the header
  const isMock = (body) => {
    const o = body?.data?.provider?.origin;
    return o ? o === "mock" : body?.meta?.data_mode === "mock";
  };
  const originBadge = (body) =>
    isMock(body)
      ? '<span class="live-mock-badge">Mock · 가상 데이터</span> '
      : "";
  async function loadVideos(id) {
    const box = () => $("live-videos-body");
    try {
      const body = await get(
        "/api/v1/foods/" + encodeURIComponent(id) + "/videos?limit=6",
      );
      if (state.detail.id !== id || !box()) return;
      const d = body.data;
      const links =
        '<p class="hint">' +
        esc(d.provider.attribution) +
        ' <a href="' +
        esc(d.provider.terms_url) +
        '" target="_blank" rel="noopener noreferrer">YouTube 이용약관</a> · ' +
        '<a href="' +
        esc(d.provider.privacy_url) +
        '" target="_blank" rel="noopener noreferrer">Google 개인정보처리방침</a></p>';
      if (d.state !== "AVAILABLE") {
        box().innerHTML =
          originBadge(body) +
          '<p class="empty-data">아직 이 음식의 YouTube 검색 결과가 없어요. 0개라는 뜻이 아니에요.</p>' +
          links;
        return;
      }
      box().innerHTML =
        '<p class="live-mode">' +
        originBadge(body) +
        "YouTube · 조회 시각 " +
        esc(when(d.fetched_at)) +
        " · 보관 중 " +
        esc(d.total_held) +
        "개 중 최근 " +
        esc(d.items.length) +
        "개</p>" +
        '<div class="live-videos">' + d.items.map((v, idx) => '<a class="live-video"' + (idx >= 3 ? ' data-extra-video hidden' : '') + ' href="' +
              esc(v.video_url) +
              '" target="_blank" rel="noopener noreferrer">' +
              (v.thumbnail_url
                ? '<img src="' +
                  esc(v.thumbnail_url) +
                  '" alt="" loading="lazy" referrerpolicy="no-referrer">'
                : "") +
              "<span><strong>" +
              esc(v.title) +
              "</strong><small>" +
              esc(v.channel_title) +
              " · " +
              esc((v.published_at || "").slice(0, 10)) +
              "</small><small>조회수 " +
              count(v.view_count) +
              " · 좋아요 " +
              count(v.like_count) +
              "</small></span></a>",
          )
          .join("") +
        "</div>" +
        (d.items.length > 3 ? '<button type="button" class="secondary-button" style="width:100%;margin-top:8px" data-toggle-videos="' + d.items.length + '">\uc601\uc0c1 \ub354 \ubcf4\uae30 (3/' + d.items.length + ')</button>' : "") +
        '<details class="source-guide"><summary>해석할 때 주의할 점</summary><ul>' +
        d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
        "</ul></details>" +
        links;
    } catch (error) {
      if (state.detail.id === id && box())
        box().innerHTML = errorBlock(error, "videos");
    }
  }

  // ---- NAVER: only when the user presses the button; the server keeps no response
  async function loadNaver(id) {
    const box = $("live-naver-body"),
      button = $("live-naver-go"),
      period = $("live-naver-period").value;
    const params = new URLSearchParams({ period });
    for (const k of ["device", "gender", "age"]) {
      const v = $("live-naver-" + k)?.value;
      if (v) params.set(k, v);
    }
    button.disabled = true;
    box.innerHTML = '<p class="loading-caption">NAVER에 조회하는 중…</p>';
    try {
      const body = await get(
        "/api/v1/foods/" +
          encodeURIComponent(id) +
          "/search-interest?" +
          params,
      );
      if (state.detail.id !== id) return;
      const d = body.data,
        weekly = d.time_unit === "week",
        last = d.points.length - 1;
      box.innerHTML =
        '<p class="live-mode">' +
        originBadge(body) +
        esc(d.period.start_date) +
        " ~ " +
        esc(d.period.end_date) +
        (weekly ? " · 주 단위(월요일 시작)" : "") +
        (d.filters?.label ? " · 조건 " + esc(d.filters.label) : "") +
        (isMock(body)
          ? " · 가상 응답 · NAVER에 조회하지 않음"
          : " · 조회 시각 " + esc(when(d.queried_at))) +
        " · 검색어 " +
        esc(d.keywords.join(", ")) +
        " · 오늘 " +
        esc(d.budget.used_today) +
        "/" +
        esc(d.budget.daily_limit) +
        "회</p>" +
        core.chartHtml(
          d.points.map((p, i) => {
            const v =
              typeof p.ratio === "number" && Number.isFinite(p.ratio)
                ? p.ratio
                : null;
            const partial = weekly && i === last && d.partial_last_point;
            return {
              date: p.date.slice(5),
              full: p.date + (weekly ? " 주" : ""),
              value: v,
              text: v === null ? "—" : String(Math.round(v)),
              progress: partial,
              tip:
                p.date.slice(5) +
                (weekly ? " 주" : "") +
                " · " +
                (v === null ? "값 없음" : String(v) + " (상대값, 최댓값 100)") +
                (partial ? " · 이번 주는 어제까지만" : ""),
            }; // the API value exactly
          }),
          {
            className: "naver-chart",
            label:
              "NAVER 검색어 트렌드 상대값 " +
              d.points.length +
              (weekly ? "주" : "일") +
              ", 이 조회의 최댓값 100",
            height: 90,
          },
        ) +
        (d.partial_last_point
          ? '<p class="hint">마지막 주는 어제까지만 들어 있어 다른 주보다 짧아요(옅은 막대).</p>'
          : "") +
        '<ul class="live-ingredients">' +
        d.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
        "</ul>";
    } catch (error) {
      if (state.detail.id === id) box.innerHTML = errorBlock(error, null);
    } finally {
      setTimeout(() => {
        if ($("live-naver-go")) $("live-naver-go").disabled = false;
      }, 10000); // the server refuses repeats for 10 s anyway
    }
  }

  function sourceSheet(id) {
    if (CANDIDATE_ID.test(id)) return candidateSheet(id);
    const d = state.detail.id === id ? state.detail : {};
    const series = d.timeline?.data.series || [];
    const supply = d.supply?.view;
    return {
      title: "자료 출처와 조회 조건",
      html:
        "<p><strong>이 음식</strong><br>" +
        esc(
          d.food
            ? d.food.canonical_name + " · " + kindText(d.food.entity_kind)
            : "불러오는 중",
        ) +
        "<br><small>음식 ID " +
        esc(id) +
        "</small></p>" +
        (d.meta?.notice ? "<p>" + esc(d.meta.notice) + "</p>" : "") +
        "<p><strong>관측 기록 (데이터 서버)</strong><br>" +
        esc(
          d.timeline ? core.modeLabel(d.timeline.meta) : "아직 불러오지 않음",
        ) +
        "<br>응답 시각 " +
        esc(when(d.timeline?.meta.generated_at)) +
        " · 기간 " +
        esc(
          d.timeline
            ? d.timeline.data.period.start_date +
                " ~ " +
                d.timeline.data.period.end_date +
                " (" +
                d.timeline.data.period.timezone +
                ")"
            : "-",
        ) +
        "</p><ul>" +
        series
          .map(
            (s) =>
              "<li>" +
              esc(s.source_name) +
              ": " +
              esc(
                s.availability === "INCLUDED"
                  ? "포함 · " + s.metric.item_label + " 고유 수"
                  : availabilityText(s),
              ) +
              "</li>",
          )
          .join("") +
        "</ul>" +
        "<p><strong>공공데이터 (식품안전나라)</strong><br>" +
        (supply
          ? esc(supply.provider) +
            " · " +
            esc(supply.datasets.join(", ")) +
            " · 조회일 " +
            esc(supply.fetchedAt ? when(supply.fetchedAt) : "조회 전") +
            " · " +
            esc(supply.originLabel)
          : "아직 불러오지 않음") +
        "</p>" +
        "<p>관측 기록(관심의 단서)과 품목제조보고 신고 건수는 서로 다른 지표라 합산하지 않아요. 신고 건수는 판매량·생산량이 아니에요.</p>",
    };
  }

  // TREND-UPGRADE (feat/trend-upgrade): the multi-source trend scores the trend worker computed (/trends/lists,
  // /foods/{id}/trend). Server values only: null means "not computed" (never 0), no example numbers, no LLM verdicts.
  const LIFECYCLE_TEXT = {
    NEW: "새로 등장",
    EMERGING: "막 뜨는 중",
    RISING: "상승 중",
    HOT: "유행 중",
    PEAKING: "정점 부근",
    SUSTAINED: "관심 지속",
    COOLING: "식는 중",
    DECLINING: "하락 중",
    DORMANT: "잠잠함",
    RESURGENT: "다시 상승",
    INSUFFICIENT_DATA: "자료 부족",
  };
  const CONFIDENCE_TEXT = {
    HIGH: "근거 충분",
    MEDIUM: "근거 보통",
    LOW: "근거 적음",
    INSUFFICIENT: "근거 부족",
  };
  const MOVE_TEXT = {
    NEW: "새로 진입",
    UP: "▲",
    DOWN: "▼",
    SAME: "변동 없음",
    RETURNING: "다시 진입",
  };
  const PARTS = [
    ["popularity", "인기도"],
    ["growth", "성장률"],
    ["acceleration", "가속도"],
    ["diffusion", "확산도"],
    ["recency", "최근성"],
    ["persistence", "지속성"],
  ];
  const BACKFILL_TEXT = {
    TS_90D: "최근 90일",
    TS_12M: "최근 12개월",
    TS_5Y: "최근 5년",
    RELATED: "관련 검색어",
    REGION: "지역별",
  };
  const scoreText = (v) => (typeof v === "number" ? v.toFixed(0) : "—");
  const movement = (i) =>
    i.movement === "UP" || i.movement === "DOWN"
      ? MOVE_TEXT[i.movement] + " " + Math.abs(i.rank_change || 0)
      : MOVE_TEXT[i.movement] || "";
  const trendUnavailable = (error) =>
    error?.status === 503 &&
    ["schema_not_ready", "not_available_in_mock"].includes(error.reason); // not deployed / Mock: keep the slots hidden
  const pressLinks = (links) =>
    (links || []).length
      ? '<ul class="trend-links">' +
        links
          .map(
            (l) =>
              '<li><a href="' +
              esc(l.url) +
              '" target="_blank" rel="noopener noreferrer">' +
              esc(l.outlet || "기사") +
              "</a> · " +
              esc(when(l.published_at)) +
              "</li>",
          )
          .join("") +
        "</ul>"
      : "";
  // ---- trend lists on the home screen (/trends/lists). Server values only: null is "—" (never 0), no example numbers, no LLM
  // verdicts. A list the server cannot give (Mock, trend worker not deployed) hides the candidate sections; 지금 뜨는 음식 then
  // says so instead of falling back to a post count order.
  const LISTS = {
    candidate_rising: 10,
    rising: 10,
    resurgent: 5,
    sustained: 5,
    candidate_popular: 30,
    new_candidates: 30,
    candidate_tracked: 10,
  };
  const CANDIDATE_ID = /^TERM_[A-Za-z0-9_-]{1,123}$/;
  const RISE_TEXT = {
    RISING: "증가 확인",
    EARLY_SIGNAL: "초기 신호(확정 전)",
    STEADY: "비슷한 수준",
    FALLING: "줄어드는 중",
    UNKNOWN: "판단 보류",
  };
  const RISE_REASON_TEXT = {
    INCREASE_WITH_EVIDENCE:
      "두 기간 모두 언급이 충분하고 최근 기간이 늘었어요.",
    NO_BASELINE: "비교할 이전 기간 언급이 거의 없어 증가를 확정하지 않았어요.",
    FEW_MENTIONS: "최근 언급이 아직 적어 증가를 확정하지 않았어요.",
    ONE_DAY: "언급이 하루에 몰려 있어 증가를 확정하지 않았어요.",
    DECREASE_WITH_EVIDENCE: "이전 기간보다 언급이 뚜렷하게 줄었어요.",
    SMALL_CHANGE: "이전 기간과 비슷한 수준이에요.",
    NO_INCREASE: "최근 기간이 늘지 않았어요.",
    TOO_FEW_EVENTS: "언급이 너무 적어 판단하지 않았어요.",
    WINDOW_NOT_OBSERVED: "비교할 기간이 아직 관측되지 않았어요.",
    NO_RECENT_EVIDENCE: "최근 언급이 없어요.",
  };
  // STEADY covers a small change and a decrease too small to call: the second one is "늘지 않음", never "비슷한 수준"
  const riseLabel = (r) =>
    r.status === "STEADY" && r.reason === "NO_INCREASE"
      ? "늘지 않음"
      : RISE_TEXT[r.status] || "판단 보류";
  const WINDOW_TEXT = { "24h": "24시간", "72h": "72시간", "7d": "7일" };
  const SUFFICIENCY_TEXT = {
    INSUFFICIENT: "자료 부족",
    PARTIAL: "일부 자료",
    SUFFICIENT: "자료 충분",
  };
  const RELEASE_TEXT = {
    ROTATED: "관측이 충분해 다른 후보에게 검색 자리를 넘겼어요",
    LOW_ACTIVITY: "게시물이 적어 멈췄어요",
    MAX_DURATION: "최대 추적 기간이 끝났어요",
    HASHTAG_NOT_FOUND: "해시태그를 찾지 못해 멈췄어요",
    NOT_FOOD: "음식 이름이 아니라고 판정돼 멈췄어요",
    TERM_RESOLVED: "이름이 정리돼 멈췄어요",
    TERM_MERGED_INTO_ENTITY: "다른 이름과 합쳐져 멈췄어요",
    DISABLED: "추적 기능이 꺼져 있어요",
  };
  // KST calendar days between two moments (the API's clock, never the device's): 0 = the same day
  const kstDays = (from, to) => {
    const a = Date.parse(from),
      b = Date.parse(to);
    return Number.isFinite(a) && Number.isFinite(b)
      ? Math.round(
          (Date.parse(core.kstToday(new Date(b))) -
            Date.parse(core.kstToday(new Date(a)))) /
            86400000,
        )
      : null;
  };
  const dayText = (iso) =>
    iso ? when(iso).replace(/\s\d{1,2}:\d{2}$/, "") : "기록 없음";
  const signed = (v) => (v > 0 ? "+" : "") + v.toLocaleString("ko-KR");
  // scope TRACKING: the name's own search, two 3-day periods it read in full (KST dates); otherwise its own mentions' windows
  const md = (iso) =>
    Number(iso.slice(5, 7)) + "월 " + Number(iso.slice(8, 10)) + "일";
  function riseCounts(r, withChange) {
    if (!r || !WINDOW_TEXT[r.window] || typeof r.recent !== "number") return "";
    const p = r.scope === "TRACKING" ? r.periods : null,
      w = WINDOW_TEXT[r.window];
    return (
      (p
        ? "직접 검색 게시물 최근 3일(" +
          md(p.recent_from) +
          "~" +
          md(p.recent_to) +
          ") " +
          r.recent +
          "건 · 그 전 3일(" +
          md(p.previous_from) +
          "~" +
          md(p.previous_to) +
          ") "
        : "최근 " + w + " " + r.recent + "건 · 그 전 " + w + " ") +
      (r.previous ?? 0) +
      "건" +
      (withChange && typeof r.change_pct === "number"
        ? " (" + signed(r.change_pct) + "%)"
        : "") +
      (typeof r.active_days === "number"
        ? (p ? " · 게시물 있는 날 " : " · 언급 있는 날 ") + r.active_days + "일"
        : "")
    );
  }
  // how long a confirmed rise has held: rise.since is when the current status began (carried while it holds)
  function riseSince(r) {
    const d = kstDays(r?.since, state.meta?.generated_at);
    return d === null
      ? ""
      : (d < 1 ? "오늘 상승 확인" : "상승 확인 " + (d + 1) + "일째") +
          " (" +
          dayText(r.since) +
          "부터)";
  }
  const firstSeen = (t) =>
    t?.first_observed_at
      ? "처음 관측 " +
        dayText(t.first_observed_at) +
        (typeof t.age_days === "number" ? " (" + t.age_days + "일 전)" : "")
      : "";
  const riseState = (i) =>
    i.rise
      ? "증감: " +
        riseLabel(i.rise) +
        (typeof i.rise.mentions_7d === "number"
          ? " · 최근 7일 언급 " + i.rise.mentions_7d + "건"
          : "")
      : i.lifecycle_state
        ? LIFECYCLE_TEXT[i.lifecycle_state] || ""
        : "";
  function candidateRow(i, lines) {
    const ok = CANDIDATE_ID.test(i.candidate_id || "");
    if (ok)
      app.registerMenu(i.candidate_id, {
        name: i.name,
        photo: "",
        description: "승인 전 후보",
        keywords: "",
      });
    const inner =
      '<span class="menu-initial live-rank" aria-hidden="true">' +
      esc(plainName(i.name).slice(0, 1)) +
      "</span><span><strong>" +
      esc(i.name) +
      ' <span class="live-tag">승인 전 후보</span></strong>' +
      lines
        .filter(Boolean)
        .map((l) => "<small>" + esc(l) + "</small>")
        .join("") +
      "</span>";
    return ok
      ? '<button class="search-result live-trend is-candidate" data-open-detail="' +
          esc(i.candidate_id) +
          '">' +
          inner +
          '<svg class="icon"><use href="#i-next"></use></svg></button>'
      : '<div class="search-result live-trend is-candidate">' +
          inner +
          "</div>";
  }
  const moreRows = (rows, n) =>
    rows.slice(0, n).join("") +
    (rows.length > n
      ? '<details class="live-more-list"><summary>' +
        (rows.length - n) +
        "개 더 보기</summary>" +
        rows.slice(n).join("") +
        "</details>"
      : "");
  // the server's rule text is long and exact: folded, with the calculation time on the summary line
  const listNote = (d) =>
    d
      ? '<details class="live-more-list live-basis"><summary>판정 기준 · ' +
        (d.calculated_at
          ? "계산 " + esc(when(d.calculated_at))
          : "아직 계산 전") +
        '</summary><p class="hint">' +
        esc(d.basis) +
        "</p></details>"
      : "";
  async function loadTrendLists(seq) {
    const names = Object.keys(LISTS),
      fetchList = (type) =>
        get(
          "/api/v1/trends/lists?" +
            new URLSearchParams({ type, limit: String(LISTS[type]) }),
        );
    // one list first: where the server has no trend lists at all (Mock, not deployed) the other six are not asked
    const first = await settleLimited(names.slice(0, 1), fetchList, 1);
    if (seq !== state.homeSeq) return;
    const settled =
      first[0].status === "rejected" && trendUnavailable(first[0].reason)
        ? names.map(() => first[0])
        : first.concat(await settleLimited(names.slice(1), fetchList, 3));
    if (seq !== state.homeSeq) return;
    const got = {},
      errs = {};
    names.forEach((n, k) => {
      if (settled[k].status === "fulfilled") got[n] = settled[k].value.data;
      else errs[n] = settled[k].reason;
    });
    const off =
      !Object.keys(got).length && Object.values(errs).every(trendUnavailable);
    $("live-new").hidden = $("live-tracked").hidden = off;
    renderRising(got, errs, off);
    renderNew(got, errs, off);
    renderPopularCandidates(got, errs, off);
    renderTracked(got, errs, off);
  }
  function renderRising(got, errs, off) {
    const body = $("live-trending-body");
    if (off) {
      body.innerHTML =
        '<p class="empty-data">이 데이터 모드에서는 증가 판정을 제공하지 않아요.</p><p class="hint">증가 판정은 운영 서버의 계산 결과로만 보여줘요. 게시물 수 순위를 대신 보여주지 않아요. 관측 순위는 아래 ‘인기 음식’에 있어요.</p>';
      return;
    }
    if (!got.rising && !got.candidate_rising) {
      body.innerHTML = errorBlock(
        errs.candidate_rising || errs.rising,
        "trend-lists",
      );
      return;
    }
    const seen = new Set(),
      foods = [];
    for (const [type, label] of [
      ["rising", "상승"],
      ["resurgent", "다시 상승"],
    ])
      for (const i of got[type]?.items || []) {
        if (!i.food_id || seen.has(i.food_id)) continue;
        seen.add(i.food_id);
        foods.push(
          trendRow(
            esc(plainName(i.name).slice(0, 1)),
            { food_id: i.food_id, canonical_name: i.name },
            esc(
              label +
                " · 성장률 " +
                scoreText(i.components?.growth) +
                "/100 (50=변화 없음, 최근 7일과 그 앞 23일 비교)",
            ),
            esc(
              [
                LIFECYCLE_TEXT[i.lifecycle_state],
                CONFIDENCE_TEXT[i.evidence_confidence],
              ]
                .filter(Boolean)
                .join(" · "),
            ),
            ' <span class="live-tag is-food">승인 음식</span>',
          ),
        );
      }
    const cands = (got.candidate_rising?.items || [])
      .filter((i) => i.rise?.status === "RISING")
      .map((i) =>
        candidateRow(i, [
          "늘어남 확인 · " + riseCounts(i.rise, true),
          [riseSince(i.rise), firstSeen(i.timeline)]
            .filter(Boolean)
            .join(" · "),
        ]),
      );
    const rows = foods.concat(cands),
      early = earlySignals(got);
    body.innerHTML =
      (rows.length
        ? moreRows(rows, 5)
        : '<p class="empty-data">지금은 증가가 확인된 음식이 없어요.</p>') +
      listNote(got.candidate_rising) +
      (early.length
        ? '<div class="live-early"><h3 class="live-sub unified-sub">초기 관심 신호</h3>' +
          '<p class="hint" style="margin:0 0 10px">아직 증가로 확정하지 않은 후보예요. 비교할 이전 기록이 없거나 언급이 적어 증가율을 붙이지 않아요.</p>' +
          moreRows(early, 3) +
          "</div>"
        : "") +
      (errs.rising || errs.candidate_rising
        ? '<p class="data-error">일부 목록을 불러오지 못했어요.</p>'
        : "");
  }
  // early signals: specific food names only (new and tracked names; an everyday word on the popular list is no early
  // trend), the most recent mentions first
  function earlySignals(got) {
    const seen = new Set(),
      pick = [];
    for (const type of ["new_candidates", "candidate_tracked"])
      for (const i of got[type]?.items || []) {
        if (i.rise?.status !== "EARLY_SIGNAL" || seen.has(i.candidate_id))
          continue;
        seen.add(i.candidate_id);
        pick.push(i);
      }
    return pick
      .sort((a, b) => (b.rise.recent || 0) - (a.rise.recent || 0))
      .map((i) =>
        candidateRow(i, [
          RISE_REASON_TEXT[i.rise.reason] || "증가를 확정하지 않았어요.",
          riseCounts(i.rise, false),
          firstSeen(i.timeline),
        ]),
      );
  }
  function renderNew(got, errs, off) {
    if (off) return;
    const body = $("live-new-body"),
      d = got.new_candidates;
    if (!d) {
      body.innerHTML = errorBlock(errs.new_candidates, "trend-lists");
      return;
    }
    const rows = d.items.map((i) =>
      candidateRow(i, [
        [
          firstSeen(i.timeline),
          i.timeline?.discovered_at
            ? "이름 발견 " + dayText(i.timeline.discovered_at)
            : "",
        ]
          .filter(Boolean)
          .join(" · "),
        riseState(i),
      ]),
    );
    body.innerHTML =
      (rows.length
        ? moreRows(rows, 5)
        : '<p class="empty-data">최근 새로 발견된 이름이 없어요.</p>') +
      listNote(d);
  }
  function renderPopularCandidates(got, errs, off) {
    const box = $("live-popular-candidates"),
      d = got.candidate_popular;
    box.hidden = off;
    if (off) return;
    const head =
      '<h3 class="live-sub unified-sub">발견된 후보</h3>' +
      '<p class="hint" style="margin:0 0 10px">후보 이름이 주제로 언급된 게시물 수 기준이에요.</p>';
    if (!d) {
      box.innerHTML = head + errorBlock(errs.candidate_popular, "trend-lists");
      return;
    }
    const rows = d.items.map((i) =>
      candidateRow(i, [
        (typeof i.rise?.mentions_7d === "number"
          ? "최근 7일 언급 " + i.rise.mentions_7d + "건 · "
          : "") +
          "인기도 " +
          scoreText(i.score) +
          "/100",
        i.rise ? "증감: " + riseLabel(i.rise) : "",
      ]),
    );
    const sustained = (got.sustained?.items || [])
      .filter((i) => i.food_id)
      .map((i) =>
        trendRow(
          esc(plainName(i.name).slice(0, 1)),
          { food_id: i.food_id, canonical_name: i.name },
          "꾸준한 관심 · 점수 " + esc(scoreText(i.score)),
          esc(LIFECYCLE_TEXT[i.lifecycle_state] || ""),
          ' <span class="live-tag is-food">승인 음식</span>',
        ),
      );
    box.innerHTML =
      head +
      (rows.length
        ? moreRows(rows, 5)
        : '<p class="empty-data">기준을 넘는 후보가 아직 없어요.</p>') +
      listNote(d) +
      (sustained.length
        ? '<h3 class="live-sub">꾸준한 관심 <small>한 달 동안 꾸준히 언급된 승인 음식</small></h3>' +
          sustained.join("") +
          listNote(got.sustained)
        : "");
  }
  function renderTracked(got, errs, off) {
    if (off) return;
    const body = $("live-tracked-body"),
      d = got.candidate_tracked;
    if (!d) {
      body.innerHTML = errorBlock(errs.candidate_tracked, "trend-lists");
      return;
    }
    const rows = d.items.map((i) => {
      const at = i.active_tracking,
        o = at?.observation;
      if (!at) return candidateRow(i, [riseState(i)]);
      return candidateRow(i, [
        at.status === "ACTIVE"
          ? "직접 검색 " + dayText(at.started_at) + "부터"
          : "직접 검색 종료 " +
            dayText(at.released_at) +
            " · " +
            (RELEASE_TEXT[at.release_reason] || ""),
        o
          ? "최근 24시간 게시물 " +
            (o.posts_24h ?? "—") +
            (o.lower_bound ? "건 이상" : "건") +
            " · 완결 관측일 " +
            o.complete_days +
            "일 · " +
            SUFFICIENCY_TEXT[o.sufficiency]
          : "",
      ]);
    });
    body.innerHTML =
      (rows.length
        ? moreRows(rows, 5)
        : '<p class="empty-data">지금 직접 추적 중인 후보가 없어요.</p>') +
      listNote(d);
  }

  // ---- candidate detail (final spec F05/F07, 2026-12-11): GET /trends/candidates/{id}. A name the service found by itself, not
  // an approved food: no save, no products. Its rise read in one constant collection scope, the times the service recorded, its
  // own mentions per source family by day (never added together; a day without a record is "—", not 0) and its own Instagram
  // search when one runs.
  const CANDIDATE_TYPE_TEXT = {
    DISH: "요리",
    GENERIC_DISH: "일반 요리명",
    FOOD_PRODUCT: "식품 제품",
    INGREDIENT: "재료",
    BRAND: "브랜드",
    STORE: "매장",
    FOOD_RELATED: "음식 관련",
  };
  const LIST_TEXT = {
    new_candidates: "새로 발견된 음식",
    early_candidates: "초기 후보",
    candidate_rising: "지금 뜨는 음식",
    candidate_popular: "인기 음식 · 발견된 후보",
    candidate_tracked: "직접 추적 중인 후보",
  };
  const FAMILY_TEXT = {
    press: "언론 기사",
    google_trends_rss: "Google 트렌드 급상승 검색어",
    instagram_cotag: "Instagram - \ud568\uaed8 \uc4f0\uc778 \ud574\uc2dc\ud0dc\uadf8",
    instagram_probe: "Instagram - \ud6c4\ubcf4\ub97c \uc9c1\uc811 \uac80\uc0c9\ud55c \uacb0\uacfc",
    trends_explore_related: "Google 트렌드 관련 검색어",
    foodsafety_reports: "식품안전나라 품목제조보고",
  };
  const FOUND_TEXT = {
    INDEPENDENT: "기사 등 다른 출처에서 독립적으로 발견",
    APPROVED_FOOD_INSTAGRAM: "승인 음식 Instagram 검색에서 함께 발견",
    PROBE_COTAG: "다른 후보 검색에서 함께 발견",
    OTHER: "기타 경로",
  };
  function renderCandidate(id) {
    const seq = ++state.detailSeq;
    state.detail = { id, candidate: null, meta: null };
    $("phone-detail").classList.add("is-candidate");
    ["live-extra", "live-relations"].forEach((x) =>
      document.getElementById(x)?.remove(),
    );
    document.querySelector("#phone-detail .menu-heading").innerHTML =
      '<div class="eyebrow" id="live-kind">승인 전 후보</div><h1 id="detail-menu-name">' +
      esc(app.menuName(id)) +
      '</h1><p class="live-mode" id="live-detail-mode">불러오는 중…</p><div class="live-summary" id="live-summary" aria-live="polite"><p class="loading-caption">후보 정보를 불러오는 중…</p></div>';
    document.querySelector("#phone-detail .section-tabs").innerHTML = [
      ["interest", "관심 흐름"],
      ["products", "근거"],
    ]
      .map(
        ([anchor, label]) =>
          '<a href="#' +
          anchor +
          '" data-anchor="' +
          anchor +
          '">' +
          label +
          "</a>",
      )
      .join("");
    $("interest").innerHTML =
      head("관심 흐름", "doc") +
      '<p class="hint">서비스가 이 이름을 처음 찾은 뒤 모은 언급이에요. 판매량이 아니며, 출처마다 수집 범위가 달라 서로 더하지 않아요.</p>' +
      '<div id="cand-interest" aria-live="polite"><p class="loading-caption">불러오는 중…</p></div>' +
      '<button class="source-link" data-source="" style="width:100%"><span><svg class="icon tiny"><use href="#i-info"></use></svg>자료 출처 · 조회 조건</span><svg class="icon"><use href="#i-next"></use></svg></button>';
    $("products").innerHTML =
      head("근거", "search") +
      '<div id="cand-evidence" aria-live="polite"><p class="loading-caption">불러오는 중…</p></div>';
    loadCandidate(id, seq);
  }
  async function loadCandidate(id, seq) {
    try {
      const body = await get(
        "/api/v1/trends/candidates/" + encodeURIComponent(id),
      );
      if (!current(id, seq)) return;
      const c = body.data;
      state.detail.candidate = c;
      state.detail.meta = body.meta;
      app.registerMenu(id, {
        name: c.name,
        photo: "",
        description: "승인 전 후보",
        keywords: "",
      });
      $("detail-menu-name").textContent = c.name;
      $("live-kind").textContent =
        "승인 전 후보" +
        (CANDIDATE_TYPE_TEXT[c.candidate_type]
          ? " · " + CANDIDATE_TYPE_TEXT[c.candidate_type]
          : "");
      $("live-detail-mode").innerHTML =
        modeBadge(body.meta) + " · 계산 " + esc(when(c.calculated_at));
      $("live-summary").innerHTML = candidateSummary(c, body.meta);
      $("cand-interest").innerHTML = candidateInterest(c, body.meta);
      $("cand-evidence").innerHTML = candidateEvidence(c);
      app.renderGlobal();
    } catch (error) {
      if (!current(id, seq)) return;
      $("live-detail-mode").textContent = "";
      $("live-summary").innerHTML =
        error.status === 404
          ? '<p class="empty-data">최근 30일 동안 공개 후보 목록에 오른 적이 없는 이름이에요. 목록에서 내려간 지 오래됐거나 잘못된 주소예요.</p>'
          : errorBlock(error, "candidate");
      $("cand-interest").innerHTML = "";
      $("cand-evidence").innerHTML = "";
    }
  }
  function candidateSummary(c, meta) {
    const r = c.interest.rise,
      t = c.timeline || {};
    const li = (label, value, sub) =>
      "<li><span>" +
      esc(label) +
      "</span><strong>" +
      esc(value) +
      "</strong>" +
      (sub ? "<small>" + esc(sub) + "</small>" : "") +
      "</li>";
    const days = kstDays(r?.since, meta?.generated_at);
    return (
      '<p class="live-summary-title">지금 상태 · 승인되지 않은 이름</p><ul class="live-summary-list">' +
      li(
        "늘고 있나요",
        r ? riseLabel(r) : "판정 기록 없음",
        r
          ? [RISE_REASON_TEXT[r.reason], riseCounts(r, r.status === "RISING")]
              .filter(Boolean)
              .join(" ")
          : "2026-12-11 전에 계산된 기록이에요.",
      ) +
      li(
        "최근 7일 언급",
        typeof c.interest.mentions_7d === "number"
          ? c.interest.mentions_7d + "건"
          : "—",
        "지금부터 거꾸로 7일 · 그 이름이 주제인 언급(직접 검색 결과 제외) · 인기도 " +
          scoreText(c.interest.popularity) +
          "/100 (수집한 표본 안의 상대 수준)",
      ) +
      li(
        "상승 기간",
        r?.status === "RISING" && days !== null
          ? days < 1
            ? "오늘 확인"
            : days + 1 + "일째"
          : "확인된 상승 없음",
        r?.status === "RISING"
          ? dayText(r.since) + "부터 증가가 이어지고 있어요."
          : t.first_rising_at
            ? "처음 상승 확인 " +
              dayText(t.first_rising_at) +
              " · 지금은 " +
              (r ? riseLabel(r) : "판정 전")
            : "증가가 확인되면 그날부터 기간을 세요.",
      ) +
      li(
        "처음 관측",
        dayText(t.first_observed_at),
        (typeof t.age_days === "number" ? t.age_days + "일 전 · " : "") +
          "서비스가 수집을 시작한 2026년 11월 전 언급은 알 수 없어요",
      ) +
      li(
        "마지막 관측",
        when(t.last_observed_at),
        "판단에 쓸 자료: " +
          (SUFFICIENCY_TEXT[c.interest.sufficiency] || "확인 필요"),
      ) +
      "</ul>"
    );
  }
  function candidateInterest(c, meta) {
    const r = c.interest.rise,
      t = c.timeline || {},
      today = core.serverToday(meta);
    let html =
      '<h3 class="live-sub">증감 판정 <small>같은 수집 범위의 두 기간</small></h3>';
    html += r
      ? "<p><strong>" +
        esc(riseLabel(r)) +
        "</strong> · " +
        esc(RISE_REASON_TEXT[r.reason] || "") +
        "</p>" +
        (riseCounts(r, true)
          ? '<p class="hint">' +
            esc(
              riseCounts(r, r.status === "RISING" || r.status === "FALLING"),
            ) +
            ". 변화율은 그 전 기간 언급이 3건 이상이고 증가나 감소가 확인될 때만 붙여요.</p>"
          : "") +
        '<p class="hint">' +
        (r.scope === "TRACKING"
          ? "이 이름을 직접 검색한 게시물로 비교했어요. 검색이 하루 전체를 읽은 날만 쓰고, 일부만 읽은 검색 첫날은 빼요. 언론 언급과는 다른 범위라 서로 더하지 않아요. "
          : "\uc11c\ube44\uc2a4\uac00 \uc774 \uc774\ub984\uc744 \uc9c1\uc811 \uac80\uc0c9\ud574 \ucc3e\uc740 \uac8c\uc2dc\ubb3c\uc740 \ub123\uc9c0 \uc54a\uc544\uc694.<br>\uc9c1\uc811 \ucd94\uc801\ud558\ub294 \uc774\ub984\uc740 \uac80\uc0c9\uc774 \ud558\ub8e8 \uc804\uccb4\ub97c \uc77d\uc740 \ub0a0\uc774 \uc5f0\uc18d 6\uc77c \uc313\uc774\uba74 \uadf8 \uac80\uc0c9\ub07c\ub9ac \ube44\uad50\ud574\uc694. \uc774 \uc0c1\ud0dc\ub294 ") +
        esc(dayText(r.since)) +
        "\ubd80\ud130\uc608\uc694.</p>"
      : '<p class="empty-data">이 기록은 증감 판정을 하기 전에 계산됐어요. 다음 계산(6시간마다)부터 보여요.</p>';
    html +=
      '<h3 class="live-sub">시간 정보</h3><dl class="live-provenance">' +
      [
        [
          "처음 관측",
          t.first_observed_at,
          "\uc218\uc9d1\ub41c \uc790\ub8cc\uc5d0\uc11c \ucc98\uc74c \uc5b8\uae09\ub41c \uc2dc\uac01\uc774\uba70 \uc720\ud589\uc758 \uc2dc\uc791\uc774 \uc544\ub2c8\uc5d0\uc694",
        ],
        ["이름 발견", t.discovered_at, "서비스가 이 이름을 처음 뽑아낸 시각"],
        [
          "처음 상승 확인",
          t.first_rising_at,
          "증가가 처음 확인된 시각(2026-12-11부터 기록)",
        ],
        ["직접 추적 시작", t.tracking_started_at, ""],
        ["마지막 관측", t.last_observed_at, ""],
      ]
        .map(
          ([k, v, note]) =>
            "<div><dt>" +
            esc(k) +
            "</dt><dd>" +
            (v ? esc(when(v)) : "기록 없음") +
            (note && v ? " <small>· " + esc(note) + "</small>" : "") +
            "</dd></div>",
        )
        .join("") +
      "</dl>";
    // per-family daily mentions: one axis from the first listed day (within the API's 30 days) to today
    const listed = c.series.flatMap((s) => s.daily.map((d) => d.date)).sort();
    const start = listed[0] && listed[0] < today ? listed[0] : today,
      days = [];
    const weekStart = new Date(Date.parse(today + "T00:00:00Z") - 6 * 864e5)
      .toISOString()
      .slice(0, 10); // per-source counts are by KST date
    for (
      let d = new Date(start + "T00:00:00Z");
      d.toISOString().slice(0, 10) <= today;
      d.setUTCDate(d.getUTCDate() + 1)
    )
      days.push(d.toISOString().slice(0, 10));
    html +=
      '<h3 class="live-sub">\ucd9c\ucc98\ubcc4 \uc77c\ubcc4 \uc5b8\uae09 <small>\ucd5c\uadfc 30\uc77c</small></h3>';
    html += c.series.length
      ? c.series
          .map((s) => {
            const by = new Map(s.daily.map((d) => [d.date, d.count])),
              stat =
                (c.interest.by_source || []).find(
                  (b) => b.source === s.source,
                ) || {};
            return (
              '<article class="live-source-card"><header><h3>' +
              esc(FAMILY_TEXT[s.source] || s.source) +
              '</h3><span class="source-mode">' +
              (s.complete ? "수집일 모두 기록" : "언급 있는 날만 기록") +
              "</span></header>" +
              '<p class="live-metric"><strong>' +
              (typeof stat.last_7d === "number" ? stat.last_7d + "건" : "—") +
              "</strong> " +
              esc(md(weekStart)) +
              "~오늘 (날짜 기준 7일)" +
              (typeof stat.previous_7d === "number"
                ? " <small>· 그 전 7일 " +
                  stat.previous_7d +
                  "건" +
                  (typeof stat.change_pct === "number"
                    ? " (" + esc(signed(stat.change_pct)) + "%)"
                    : "") +
                  "</small>"
                : "") +
              "</p>" +
              core.chartHtml(
                days.map((day) => {
                  const v = by.has(day) ? by.get(day) : null;
                  return {
                    date: day.slice(5),
                    full: day,
                    value: v,
                    text: v === null ? "—" : String(v),
                    progress: day === today,
                    tip:
                      day.slice(5) +
                      " · " +
                      (v === null
                        ? s.complete
                          ? "수집 안 된 날"
                          : "기록 없음(0건이거나 관측 안 됨)"
                        : v + "건") +
                      (day === today ? " (오늘, 진행 중)" : ""),
                  };
                }),
                {
                  label:
                    (FAMILY_TEXT[s.source] || s.source) +
                    " 일별 언급 막대그래프. —는 기록 없음",
                },
              ) +
              '<p class="hint">' +
              esc(s.unit) +
              "</p></article>"
            );
          })
          .join("")
      : '<p class="empty-data">최근 30일 동안 기록된 언급이 없어요.</p>';
    // its own Instagram search: posts per KST day; a day the search did not run all day is partial
    const at = c.active_tracking;
    html +=
      '<h3 class="live-sub">직접 추적 <small>Instagram 해시태그 직접 검색</small></h3>';
    if (!at)
      return (
        html +
        '<p class="empty-data">이 이름은 직접 검색하고 있지 않아요. 검색 자리는 한정돼 있어 후보마다 차례로 돌아가요.</p>'
      );
    const o = at.observation || {};
    html +=
      "<p><strong>" +
      (at.status === "ACTIVE" ? "추적 중" : "추적 종료") +
      "</strong> · " +
      esc(when(at.started_at)) +
      " 시작" +
      (at.status !== "ACTIVE"
        ? " · " +
          esc(when(at.released_at)) +
          " 종료 · " +
          esc(RELEASE_TEXT[at.release_reason] || "")
        : "") +
      (FOUND_TEXT[at.found_path]
        ? '</p><p class="hint">찾은 경로: ' + esc(FOUND_TEXT[at.found_path])
        : "") +
      "</p>";
    if (o.daily?.length)
      html += core.chartHtml(
        o.daily.map((d) => ({
          date: d.date.slice(5),
          full: d.date,
          value: d.posts,
          text: String(d.posts),
          progress: !d.complete,
          tip:
            d.date.slice(5) +
            " · 게시물 " +
            d.posts +
            (o.lower_bound ? "건 이상" : "건") +
            (d.complete ? "" : " (하루 전체를 관측하지 못함)"),
        })),
        { label: "직접 검색으로 확인한 일별 게시물" },
      );
    return (
      html +
      '<p class="hint">최근 24시간 ' +
      (o.posts_24h ?? "—") +
      "건 · 72시간 " +
      (o.posts_72h ?? "—") +
      "건 · 하루 전체를 관측한 날 " +
      (o.complete_days || 0) +
      "일 · 관측 " +
      (o.observed_hours || 0) +
      "시간 · 검색 " +
      (o.searches || 0) +
      "회(실패 " +
      (o.failed_searches || 0) +
      "회) · " +
      esc(SUFFICIENCY_TEXT[o.sufficiency] || "") +
      (o.lower_bound
        ? "<br>\u201c\uc774\uc0c1\u201d\uc740 \uc218\uc9d1 \ucabd\uc218 \uc0c1\ud55c\uc5d0 \uac78\ub824 \uc2e4\uc81c\ubcf4\ub2e4 \uc791\uc744 \uc218 \uc788\ub2e4\ub294 \ub73b."
        : "") +
      "<br>\uc99d\uac10 \ud310\uc815\uc5d0\ub294 \ud558\ub8e8 \uc804\uccb4\ub97c \uad00\uce21\ud55c \ub0a0\uc774 \uc5f0\uc18d 6\uc77c \uc313\uc778 \ub4a4\ubd80\ud130 \ucd5c\uadfc 3\uc77c\uacfc \uadf8 \uc55e 3\uc77c\uc744 \ube44\uad50\ud574 \uc368\uc694(\uc77c\ubd80\ub9cc \uc77d\uc740 \uac80\uc0c9 \uccab\ub0a0\uc740 \ube7c\uc694).</p>"
    );
  }
  function candidateEvidence(c) {
    return (
      '<h3 class="live-sub">지금 실린 목록</h3>' +
      (c.lists.length
        ? '<ul class="live-status-list">' +
          c.lists
            .map(
              (l) =>
                "<li>" +
                esc(LIST_TEXT[l.type] || l.type) +
                " · " +
                esc(l.rank) +
                "위</li>",
            )
            .join("") +
          "</ul>"
        : '<p class="empty-data">지금은 어느 후보 목록에도 없어요. 최근 30일 안에 실린 적이 있어 상세를 보여줘요.</p>') +
      '<h3 class="live-sub">언론 근거 <small>매체·날짜·원문 링크</small></h3>' +
      (c.links.length
        ? pressLinks(c.links)
        : '<p class="empty-data">연결된 기사가 없어요.</p>') +
      (c.canonical_name && c.canonical_name !== c.name
        ? '<p class="hint">대표 표기: ' + esc(c.canonical_name) + "</p>"
        : "") +
      '<h3 class="live-sub">읽을 때 주의</h3><ul class="live-status-list">' +
      c.notes.map((n) => "<li>" + esc(n) + "</li>").join("") +
      "</ul>"
    );
  }
  function candidateSheet(id) {
    const d = state.detail.id === id ? state.detail : {},
      c = d.candidate;
    return {
      title: "자료 출처와 조회 조건",
      html:
        "<p><strong>이 후보</strong><br>" +
        esc(c ? c.name : "불러오는 중") +
        " · 승인 전 후보<br><small>후보 ID " +
        esc(id) +
        "</small></p>" +
        "<p><strong>후보 상세 (데이터 서버)</strong><br>" +
        esc(d.meta ? core.modeLabel(d.meta) : "아직 불러오지 않음") +
        " · 응답 " +
        esc(when(d.meta?.generated_at)) +
        (c ? " · 계산 " + esc(when(c.calculated_at)) : "") +
        "</p><ul>" +
        (c
          ? c.series
              .map(
                (s) =>
                  "<li>" +
                  esc(FAMILY_TEXT[s.source] || s.source) +
                  ": " +
                  esc(s.unit) +
                  "</li>",
              )
              .join("")
          : "") +
        "</ul>" +
        "<p>출처마다 수집 범위가 달라 서로 더하지 않아요. 증감 판정은 같은 수집 범위의 두 기간만 비교해요. 직접 검색 게시물은 그 검색이 두 기간을 모두 다 읽었을 때만 써요.</p>",
    };
  }
  async function loadTrend(id, seq) {
    const score = $("slot-score-breakdown"),
      life = $("slot-lifecycle"),
      backfill = $("slot-backfilled-interest");
    if (!score) return;
    try {
      const r = await get("/api/v1/foods/" + encodeURIComponent(id) + "/trend");
      if (seq !== state.detailSeq) return;
      const d = r.data,
        c = d.components || {};
      if (d.state !== "SCORED") {
        score.innerHTML =
          '<h3 class="live-sub">유행 점수</h3><p class="empty-data">아직 이 음식의 유행 점수를 계산하지 않았어요. 서버가 6시간마다 계산해요.</p>';
      } else {
        const missing = (d.basis.missing_components || []).map(
          (k) => (PARTS.find((p) => p[0] === k) || [k, k])[1],
        );
        score.innerHTML =
          '<h3 class="live-sub">유행 점수 <small>' +
          esc(CONFIDENCE_TEXT[d.evidence_confidence] || "") +
          "</small></h3>" +
          viz.tiles(
            [
              viz.tile({
                label: "유행 점수",
                value: scoreText(c.trend_score),
                unit: "/100",
                sub:
                  typeof c.trend_score === "number"
                    ? "6개 항목 가중합"
                    : "계산 안 함: " + (missing.join("·") || "항목 부족"),
                spark: (d.history || []).map((h) => h.trend_score),
                sparkLabel: "유행 점수 추이",
              }),
            ].concat(
              PARTS.map(([k, label]) =>
                viz.tile({
                  label,
                  value: scoreText(c[k]),
                  unit: typeof c[k] === "number" ? "/100" : "",
                }),
              ),
            ),
          ) +
          '<p class="hint">성장률·가속도는 50이 변화 없음이에요.<br>—는 관측이 부족해 계산하지 않은 값으로 0이 아니에요.<br>' +
          "성장률 기준: " +
          esc(
            {
              search_interest: "검색어 트렌드",
              instagram_graph: "Instagram",
              press: "언론 언급",
            }[d.basis.growth_basis] || "없음",
          ) +
          " · 최근 7일 언급 출처 " +
          esc((d.basis.diffusion_sources || []).length) +
          "곳, 언론 매체 " +
          esc(d.basis.press_outlets) +
          "곳" +
          (d.calculated_at ? " · 계산 " + esc(when(d.calculated_at)) : "") +
          "</p>" +
          (d.press_links?.length
            ? '<h3 class="live-sub">언론 근거 <small>매체·날짜·원문 링크</small></h3>' +
              pressLinks(d.press_links)
            : "");
      }
      score.hidden = false;
      const lc = d.lifecycle || {};
      life.innerHTML =
        '<h3 class="live-sub">관심 흐름</h3>' +
        (lc.state
          ? "<p><strong>" +
            esc(LIFECYCLE_TEXT[lc.state] || lc.state) +
            "</strong>" +
            (lc.since ? " · " + esc(when(lc.since)) + "부터" : "") +
            (lc.previous_state
              ? " · 이전 " +
                esc(LIFECYCLE_TEXT[lc.previous_state] || lc.previous_state)
              : "") +
            "</p>"
          : '<p class="empty-data">아직 판정하지 않았어요.</p>') +
        "<p>" +
        (typeof c.growth === "number"
          ? "증감: 성장률 " +
            esc(scoreText(c.growth)) +
            "/100 (50=변화 없음, 최근 7일과 그 앞 23일" +
            (d.basis?.growth_bound === "LOWER"
              ? ", 수집 상한 때문에 최소값"
              : "") +
            ")"
          : "증감: 아직 판정하지 않았어요. 같은 출처의 비교할 이전 기간 관측이 쌓이면 판정해요.") +
        "</p>" +
        '<p class="hint">관측된 상태를 나타낼 뿐 앞으로를 예측하지 않아요.</p>';
      life.hidden = false;
      const jobs = d.search_backfill || [];
      backfill.innerHTML =
        '<h3 class="live-sub">과거 검색 추세 확보</h3>' +
        (jobs.length
          ? '<ul class="trend-jobs">' +
            jobs
              .map(
                (j) =>
                  "<li>" +
                  esc(BACKFILL_TEXT[j.job_kind] || j.job_kind) +
                  " · " +
                  esc(
                    j.status === "WAITING_PROVIDER"
                      ? "자동 제공처 승인 대기"
                      : j.status === "SUCCEEDED"
                        ? "확보 " + when(j.finished_at)
                        : j.status === "QUEUED"
                          ? "대기 중"
                          : "확보 못 함",
                  ) +
                  "</li>",
              )
              .join("") +
            "</ul>"
          : '<p class="empty-data">요청된 과거 추세 작업이 없어요.</p>') +
        '<p class="hint">자동으로 과거 검색 추세를 가져오는 제공처는 아직 승인되지 않았어요. 운영자가 가져온 Google 트렌드 파일은 위 “Google 트렌드 Explore”에 따로 보여요.</p>';
      backfill.hidden = false;
    } catch (error) {
      if (seq !== state.detailSeq) return;
      if (trendUnavailable(error)) return;
      score.innerHTML =
        '<h3 class="live-sub">유행 점수</h3>' + errorBlock(error, "trend");
      score.hidden = false;
    }
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-live-retry]");
    if (!b) return;
    const what = b.dataset.liveRetry,
      id = state.detail.id;
    if (what === "home") loadHome();
    else if (what === "status") loadStatus();
    else if (what === "trending") loadTrending(state.homeFoods);
    else if (id && what === "videos") loadVideos(id);
    else if (id && what === "detail") renderDetail(id);
    else if (id && what === "observations")
      loadObservations(id, state.detailSeq);
    else if (id && what === "supply") loadSupply(id, state.detailSeq);
    else if (id && what === "insights") loadInsights(id);
    else if (id && what === "explore") loadExplore(id);
    else if (id && what === "search-trends") loadSearchTrends(id);
    else if (what === "trend-lists") loadTrendLists(state.homeSeq);
    else if (id && what === "candidate") renderDetail(id);
    else if (id && what === "trend") loadTrend(id, state.detailSeq);
  });
  if (!document.body.dataset.mzToggleBound) {
    document.body.dataset.mzToggleBound = "1";
    document.addEventListener("click", (e) => {
      const geoBtn = e.target.closest("[data-toggle-prev]");
      if (geoBtn) {
        const box = geoBtn.previousElementSibling;
        if (box) {
          const open = !box.hidden;
          box.hidden = open;
          geoBtn.textContent = open ? geoBtn.dataset.togglePrev : "\uc9c0\uc5ed \ubaa9\ub85d \uc811\uae30";
        }
        return;
      }
      const vidBtn = e.target.closest("[data-toggle-videos]");
      if (vidBtn) {
        const box = vidBtn.previousElementSibling;
        if (box) {
          const open = vidBtn.dataset.open === "1";
          box.querySelectorAll("[data-extra-video]").forEach((el) => (el.hidden = open));
          vidBtn.dataset.open = open ? "0" : "1";
          vidBtn.textContent = open
            ? "\uc601\uc0c1 \ub354 \ubcf4\uae30 (3/" + vidBtn.dataset.toggleVideos + ")"
            : "\uc601\uc0c1 \uc811\uae30";
        }
      }
    });
  }
  window.MZLive = {
    enabled: true,
    placeholder,
    renderDetail,
    search,
    sourceSheet,
    reloadHome: () => loadHome(),
  };
  loadHome();
  loadStatus();
})();
