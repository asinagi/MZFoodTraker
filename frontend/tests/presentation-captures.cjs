/* Presentation captures of the user screens on a running frontend (real or Mock), Playwright + installed Chrome.

   NODE_PATH=<playwright> CHROMIUM_PATH=<chrome.exe> node frontend/tests/presentation-captures.cjs <base url> <out dir> [--naver]
   GET requests only, except one press of the NAVER button with --naver (one NAVER DataLab request, nothing stored).
   Writes PNGs and captures.json (what each screen showed, the data mode, the API answers used). Mock answers are labelled. */
const {chromium} = require("playwright"), fs = require("node:fs"), path = require("node:path");
const [base, outArg, flag] = process.argv.slice(2);
const out = path.resolve(outArg || "captures"); fs.mkdirSync(out, {recursive: true});
const log = {base, at: new Date().toISOString(), screens: [], consoleErrors: [], pageErrors: [], badResponses: []};

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || undefined});
  const ctx = await browser.newContext({viewport: {width: 390, height: 844}, deviceScaleFactor: 2, hasTouch: true});
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") log.consoleErrors.push(m.text().slice(0, 200)); });
  page.on("pageerror", (e) => log.pageErrors.push(e.message.slice(0, 200)));
  page.on("response", (r) => { if (r.status() >= 400) log.badResponses.push(r.status() + " " + r.url().replace(base, "")); });
  const shot = async (name, note, locator) => {
    const file = name + ".png";
    if (locator) {  // scroll the section to the top of the detail scroller, let lazy images load, then capture the viewport
      await locator.evaluate((el) => el.scrollIntoView({block: "start"}));
      await page.waitForTimeout(400);
      await locator.evaluate((el) => Promise.all([...el.querySelectorAll("img")].map((i) => { i.loading = "eager"; return i.complete ? 0 : new Promise((r) => { i.onload = i.onerror = r; setTimeout(r, 5000); }); })));
      await page.screenshot({path: path.join(out, file)});
    } else await page.screenshot({path: path.join(out, file)});
    log.screens.push({file, note});
  };
  const mode = async () => (await page.locator(page.url().includes("#/menus/") ? "#live-detail-mode" : "#live-home-mode").innerText().catch(() => "")).replace(/\s+/g, " ");

  await page.goto(base + "/#/home");
  await page.locator("#phone-home .menu-grid .live-card").first().waitFor({timeout: 30000});
  await page.locator("#live-trending .live-trend, #live-trending .empty-data").first().waitFor({timeout: 30000});
  await shot("01-home", "사용자 홈: 지금 뜨는 음식(Instagram 관측) · " + await mode());
  await page.locator("#live-trending").screenshot({path: path.join(out, "02-trending.png")});
  log.screens.push({file: "02-trending.png", note: (await page.locator("#live-trending").innerText()).replace(/\s+/g, " ").slice(0, 400)});
  await page.locator("#phone-home .menu-grid").scrollIntoViewIfNeeded();
  await shot("03-home-foods", "승인 음식 목록(최근 관측순)");

  const food = await page.locator("#phone-home .menu-grid .live-card").first().getAttribute("data-open-detail");
  const name = (await page.locator("#phone-home .menu-grid .live-card .menu-card-title").first().innerText()).trim();
  await page.goto(base + "/#/search");
  await page.locator("#search-query").fill(name.replace(/^\[MOCK\]\s*/, "").slice(0, 2));
  await page.locator("#search-query").press("Enter");
  await page.locator("#search-result-list .search-result").first().waitFor({timeout: 30000});
  await shot("04-search", "음식 검색(대표명·승인 별칭): " + (await page.locator("#search-count").innerText()));

  await page.goto(base + "/#/menus/" + food);
  await page.locator("#live-summary li").first().waitFor({timeout: 30000});
  await page.locator("#interest .live-source-card").first().waitFor({timeout: 30000});
  await page.evaluate(() => document.getElementById("detail-scroll")?.scrollTo(0, 0));
  await shot("05-detail-first", "음식 상세 첫 화면: " + name + " · " + await mode());
  for (const period of ["7d", "30d"]) {
    await page.selectOption("#live-period", period);
    await page.waitForFunction((n) => document.querySelector("#interest [data-chart]")?.querySelectorAll(".live-column").length === n, period === "7d" ? 7 : 30, {timeout: 30000});
    await shot("06-observations-" + period, "출처별 관측 추이 " + period, page.locator("#interest"));
  }
  await page.locator("#live-supply .supply-count, #live-supply .empty-data").first().waitFor({timeout: 30000});
  await shot("07-public-supply", "식품안전나라 신고 제품·원재료: " + (await page.locator("#live-supply").innerText()).replace(/\s+/g, " ").slice(0, 200), page.locator("#products"));
  await page.locator("#live-videos .live-video, #live-videos .empty-data").first().waitFor({timeout: 30000});
  await shot("08-youtube", "최근 YouTube 영상(영상별 값, 합산 없음)", page.locator("#live-videos"));
  if (flag === "--naver") {
    await page.selectOption("#live-naver-period", "30d");
    await page.click("#live-naver-go");
    await page.locator("#live-naver [data-chart], #live-naver .live-error").first().waitFor({timeout: 30000});
    await shot("09-naver", "NAVER 검색어 트렌드(누를 때만 조회, 저장 안 함): " + (await page.locator("#live-naver .live-mode, #live-naver .live-error").first().innerText()).replace(/\s+/g, " "), page.locator("#live-naver"));
  }
  await page.goto(base + "/#/home");
  await page.locator("#live-status").evaluate((d) => { d.open = true; });
  await page.locator("#live-status .live-status-list").waitFor({timeout: 30000});
  await shot("10-source-status", "출처별 수집 상태(사용자 화면): " + (await page.locator("#live-status").innerText()).replace(/\s+/g, " ").slice(0, 300), page.locator("#live-status"));
  const desk = await browser.newContext({viewport: {width: 1280, height: 800}});
  const dp = await desk.newPage();
  await dp.goto(base + "/#/menus/" + food);
  await dp.locator("#live-summary li").first().waitFor({timeout: 30000});
  await dp.screenshot({path: path.join(out, "11-desktop-detail.png")});
  log.screens.push({file: "11-desktop-detail.png", note: "데스크톱 1280px 상세"});
  fs.writeFileSync(path.join(out, "captures.json"), JSON.stringify(log, null, 1));
  console.log(JSON.stringify({screens: log.screens.length, consoleErrors: log.consoleErrors.length, pageErrors: log.pageErrors.length, bad: log.badResponses}));
  await browser.close();
})().catch((e) => { console.error(e); process.exitCode = 1; });
