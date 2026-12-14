(function (global) {
  "use strict";
  const safeText = (v) => (v == null ? "" : String(v));
  function validateReport(report) {
    if (
      !report ||
      typeof report !== "object" ||
      !Array.isArray(report.products) ||
      (!(typeof report.food === "string" && report.food.trim()) &&
        !(typeof report.ingredient === "string" && report.ingredient.trim()))
    )
      throw Error(
        "foodsafety.lookup 결과 JSON이 필요합니다. food 또는 ingredient, products를 확인하세요.",
      );
    if (report.products.length > 10000)
      throw Error("최대 10,000개 제품까지 열 수 있습니다.");
    for (const key of ["source", "fetched_at", "search_term"]) {
      if (report[key] != null && typeof report[key] !== "string")
        throw Error(key + "는 문자열이어야 합니다.");
    }
    if (
      report.aliases_searched != null &&
      (!Array.isArray(report.aliases_searched) ||
        report.aliases_searched.some((v) => typeof v !== "string"))
    )
      throw Error("aliases_searched는 문자열 목록이어야 합니다.");
    const seen = new Set();
    const products = report.products.map((p) => {
      if (
        !p ||
        typeof p !== "object" ||
        typeof p.report_no !== "string" ||
        !p.report_no
      )
        throw Error("제품 report_no 문자열이 필요합니다.");
      if (seen.has(p.report_no))
        throw Error("중복 품목보고번호가 있습니다. 원본을 검토해 주세요.");
      seen.add(p.report_no);
      if (p.raw_materials != null && typeof p.raw_materials !== "string")
        throw Error("raw_materials는 문자열 또는 null이어야 합니다.");
      return {
        ...p,
        report_no: p.report_no,
        name: safeText(p.name),
        maker: safeText(p.maker),
        food_type: safeText(p.food_type),
        permitted_on: safeText(p.permitted_on),
        raw_materials: p.raw_materials ?? null,
      };
    });
    return {
      ...report,
      products,
      food:
        typeof report.food === "string" && report.food.trim()
          ? report.food
          : report.ingredient,
      report_kind:
        typeof report.food === "string" && report.food.trim()
          ? "food"
          : "ingredient",
    };
  }
  function modeLabel(meta) {
    if (meta?.data_mode === "mock" || meta?.observation_origin === "mock")
      return "Mock · 가상 관측 데이터";
    if (
      meta?.data_mode === "database" &&
      meta?.observation_origin === "live_api"
    )
      return "최근 업데이트";
    return "출처 확인 필요";
  }
  function validEndpoint(path) {
    return /^\/api\/v1\/(health|foods(?:\/[A-Za-z0-9_-]{1,128}(?:\/(?:timeline|metrics|public-supply|videos|search-interest|instagram-insights|trends-explore|search-trends|trend))?)?|sources\/status|trends\/(?:rankings|lists|top)|public-data\/(?:products(?:\/[0-9]{1,20})?|ingredients|makers|food-types|status|foods\/[A-Za-z0-9_-]{1,128}\/analysis))(?:\?[^#]*)?$/.test(
      path,
    );
  }
  // FE-P1-03: every API code a screen shows, in Korean, in one place (values: docs/app-api/DATA_DICTIONARY.md).
  // An unknown code reads "확인 필요"; the raw code goes into a title attribute only.
  const CODE_LABELS = {
    coverage: {
      COMPLETE: "전체 관측",
      LIMITED: "일부 게시물만 집계",
      PARTIAL: "일부 기간만 관측",
      NONE: "관측 없음",
    },
    changeState: { COMPARABLE: "비교 가능", NOT_COMPARABLE: "비교 불가" },
    changeReason: {
      CURRENT_PERIOD_INSUFFICIENT: "이번 기간 관측이 부족해요",
      PREVIOUS_PERIOD_INSUFFICIENT: "이전 기간 관측이 부족해요",
      COVERAGE_LIMITED: "수집 상한이 있어 증감을 계산하지 않아요",
      PREVIOUS_ZERO: "이전 기간이 0건이라 비율을 계산하지 않아요",
    },
    availability: {
      INCLUDED: "제공",
      POLICY_BLOCKED: "이용 정책상 이 출처의 값은 보여드리지 않아요",
      NOT_STORED: "이 출처는 저장하지 않아 기록이 없어요",
    },
    valueState: {
      OBSERVED: "관측",
      NOT_OBSERVED: "미관측",
      INSUFFICIENT_COVERAGE: "관측 부족",
      EVIDENCE_EXPIRED: "근거 만료",
    },
    kind: {
      DISH: "요리",
      PRODUCT: "제품",
      INGREDIENT: "재료",
      FOOD_CONCEPT: "음식 개념",
    },
  };
  function codeLabel(group, code) {
    const text = CODE_LABELS[group]?.[code];
    return {
      text: text || "확인 필요",
      raw: code == null ? "" : String(code),
      known: !!text,
    };
  }
  // FE-P1-04: timestamps in Korea time ("12월 1일 16:17"; the year only when it is not this year). Date-only fields
  // (start_date and the like) are already KST days and never go through this.
  const KST_FORMAT = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  function formatKst(iso, now = new Date()) {
    const t = iso == null || iso === "" ? NaN : Date.parse(iso);
    if (!Number.isFinite(t)) return "기록 없음";
    const parts = Object.fromEntries(
      KST_FORMAT.formatToParts(new Date(t)).map((p) => [p.type, p.value]),
    );
    const year = Number(parts.year);
    return (
      (year !== Number(kstToday(now).slice(0, 4)) ? year + "년 " : "") +
      Number(parts.month) +
      "월 " +
      Number(parts.day) +
      "일 " +
      parts.hour +
      ":" +
      parts.minute
    );
  }
  // FE-P1-05: the API takes q up to 100 characters; spaces alone mean "no query" (all approved foods).
  const SEARCH_MAX = 100;
  function searchQuery(raw) {
    const query = String(raw ?? "").trim();
    return Array.from(query).length > SEARCH_MAX
      ? {
          ok: false,
          query,
          message: "검색어는 " + SEARCH_MAX + "자까지 입력할 수 있어요.",
        }
      : { ok: true, query };
  }
  // Errors a user can act on; developer hints go to console.warn, never onto the screen.
  function networkError(detail) {
    if (detail && typeof console !== "undefined")
      console.warn("[MZ] API 연결 실패:", detail);
    const error = Error(
      "서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
    );
    error.status = 0;
    error.code = "NETWORK";
    error.reason = null;
    return error;
  }
  // FE-P1-08: which bars carry a date label and which a value label. Every point is still drawn; date labels are counted
  // back from the latest day so the most recent date is always labelled; value labels are all (<= max) or the peak and the latest.
  function chartLabels(values, maxLabels = 7) {
    const n = values.length,
      dates = new Set(),
      shown = new Set();
    const step = n <= maxLabels ? 1 : Math.ceil((n - 1) / (maxLabels - 1));
    for (let i = n - 1; i >= 0; i -= step) dates.add(i);
    const observed = values
      .map((v, i) => [v, i])
      .filter(([v]) => typeof v === "number" && Number.isFinite(v));
    if (n <= maxLabels) values.forEach((_, i) => shown.add(i));
    else if (observed.length) {
      shown.add(observed[observed.length - 1][1]);
      shown.add(observed.reduce((a, b) => (b[0] >= a[0] ? b : a))[1]);
    }
    return { dates, values: shown, step };
  }
  // FE-P1-08: a bar chart that fits the screen width: one grid column per point (none dropped, none merged), sparse labels,
  // a readout with the exact value of the point under the finger/mouse/arrow keys, and a full table for every value.
  // points: [{date: "11-02", full: "2026-11-02", value: number|null, text: "54", tip: "11-02 · 54건", progress: bool}]
  const escHtml = (v) =>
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
  function chartHtml(points, o = {}) {
    const values = points.map((p) =>
      typeof p.value === "number" && Number.isFinite(p.value) ? p.value : null,
    );
    const l = chartLabels(values),
      height = o.height || 90;
    const max = Math.max(1, ...values.map((v) => v ?? 0));
    let latest = -1;
    values.forEach((v, i) => {
      if (v !== null) latest = i;
    });
    const readout =
      latest >= 0 ? "최근 " + points[latest].tip : "관측된 값이 없어요";
    return (
      '<div class="live-chart fit-chart' +
      (points.length > 14 ? " dense" : "") +
      (o.className ? " " + escHtml(o.className) : "") +
      '" data-chart tabindex="0" role="group" style="--n:' +
      points.length +
      '" aria-label="' +
      escHtml(o.label || "막대그래프") +
      '. 막대를 누르거나 좌우 화살표로 날짜별 값을 확인할 수 있어요."><div class="chart-bars">' +
      points
        .map(
          (p, i) =>
            '<div class="live-column' +
            (p.progress ? " in-progress" : "") +
            (values[i] === null ? " is-missing" : "") +
            '" data-i="' +
            i +
            '" data-tip="' +
            escHtml(p.tip) +
            '"><strong' +
            (l.values.has(i) ? "" : ' class="label-hidden"') +
            ">" +
            escHtml(p.text) +
            '</strong><div class="bar-space">' +
            (values[i] === null
              ? '<span class="missing-mark" aria-hidden="true">—</span>'
              : '<div class="live-bar" style="height:' +
                Math.max(
                  values[i] === 0 ? 2 : 4,
                  (values[i] / max) * height,
                ).toFixed(1) +
                'px"></div>') +
            "</div><span" +
            (l.dates.has(i) ? "" : ' class="label-hidden"') +
            ">" +
            escHtml(p.date) +
            "</span></div>",
        )
        .join("") +
      '</div><p class="chart-readout" aria-live="polite">' +
      escHtml(readout) +
      "</p></div>" +
      '<details class="chart-table"><summary>날짜별 값 전체 보기 (' +
      points.length +
      '개)</summary><table class="data-table"><thead><tr><th>날짜</th><th>값</th></tr></thead><tbody>' +
      points
        .map(
          (p) =>
            "<tr><td>" +
            escHtml(p.full) +
            "</td><td>" +
            escHtml(p.tip.replace(/^[^·]*·\s*/, "")) +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table></details>"
    );
  }
  function bindCharts(doc) {
    if (!doc || doc.mzChartsBound) return;
    doc.mzChartsBound = true;
    const pick = (chart, i) => {
      const cols = chart.querySelectorAll(".live-column");
      if (!cols.length) return;
      const k = Math.max(0, Math.min(cols.length - 1, i));
      cols.forEach((c, j) => c.classList.toggle("selected", j === k));
      chart.dataset.sel = String(k);
      chart.querySelector(".chart-readout").textContent = cols[k].dataset.tip;
    };
    const at = (e) => {
      const bars =
        e.target.closest && e.target.closest("[data-chart] .chart-bars");
      if (!bars) return;
      const r = bars.getBoundingClientRect();
      if (r.width > 0)
        pick(
          bars.closest("[data-chart]"),
          Math.floor(((e.clientX - r.left) / r.width) * bars.children.length),
        );
    };
    doc.addEventListener("pointerdown", at);
    doc.addEventListener("pointermove", (e) => {
      if (e.pointerType === "mouse" || e.buttons) at(e);
    });
    doc.addEventListener("click", (e) => {
      const col =
        e.target.closest && e.target.closest("[data-chart] .live-column");
      if (col) pick(col.closest("[data-chart]"), Number(col.dataset.i));
    });
    doc.addEventListener("keydown", (e) => {
      const chart = e.target.closest && e.target.closest("[data-chart]");
      if (!chart) return;
      const n = chart.querySelectorAll(".live-column").length,
        cur = chart.dataset.sel == null ? n - 1 : Number(chart.dataset.sel);
      const next = {
        ArrowLeft: cur - 1,
        ArrowRight: cur + 1,
        Home: 0,
        End: n - 1,
      }[e.key];
      if (next === undefined) return;
      e.preventDefault();
      pick(chart, next);
    });
  }
  // B8 FOOD_ID. A 식품안전나라 품목보고번호(report_no) is a different identifier and never goes through this check.
  const validFoodId = (id) =>
    typeof id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(id);
  const SUPPLY_COUNT_LABEL =
    "등록 제품 수(품목제조보고) · 판매량·생산량이 아닙니다";
  // One source's period value from /metrics. null stays null (미관측); 0 is an observed zero.
  function metricView(metric) {
    const current = metric?.current || {};
    const observed =
      current.value_state === "OBSERVED" &&
      typeof current.value === "number" &&
      Number.isFinite(current.value);
    const change = metric?.change || {};
    return {
      value: observed ? current.value : null,
      label: observed
        ? String(current.value)
        : {
            NOT_OBSERVED: "미관측",
            INSUFFICIENT_COVERAGE: "관측 부족",
            EVIDENCE_EXPIRED: "근거 만료",
          }[current.value_state] || "확인 필요",
      coverage: current.coverage || "NONE",
      coverageLabel: codeLabel("coverage", current.coverage || "NONE").text,
      observedDays: current.day_counts?.observed ?? null,
      change:
        change.state === "COMPARABLE" && typeof change.absolute === "number"
          ? (change.absolute > 0 ? "+" : "") +
            change.absolute +
            " (이전 기간 대비)"
          : change.reason
            ? "비교 불가 · " + codeLabel("changeReason", change.reason).text
            : "비교 불가",
      changeRaw: change.reason || change.state || "",
    };
  }
  // /public-supply data -> what the screen may say. NOT_COLLECTED is "not looked up yet", never "0 products".
  function supplyView(data) {
    if (!data || !["AVAILABLE", "NOT_COLLECTED"].includes(data.state))
      throw Error("공공데이터 응답 형식을 확인해 주세요.");
    const provider = data.provider || {};
    const base = {
      state: data.state,
      provider: safeText(provider.name) || "제공기관 미기재",
      datasets: Array.isArray(provider.datasets)
        ? provider.datasets.map(safeText)
        : [],
      mock: provider.origin === "mock",
      originLabel:
        provider.origin === "mock"
          ? "가상 데이터 · 실제 신고 기록 아님"
          : data.state === "NOT_COLLECTED"
            ? "실제 데이터 서버 · 저장된 조회 기록 없음"
            : "공공데이터 조회 기록",
      fetchedAt: data.fetched_at || null,
      notes: Array.isArray(data.notes) ? data.notes.map(safeText) : [],
      countLabel: SUPPLY_COUNT_LABEL,
    };
    if (data.state === "NOT_COLLECTED")
      return {
        ...base,
        collected: false,
        counts: null,
        months: [],
        ingredients: [],
        products: [],
        summary:
          "아직 공공데이터를 조회하지 않았어요. 등록 제품 0건과 다릅니다.",
      };
    const c = data.counts || {};
    // market.truncated: the record compared each name's provider total_count with the rows received (true/false). Only
    // when it could not (null, or an older record without market) does the one-page rule apply: 1,000 rows may be a cap.
    const truncated =
      data.market && typeof data.market === "object"
        ? data.market.truncated
        : null;
    return {
      ...base,
      collected: true,
      counts: c,
      summary:
        "등록 제품 " +
        c.products +
        "건 (음식 자체 " +
        c.core_products +
        " · 파생 " +
        c.derived_products +
        ")",
      capped: truncated === true || (truncated !== false && c.products >= 1000),
      range: [data.first_permitted_on, data.latest_permitted_on],
      months: (data.monthly_permits || []).map((m) => ({
        month: m.month,
        products: m.products,
      })),
      basis:
        data.ingredient_basis === "core"
          ? "음식 자체 제품 기준"
          : "전체 등록 제품 기준",
      ingredients: (data.top_ingredients || []).map((i) => ({
        name: safeText(i.ingredient),
        products: i.products,
        share: Math.round(i.share * 100) + "% 제품에 기재 (함량 아님)",
        estimated: i.estimated === true,
      })),
      products: (data.recent_products || []).map((p) => ({
        report_no:
          typeof p.report_no === "string" && p.report_no ? p.report_no : null,
        name: safeText(p.name),
        maker: safeText(p.maker),
        food_type: safeText(p.food_type),
        permitted_on: p.permitted_on || null,
        changed_on: p.changed_on || p.updated_on || null,
        match: p.match,
      })),
      market:
        data.market && typeof data.market === "object" ? data.market : null, // null: record kept before the market summary
      cumulative: cumulativePermits(data.monthly_permits || []),
    };
  }
  // 누적 제품화: months from the first to the last reported month (a month with no report adds 0, as in the fetched list);
  // longer than 48 months -> one point per year (the running total at the year's last month). Only reported months come in.
  // monthly: the same span month by month (a month without a report is 0), for 월별 신고 건수.
  function cumulativePermits(months, yearlyAfter = 48) {
    const added = new Map();
    for (const m of months) {
      if (
        !m ||
        !/^\d{4}-\d{2}$/.test(m.month) ||
        typeof m.products !== "number" ||
        m.products < 0
      )
        continue;
      added.set(m.month, (added.get(m.month) || 0) + m.products);
    }
    const keys = [...added.keys()].sort();
    if (!keys.length)
      return { unit: "month", points: [], total: 0, monthly: [] };
    const step = (ym) => {
      const [y, mo] = ym.split("-").map(Number);
      return mo === 12
        ? y + 1 + "-01"
        : y + "-" + String(mo + 1).padStart(2, "0");
    };
    const span = [];
    for (let ym = keys[0]; ym <= keys[keys.length - 1]; ym = step(ym))
      span.push(ym);
    let total = 0;
    const monthly = span.map((ym) => {
      const a = added.get(ym) || 0;
      total += a;
      return { key: ym, added: a, total };
    });
    if (monthly.length <= yearlyAfter)
      return { unit: "month", points: monthly, total, monthly };
    const years = new Map();
    for (const m of monthly) {
      const y = m.key.slice(0, 4),
        cur = years.get(y);
      years.set(y, {
        key: y,
        added: (cur?.added || 0) + m.added,
        total: m.total,
      });
    }
    return { unit: "year", points: [...years.values()], total, monthly };
  }
  // Reported products in the n calendar months up to today's month (today: YYYY-MM-DD on the API clock). Counts reports, not sales.
  function recentPermits(months, today, n = 12) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(today || "")) return null;
    const [y, m] = today.split("-").map(Number),
      to = today.slice(0, 7);
    const from = new Date(Date.UTC(y, m - n, 1)).toISOString().slice(0, 7);
    let products = 0;
    for (const x of months || [])
      if (
        x &&
        /^\d{4}-\d{2}$/.test(x.month) &&
        x.month >= from &&
        x.month <= to &&
        typeof x.products === "number" &&
        x.products >= 0
      )
        products += x.products;
    return { from, to, products };
  }
  // Heatmap step for a count (0 stays apart: an observed zero, not a light shade of something)
  function heatStep(value, max, steps = 5) {
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0)
      return null;
    if (value === 0 || !(max > 0)) return 0;
    return Math.min(steps, Math.max(1, Math.ceil((value / max) * steps)));
  }
  // "지금 뜨는 음식" without a 7-day ranking (FE-P1-10): NOT a ranking. Per food, the latest completed observed day of one source
  // (a page-capped value is a lower bound: "이상"); a still-running today is kept apart as inProgress and never used to order.
  // Newest day first, then by name: values of different coverage are never ordered against each other.
  function latestObserved(entries) {
    const nameOf = (f) => String(f?.canonical_name || f?.food_id || "");
    return entries
      .map(({ food, series }) => {
        const points = (
          series?.availability === "INCLUDED" ? series.points : []
        ).filter((p) => pointValue(p) !== null);
        const done = points.filter((p) => p.complete === true);
        const last = done[done.length - 1] || null;
        const tail = points[points.length - 1];
        const running =
          tail && tail.complete !== true
            ? {
                date: tail.start_date,
                value: pointValue(tail),
                lowerBound: tail.coverage !== "COMPLETE",
              }
            : null;
        if (!last && !running) return null;
        return last
          ? {
              food,
              date: last.start_date,
              value: pointValue(last),
              coverage: last.coverage,
              complete: true,
              lowerBound: last.coverage !== "COMPLETE",
              inProgress: running,
            }
          : {
              food,
              date: null,
              value: null,
              coverage: null,
              complete: false,
              lowerBound: false,
              inProgress: running,
            };
      })
      .filter(Boolean)
      .sort((a, b) => {
        const da = a.date || "",
          db = b.date || "";
        return da !== db
          ? da < db
            ? 1
            : -1
          : nameOf(a.food).localeCompare(nameOf(b.food), "ko");
      });
  }
  function kstToday(now = new Date()) {
    return new Date(now.getTime() + 9 * 3600 * 1000).toISOString().slice(0, 10);
  }
  // "Today" (KST) on the API's clock, from a response's meta.generated_at. Use it for end_date, never the device date:
  // the mock API runs on a fixed clock (2026-11-03) and answers 400 out_of_range to a later end_date.
  function serverToday(meta, now = new Date()) {
    const t = Date.parse(meta?.generated_at);
    return kstToday(Number.isFinite(t) ? new Date(t) : now);
  }
  function apiError(status, body) {
    const e = body?.error;
    const reason = e?.details?.[0]?.reason || null;
    const byReason = {
      not_available_in_mock: "Mock 서버에서는 NAVER 실시간 조회를 하지 않아요.",
      naver_not_configured:
        "NAVER 실시간 조회가 꺼져 있어요(인증 정보 또는 운영 설정 필요).",
      naver_daily_budget:
        "오늘 NAVER 조회 한도를 다 썼어요. 내일 다시 조회해 주세요.",
      naver_debounced: "방금 같은 조회를 했어요. 몇 초 뒤 다시 눌러 주세요.",
      naver_authentication:
        "NAVER 인증에 실패했어요. 관리자에게 인증 정보 확인을 요청하세요.",
      naver_rate_limited:
        "NAVER 호출 제한에 걸렸어요. 잠시 후 다시 시도해 주세요.",
      naver_upstream: "NAVER 응답에 문제가 있어요. 잠시 후 다시 시도해 주세요.",
    }[reason];
    const known =
      byReason ||
      {
        FOOD_NOT_FOUND:
          "이 음식을 찾을 수 없어요. 병합·삭제되었거나 주소가 잘못됐을 수 있어요.",
        DATA_UNAVAILABLE:
          "데이터 저장소를 지금 읽을 수 없어요. 잠시 후 다시 시도해 주세요.",
        INVALID_PARAMETER:
          "요청 조건을 확인해 주세요. 검색어는 100자까지 입력할 수 있어요.",
        INVALID_CURSOR: "목록 위치가 만료됐어요. 처음부터 다시 불러와 주세요.",
        INTERNAL_ERROR: "서버에서 문제가 생겼어요. 잠시 후 다시 시도해 주세요.",
      }[e?.code];
    // FE-P1-05: the code stays on error.code (for a title attribute or logs), never in the sentence the user reads.
    // design audit F14: a gateway or proxy failure (5xx without a known code) never shows its internal wording
    // ("B8 서버에 …"); the server's text goes to the console only.
    if (!known && status >= 500 && e?.message && typeof console !== "undefined")
      console.warn("[MZ] 서버 오류:", status, e.message);
    const message =
      known ||
      (status >= 500
        ? "서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요."
        : e?.message) ||
      "조회하지 못했어요 (HTTP " + status + "). 잠시 후 다시 시도해 주세요.";
    const error = Error(message);
    error.status = status;
    error.code = e?.code || null;
    error.reason = reason;
    return error;
  }
  function pointValue(p) {
    return p?.value_state === "OBSERVED" &&
      typeof p.value === "number" &&
      Number.isFinite(p.value) &&
      p.value >= 0
      ? p.value
      : null;
  }
  function pointLabel(p) {
    const n = pointValue(p);
    return n !== null
      ? String(n)
      : {
          NOT_OBSERVED: "미관측",
          EVIDENCE_EXPIRED: "근거 만료",
          INSUFFICIENT_COVERAGE: "관측 부족",
        }[p?.value_state] || "확인 필요";
  }

  function reportChoices(input) {
    const main = validateReport(input);
    const children = input.ingredient_suppliers ?? [];
    if (!Array.isArray(children) || children.length > 20)
      throw Error("재료별 보고서 목록은 최대 20개까지 가능합니다.");
    const reports = [main, ...children.map(validateReport)];
    if (reports.reduce((n, r) => n + r.products.length, 0) > 10000)
      throw Error("파일 전체에서 최대 10,000개 제품까지 열 수 있습니다.");
    return reports;
  }
  function reportOrigin(report) {
    const text = [
      report.source,
      report.data_mode,
      ...report.products.map((p) => p.report_no),
    ].join(" ");
    return /mock|synthetic|합성|가상|TEST_/i.test(text)
      ? "합성 예시 · 실제 수집 자료 아님"
      : "가져온 자료 · 원본 대조 필요";
  }
  function relationLabel(product, report) {
    if (report.report_kind === "ingredient") {
      if (product.ingredient_use !== true) return "재료용 여부 확인 필요";
      return product.basis === "usage"
        ? "용도 문구 기준 · 재료용 추정"
        : product.basis === "name"
          ? "제품명 기준 · 재료용 추정"
          : "재료용 추정 · 규칙 확인 필요";
    }
    return product.match === "core"
      ? "음식 자체·변형 후보 · 이름 규칙"
      : product.match === "derived"
        ? "파생 제품 후보 · 이름 규칙"
        : "메뉴 관련성 확인 필요";
  }
  function reportSummary(report) {
    const products = report.products;
    const expected =
      report.report_kind === "ingredient"
        ? report.counts?.ingredient_use
        : report.counts?.products;
    return {
      products: products.length,
      withMaterials: products.filter(
        (p) => typeof p.raw_materials === "string" && p.raw_materials.trim(),
      ).length,
      warning:
        typeof expected === "number" && expected !== products.length
          ? "파일의 요약 건수와 제품 목록 수가 다릅니다. 원본 집계를 확인해 주세요."
          : null,
    };
  }
  function ingredientEvidence(report, term) {
    const needle = String(term || "")
      .trim()
      .toLocaleLowerCase();
    if (!needle)
      return {
        term: "",
        matched: [],
        withMaterials: reportSummary(report).withMaterials,
      };
    return {
      term: String(term).trim(),
      matched: report.products
        .filter(
          (p) =>
            typeof p.raw_materials === "string" &&
            p.raw_materials.toLocaleLowerCase().includes(needle),
        )
        .map((p) => p.report_no),
      withMaterials: reportSummary(report).withMaterials,
    };
  }
  function snapshotEvidence(food, body, sourceCode) {
    const series = body?.data?.series?.find(
      (s) => s.source_code === sourceCode,
    );
    if (!series) throw Error("선택한 관측 출처가 응답에 없습니다.");
    return JSON.parse(
      JSON.stringify({
        food_id: food.food_id,
        source: sourceCode,
        period: body.data.period,
        generated_at: body.meta?.generated_at,
        origin: modeLabel(body.meta),
        series,
        snapshot_version: 1,
      }),
    );
  }

  // GT-PIPELINE-1: the 'Google 트렌드 분석' section opens on the first tab with something to show (long-term, related,
  // comparison, regions), so a food known only from a several-food request does not open on an empty long-term tab.
  function gtFirstTab(d) {
    const has = {
      long: !!(d?.long_term?.length || d?.estimate),
      related: !!(d?.related?.queries || d?.related?.topics),
      compare: !!d?.comparisons?.length,
      regions: !!d?.regions?.length,
    };
    return (
      ["long", "related", "compare", "regions"].find((k) => has[k]) || "long"
    );
  }

  const api = {
    reportChoices,
    reportOrigin,
    relationLabel,
    reportSummary,
    ingredientEvidence,
    snapshotEvidence,
    validateReport,
    validFoodId,
    metricView,
    supplyView,
    cumulativePermits,
    recentPermits,
    heatStep,
    apiError,
    latestObserved,
    kstToday,
    serverToday,
    codeLabel,
    formatKst,
    searchQuery,
    networkError,
    chartLabels,
    chartHtml,
    bindCharts,
    SEARCH_MAX,
    modeLabel,
    validEndpoint,
    pointValue,
    pointLabel,
    gtFirstTab,
  };
  if (typeof module !== "undefined") module.exports = api;
  global.MZDataCore = api;
})(typeof window !== "undefined" ? window : globalThis);
