"""APP-CONTAINER-1: the public gateway (frontend, admin behind Basic auth, health) and the container supervisor."""
import base64
import json
import os
import re
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from deploy.app import gateway, supervisor

ROOT = Path(__file__).resolve().parents[1]
APPROVAL = {'schema': 'MZ_APP', 'approved_by': 'owner', 'approved_at': '2026-11-08T00:00:00+00:00',
            'gates': {'G-OPS-1': 'backup', 'G-OPS-2': 'stopped', 'G-OPS-3': 'path', 'G-OPS-6': 'cutover'}}
ABSOLUTE = re.compile(r'''["'`]/[A-Za-z]''')


class FakeBackend(BaseHTTPRequestHandler):
    """Stands in for the admin server (records what reaches it) and the B8 app API (/api/v1/health)."""
    seen = []
    healthy = True

    def log_message(self, *args):
        pass

    def reply(self, status, body, content_type):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        FakeBackend.seen.append(('GET', self.path, dict(self.headers)))
        if self.path == '/api/v1/health':
            status = 'ok' if FakeBackend.healthy else 'unavailable'
            return self.reply(200 if FakeBackend.healthy else 503, json.dumps({'data': {'status': status}}), 'application/json')
        if self.path == '/':
            return self.reply(200, '<script src="/admin.js"></script><a href="/api/export">x</a>', 'text/html; charset=utf-8')
        if self.path == '/foods.js':
            return self.reply(200, "fetch('/api/foods');fetch(`/api/tracking/${id}`)", 'text/javascript; charset=utf-8')
        return self.reply(404, '{"error":"경로 없음"}', 'application/json; charset=utf-8')

    def do_POST(self):
        size = int(self.headers.get('Content-Length', '0'))
        FakeBackend.seen.append(('POST', self.path, dict(self.headers), self.rfile.read(size)))
        self.reply(200, '{"ok":true}', 'application/json; charset=utf-8')


def serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


class RewriteTests(unittest.TestCase):
    def test_every_absolute_path_of_the_admin_files_is_prefixed(self):
        for path in sorted((ROOT / 'static').iterdir()):
            kind = 'text/html; charset=utf-8' if path.suffix == '.html' else 'text/javascript; charset=utf-8'
            if path.suffix not in ('.html', '.js'):
                continue
            text = gateway.rewrite_admin(path.read_bytes(), kind).decode('utf-8')
            for match in ABSOLUTE.finditer(text):
                self.assertTrue(text.startswith('/admin/', match.start() + 1), '%s: %s' % (path.name, text[match.start():match.start() + 40]))

    def test_json_and_already_prefixed_paths_stay_unchanged(self):
        self.assertEqual(gateway.rewrite_admin(b'{"href":"/api/x"}', 'application/json'), b'{"href":"/api/x"}')
        page = b'<script src="/admin/admin.js"></script><a href="//cdn.example/x">'
        self.assertEqual(gateway.rewrite_admin(page, 'text/html'), page)


class GatewayTests(unittest.TestCase):
    def setUp(self):
        FakeBackend.seen, FakeBackend.healthy = [], True
        self.backend = serve(ThreadingHTTPServer(('127.0.0.1', 0), FakeBackend))
        self.addCleanup(self.backend.server_close)
        self.addCleanup(self.backend.shutdown)
        self.start({'MZ_PUBLIC_HOSTS': 'mz.example.app', 'MZ_ADMIN_USER': 'owner', 'MZ_ADMIN_PASSWORD': 'x' * 24})
        self.opener = build_opener(ProxyHandler({}))

    def start(self, environ):
        port = self.backend.server_port
        self.server = serve(gateway.make_gateway(0, port, port, environ, host='127.0.0.1'))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, host='mz.example.app', method='GET', headers=None, body=None, user=None):
        headers = dict(headers or {}, Host=host)
        if user is not None:
            headers['Authorization'] = 'Basic ' + base64.b64encode(user.encode()).decode()
        request = Request('http://127.0.0.1:%d%s' % (self.server.server_port, path), data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, dict(response.headers), response.read()
        except HTTPError as error:
            return error.code, dict(error.headers), error.read()

    def test_unknown_hosts_are_refused_and_health_needs_no_host(self):
        self.assertEqual(self.call('/', host='evil.example')[0], 403)
        self.assertEqual(self.call('/admin/', host='evil.example', user='owner:' + 'x' * 24)[0], 403)
        status, _, body = self.call('/healthz', host='healthcheck.local')
        self.assertEqual((status, json.loads(body)), (200, {'status': 'ok'}))
        FakeBackend.healthy = False
        self.assertEqual(self.call('/healthz', host='healthcheck.local')[0], 503)

    def test_fixed_assets_are_cached_and_pages_are_not(self):
        lower = lambda h: {k.lower(): v for k, v in h.items()}  # http.server writes 'Content-type'
        # 2026-12-15: the team app (apps/mz-news/public) at /, the previous frontend at /classic/
        status, headers, _ = self.call('/assets/pretendard-400-core.woff2')
        headers = lower(headers)
        self.assertEqual((status, headers['content-type']), (200, 'font/woff2'))
        self.assertIn('max-age=604800', headers['cache-control'])
        # the page, its scripts and styles are revalidated on every load (no heuristic copy of an older release)
        for page in ('/', '/studio.html', '/studio.js', '/studio.css', '/classic/', '/classic/index.html', '/classic/live-menus.js'):
            status, headers, _ = self.call(page)
            self.assertEqual((status, lower(headers).get('cache-control')), (200, 'no-cache'), page)
        self.assertIn(b'studio.js', self.call('/')[2])
        self.assertEqual(self.call('/classic')[0], 200)   # redirected to /classic/
        self.assertEqual(self.call('/app.webmanifest')[0], 200)
        modified = lower(self.call('/studio.js')[1])['last-modified']
        status, headers, _ = self.call('/studio.js', headers={'If-Modified-Since': modified})
        self.assertEqual((status, lower(headers).get('cache-control')), (304, 'no-cache'))  # unchanged: a 304, no body
        self.assertEqual(self.call('/classic/assets/asset-1.woff2')[0], 200)
        self.assertEqual(self.call('/classic/developer.html')[0], 404)
        status, headers, _ = self.call('/assets/asset-5.webp')
        self.assertEqual((status, lower(headers)['content-type']), (200, 'image/webp'))
        status, headers, _ = self.call('/assets/missing.png')
        self.assertEqual(status, 404)
        self.assertNotIn('max-age', lower(headers).get('cache-control', ''))

    def test_several_public_hosts_may_be_named(self):
        self.start({'MZ_PUBLIC_HOSTS': 'a.example.app, 34-64-236-178.sslip.io'})
        self.assertEqual(self.call('/', host='34-64-236-178.sslip.io')[0], 200)
        self.assertEqual(self.call('/', host='mz.example.app')[0], 403)

    def test_public_site_is_read_only_same_origin_and_hides_developer_pages(self):
        status, headers, body = self.call('/', headers={'X-Forwarded-Proto': 'https'})
        self.assertEqual(status, 200)
        self.assertIn(b'<html', body.lower())
        self.assertEqual(headers['X-Frame-Options'], 'SAMEORIGIN')
        self.assertIn('max-age', headers['Strict-Transport-Security'])
        for hidden in ('/developer.html', '/mobile-check.html', '/%64eveloper.html', '/assets/../developer.html'):
            self.assertEqual(self.call(hidden)[0], 404, hidden)
        self.assertEqual(self.call('/', method='POST', body=b'{}')[0], 405)
        self.assertEqual(self.call('/api/v1/health', headers={'Origin': 'https://evil.example'})[0], 403)
        status, headers, body = self.call('/api/v1/health', headers={'Origin': 'https://mz.example.app'})
        self.assertEqual((status, json.loads(body)['data']['status']), (200, 'ok'))
        self.assertEqual(headers['Cache-Control'], 'no-store')  # API answers keep their one no-store (no page no-cache added)
        self.assertEqual(self.call('/api/v1/../../admin')[0], 404)  # only the frontend's read endpoints are proxied

    def test_admin_needs_basic_auth_and_locks_out_guessing(self):
        status, headers, _ = self.call('/admin/')
        self.assertEqual(status, 401)
        self.assertIn('Basic', headers['WWW-Authenticate'])
        self.assertEqual(FakeBackend.seen, [])  # nothing of the admin (its page embeds the write token) before authentication
        for _ in range(gateway.CLIENT_FAILURES):
            self.assertEqual(self.call('/admin/', user='owner:wrong', headers={'X-Real-IP': '203.0.113.9'})[0], 401)
        self.assertEqual(self.call('/admin/', user='owner:' + 'x' * 24, headers={'X-Real-IP': '203.0.113.9'})[0], 429)
        status, headers, body = self.call('/admin/', user='owner:' + 'x' * 24, headers={'X-Real-IP': '198.51.100.7'})
        self.assertEqual(status, 200)
        self.assertEqual(body, b'<script src="/admin/admin.js"></script><a href="/admin/api/export">x</a>')
        self.assertEqual((headers['Cache-Control'], headers['X-Frame-Options']), ('no-store', 'DENY'))
        self.assertEqual(FakeBackend.seen[-1][2]['Host'], '127.0.0.1:%d' % self.backend.server_port)
        _, _, script = self.call('/admin/foods.js', user='owner:' + 'x' * 24)
        self.assertEqual(script, b"fetch('/admin/api/foods');fetch(`/admin/api/tracking/${id}`)")

    def test_global_lockout_stops_a_spray_of_addresses(self):
        for n in range(gateway.GLOBAL_FAILURES):
            self.call('/admin/', user='owner:wrong', headers={'X-Real-IP': '192.0.2.%d' % n})
        self.assertEqual(self.call('/admin/', user='owner:' + 'x' * 24, headers={'X-Real-IP': '198.51.100.8'})[0], 429)

    def test_admin_posts_need_the_same_origin_and_reach_the_admin_as_loopback(self):
        good, admin = 'owner:' + 'x' * 24, {'X-MZ-Admin-Token': 't' * 40, 'Content-Type': 'application/json'}
        self.assertEqual(self.call('/admin/api/foods', method='POST', body=b'{}', user=good, headers=admin)[0], 403)
        cross = dict(admin, Origin='https://evil.example')
        self.assertEqual(self.call('/admin/api/foods', method='POST', body=b'{}', user=good, headers=cross)[0], 403)
        same = dict(admin, Origin='https://mz.example.app')
        self.assertEqual(self.call('/admin/api/foods', method='POST', body=b'{"a":1}', user=good, headers=same)[0], 200)
        method, path, headers, body = FakeBackend.seen[-1]
        headers = {k.lower(): v for k, v in headers.items()}  # header names are case-insensitive (urllib capitalizes them)
        self.assertEqual((method, path, body), ('POST', '/api/foods', b'{"a":1}'))
        self.assertEqual(headers['origin'], 'http://127.0.0.1:%d' % self.backend.server_port)
        self.assertEqual(headers['x-mz-admin-token'], 't' * 40)
        self.assertNotIn('authorization', headers)  # the admin password never travels further than the gateway

    def test_admin_is_closed_without_a_strong_password(self):
        for environ in ({'MZ_PUBLIC_HOSTS': 'mz.example.app'},
                        {'MZ_PUBLIC_HOSTS': 'mz.example.app', 'MZ_ADMIN_USER': 'owner', 'MZ_ADMIN_PASSWORD': 'short'}):
            self.start(environ)
            self.assertEqual(self.call('/admin/', user='owner:short')[0], 404)


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.environ = {'ORACLE_DSN': 'db:1521/FREEPDB1', 'ORACLE_USER': 'MZ_APP', 'ORACLE_PASSWORD': 'pw', 'ORACLE_PRODUCTION_SCHEMA': 'MZ_APP',
                        'ORACLE_PRODUCTION_APPROVAL_JSON': json.dumps(APPROVAL), 'ORACLE_TEST_USER': 'MZ_TEST', 'ORACLE_TEST_ALLOW_RESET': 'true',
                        'DATABASE_PATH': 'data/trends.sqlite3', 'INSTAGRAM_COLLECTION_ENABLED': 'true'}

    def test_environment_is_production_only_with_private_approval_file(self):
        env = supervisor.prepare_environment(self.environ, self.data)
        for name in ('ORACLE_TEST_USER', 'ORACLE_TEST_ALLOW_RESET', 'DATABASE_PATH', 'ORACLE_PRODUCTION_APPROVAL_JSON'):
            self.assertNotIn(name, env)
        self.assertEqual((env['ORACLE_ENVIRONMENT'], env['ORACLE_ALLOW_PRODUCTION']), ('production', 'true'))
        self.assertTrue(all(env[f] == 'false' for f in supervisor.LEGACY_FLAGS))
        approval = Path(env['ORACLE_PRODUCTION_APPROVAL'])
        self.assertEqual(json.loads(approval.read_text(encoding='utf-8')), APPROVAL)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(approval.stat().st_mode), 0o600)

    def test_missing_or_invalid_settings_are_named_without_values(self):
        with self.assertRaisesRegex(supervisor.ConfigError, 'ORACLE_PASSWORD'):
            supervisor.prepare_environment({k: v for k, v in self.environ.items() if k != 'ORACLE_PASSWORD'}, self.data)
        broken = dict(self.environ, ORACLE_PRODUCTION_APPROVAL_JSON=json.dumps(dict(APPROVAL, gates={})))
        with self.assertRaisesRegex(supervisor.ConfigError, 'production_approval_invalid') as caught:
            supervisor.prepare_environment(broken, self.data)
        self.assertNotIn('pw', str(caught.exception))

    def test_collection_is_off_unless_live_is_asked_and_ready(self):
        env = supervisor.prepare_environment(self.environ, self.data)
        argv, _, mode = supervisor.admin_command(env, lambda *a: self.fail('no readiness check when off'))
        self.assertEqual((mode, argv[-1]), ('off', '--no-schedulers'))
        live = dict(env, MZ_COLLECTION_MODE='live')
        self.assertEqual(supervisor.admin_command(live, lambda *a: self.fail('incomplete'))[2], 'off')
        live.update(MZ_EXECUTION_REGISTRY='/data/run/registry.json', B3_LIVE_ENABLED='true',
                    B3_EXCLUSIVE_SOURCES='google_trends_rss,instagram_graph,youtube,naver_datalab')
        refused = {'ready': False, 'blockers': ['ORACLE_PRODUCTION_LOCKED'], 'sources': {}}
        self.assertEqual(supervisor.admin_command(live, lambda *a: refused)[2], 'off')
        partial = {'ready': False, 'blockers': [], 'sources': {
            'google_trends_rss': {'ready': True}, 'instagram_graph': {'ready': False, 'blockers': ['ACCOUNT_BLOCKED_auth']},
            'youtube': {'ready': True}, 'naver_datalab': {'ready': False, 'blockers': ['NOT_CONFIGURED']}}}
        argv, admin_env, mode = supervisor.admin_command(live, lambda *a: partial)
        self.assertEqual((mode, admin_env['B3_EXCLUSIVE_SOURCES']), ('live-manual', 'google_trends_rss,youtube'))
        self.assertIn('--no-schedulers', argv)  # manual: not even the RSS schedule runs
        argv, auto_env, mode = supervisor.admin_command(dict(live, B3_AUTOMATIC_ENABLED='true'), lambda *a: partial)
        self.assertEqual((mode, argv[-1]), ('live-automatic', '--execution-automatic'))
        self.assertNotIn('--no-schedulers', argv)
        self.assertTrue(auto_env['FOODSAFETY_LEDGER'].endswith('foodsafety-daily.json'))
        self.assertTrue(auto_env['MZ_RETENTION_LOG'].endswith('retention.jsonl'))
        self.assertTrue(auto_env['NAVER_SEARCH_LEDGER'].endswith('naver-search-daily.json'))
        self.assertEqual(auto_env['NAVER_SEARCH_DAILY_LIMIT'], '100')
        self.assertNotIn('FOODSAFETY_LEDGER', admin_env)  # the daily 식품안전나라 refresh belongs to automatic collection only

    def test_live_modes_run_on_the_approved_budget_whatever_the_env_file_says(self):
        env = dict(supervisor.prepare_environment(self.environ, self.data), MZ_COLLECTION_MODE='live', B3_LIVE_ENABLED='true',
                   MZ_EXECUTION_REGISTRY='r.json', B3_EXCLUSIVE_SOURCES='instagram_graph', INSTAGRAM_MAX_PAGES='20',
                   NAVER_DATALAB_DAILY_LIMIT='1000')
        ready = {'blockers': [], 'sources': {'instagram_graph': {'ready': True}}}
        _, live_env, _ = supervisor.admin_command(env, lambda *a: ready)
        self.assertEqual({k: live_env[k] for k in supervisor.APPROVED_BUDGET}, supervisor.APPROVED_BUDGET)
        self.assertEqual((live_env['INSTAGRAM_MAX_PAGES'], live_env['INSTAGRAM_SEARCH_SOFT_LIMIT']), ('3', '28'))

    def test_on_demand_naver_comes_with_automatic_collection_only(self):
        for mode, expected in (('off', False), ('live-manual', False), ('live-automatic', True)):
            argv = supervisor.app_command({}, mode, self.data, '8020')
            self.assertEqual('--naver-ondemand' in argv, expected, mode)
        argv = supervisor.app_command({}, 'live-automatic', self.data, '8020')
        self.assertEqual(argv[argv.index('--naver-ledger') + 1], str(self.data / 'run' / 'naver-ondemand.json'))

    def test_servers_wait_for_the_database(self):
        answers = iter(['', 'not json', '{"ready": false}', '{"mode": "oracle-production", "ready": true}'])

        class Done:
            def __init__(self, text):
                self.stdout = text

        calls = []
        ok = supervisor.wait_for_database({}, timeout=60, pause=0, run=lambda *a, **k: calls.append(a) or Done(next(answers)))
        self.assertTrue(ok)
        self.assertEqual(len(calls), 4)
        self.assertIn('--runtime-status', calls[0][0])
        self.assertFalse(supervisor.wait_for_database({}, timeout=0, pause=0, run=lambda *a, **k: Done('{"ready": false}')))

    def test_no_command_resets_migrates_or_mocks(self):
        env = dict(supervisor.prepare_environment(self.environ, self.data), MZ_COLLECTION_MODE='live', B3_LIVE_ENABLED='true',
                   MZ_EXECUTION_REGISTRY='r.json', B3_EXCLUSIVE_SOURCES='youtube', B3_AUTOMATIC_ENABLED='true')
        argv = supervisor.admin_command(env, lambda *a: {'blockers': [], 'sources': {'youtube': {'ready': True}}})[0]
        source = (ROOT / 'deploy' / 'app' / 'supervisor.py').read_text(encoding='utf-8')
        for forbidden in ('--migrate', '--target-migrate', '--target-load', '--create-database', '--rss-mock-file', 'app_mock',
                          'reset_target_schema', '--recovery', '--shadow', '--writer-transfer', '--writer-release'):
            self.assertNotIn(forbidden, argv)
            self.assertNotIn(forbidden, source)

    @unittest.skipUnless(os.name == 'posix', 'symlinks need POSIX permissions')
    def test_project_data_paths_point_at_the_volume(self):
        root = self.data / 'app'
        root.mkdir()
        volume = self.data / 'volume'
        volume.mkdir()
        supervisor.link_data_dir(volume, root)
        self.assertEqual((root / 'data').resolve(), volume.resolve())
        self.assertTrue((volume / 'foodsafety' / 'by_food').is_dir())


class VariablesTests(unittest.TestCase):
    def test_env_file_lines_quote_json_and_refuse_unsafe_values(self):
        from deploy.app import make_variables
        text = make_variables.render({'PORT': '8080', 'ORACLE_PRODUCTION_APPROVAL_JSON': make_variables.compact(dict(APPROVAL, approved_by="o'wner")),
                                      'B3_EXCLUSIVE_SOURCES': 'google_trends_rss,youtube'})
        lines = text.splitlines()
        self.assertEqual(lines[0], 'PORT=8080')
        self.assertTrue(lines[1].startswith("ORACLE_PRODUCTION_APPROVAL_JSON='{") and lines[1].endswith("}'"))
        self.assertEqual(json.loads(lines[1].split('=', 1)[1][1:-1])['approved_by'], "o'wner")
        self.assertEqual(lines[2], 'B3_EXCLUSIVE_SOURCES=google_trends_rss,youtube')
        for bad in ("it's", 'a\nb'):
            with self.assertRaises(ValueError):
                make_variables.render({'X': bad})


class ImageTests(unittest.TestCase):
    def test_image_contains_code_only(self):
        lines = (ROOT / '.dockerignore').read_text(encoding='utf-8').splitlines()
        rules = [r.strip() for r in lines if r.strip() and not r.startswith('#')]
        self.assertEqual(rules[0], '*')
        allowed = {r[1:] for r in rules if r.startswith('!')}
        self.assertEqual(allowed, {'requirements.txt', 'food_trends/', 'static/', 'frontend/serve.py', 'frontend/public/', 'apps/mz-news/public/',
                                   'deploy/'})
        dockerfile = (ROOT / 'Dockerfile').read_text(encoding='utf-8')
        self.assertNotIn('COPY . ', dockerfile)
        self.assertNotRegex(dockerfile, r'(?m)^(ARG|ENV)\s+\S*(PASSWORD|TOKEN|SECRET|KEY)')


if __name__ == '__main__':
    unittest.main()
