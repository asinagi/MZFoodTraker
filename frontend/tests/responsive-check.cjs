/* Real-Chrome responsive check of the FE-P1 fixes (Playwright + installed Chrome), read-only GETs only.

   NODE_PATH=<folder with playwright> CHROMIUM_PATH=<chrome.exe> node frontend/tests/responsive-check.cjs <base url> <out dir> [mock|real]
   mock: base url = frontend/serve.py on the Mock API (python -m food_trends.app_mock); real: any running frontend (no NAVER press).
   Per width (320/360/390/430/1280): no horizontal page scroll; detail first screen shows the name, one mode line and the
   per-source summary; 7/30/90-day observation charts and (mock) NAVER 7/30/90-day charts fit their box with every point drawn;
   tapping a bar reads out the exact API value; no UTC, internal names or raw codes on screen; console errors and >=400 responses. */
const {chromium} = require("playwright"), fs = require("node:fs"), path = require("node:path");
const [base = "http://127.0.0.1:8098", outArg = "responsive", label = "mock"] = process.argv.slice(2);
const out = path.resolve(outArg); fs.mkdirSync(out, {recursive: true});
const WIDTHS = [[320, 640], [360, 740], [390, 844], [430, 932], [1280, 800]];
const results = [], consoleErrors = [], pageErrors = [], bad = [];
const ok = (cond, msg) => { if (!cond) throw Error(msg); };
async function step(name, fn) {
  try { const d = await fn(); results.push({name, result: "PASS", detail: d}); console.log("PASS | " + name + (d ? " | " + JSON.stringify(d) : "")); }
  catch (e) { results.push({name, result: "FAIL", detail: String(e.message).split("\n")[0]}); console.log("FAIL | " + name + " | " + String(e.message).split("\n")[0]); }
}
const pageScroll = (page) => page.evaluate(() => ({doc: document.documentElement.scrollWidth, win: window.innerWidth}));
const FORBIDDEN = /UTC|B8|검색 관심|serve\.py|api-port|\[(?:INVALID|FOOD|DATA)_[A-Z_]+\]/;

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || undefined});
  for (const [w, h] of WIDTHS) {
    const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: w < 768, deviceScaleFactor: 1});
    const page = await ctx.newPage();
    page.on("console", (m) => { if (m.type() === "error") consoleErrors.push({w, text: m.text().slice(0, 200)}); });
    page.on("pageerror", (e) => pageErrors.push({w, text: e.message.slice(0, 200)}));
    page.on("response", (r) => { if (r.status() >= 400) bad.push({w, status: r.status(), url: r.url().replace(base, "")}); });
    await step(w + "px home: no horizontal scroll, no UTC/internal names", async () => {
      await page.goto(base + "/#/home");
      // frontend redesign (79200ad): the approved-food list is in the 전체 메뉴 tab (hidden on first view); a row is a button
      await page.locator("#phone-home .menu-grid [data-open-detail]").first().waitFor({state: "attached", timeout: 20000});
      await page.locator("#top-rising-body .top-row, #top-rising-body .empty-data, #top-rising-body .live-error").first().waitFor({timeout: 20000});
      const s = await pageScroll(page), text = await page.locator("#phone-home").innerText();
      await page.screenshot({path: path.join(out, w + "-home.png")});
      ok(s.doc <= s.win, "page scrolls sideways " + s.doc + " > " + s.win);
      ok(!FORBIDDEN.test(text), "forbidden text: " + text.match(FORBIDDEN));
      return {scrollWidth: s.doc};
    });
    const food = label === "mock" ? "FOOD_MOCK_DUJJONKU" : null;
    let target = food;
    if (!target) target = await page.locator("#phone-home .menu-grid [data-open-detail]").first().getAttribute("data-open-detail");
    await step(w + "px detail first screen: name, one mode line, per-source summary", async () => {
      await page.goto(base + "/#/menus/" + target);
      await page.locator("#live-summary li").first().waitFor({timeout: 20000});
      await page.locator("#interest .live-source-card").first().waitFor({timeout: 20000});
      await page.evaluate(() => document.getElementById("detail-scroll")?.scrollTo(0, 0));
      const r = await page.evaluate(() => {
        const vis = (el) => { const b = el.getBoundingClientRect(); return b.height > 0 && b.top < innerHeight && b.bottom > 0; };
        const firstRow = document.querySelector("#live-summary li");
        return {name: vis(document.getElementById("detail-menu-name")), summaryRow: vis(firstRow), rows: document.querySelectorAll("#live-summary li").length,
          modeLines: document.querySelectorAll("#phone-detail .menu-heading .live-mode").length,
          mockBadge: !!document.querySelector("#live-detail-mode .live-mock-badge"),
          text: document.querySelector("#phone-detail .menu-heading").innerText};
      });
      await page.screenshot({path: path.join(out, w + "-detail-first.png")});
      ok(r.name && r.summaryRow, "name or summary not on the first screen " + JSON.stringify(r));
      ok(r.modeLines === 1, "mode lines " + r.modeLines);
      if (label === "mock") ok(r.mockBadge, "Mock badge missing");
      ok(!FORBIDDEN.test(r.text) && !/[A-Z][A-Z_]{5,}/.test(r.text.replace(/\[MOCK\]/g, "")), "code/forbidden text in heading: " + r.text.slice(0, 120));
      return {rows: r.rows, mockBadge: r.mockBadge};
    });
    for (const period of ["7d", "30d", "90d"]) {
      await step(w + "px observations " + period + ": every point drawn, chart fits, no page scroll", async () => {
        await page.selectOption("#live-period", period);
        const n = period === "90d" ? null : Number(period.slice(0, -1));
        await page.waitForFunction((n) => { const c = document.querySelector("#interest .live-source-card [data-chart]"); return c && (!n || c.querySelectorAll(".live-column").length === n); }, n, {timeout: 20000});
        const r = await page.evaluate(() => [...document.querySelectorAll("#interest [data-chart]")].map((c) => ({cols: c.querySelectorAll(".live-column").length,
          over: c.scrollWidth - c.clientWidth, labels: [...c.querySelectorAll(".live-column>span")].filter((s) => getComputedStyle(s).visibility !== "hidden").length,
          lastLabelled: getComputedStyle(c.querySelector(".live-column:last-child>span")).visibility !== "hidden"})));
        const s = await pageScroll(page);
        await page.locator("#interest").screenshot({path: path.join(out, w + "-observations-" + period + ".png")});
        ok(r.length > 0, "no chart");
        ok(r.every((c) => c.over <= 1), "chart wider than its box " + JSON.stringify(r));
        ok(r.every((c) => c.labels <= 7 && c.lastLabelled), "labels " + JSON.stringify(r));
        ok(s.doc <= s.win, "page scrolls sideways " + s.doc);
        const text = await page.locator("#interest").innerText();
        ok(!FORBIDDEN.test(text) && !/[A-Z][A-Z_]{5,}/.test(text.replace(/\[MOCK\]/g, "")), "code/forbidden text: " + (text.match(FORBIDDEN) || text.match(/[A-Z][A-Z_]{5,}/)));
        return r.map((c) => c.cols);
      });
    }
    if (label === "mock") for (const period of ["7d", "30d", "90d"]) {
      await step(w + "px NAVER " + period + ": fits, tap reads the exact API value, Mock marked", async () => {
        await page.locator('#phone-detail .section-tabs a[data-anchor="trend-long"]').click();  // redesign: 장기 추세 is a tab panel
        await page.waitForFunction(() => !document.getElementById("live-naver-go").disabled, null, {timeout: 15000});
        await page.selectOption("#live-naver-period", period);
        const api = await page.evaluate(async ([id, p]) => (await (await fetch("/api/v1/foods/" + id + "/search-interest?period=" + p)).json()).data.points, [target, period]);
        await page.click("#live-naver-go");
        await page.waitForFunction((n) => document.querySelectorAll("#live-naver [data-chart] .live-column").length === n, api.length, {timeout: 15000});
        const box = await page.locator("#live-naver .chart-bars").boundingBox();
        const i = Math.floor(api.length / 3);
        await page.locator("#live-naver [data-chart]").scrollIntoViewIfNeeded();
        const box2 = await page.locator("#live-naver .chart-bars").boundingBox();
        const x = box2.x + (i + 0.5) * (box2.width / api.length), y = box2.y + box2.height / 2;
        if (w < 768) await page.touchscreen.tap(x, y); else await page.mouse.click(x, y);
        const readout = await page.locator("#live-naver .chart-readout").innerText();
        const expect = api[i].date.slice(5) + " · " + String(api[i].ratio);
        const r = await page.evaluate(() => { const c = document.querySelector("#live-naver [data-chart]"); return {over: c.scrollWidth - c.clientWidth, head: document.querySelector("#live-naver .live-mode").innerText}; });
        const s = await pageScroll(page);
        await page.locator("#live-naver").screenshot({path: path.join(out, w + "-naver-" + period + ".png")});
        ok(box && r.over <= 1, "NAVER chart wider than its box " + r.over);
        ok(s.doc <= s.win, "page scrolls sideways " + s.doc);
        ok(readout.startsWith(expect), "readout '" + readout + "' != API '" + expect + "'");
        ok(/Mock · 가상 데이터/.test(r.head) && /NAVER에 조회하지 않음/.test(r.head), "Mock not marked: " + r.head);
        return {points: api.length, tapped: i, readout};
      });
    }
    if (w === 390) await step("390px search: 120 characters cannot be sent; a readable limit", async () => {
      await page.goto(base + "/#/search");
      await page.locator("#search-query").fill("가".repeat(120));
      const len = await page.locator("#search-query").evaluate((e) => e.value.length);
      await page.evaluate(() => { location.hash = "#/search?q=" + encodeURIComponent("가".repeat(120)); });
      await page.locator("#search-error").waitFor({state: "visible", timeout: 10000});
      const text = await page.locator("#search-error").innerText();
      await page.screenshot({path: path.join(out, "390-search-too-long.png")});
      ok(len <= 100, "input accepted " + len + " characters");
      ok(/100자까지/.test(text) && !FORBIDDEN.test(text), "message: " + text);
      return {inputLength: len, message: text.replace(/\s+/g, " ").slice(0, 80)};
    });
    await ctx.close();
  }
  const summary = {base, label, chrome: browser.version(), total: results.length, passed: results.filter((r) => r.result === "PASS").length,
    failed: results.filter((r) => r.result === "FAIL").length, consoleErrors, pageErrors, badResponses: bad, results};
  fs.writeFileSync(path.join(out, "result.json"), JSON.stringify(summary, null, 1));
  console.log("total " + summary.total + ", passed " + summary.passed + ", failed " + summary.failed + ", console errors " + consoleErrors.length + ", page errors " + pageErrors.length + ", >=400 " + bad.length);
  await browser.close();
  process.exitCode = summary.failed || pageErrors.length ? 1 : 0;
})().catch((e) => { console.error(e); process.exitCode = 1; });
