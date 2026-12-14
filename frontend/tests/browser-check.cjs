/* Real-browser check of the mobile frontend (installed Chrome through Playwright). Moved here from
   reports/integration-audit-2026-12-01/browser_check.cjs (FE-P2-10) and updated for the FE-P1 fixes (fit-to-width charts,
   the FOOD_ID in data-food-id instead of on screen, the 100-character search limit). Read-only: it only loads pages and
   sends GET requests through frontend/serve.py; review records go to the test browser's own localStorage.

   NODE_PATH=<folder with playwright> CHROMIUM_PATH=<chrome.exe> node browser_check.cjs <label> <base url> [out dir]
     label "mock": base url is a serve.py connected to python -m food_trends.app_mock (all scenarios)
     label "real": base url is the running frontend on the read-only production app API (viewing scenarios only)
*/
const {chromium} = require('playwright'), fs = require('node:fs'), path = require('node:path');
const [label = 'mock', base = 'http://127.0.0.1:8098', outArg] = process.argv.slice(2);
const out = path.resolve(outArg || path.join(process.cwd(), 'browser-check', label));
fs.mkdirSync(out, {recursive: true});
const WIDTHS = [[360, 740], [375, 812], [390, 844], [430, 932], [768, 1024], [1280, 800]];
const results = [], consoleErrors = [], pageErrors = [], badResponses = [];
const record = (name, result, detail) => { results.push({name, result, detail}); console.log(result + ' | ' + name + (detail ? ' | ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : '')); };
async function step(name, fn) {
  try { const detail = await fn(); record(name, 'PASS', detail); }
  catch (error) { record(name, 'FAIL', String(error.message || error).split('\n')[0].slice(0, 300)); }
}
const expect = (ok, message) => { if (!ok) throw Error(message); };

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || undefined});
  const version = browser.version();
  async function open(width, height, hash = '#/home') {
    const context = await browser.newContext({viewport: {width, height}, hasTouch: width < 768, deviceScaleFactor: 1});
    const page = await context.newPage();
    page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push({width, text: m.text().slice(0, 200)}); });
    page.on('pageerror', (e) => pageErrors.push({width, text: e.message.slice(0, 200)}));
    page.on('response', (r) => { if (r.status() >= 400) badResponses.push({width, status: r.status(), url: r.url().replace(base, '')}); });
    if (hash !== null) await page.goto(base + '/' + hash); // null: the caller installs routes first, then navigates
    return {context, page};
  }
  // frontend redesign (79200ad), trend-v2.0 tabs: home opens on the 유행 음식 tab; the approved-food list (and its loading and error
  // states) sits behind the 전체 메뉴 tab, and a food row is a button with data-open-detail
  const homeCards = (page) => page.locator('#phone-home .menu-grid [data-open-detail]');
  const showAll = async (page) => { const tab = page.locator('#home-cat-tabs [data-home-tab="all"]'); await tab.waitFor({timeout: 20000}); await tab.click(); };
  const waitHome = async (page) => { await showAll(page); await homeCards(page).first().waitFor({timeout: 20000}); };
  // trend-v2.0: the 유행 음식 tab opens first; its 지금 뜨는 음식 list settles on rows, an empty or Mock note, or an error
  const topSettled = '#top-rising-body .top-row, #top-rising-body .empty-data, #top-rising-body .live-error';
  // Elements that stick out of the viewport horizontally, and whether the page itself scrolls sideways.
  const overflow = (page) => page.evaluate(() => {
    const vw = document.documentElement.clientWidth, bad = [];
    for (const el of document.querySelectorAll('body *')) {
      if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
      const r = el.getBoundingClientRect();
      if (r.width && r.height && (r.right > vw + 1 || r.left < -1)) {
        let clipped = false;
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
          const o = getComputedStyle(p).overflowX;
          if (o !== 'visible') { clipped = true; break; }
        }
        if (!clipped) bad.push((el.id ? '#' + el.id : el.tagName.toLowerCase() + '.' + String(el.className).split(' ')[0]) + ' right=' + Math.round(r.right));
      }
    }
    return {viewport: vw, pageScrollWidth: document.scrollingElement.scrollWidth, sticking: bad.slice(0, 8)};
  });
  // Text cut off inside its own box (single-line clipping) on the visible screen.
  const smallTargets = (page) => page.evaluate(() => [...document.querySelectorAll('.view-active button, .view-active a, .view-active select, .view-active input')]
    .filter((el) => el.offsetParent).map((el) => ({el, r: el.getBoundingClientRect()})).filter(({r}) => r.width && r.height && (r.height < 32 || r.width < 32))
    .map(({el, r}) => (el.textContent.trim().slice(0, 14) || el.getAttribute('aria-label') || el.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height)).slice(0, 12));

  // ---- 1. every width: first visit, home, detail, search, saved
  for (const [width, height] of WIDTHS) {
    const {context, page} = await open(width, height, '');
    await step(width + 'px first visit shows the welcome screen', async () => {
      await page.locator('#welcome-title').waitFor({timeout: 10000});
      expect(page.url().endsWith('#/welcome'), 'route is ' + page.url());
      await page.screenshot({path: path.join(out, width + '-0-welcome.png')});
    });
    await step(width + 'px home lists foods from the API', async () => {
      await page.locator('a.welcome-start').click();
      await page.locator(topSettled).first().waitFor({timeout: 25000});
      await page.screenshot({path: path.join(out, width + '-1-home.png'), fullPage: true});
      let o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow ' + JSON.stringify(o));
      await waitHome(page);
      await page.screenshot({path: path.join(out, width + '-1b-home-all.png'), fullPage: true});
      o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow (전체 메뉴) ' + JSON.stringify(o));
      return {cards: await homeCards(page).count(), mode: (await page.locator('#live-home-mode').innerText()).slice(0, 90)};
    });
    await step(width + 'px detail renders observations and public data', async () => {
      await homeCards(page).first().click();
      await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
      await page.screenshot({path: path.join(out, width + '-2-detail.png'), fullPage: true});
      let o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow ' + JSON.stringify(o));
      // frontend redesign (79200ad): the detail sections are tab panels; 시장 제품화 holds the public data
      await page.locator('#phone-detail .section-tabs a[data-anchor="products"]').click();
      await page.locator('#live-supply > *:not(.loading-caption)').first().waitFor({timeout: 20000});
      await page.screenshot({path: path.join(out, width + '-2b-detail-products.png'), fullPage: true});
      o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow (시장 제품화) ' + JSON.stringify(o));
      return {route: page.url().split('#')[1], sourceCards: await page.locator('#live-observations .live-source-card').count()};
    });
    await step(width + 'px search screen', async () => {
      await page.goto(base + '/#/search');
      await page.locator('#search-result-list .search-result').first().waitFor({timeout: 20000});
      await page.screenshot({path: path.join(out, width + '-3-search.png')});
      const o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow ' + JSON.stringify(o));
    });
    await step(width + 'px my reviews (signed out) and login prototype', async () => {
      await page.goto(base + '/#/reviews');
      await page.locator('#saved-guest').waitFor({timeout: 10000});
      await page.screenshot({path: path.join(out, width + '-4-reviews.png')});
      await page.goto(base + '/#/login');
      await page.locator('#form-login').waitFor();
      const note = await page.locator('#phone-login .app-demo-note').innerText();
      expect(/시안/.test(note) && /실제 인증이 아닙니다/.test(note), 'no prototype notice on the login screen');
      await page.screenshot({path: path.join(out, width + '-5-login.png')});
      const o = await overflow(page);
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, 'horizontal overflow ' + JSON.stringify(o));
    });
    if (width === 390) await step('390px touch targets smaller than 32px on home', async () => {
      await page.goto(base + '/#/home'); await waitHome(page);
      return await smallTargets(page);
    });
    await context.close();
  }

  // ---- 2. behaviour at 390px
  const {context, page} = await open(390, 844, '#/home');
  await waitHome(page);
  const firstId = await homeCards(page).first().getAttribute('data-open-detail');
  const ids = await homeCards(page).evaluateAll((els) => els.map((e) => e.dataset.openDetail));

  await step('refresh on a detail route restores the same food', async () => {
    await page.goto(base + '/#/menus/' + firstId);
    await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
    const before = await page.locator('#detail-menu-name').innerText();
    await page.reload();
    await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
    expect(await page.locator('#detail-menu-name').innerText() === before, 'name changed after reload');
    return before;
  });
  await step('period switch 7d -> 30d -> 90d redraws the charts', async () => {
    const seen = {};
    for (const period of ['7d', '30d', '90d']) {
      await page.locator('#live-period').selectOption(period);
      await page.waitForFunction((p) => { const c = document.querySelector('#live-observations .live-chart .chart-bars'); return c && c.children.length === ({'7d': 7, '30d': 30}[p] || c.children.length) && !document.querySelector('#live-observations .loading-caption'); }, period, {timeout: 20000});
      seen[period] = await page.locator('#live-observations .live-chart').first().locator('.live-column').count();
      await page.screenshot({path: path.join(out, '390-detail-' + period + '.png'), fullPage: true});
    }
    expect(seen['7d'] === 7 && seen['30d'] === 30 && seen['90d'] >= 12, JSON.stringify(seen));
    return seen;
  });
  await step('30d chart fits the screen with every day drawn and the latest date labelled (FE-P1-08)', async () => {
    await page.locator('#live-period').selectOption('30d');
    await page.waitForFunction(() => document.querySelector('#live-observations .chart-bars')?.children.length === 30, null, {timeout: 20000});
    const m = await page.evaluate(() => { const chart = document.querySelector('#live-observations .live-chart'), bars = chart.querySelector('.chart-bars');
      const last = bars.lastElementChild.querySelector('span');
      return {columns: bars.children.length, chartScrollWidth: chart.scrollWidth, chartClientWidth: chart.clientWidth,
        latestLabelVisible: getComputedStyle(last).visibility !== 'hidden', latestInside: last.getBoundingClientRect().right <= chart.getBoundingClientRect().right + 1,
        labelFont: getComputedStyle(last).fontSize}; });
    expect(m.columns === 30 && m.chartScrollWidth <= m.chartClientWidth + 1 && m.latestLabelVisible && m.latestInside, JSON.stringify(m));
    return m;
  });
  await step('opening several foods one after another shows each food', async () => {
    const names = [];
    for (const id of ids.slice(0, 5)) {
      await page.goto(base + '/#/menus/' + id);
      await page.waitForFunction((x) => document.querySelector('#phone-detail .menu-heading')?.dataset.foodId === x, id, {timeout: 20000});
      names.push(await page.locator('#detail-menu-name').innerText());
    }
    expect(new Set(names).size === names.length, 'duplicate names ' + names.join(','));
    return names;
  });
  await step('browser back: home -> detail -> back returns home; search -> detail -> back returns search', async () => {
    await page.goto(base + '/#/home'); await waitHome(page);
    await homeCards(page).first().click(); await page.waitForURL(/#\/menus\//);
    await page.goBack(); await page.waitForURL(/#\/home$/);
    expect(await page.locator('#phone-home').isVisible(), 'home not visible after back');
    await page.goto(base + '/#/search?q=' + encodeURIComponent('쿠')); await page.locator('#search-result-list .search-result').first().waitFor();
    await page.locator('#search-result-list .search-result').first().click(); await page.waitForURL(/#\/menus\//);
    await page.goBack(); await page.waitForURL(/#\/search/);
    expect(await page.locator('#search-query').inputValue() === '쿠', 'search query lost after back');
  });
  await step('search: match, no match, cleared', async () => {
    await page.goto(base + '/#/search');
    await page.locator('#search-query').fill('존재하지않는음식zzz'); await page.locator('#search-query').press('Enter');
    await page.locator('#search-empty').waitFor({state: 'visible', timeout: 10000});
    const empty = await page.locator('#search-empty').innerText();
    await page.screenshot({path: path.join(out, '390-search-empty.png')});
    await page.locator('#search-query').fill(''); await page.locator('#search-query').press('Enter');
    await page.locator('#search-result-list .search-result').first().waitFor();
    return empty.replace(/\s+/g, ' ').slice(0, 80);
  });
  await step('search: a query longer than the API limit shows a readable message', async () => {
    await page.goto(base + '/#/search');
    await page.locator('#search-query').fill('가'.repeat(120));
    const typed = await page.locator('#search-query').evaluate((e) => e.value.length);
    expect(typed <= 100, 'the input took ' + typed + ' characters'); // maxlength=100 (FE-P1-05)
    await page.evaluate(() => { location.hash = '#/search?q=' + encodeURIComponent('가'.repeat(120)); }); // a pasted link bypasses maxlength
    await page.locator('#search-error').waitFor({state: 'visible', timeout: 10000});
    const text = (await page.locator('#search-error').innerText()).replace(/\s+/g, ' ');
    expect(/100자까지/.test(text) && !/INVALID_PARAMETER|serve\.py|api-port/.test(text), text);
    await page.screenshot({path: path.join(out, '390-search-too-long.png')});
    return text.slice(0, 160);
  });
  await step('unknown food id shows "not found" (no example numbers)', async () => {
    await page.goto(base + '/#/menus/FOOD_DOES_NOT_EXIST');
    await page.locator('#live-detail-mode .live-error').waitFor({timeout: 15000});
    await page.screenshot({path: path.join(out, '390-detail-not-found.png'), fullPage: true});
    return (await page.locator('#detail-menu-name').innerText());
  });
  await step('keyboard: Tab reaches a food card, Enter opens it, focus is visible', async () => {
    await page.goto(base + '/#/home'); await waitHome(page);
    let reached = false, outline = '';
    for (let i = 0; i < 40 && !reached; i++) {
      await page.keyboard.press('Tab');
      reached = await page.evaluate(() => !!document.activeElement?.matches('#phone-home [data-open-detail]'));
      if (reached) outline = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle + ' ' + getComputedStyle(document.activeElement).outlineWidth);
    }
    expect(reached, 'a food card was not reached in 40 Tab presses');
    await page.keyboard.press('Enter'); await page.waitForURL(/#\/menus\//, {timeout: 5000});
    return {outline};
  });
  await step('accessibility basics on the detail screen (names, alt, lang)', async () => {
    await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
    const a = await page.evaluate(() => ({
      lang: document.documentElement.lang,
      unnamedButtons: [...document.querySelectorAll('.view-active button, .view-active a')].filter((b) => b.offsetParent && !(b.textContent.trim() || b.getAttribute('aria-label') || b.title)).length,
      imagesWithoutAlt: [...document.querySelectorAll('.view-active img')].filter((i) => i.offsetParent && !i.hasAttribute('alt')).length,
      unlabelledInputs: [...document.querySelectorAll('.view-active input, .view-active select, .view-active textarea')].filter((i) => i.offsetParent && !(i.labels?.length || i.getAttribute('aria-label'))).length,
    }));
    expect(a.lang === 'ko' && !a.unnamedButtons && !a.imagesWithoutAlt && !a.unlabelledInputs, JSON.stringify(a));
    return a;
  });

  // ---- 3. review records in this browser
  await step('save a review (prototype login), edit the memo, reload: the record is restored', async () => {
    await page.goto(base + '/#/menus/' + firstId);
    await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
    await page.locator('#phone-detail .detail-footer .primary').click();
    await page.locator('#form-login').waitFor({state: 'visible'});
    await page.locator('#login-email').fill('tester@example.com'); await page.locator('#login-password').fill('not-a-real-password');
    await page.locator('#form-login button[type=submit]').click();
    await page.locator('#phone-detail.show-save').waitFor({timeout: 5000});
    await page.locator('[data-save-next]').filter({visible: true}).click();
    await page.locator('#saved-list .saved-card').first().waitFor();
    await page.locator('#saved-list .saved-main').first().click();
    await page.locator('[data-edit-memo]').filter({visible: true}).click();
    await page.locator('#memo-input').fill('최소 주문량 확인 — 검증 메모');
    await page.locator('[data-apply-editor]').filter({visible: true}).click();
    await page.reload();
    await page.goto(base + '/#/reviews');
    await page.locator('#saved-list .saved-card').first().waitFor({timeout: 10000});
    await page.locator('#saved-list .saved-main').first().click();
    const memo = await page.locator('#resume-memo').innerText();
    expect(memo.includes('검증 메모'), 'memo after reload: ' + memo);
    await page.screenshot({path: path.join(out, '390-review-restored.png')});
    return {stored: await page.evaluate(() => Object.keys(JSON.parse(localStorage.getItem('mz-maker:mobile-demo:v1')).records))};
  });
  await step('sign out and sign in again keeps the saved record', async () => {
    await page.goto(base + '/#/account');
    await page.locator('[data-logout]').filter({visible: true}).click();
    const kept = await page.evaluate(() => Object.keys(JSON.parse(localStorage.getItem('mz-maker:mobile-demo:v1')).records).length);
    expect(kept === 1, 'records in storage after sign-out: ' + kept);
  });
  await step('RISK CHECK: opening ?session=member must not replace saved records', async () => {
    const before = await page.evaluate(() => localStorage.getItem('mz-maker:mobile-demo:v1'));
    await page.goto(base + '/?session=member#/reviews');
    await page.waitForTimeout(800);
    const after = await page.evaluate(() => Object.keys(JSON.parse(localStorage.getItem('mz-maker:mobile-demo:v1')).records));
    await page.evaluate((v) => localStorage.setItem('mz-maker:mobile-demo:v1', v), before);
    expect(after.includes(firstId), 'saved record was replaced by demo records: ' + after.join(','));
  });
  await context.close();

  // ---- 4. failure, slow network, empty and long data (mock server only: responses are rewritten in the test browser)
  if (label === 'mock') {
    await step('API down: error + retry on home, no example data; retry recovers', async () => {
      const {context, page} = await open(390, 844, null);
      let down = true;
      await page.route('**/api/v1/**', (route) => down ? route.fulfill({status: 502, contentType: 'application/json', body: JSON.stringify({error: {message: 'B8 서버에 연결하지 못했습니다.'}})}) : route.continue());
      await page.goto(base + '/#/home'); await showAll(page);
      await page.locator('#phone-home .menu-grid .live-error').waitFor({timeout: 15000});
      expect(await homeCards(page).count() === 0, 'cards shown while the API is down');
      await page.screenshot({path: path.join(out, '390-api-down.png'), fullPage: true});
      down = false;
      await page.locator('#phone-home .menu-grid [data-live-retry]').click();
      await waitHome(page);
      const trending = await page.locator('#top-rising-body').innerText();
      await page.screenshot({path: path.join(out, '390-api-recovered.png'), fullPage: true});
      await context.close();
      return {trendingAfterRetry: trending.replace(/\s+/g, ' ').slice(0, 70)};
    });
    await step('API 503 on the detail screen: each block shows its error and a retry', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route('**/api/v1/foods/**', (route) => route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({error: {code: 'DATA_UNAVAILABLE', message: '저장소 사용 불가', details: []}, meta: {}})}));
      await page.goto(base + '/#/menus/' + firstId);
      await page.locator('#live-observations .live-error').waitFor({timeout: 15000});
      await page.locator('#live-supply .live-error').waitFor({timeout: 15000});
      await page.screenshot({path: path.join(out, '390-detail-503.png'), fullPage: true});
      const retries = await page.locator('#phone-detail [data-live-retry]').count();
      await context.close();
      expect(retries >= 3, 'retry buttons: ' + retries);
    });
    await step('slow network (3 s per request): a loading state is visible, then data', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route('**/api/v1/**', async (route) => { await new Promise((r) => setTimeout(r, 3000)); route.continue(); });
      await page.goto(base + '/#/home'); await showAll(page);
      await page.locator('#phone-home .menu-grid .loading-caption').waitFor({timeout: 3000});
      await page.screenshot({path: path.join(out, '390-slow-loading.png')});
      const started = Date.now();
      await waitHome(page);
      await page.locator(topSettled).first().waitFor({state: 'attached', timeout: 40000});
      const seconds = Math.round((Date.now() - started) / 100) / 10;
      await context.close();
      return {secondsUntilListAndTrending: seconds};
    });
    await step('request that never answers: the 10 s timeout turns into an error with retry', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route((u) => u.pathname === '/api/v1/foods', () => {});
      await page.goto(base + '/#/home'); await showAll(page);
      await page.locator('#phone-home .menu-grid .live-error').waitFor({timeout: 15000});
      const text = await page.locator('#phone-home .menu-grid .live-error').innerText();
      await context.close();
      return text.replace(/\s+/g, ' ').slice(0, 120);
    });
    await step('empty data: no approved foods', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route((u) => u.pathname === '/api/v1/foods', async (route) => { const r = await route.fetch(), body = await r.json(); body.data.items = []; body.page = {...body.page, total_items: 0, has_more: false, next_cursor: null}; route.fulfill({response: r, json: body}); });
      await page.goto(base + '/#/home'); await showAll(page);
      await page.locator('#phone-home .menu-grid .empty-data').waitFor({timeout: 15000});
      await page.waitForTimeout(1500);
      const trending = (await page.locator('#top-rising-body').innerText()).replace(/\s+/g, ' ');
      await page.screenshot({path: path.join(out, '390-empty.png'), fullPage: true});
      await context.close();
      return {trending: trending.slice(0, 100)};
    });
    await step('home pagination: "more" loads the next page without duplicates', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route((u) => u.pathname === '/api/v1/foods', (route) => route.continue({url: route.request().url().replace('limit=20', 'limit=3')}));
      await page.goto(base + '/#/home'); await waitHome(page);
      const counts = [await homeCards(page).count()];
      while (await page.locator('#live-home-more').isVisible() && counts.length < 6) {
        await page.locator('#live-home-more').click();
        await page.waitForFunction((n) => document.querySelectorAll('#phone-home .menu-grid [data-open-detail]').length > n, counts[counts.length - 1], {timeout: 10000});
        counts.push(await homeCards(page).count());
      }
      const all = await homeCards(page).evaluateAll((els) => els.map((e) => e.dataset.openDetail));
      await context.close();
      expect(counts.length > 1 && new Set(all).size === all.length, JSON.stringify(counts));
      return {cardsAfterEachPage: counts};
    });
    for (const width of [360, 390]) await step(width + 'px very long food name (60 chars) stays inside the screen', async () => {
      const {context, page} = await open(width, 844, null);
      const long = '[MOCK] ' + '아주긴음식이름'.repeat(8) + 'VeryLongUnbrokenFoodNameWithoutSpaces';
      await page.route('**/api/v1/**', async (route) => {
        try {  // a request still in flight when the page navigates away is disposed: nothing to rewrite then
          const r = await route.fetch(); let text = await r.text();
          text = text.split('[MOCK] 두쫀쿠').join(long);
          await route.fulfill({response: r, body: text});
        } catch {}
      });
      await page.goto(base + '/#/home');
      await page.locator(topSettled).first().waitFor({timeout: 25000});
      const homeTop = await overflow(page);
      await waitHome(page);
      const homeAll = await overflow(page);
      const home = {viewport: homeTop.viewport, pageScrollWidth: Math.max(homeTop.pageScrollWidth, homeAll.pageScrollWidth), sticking: homeTop.sticking.concat(homeAll.sticking)};
      await page.screenshot({path: path.join(out, width + '-long-name-home.png'), fullPage: true});
      await page.goto(base + '/#/menus/FOOD_MOCK_DUJJONKU');
      await page.locator('#live-observations .live-source-card').first().waitFor({timeout: 20000});
      const detail = await overflow(page);
      await page.screenshot({path: path.join(out, width + '-long-name-detail.png')});
      await context.close();
      expect(home.pageScrollWidth <= home.viewport + 1 && !home.sticking.length && detail.pageScrollWidth <= detail.viewport + 1 && !detail.sticking.length, JSON.stringify({home, detail}));
    });
    await step('fast switching between two foods ends on the last one (no stale data)', async () => {
      const {context, page} = await open(390, 844, null);
      await page.route('**/api/v1/foods/FOOD_MOCK_DUJJONKU**', async (route) => { await new Promise((r) => setTimeout(r, 2500)); route.continue(); });
      await page.goto(base + '/#/menus/FOOD_MOCK_DUJJONKU');
      await page.waitForTimeout(300);
      await page.evaluate(() => { location.hash = '#/menus/FOOD_MOCK_TANGHULU'; });
      await page.waitForTimeout(4500);
      const kind = await page.locator('#phone-detail .menu-heading').getAttribute('data-food-id'), name = await page.locator('#detail-menu-name').innerText();
      const supply = await page.locator('#live-supply').innerText();
      await context.close();
      expect(kind.includes('FOOD_MOCK_TANGHULU') && name.includes('탕후루'), kind + ' / ' + name);
      return {name, supply: supply.replace(/\s+/g, ' ').slice(0, 50)};
    });
    // trend-v2.0 (2026-12-14, F06/F07): the two TOP lists and the detail hero need the trend worker, which the Mock server
    // does not run (503). Synthetic [MOCK] answers stand in for it here, only in this test browser, to check layout at
    // every width: no sideways overflow, 44px touch targets, dark text on the active tab, the main chart 180-240px high.
    const synthMeta = {data_mode: 'mock', observation_origin: 'mock', generated_at: '2026-11-03T03:00:00Z', notice: '가상 데이터'};
    const sparkDays = (vals) => vals.map((v, i) => ({date: '2026-10-' + String(27 + i).padStart(2, '0'), value: v, state: v === null ? 'LIMITED' : 'COMPLETE'}));
    const synthItem = (rank, id, name, extra) => Object.assign({rank, previous_rank: rank + 1, rank_change: 1, movement: 'UP', food_id: id, name, public_status: 'SUSTAINED', lifecycle: 'ACTIVE',
      components: {popularity: 70, growth: 55, acceleration: null, diffusion: null, recency: 90, sustain: 70}, posts_7d: 1234 - rank * 50, posts_7d_estimated: false,
      recent_72h: 300, previous_72h: 250, growth_rate: 0.2, sparkline: sparkDays([40, 42, null, 45, 47, 50, 52])}, extra || {});
    const synthTop = (longName) => ({meta: synthMeta, data: {policy_version: 'trend-v2.0', snapshot_id: 'SYNTH', calculated_at: '2026-11-03T01:10:00Z', as_of_date: '2026-11-02',
      previous_as_of_date: '2026-11-01', foods_evaluated: 8, notes: [],
      rising: {status: 'OK', ranked_by: 'detection', basis: '', items: [synthItem(1, 'FOOD_MOCK_MALATANG', longName || '[MOCK] 마라탕', {public_status: 'RISING', growth_rate: 2.0, movement: 'NEW', rank_change: null, previous_rank: null})]},
      sustained: {status: 'OK', ranked_by: 'popularity', basis: '', items: ['DUJJONKU', 'BUTTERTTEOK', 'YAKGWA', 'JJAPJJONKU', 'TANGHULU', 'PISTACHIO', 'HEUGIMJA']
        .map((k, i) => synthItem(i + 1, 'FOOD_MOCK_' + k, i === 0 && longName ? longName : '[MOCK] ' + k))}}});
    const synthTrend = (id) => ({meta: synthMeta, data: {food: {food_id: id, canonical_name: '[MOCK]', entity_kind: 'DISH'}, state: 'NOT_SCORED', calculated_at: null, algorithm_version: null,
      components: {}, missing_reasons: {}, evidence_confidence: null, lifecycle: {state: null, since: null, previous_state: null},
      basis: {growth_basis: null, growth_bound: null, diffusion_sources: [], press_outlets: 0, last_mention_at: null, missing_components: []},
      history: [], search_backfill: [], press_links: [], notes: [],
      v2: {policy_version: 'trend-v2.0', state: 'EVALUATED', as_of_date: '2026-11-02', components: {popularity: 80.1, growth: 61, acceleration: null, diffusion: null, recency: 90, sustain: 70},
        missing: [], public_status: 'SUSTAINED', lifecycle: 'ACTIVE', lifecycle_since: '2026-10-05T15:00:00Z', sustained: true, episode_no: 1, posts_7d: 1234,
        recent_72h: 560, previous_72h: 448, growth_rate: 0.25,
        days: Array.from({length: 30}, (_, i) => { const dt = new Date(Date.UTC(2026, 9, 4 + i)).toISOString().slice(0, 10), gap = i === 12 || i === 20;
          return {date: dt, state: gap ? 'LIMITED' : 'COMPLETE', posts: gap ? 9 : 120 + i * 3, popularity: 70 + i / 3, detection: 50 + i / 2, tracking: 75, public_status: 'SUSTAINED'}; })}}});
    const routeTrend = (page, longName) => page.route((u) => u.pathname === '/api/v1/trends/top' || /^\/api\/v1\/foods\/[^/]+\/trend$/.test(u.pathname), (route) => {
      const p = new URL(route.request().url()).pathname;
      route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(p === '/api/v1/trends/top' ? synthTop(longName) : synthTrend(p.split('/')[4]))});
    });
    const targets = (page, sel) => page.evaluate((s) => [...document.querySelectorAll(s)].filter((el) => el.offsetParent)
      .map((el) => el.getBoundingClientRect()).filter((r) => r.height < 44 || r.width < 44).map((r) => Math.round(r.width) + 'x' + Math.round(r.height)), sel);
    for (const [width, height] of WIDTHS.filter(([w]) => w !== 375)) await step(width + 'px trend-v2 lists and detail hero (synthetic answers): fit, 44px targets, contrast', async () => {
      const {context, page} = await open(width, height, null);
      await routeTrend(page);
      await page.goto(base + '/#/home');
      await page.locator('#top-sustained-body .top-row').first().waitFor({timeout: 20000});
      const shown = await page.locator('#top-sustained-body .top-row:visible').count();
      await page.screenshot({path: path.join(out, width + '-v2-home-lists.png'), fullPage: true});
      const home = await overflow(page);
      const small = await targets(page, '#home-cat-tabs [role=tab], #phone-home .top-item, #phone-home .top-more, #top-info');
      const tab = await page.locator('#home-tab-trending').evaluate((el) => getComputedStyle(el).color);
      await page.locator('#top-sustained-body .top-item').first().click();
      await page.locator('#v2-hero .hero-plot').waitFor({timeout: 20000});
      const hero = await page.locator('#v2-hero .hero-svg').evaluate((el) => Math.round(el.getBoundingClientRect().height));
      const heroSmall = await targets(page, '#v2-hero .hero-seg button, #v2-hero .hero-table summary');
      await page.locator('#v2-hero').screenshot({path: path.join(out, width + '-v2-detail-hero.png')});
      const detail = await overflow(page);
      await context.close();
      expect(shown === 5, 'rows shown first: ' + shown);
      expect(home.pageScrollWidth <= home.viewport + 1 && !home.sticking.length && detail.pageScrollWidth <= detail.viewport + 1 && !detail.sticking.length, JSON.stringify({home, detail}));
      expect(!small.length && !heroSmall.length, 'targets under 44px: ' + JSON.stringify({small, heroSmall}));
      expect(tab === 'rgb(23, 32, 27)', 'active tab text colour ' + tab);
      expect(hero >= 180 && hero <= 240, 'main chart height ' + hero);
      return {rowsShown: shown, heroHeight: hero, activeTab: tab};
    });
    await step('390px trend-v2 lists with a 60-character name stay inside the screen', async () => {
      const {context, page} = await open(390, 844, null);
      await routeTrend(page, '[MOCK] ' + '아주긴음식이름'.repeat(8) + 'VeryLongUnbrokenFoodNameWithoutSpaces');
      await page.goto(base + '/#/home');
      await page.locator('#top-rising-body .top-row').first().waitFor({timeout: 20000});
      const o = await overflow(page);
      await page.screenshot({path: path.join(out, '390-v2-long-name.png'), fullPage: true});
      // design audit F10: the detail title wraps inside its box (a clipping ancestor would hide an overflow from the check above)
      await page.locator('#top-rising-body .top-item').first().click();
      await page.locator('#v2-hero .hero-plot').waitFor({timeout: 20000});
      const title = await page.locator('#detail-menu-name').evaluate((el) => ({scroll: el.scrollWidth, client: el.clientWidth,
        scroller: document.getElementById('detail-scroll') ? document.getElementById('detail-scroll').scrollWidth - document.getElementById('detail-scroll').clientWidth : 0}));
      await page.screenshot({path: path.join(out, '390-v2-long-name-detail.png')});
      await context.close();
      expect(o.pageScrollWidth <= o.viewport + 1 && !o.sticking.length, JSON.stringify(o));
      expect(title.scroll <= title.client + 1 && title.scroller <= 1, 'detail title overflows its box: ' + JSON.stringify(title));
      return title;
    });
    await step('390px data guide opens on the home screen as a dialog; Esc closes it and focus returns (design audit F1)', async () => {
      const {context, page} = await open(390, 844, null);
      await routeTrend(page);
      await page.goto(base + '/#/home');
      await page.locator('#top-rising-body .top-row').first().waitFor({timeout: 20000});
      const hash = await page.evaluate(() => location.hash);
      await page.locator('#top-info').click();
      const dlg = page.locator('#top-info-dialog');
      await dlg.waitFor({state: 'visible', timeout: 5000});
      const box = await dlg.boundingBox();
      const after = await page.evaluate(() => location.hash);
      const modal = await dlg.evaluate((el) => el.matches(':modal'));
      await page.screenshot({path: path.join(out, '390-v2-data-guide.png')});
      await page.keyboard.press('Escape');
      await page.waitForTimeout(200);
      const closed = await dlg.evaluate((el) => !el.open);
      const focus = await page.evaluate(() => document.activeElement && document.activeElement.id);
      await context.close();
      expect(box && box.width > 200 && box.height > 120, 'dialog visible ' + JSON.stringify(box));
      expect(modal, 'opened as a modal dialog');
      expect(after === hash, 'route changed: ' + hash + ' -> ' + after);
      expect(closed && focus === 'top-info', 'closed=' + closed + ' focus=' + focus);
      return {hash: after, width: Math.round(box.width)};
    });
  }

  await browser.close();
  const requests404 = badResponses.filter((r) => !r.url.startsWith('/api/'));
  const summary = {label, base, browser: 'Chrome ' + version, checkedAt: new Date().toISOString(), total: results.length,
    passed: results.filter((r) => r.result === 'PASS').length, failed: results.filter((r) => r.result === 'FAIL').length,
    results, pageErrors, missingResources: requests404, consoleErrors: consoleErrors.slice(0, 30), apiErrorResponses: badResponses.filter((r) => r.url.startsWith('/api/')).length};
  fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify(summary, null, 2));
  console.log('total ' + summary.total + ', passed ' + summary.passed + ', failed ' + summary.failed + ', page errors ' + pageErrors.length + ', missing resources ' + requests404.length);
})().catch((error) => { console.error(error); process.exit(2); });
