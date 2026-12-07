// Production (GET only): open a food's detail, tap its first reported product, wait for the C002 ingredients the sheet
// loads from /api/v1/public-data/products/{report_no}, compare with that API answer, screenshot. Never touches NAVER.
//   NODE_PATH=... CHROMIUM_PATH=... node product_sheet_real.cjs <base> <FOOD_ID> <out dir> <label>
const {chromium} = require('playwright');
(async () => {
  const [base, foodId, out, label] = process.argv.slice(2);
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
  const page = await browser.newPage({viewport: {width: 390, height: 844}});
  const errors = [], calls = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('request', (r) => { if (r.url().includes('/api/')) calls.push(r.method() + ' ' + r.url().replace(base, '')); });
  await page.goto(base + '/#/menus/' + foodId);
  await page.waitForSelector('#live-supply [data-product]', {timeout: 40000});
  const first = page.locator('#live-supply [data-product]').first();
  await first.scrollIntoViewIfNeeded();
  await first.click();
  await page.waitForFunction(() => /C002 원재료|아직 없어요|준비되지 않아/.test(document.getElementById('product-ingredients')?.textContent || ''),
    null, {timeout: 20000});
  const sheet = await page.evaluate(() => ({ingredients: document.getElementById('product-ingredients').textContent,
    name: document.getElementById('product-name').textContent}));
  const reportCall = calls.find((c) => /public-data\/products\/\d+/.test(c));
  const reportNo = reportCall ? reportCall.match(/products\/(\d+)/)[1] : null;
  const api = reportNo ? await page.evaluate(async (no) => (await (await fetch('/api/v1/public-data/products/' + no)).json()), reportNo) : null;
  const apiIngredients = api && api.data ? api.data.ingredients.length : null;
  const shown = (sheet.ingredients.match(/C002 원재료 (\d+)개/) || [])[1];
  await page.screenshot({path: out + '/product-sheet-' + label + '.png'});
  console.log(JSON.stringify({label, foodId, reportNo, sheet: {name: sheet.name, ingredients: sheet.ingredients.slice(0, 300)},
    shown_count: shown ? Number(shown) : null, api_count: apiIngredients, equal: shown ? Number(shown) === apiIngredients : null,
    non_get: calls.filter((c) => !c.startsWith('GET ')), naver_calls: calls.filter((c) => /search-interest/.test(c)), errors}));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
