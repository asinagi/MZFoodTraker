"""APP-CONTAINER-1: the only listener of the app container, behind the reverse proxy that terminates TLS (Caddy).

Everything behind it keeps its loopback-only design unchanged:
- the mobile frontend (frontend/serve.py's Handler, reused as is) with its read-only /api/v1 proxy to the B8 app API;
- the admin server under /admin/, only after HTTP Basic authentication (MZ_ADMIN_USER / MZ_ADMIN_PASSWORD), with a
  per-client and a global lockout. The admin page embeds its own write token, so nothing of it (page, scripts, API)
  is served before authentication. Without both settings the admin path answers 404 (fail closed).

The admin server and its static files use absolute paths ('/api/...', '/app.js'); under /admin/ the gateway prefixes them
in HTML and JavaScript responses (rewrite_admin), so the admin files and the local run stay unchanged.

No secret is logged: request lines are not printed, and the authorization header is never echoed.
"""
import base64
import hmac
import importlib.util
import json
import os
import re
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
ADMIN_PREFIX = '/admin'
HEALTH_PATH = '/healthz'
ASSET_PREFIX = '/assets/'
# 2026-12-15 final integration: the user-facing app at / is the team frontend (apps/mz-news, merged from feat/mz-news-app);
# the previous frontend stays at /classic/ (its full menus: public supply, market and related analysis). Both use the same
# read-only /api/v1 allowlist of frontend/serve.py; the admin, health and API routes are unchanged.
APP_ROOT = ROOT / 'apps' / 'mz-news' / 'public'
APP_INDEX = '/studio.html'
CLASSIC_PREFIX = '/classic'
CLASSIC_ROOT = ROOT / 'frontend' / 'public'
HIDDEN_PAGES = {'developer.html', 'mobile-check.html'}  # the same files build_static.py leaves out of a presentation host
ADMIN_BODY_LIMIT = 1 << 20
ADMIN_TIMEOUT = 180  # an approved live run started from the admin page may wait on provider requests
CLIENT_FAILURES, CLIENT_WINDOW = 5, 15 * 60
GLOBAL_FAILURES, GLOBAL_WINDOW = 30, 15 * 60
MIN_PASSWORD = 16
FORWARD_REQUEST_HEADERS = ('Content-Type', 'Accept', 'X-MZ-Admin-Token')
FORWARD_RESPONSE_HEADERS = ('Content-Type', 'Content-Disposition')
REWRITE_TYPES = ('text/html', 'text/javascript', 'application/javascript')
# Absolute same-site paths in the admin HTML and scripts: attribute values and string/template literals.
_HTML_ATTR = re.compile(r'''(\b(?:src|href|action)=["'])/(?!/|admin/)''')
_JS_LITERAL = re.compile(r'''(["'`])/(?=api/|[A-Za-z0-9_-]+\.(?:js|css)\b)''')


def _load_frontend():
    spec = importlib.util.spec_from_file_location('mz_frontend_serve', ROOT / 'frontend' / 'serve.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


frontend = _load_frontend()


def rewrite_admin(body, content_type):
    """Prefix the admin page's absolute paths with /admin (HTML attributes, JS string and template literals)."""
    if not content_type.startswith(REWRITE_TYPES):
        return body
    text = body.decode('utf-8')
    if content_type.startswith('text/html'):
        text = _HTML_ATTR.sub(r'\1' + ADMIN_PREFIX + '/', text)
    text = _JS_LITERAL.sub(r'\1' + ADMIN_PREFIX + '/', text)
    return text.encode('utf-8')


class Lockout:
    """Failed admin logins: CLIENT_FAILURES per client in CLIENT_WINDOW, GLOBAL_FAILURES over all clients in GLOBAL_WINDOW.
    A lock lasts its window from the last failure; a success clears only that client's count."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.clients, self.all = {}, []

    def _recent(self, stamps, window):
        now = self.clock()
        return [t for t in stamps if now - t < window]

    def locked(self, client):
        with self.lock:
            self.all = self._recent(self.all, GLOBAL_WINDOW)
            mine = self.clients[client] = self._recent(self.clients.get(client, []), CLIENT_WINDOW)
            return len(mine) >= CLIENT_FAILURES or len(self.all) >= GLOBAL_FAILURES

    def fail(self, client):
        with self.lock:
            now = self.clock()
            self.clients.setdefault(client, []).append(now)
            self.all.append(now)
            if len(self.clients) > 10000:  # bounded memory under a spray of client addresses
                self.clients = {k: v for k, v in self.clients.items() if v and now - v[-1] < CLIENT_WINDOW}

    def succeed(self, client):
        with self.lock:
            self.clients.pop(client, None)


def admin_credentials(environ=None):
    """(user, password) when the admin path is enabled, else None. A short password disables it (fail closed)."""
    env = os.environ if environ is None else environ
    user, password = env.get('MZ_ADMIN_USER', '').strip(), env.get('MZ_ADMIN_PASSWORD', '')
    if not user or len(password) < MIN_PASSWORD:
        return None
    return user, password


def public_hosts(environ=None):
    """The host names this deployment answers to: MZ_PUBLIC_HOSTS (comma separated)."""
    env = os.environ if environ is None else environ
    names = [h.strip().lower() for h in env.get('MZ_PUBLIC_HOSTS', '').split(',')]
    return frozenset(h for h in names if h)


class Gateway(frontend.Handler):
    server_version = 'mz-gateway'
    sys_version = ''

    # --- host, client and common headers -------------------------------------------------------------------------
    def host_name(self):
        return urlsplit('http://' + self.headers.get('Host', '')).hostname or ''

    def allowed_host(self):
        """Replaces the frontend's loopback check: the configured public names, or loopback for a local check."""
        name = self.host_name()
        return name in self.server.public_hosts or name in ('127.0.0.1', 'localhost')

    def client(self):
        real = self.headers.get('X-Real-IP', '').strip()
        forwarded = self.headers.get('X-Forwarded-For', '').split(',')[0].strip()
        return real or forwarded or self.client_address[0]

    extensions_map = {**frontend.Handler.extensions_map, '.woff2': 'font/woff2', '.webp': 'image/webp',
                      '.webmanifest': 'application/manifest+json'}

    def send_response(self, code, message=None):
        self._status = code
        super().send_response(code, message)

    def end_headers(self):
        status = getattr(self, '_status', 200)
        if self.path.startswith(ASSET_PREFIX) and status == 200:
            # Fonts and photos (3 MB of the first page) are fixed files: one download per browser for a week.
            self.send_header('Cache-Control', 'public, max-age=604800, immutable')
        elif status in (200, 304) and self.is_frontend_file():
            # The page, its scripts and styles change with every deploy under the same names. Without a policy a browser may
            # keep a heuristic copy (10% of its age since Last-Modified, hours) and show an older release, or mix one
            # release's index.html with another's scripts. no-cache: always revalidated, a 304 when unchanged.
            self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY' if self.path.startswith(ADMIN_PREFIX) else 'SAMEORIGIN')
        if self.headers.get('X-Forwarded-Proto', '') == 'https':
            self.send_header('Strict-Transport-Security', 'max-age=1209600')
        super().end_headers()

    def is_frontend_file(self):
        """The mobile frontend's own page, scripts and styles (not the API, the admin, health or the fixed assets)."""
        path = urlsplit(self.path).path
        if path.startswith(('/api/', ADMIN_PREFIX + '/', ASSET_PREFIX)) or path in (ADMIN_PREFIX, HEALTH_PATH):
            return False
        return path.endswith('/') or path.endswith(('.html', '.js', '.css'))

    def log_message(self, format, *args):  # request lines can carry query text; status codes go to the log only
        pass

    def same_origin(self):
        """No Origin, or the Origin of the host the request was sent to (https behind the proxy, http for a local check)."""
        origin = self.headers.get('Origin')
        if origin is None:
            return True
        parts = urlsplit(origin)
        return parts.scheme in ('https', 'http') and parts.netloc.lower() == self.headers.get('Host', '').lower()

    def plain(self, status, message, extra=()):
        data = json.dumps({'error': {'message': message}}, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    # --- routing ---------------------------------------------------------------------------------------------------
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == HEALTH_PATH:
            return self.health()
        if not self.allowed_host():
            return self.plain(403, 'Unknown host')
        if path == ADMIN_PREFIX or path.startswith(ADMIN_PREFIX + '/'):
            return self.admin('GET')
        if Path(self.translate_path(self.path)).name in HIDDEN_PAGES:  # after the same normalisation the file server applies
            return self.plain(404, 'Not found')
        if not self.same_origin():
            return self.plain(403, 'Same-origin requests only')
        del self.headers['Origin']  # same origin, checked above; the frontend handler compares it with its loopback origin
        if path == CLASSIC_PREFIX:
            self.send_response(301)
            self.send_header('Location', CLASSIC_PREFIX + '/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return None
        if path.startswith(CLASSIC_PREFIX + '/'):
            self.directory = str(CLASSIC_ROOT)
            self.path = self.path[len(CLASSIC_PREFIX):]
        elif not path.startswith('/api/'):
            self.directory = str(APP_ROOT)
            if path == '/':
                self.path = APP_INDEX + self.path[1:]
        return super().do_GET()

    def read_body(self):
        """Read a bounded request body before any answer: an answer sent over unread bytes makes Windows reset the
        connection (the same reason as food_trends/api.py). None when it is too large or malformed."""
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return None
        if not 0 <= size <= ADMIN_BODY_LIMIT:
            self.close_connection = True
            return None
        return self.rfile.read(size)

    def do_POST(self):
        self.body = self.read_body()
        path = urlsplit(self.path).path
        if not self.allowed_host():
            return self.plain(403, 'Unknown host')
        if path.startswith(ADMIN_PREFIX + '/'):
            return self.admin('POST')
        return super().do_POST()  # the public site is read-only (405)

    def health(self):
        """Liveness for the container healthcheck: the B8 app API answers (it opens the database); no data, no secret."""
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open('http://127.0.0.1:%d/api/v1/health' % self.server.api_port, timeout=10) as response:
                ok = response.status == 200 and json.loads(response.read(1 << 16))['data']['status'] == 'ok'
        except (OSError, ValueError, KeyError, TypeError):
            ok = False
        data = json.dumps({'status': 'ok' if ok else 'unavailable'}).encode()
        self.send_response(200 if ok else 503)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # --- admin -----------------------------------------------------------------------------------------------------
    def authenticated(self):
        credentials = self.server.admin_credentials
        if credentials is None:
            self.plain(404, 'Not found')
            return False
        client = self.client()
        if self.server.lockout.locked(client):
            self.plain(429, '로그인 시도가 너무 많습니다. 15분 뒤 다시 시도하세요.', [('Retry-After', str(CLIENT_WINDOW))])
            return False
        header = self.headers.get('Authorization', '')
        given = b''
        if header[:6].lower() == 'basic ':
            try:
                given = base64.b64decode(header[6:].strip(), validate=True)
            except ValueError:
                given = b''
        expected = ('%s:%s' % credentials).encode('utf-8')
        if given and hmac.compare_digest(given, expected):
            self.server.lockout.succeed(client)
            return True
        if given:
            self.server.lockout.fail(client)
        self.plain(401, '관리자 인증이 필요합니다.', [('WWW-Authenticate', 'Basic realm="MZFoodTraker admin", charset="UTF-8"')])
        return False

    def admin(self, method):
        if not self.authenticated():
            return
        target = self.path[len(ADMIN_PREFIX):] or '/'
        if self.path == ADMIN_PREFIX:  # relative links of the page resolve under /admin/
            self.send_response(308)
            self.send_header('Location', ADMIN_PREFIX + '/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        headers = {name: self.headers[name] for name in FORWARD_REQUEST_HEADERS if self.headers.get(name) is not None}
        headers['Host'] = '127.0.0.1:%d' % self.server.admin_port
        body = None
        if method == 'POST':
            if self.headers.get('Origin') is None or not self.same_origin():
                return self.plain(403, '같은 관리 화면에서 요청하세요.')
            headers['Origin'] = 'http://127.0.0.1:%d' % self.server.admin_port
            if self.body is None:
                return self.plain(413, '요청 본문이 너무 크거나 길이가 잘못되었습니다.')
            body = self.body
        opener = build_opener(ProxyHandler({}), frontend.NoRedirect())
        request = Request('http://127.0.0.1:%d%s' % (self.server.admin_port, target), data=body, headers=headers, method=method)
        try:
            with opener.open(request, timeout=ADMIN_TIMEOUT) as response:
                status, reply, data = response.status, response.headers, response.read()
        except HTTPError as error:
            status, reply, data = error.code, error.headers, error.read()
        except (URLError, OSError):
            return self.plain(502, '관리 서버에 연결하지 못했습니다.')
        content_type = reply.get('Content-Type', 'application/octet-stream')
        data = rewrite_admin(data, content_type)
        self.send_response(status)
        for name in FORWARD_RESPONSE_HEADERS:
            if reply.get(name):
                self.send_header(name, reply[name])
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class GatewayServer(ThreadingHTTPServer):
    # the home screen asks about several foods at once; the default backlog of 5 is too small for that burst
    request_queue_size = 64


def make_gateway(port, api_port, admin_port, environ=None, host='0.0.0.0'):
    server = GatewayServer((host, port), Gateway)
    server.daemon_threads = True
    server.api_port, server.admin_port = api_port, admin_port
    server.public_hosts = public_hosts(environ)
    server.admin_credentials = admin_credentials(environ)
    server.lockout = Lockout()
    return server


def main():
    port = int(os.environ.get('PORT', '8080'))
    api_port = int(os.environ.get('MZ_INTERNAL_APP_PORT', '8020'))
    admin_port = int(os.environ.get('MZ_INTERNAL_ADMIN_PORT', '8000'))
    server = make_gateway(port, api_port, admin_port)
    print(json.dumps({'gateway': 'listening', 'port': port, 'public_hosts': sorted(server.public_hosts),
                      'admin': 'enabled' if server.admin_credentials else 'disabled'}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
