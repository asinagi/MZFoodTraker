"""Standalone browser QA of the new admin review tools on a disposable SQLite stand-in of the target schema.

Run: NODE_PATH=<playwright-core> python -B tests/admin_discovery_browser_check.py --output <dir>
Checks, in headless Chrome: the candidate card's "NAVER 뉴스·블로그·카페 확인" (answers from a fake NAVER, nothing stored),
the 식품안전나라 new-report names in the execution panel and their "후보로 등록" (a candidate in the review queue, never a
food), and the "승인 후 Instagram 추적 시작" option on the review form. No external request, credential, production or
Oracle database is used.
"""
import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from food_trends.__main__ import oracle_admin_server  # noqa: E402
from food_trends import foodsafety_discovery  # noqa: E402
from food_trends.naver_search import NaverSearchCheck  # noqa: E402
from food_trends.target_db import SQLiteTarget  # noqa: E402
from food_trends.target_repository import TargetRepository  # noqa: E402
from test_oracle_backend import Feed  # noqa: E402
from test_oracle_rss import BAGEL, BRAND, COOKIE, PERSON, feed  # noqa: E402

NODE = r'''
const {chromium} = require("playwright-core"); const fs = require("node:fs"), path = require("node:path");
const [base, out] = process.argv.slice(1); const r = {}, errors = [], api = [];
(async () => {
  const b = await chromium.launch({executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe", headless: true});
  const page = await b.newPage({viewport: {width: 1280, height: 900}});
  page.on("pageerror", (e) => errors.push(String(e))); page.on("console", (m) => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text()); });
  page.on("request", (q) => { const u = new URL(q.url()); if (!["127.0.0.1", "localhost"].includes(u.hostname) && !u.protocol.startsWith("data")) errors.push("external " + u.href); });
  page.on("response", (x) => { const u = new URL(x.url()); if (u.pathname.startsWith("/api/")) api.push(x.status() + " " + x.request().method() + " " + u.pathname); });
  await page.goto(base);
  await page.click("#collect"); await page.waitForFunction(() => document.getElementById("status").textContent.includes("RSS 수집 성공"), null, {timeout: 30000});
  await page.click("#food-reload");
  const open = page.locator("#food-candidate-list button", {hasText: "검토·이력"}).first();
  await open.waitFor({timeout: 30000}); await open.click();
  const naver = page.locator("button", {hasText: "NAVER 뉴스·블로그·카페 확인"}).first();
  await naver.waitFor({timeout: 30000});
  r.naverButtons = await page.locator("button", {hasText: "NAVER 뉴스·블로그·카페 확인"}).count();
  await naver.click();
  await page.waitForFunction(() => [...document.querySelectorAll("button")].some((x) => x.textContent === "NAVER 뉴스·블로그·카페 확인" && x.nextElementSibling && /검색 결과/.test(x.nextElementSibling.textContent)), null, {timeout: 20000});
  const result = naver.locator("xpath=following-sibling::div[1]");
  r.naverResult = (await result.textContent()).replace(/\s+/g, " ").slice(0, 600);
  r.naverLinks = await result.locator("a").evaluateAll((x) => x.map((a) => [a.textContent, a.getAttribute("href"), a.rel]));
  r.trackOption = await page.locator("label", {hasText: "승인 후 Instagram 추적 시작"}).count();
  await page.screenshot({path: path.join(out, "candidate-naver-check.png")});
  await page.click("#food-dialog-close");
  await page.waitForFunction(() => document.body.textContent.includes("식품안전나라 신규 신고"), null, {timeout: 20000});
  r.reportsPanel = (await page.locator("p", {hasText: "식품안전나라 신규 신고"}).first().textContent()).replace(/\s+/g, " ");
  r.reportLines = await page.locator("p", {hasText: "제조사"}).evaluateAll((x) => x.filter((p) => /신고 \d+건/.test(p.textContent)).map((p) => p.textContent.replace(/\s+/g, " ")));
  const add = page.locator("button", {hasText: "후보로 등록"}).first();
  r.addButtons = await page.locator("button", {hasText: "후보로 등록"}).count();
  await add.click();
  await page.waitForFunction(() => document.body.textContent.includes("후보 등록 완료"), null, {timeout: 20000});
  await page.click("#food-reload"); await page.waitForTimeout(1500);
  r.queueAfterAdd = await page.locator("#food-candidate-list").textContent().then((t) => t.replace(/\s+/g, " ").slice(0, 900));
  await page.screenshot({path: path.join(out, "admin-discovery.png"), fullPage: true});
  r.api = api; r.pageErrors = errors; console.log(JSON.stringify(r)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
'''


class FakeNaver:
    """Answers like the NAVER search API; records each request so the check can show nothing left the machine."""

    def __init__(self):
        self.urls = []

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        kind = request.full_url.split('/search/v1/')[1].split('?')[0]
        items = [{'title': '<b>버터떡</b> 열풍 %s %d' % (kind, i), 'link': 'https://example.invalid/%s/%d' % (kind, i),
                  **({'pubDate': '20261201'} if kind == 'news' else {'postdate': '20261201', 'bloggername': '블로그%d' % i} if kind == 'blog' else {'cafename': '카페%d' % i})}
                 for i in (1, 2)]
        return io.BytesIO(json.dumps({'total': {'news': 1234, 'blog': 56789, 'cafearticle': 4321}[kind], 'items': items}).encode())


def reports(now):
    rows = [{'PRDLST_REPORT_NO': str(i), 'PRDLST_NM': '%s 버터떡 %dg' % (m, 80 + i), 'BSSH_NM': '%s식품' % m,
             'PRMS_DT': now.strftime('%Y%m%d'), 'PRDLST_DCNM': '떡류'} for i, m in enumerate(('가나', '다라', '마바', '사아'))]
    return foodsafety_discovery.analyse(rows, known=set(), candidates=set(), now=now)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    out = Path(parser.parse_args().output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        repo = TargetRepository(SQLiteTarget(Path(directory) / 'target.sqlite3'))
        repo.migrate()
        server, backend = oracle_admin_server(repo, 0, rss_fetcher=lambda timeout: (feed(COOKIE, BAGEL, BRAND, PERSON), 200), transport=Feed())
        server.RequestHandlerClass.log_message = lambda *a: None
        fake = FakeNaver()
        os.environ['NAVER_SEARCH_LEDGER'] = str(Path(directory) / 'naver-search.json')
        config = SimpleNamespace(configured=True, client_id='fake-id', client_secret='fake-secret', timeout=5)
        backend.controller.naver_search = NaverSearchCheck(config, os.environ['NAVER_SEARCH_LEDGER'], daily_limit=10, opener=fake)
        backend.controller.last_report_discovery = reports(datetime.now(timezone.utc))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run = subprocess.run(['node', '-e', NODE, 'http://127.0.0.1:%d/' % server.server_port, str(out)],
                                 capture_output=True, text=True, encoding='utf-8', timeout=180)
        finally:
            server.shutdown()
        if run.returncode:
            raise SystemExit(run.stderr[-3000:])
        r = json.loads(run.stdout.strip().splitlines()[-1])
        ledger = json.loads(Path(os.environ['NAVER_SEARCH_LEDGER']).read_text(encoding='utf-8'))
        candidates = [c['surface_form'] for c in backend.foods.candidates()]
        foods = [f['canonical_name'] for f in backend.foods.foods()]
        checks = {
            'naver_three_requests': len(fake.urls) == 3 and ledger['count'] == 3 and set(ledger) == {'day', 'count'},
            'naver_shown_as_returned': all(x in r['naverResult'] for x in ('뉴스 검색 결과 1234건', '블로그 검색 결과 56789건', '카페 검색 결과 4321건', '저장하지 않습니다')),
            'naver_links_open_safely': all(rel == 'noopener noreferrer' for _, _, rel in r['naverLinks']) and len(r['naverLinks']) == 9,
            'reports_panel_says_not_a_trend': '유행 지표가 아닙니다' in r['reportsPanel'],
            'report_added_as_candidate_only': '버터떡' in candidates and '버터떡' not in foods,
            'track_option_present': r['trackOption'] >= 1,
            'no_page_errors_or_external_requests': not r['pageErrors'],
            # the legacy direct collectors are not attached to this assembly (oracle_admin_server): their panels answer 503
            'only_unattached_panels_fail': {a.split(' ', 2)[2] for a in r['api'] if not a.startswith('2')} <= {'/api/instagram', '/api/naver', '/api/youtube'},
        }
        summary = {'checks': checks, 'passed': all(checks.values()), 'naver_requests': len(fake.urls), 'candidates': candidates,
                   'foods': foods, 'browser': r}
        (out / 'admin-discovery.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps({k: summary[k] for k in ('checks', 'passed', 'naver_requests', 'candidates', 'foods')}, ensure_ascii=False))
        return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
