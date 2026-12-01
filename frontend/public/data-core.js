(function (global) {
  "use strict";
  const safeText = (v) => (v == null ? "" : String(v));
  function validateReport(report) {
    if (
      !report ||
      typeof report !== "object" ||
      !Array.isArray(report.products) ||
      (
      !(typeof report.food === "string" && report.food.trim()) &&
      !(typeof report.ingredient === "string" && report.ingredient.trim()))
    )
      throw Error(
        "foodsafety.lookup 결과 JSON이 필요합니다. food 또는 ingredient, products를 확인하세요.",
      );
    if (report.products.length > 10000)
      throw Error("최대 10,000개 제품까지 열 수 있습니다.");
    for (const key of ['source','fetched_at','search_term']) {
      if (report[key] != null && typeof report[key] !== 'string') throw Error(key + '는 문자열이어야 합니다.');
    }
    if (report.aliases_searched != null && (!Array.isArray(report.aliases_searched) || report.aliases_searched.some(v => typeof v !== 'string')))
      throw Error('aliases_searched는 문자열 목록이어야 합니다.');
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
    return { ...report, products, food: typeof report.food === "string" && report.food.trim() ? report.food : report.ingredient, report_kind: typeof report.food === "string" && report.food.trim() ? "food" : "ingredient" };
  }
  function modeLabel(meta) {
    if (meta?.data_mode === "mock" || meta?.observation_origin === "mock")
      return "Mock · 가상 관측 데이터";
    if (
      meta?.data_mode === "database" &&
      meta?.observation_origin === "live_api"
    )
      return "DB 관측 기록 · 실시간 조회 아님";
    return "출처 확인 필요";
  }
  function validEndpoint(path) {
    return /^\/api\/v1\/(health|foods(?:\/[A-Za-z0-9_-]{1,128}(?:\/(?:timeline|metrics|public-supply|videos|search-interest))?)?|sources\/status|trends\/rankings)(?:\?[^#]*)?$/.test(
      path,
    );
  }
  // B8 FOOD_ID. A 식품안전나라 품목보고번호(report_no) is a different identifier and never goes through this check.
  const validFoodId = (id) => typeof id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(id);
  const SUPPLY_COUNT_LABEL = "품목제조보고 신고 제품 수 · 판매량·생산량이 아닙니다";
  // One source's period value from /metrics. null stays null (미관측); 0 is an observed zero.
  function metricView(metric) {
    const current = metric?.current || {};
    const observed = current.value_state === "OBSERVED" && typeof current.value === "number" && Number.isFinite(current.value);
    const change = metric?.change || {};
    return {
      value: observed ? current.value : null,
      label: observed ? String(current.value) : ({
        NOT_OBSERVED: "미관측", INSUFFICIENT_COVERAGE: "관측 부족", EVIDENCE_EXPIRED: "근거 만료",
      }[current.value_state] || "확인 필요"),
      coverage: current.coverage || "NONE",
      observedDays: current.day_counts?.observed ?? null,
      change: change.state === "COMPARABLE" && typeof change.absolute === "number"
        ? (change.absolute > 0 ? "+" : "") + change.absolute + " (이전 기간 대비)"
        : change.reason ? "비교 불가 · " + change.reason : "비교 불가",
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
      datasets: Array.isArray(provider.datasets) ? provider.datasets.map(safeText) : [],
      mock: provider.origin === "mock",
      originLabel: provider.origin === "mock" ? "가상 데이터 · 실제 신고 기록 아님"
        : data.state === "NOT_COLLECTED" ? "실제 데이터 서버 · 저장된 조회 기록 없음" : "공공데이터 조회 기록",
      fetchedAt: data.fetched_at || null,
      notes: Array.isArray(data.notes) ? data.notes.map(safeText) : [],
      countLabel: SUPPLY_COUNT_LABEL,
    };
    if (data.state === "NOT_COLLECTED")
      return { ...base, collected: false, counts: null, months: [], ingredients: [], products: [],
        summary: "아직 공공데이터를 조회하지 않았어요. 신고 제품 0건과 다릅니다." };
    const c = data.counts || {};
    return {
      ...base, collected: true, counts: c,
      summary: "신고 제품 " + c.products + "건 (음식 자체 " + c.core_products + " · 파생 " + c.derived_products + ")",
      capped: c.products >= 1000,  // one request returns at most 1,000 rows: the real number can be larger
      range: [data.first_permitted_on, data.latest_permitted_on],
      months: (data.monthly_permits || []).map((m) => ({ month: m.month, products: m.products })),
      basis: data.ingredient_basis === "core" ? "음식 자체 제품 기준" : "전체 신고 제품 기준",
      ingredients: (data.top_ingredients || []).map((i) => ({
        name: safeText(i.ingredient), products: i.products,
        share: Math.round(i.share * 100) + "% 제품에 기재 (함량 아님)", estimated: i.estimated === true,
      })),
      products: (data.recent_products || []).map((p) => ({
        report_no: typeof p.report_no === "string" && p.report_no ? p.report_no : null,
        name: safeText(p.name), maker: safeText(p.maker), food_type: safeText(p.food_type),
        permitted_on: p.permitted_on || null, match: p.match,
      })),
    };
  }
  // "지금 뜨는 음식": the latest observed day of one source per food, largest first. Not a 7-day ranking and never a sum of sources.
  function latestObserved(entries) {
    return entries.map(({ food, series }) => {
      const points = (series?.availability === "INCLUDED" ? series.points : []).filter((p) => pointValue(p) !== null);
      const last = points[points.length - 1];
      return last ? { food, date: last.start_date, value: pointValue(last), coverage: last.coverage, complete: last.complete === true } : null;
    }).filter(Boolean).sort((a, b) => b.value - a.value || (a.date < b.date ? 1 : -1));
  }
  function kstToday(now = new Date()) { return new Date(now.getTime() + 9 * 3600 * 1000).toISOString().slice(0, 10); }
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
      naver_not_configured: "NAVER 실시간 조회가 꺼져 있어요(인증 정보 또는 운영 설정 필요).",
      naver_daily_budget: "오늘 NAVER 조회 한도를 다 썼어요. 내일 다시 조회해 주세요.",
      naver_debounced: "방금 같은 조회를 했어요. 몇 초 뒤 다시 눌러 주세요.",
      naver_authentication: "NAVER 인증에 실패했어요. 관리자에게 인증 정보 확인을 요청하세요.",
      naver_rate_limited: "NAVER 호출 제한에 걸렸어요. 잠시 후 다시 시도해 주세요.",
      naver_upstream: "NAVER 응답에 문제가 있어요. 잠시 후 다시 시도해 주세요.",
    }[reason];
    const known = byReason || {
      FOOD_NOT_FOUND: "이 음식을 찾을 수 없어요. 병합·삭제되었거나 주소가 잘못됐을 수 있어요.",
      DATA_UNAVAILABLE: "데이터 저장소를 지금 읽을 수 없어요.",
    }[e?.code];
    const message = known || e?.message || "조회 실패 (" + status + ")";
    const error = Error(message + (e?.code ? " [" + e.code + "]" : ""));
    error.status = status; error.code = e?.code || null; error.reason = reason;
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
    const text = [report.source, report.data_mode, ...report.products.map(p => p.report_no)].join(" ");
    return /mock|synthetic|합성|가상|TEST_/i.test(text)
      ? "합성 예시 · 실제 수집 자료 아님"
      : "가져온 자료 · 원본 대조 필요";
  }
  function relationLabel(product, report) {
    if (report.report_kind === "ingredient") {
      if (product.ingredient_use !== true) return "재료용 여부 확인 필요";
      return product.basis === "usage" ? "용도 문구 기준 · 재료용 추정"
        : product.basis === "name" ? "제품명 기준 · 재료용 추정" : "재료용 추정 · 규칙 확인 필요";
    }
    return product.match === "core" ? "음식 자체·변형 후보 · 이름 규칙"
      : product.match === "derived" ? "파생 제품 후보 · 이름 규칙" : "메뉴 관련성 확인 필요";
  }
  function reportSummary(report) {
    const products = report.products;
    const expected = report.report_kind === "ingredient" ? report.counts?.ingredient_use : report.counts?.products;
    return {
      products: products.length,
      withMaterials: products.filter(p => typeof p.raw_materials === "string" && p.raw_materials.trim()).length,
      warning: typeof expected === "number" && expected !== products.length
        ? "파일의 요약 건수와 제품 목록 수가 다릅니다. 원본 집계를 확인해 주세요." : null
    };
  }
  function ingredientEvidence(report, term) {
    const needle = String(term || "").trim().toLocaleLowerCase();
    if (!needle) return {term: "", matched: [], withMaterials: reportSummary(report).withMaterials};
    return {
      term: String(term).trim(),
      matched: report.products.filter(p => typeof p.raw_materials === "string" && p.raw_materials.toLocaleLowerCase().includes(needle)).map(p => p.report_no),
      withMaterials: reportSummary(report).withMaterials
    };
  }
  function snapshotEvidence(food, body, sourceCode) {
    const series = body?.data?.series?.find(s => s.source_code === sourceCode);
    if (!series) throw Error("선택한 관측 출처가 응답에 없습니다.");
    return JSON.parse(JSON.stringify({
      food_id: food.food_id, source: sourceCode, period: body.data.period,
      generated_at: body.meta?.generated_at, origin: modeLabel(body.meta),
      series, snapshot_version: 1
    }));
  }

  const api = {
    reportChoices, reportOrigin, relationLabel, reportSummary, ingredientEvidence, snapshotEvidence,
    validateReport,
    validFoodId, metricView, supplyView, apiError, latestObserved, kstToday, serverToday,
    modeLabel,
    validEndpoint,
    pointValue,
    pointLabel,
  };
  if (typeof module !== "undefined") module.exports = api;
  global.MZDataCore = api;
})(typeof window !== "undefined" ? window : globalThis);
