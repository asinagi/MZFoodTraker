"""APP-CONTAINER-1: the app container's entry point. Starts the existing processes unchanged, on loopback, plus the public gateway:

  admin server   python -m food_trends --backend oracle-production ...        127.0.0.1:MZ_INTERNAL_ADMIN_PORT (8000)
  B8 app API     python -m food_trends.app_api --store oracle-production ...   127.0.0.1:MZ_INTERNAL_APP_PORT (8020)
  gateway        deploy/app/gateway.py                                         0.0.0.0:PORT (behind the reverse proxy)

What it adds is only what a container needs:
- the production approval record and the reviewed registry come from the env file (JSON text) and are written to private
  files under the run directory; their paths are what the existing code reads (ORACLE_PRODUCTION_APPROVAL);
- every project-anchored data path (data/foodsafety, data/foodsafety/by_food) points at the volume (MZ_DATA_DIR) through
  one symlink, so files written at runtime survive restarts and re-creations;
- the test schema's variables are removed and the legacy SQLite collectors stay off, as scripts/ops/common.ps1 does;
- it waits for the database before starting the servers (an Oracle restart or a first start takes minutes).

Collection is off unless MZ_COLLECTION_MODE=live. Then the existing read-only readiness check runs first, only the sources
it finds ready are handed to the live runtime (a source with a missing key or an active block is left out and logged), and
the approved budget of scripts/ops/start-backend.ps1 -Collect applies (APPROVED_BUDGET). Automatic runs need
B3_AUTOMATIC_ENABLED=true on top; with them come, as with -Collect, the daily 식품안전나라 refresh of the automatic loop
and the detail screen's on-demand NAVER interest. Nothing here migrates, resets or seeds a database, and no mock source is
ever started.

If any process stops, the others are stopped and the container exits non-zero, so the restart policy restarts it.
SIGTERM (a stop or a re-creation) is passed on as SIGINT, which the servers handle by releasing their runtime lease.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = sys.executable
LEGACY_FLAGS = ('INSTAGRAM_COLLECTION_ENABLED', 'YOUTUBE_COLLECTION_ENABLED', 'NAVER_DATALAB_ENABLED')
DROPPED = ('ORACLE_TEST_DSN', 'ORACLE_TEST_USER', 'ORACLE_TEST_PASSWORD', 'ORACLE_TEST_ENVIRONMENT', 'ORACLE_TEST_ALLOW_RESET',
           'DATABASE_PATH')
REQUIRED = ('ORACLE_DSN', 'ORACLE_USER', 'ORACLE_PASSWORD', 'ORACLE_PRODUCTION_SCHEMA')
LIVE_SOURCES = ('google_trends_rss', 'instagram_graph', 'youtube', 'naver_datalab')
STOP_GRACE = 25  # seconds between SIGINT and SIGKILL (the compose file's stop_grace_period is longer)
# The owner-approved operating budget of scripts/ops/start-backend.ps1 -Collect (2026-12-01); the providers' limits still win.
APPROVED_BUDGET = {'COLLECT_INTERVAL_SECONDS': '1800', 'INSTAGRAM_MAX_PAGES': '3', 'INSTAGRAM_SEARCH_SOFT_LIMIT': '28',
                   'YOUTUBE_DAILY_SEARCH_LIMIT': '40', 'YOUTUBE_MAX_PAGES': '1', 'NAVER_DATALAB_DAILY_LIMIT': '100',
                   'FOODSAFETY_DAILY_LIMIT': '50', 'NAVER_SEARCH_DAILY_LIMIT': '100'}


class ConfigError(Exception):
    pass


def log(event, **fields):
    print(json.dumps({'supervisor': event, **fields}, ensure_ascii=False), flush=True)


def truthy(value):
    return str(value).strip().lower() == 'true'


def unquote(value):
    """A JSON variable as docker compose hands it over, or still wrapped in the quotes of the env file (podman's
    --env-file passes values verbatim)."""
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        return text[1:-1]
    return text


def write_approval(environ, path):
    """The approval record from ORACLE_PRODUCTION_APPROVAL_JSON to a private file (for one-off commands in the container)."""
    text = unquote(environ.get('ORACLE_PRODUCTION_APPROVAL_JSON', ''))
    if not text:
        raise ConfigError('missing variables: ORACLE_PRODUCTION_APPROVAL_JSON')
    return write_private(Path(path), text)


def prepare_environment(environ, data_dir):
    """The children's environment: production settings checked, secrets files written, test and legacy paths closed.
    Raises ConfigError with a variable name (never a value)."""
    env = {k: v for k, v in environ.items() if k not in DROPPED}
    missing = [name for name in REQUIRED if not env.get(name, '').strip()]
    if missing:
        raise ConfigError('missing variables: ' + ', '.join(missing))
    env['ORACLE_ENVIRONMENT'] = 'production'
    env['ORACLE_ALLOW_PRODUCTION'] = 'true'
    for flag in LEGACY_FLAGS:
        env[flag] = 'false'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    run = data_dir / 'run'
    run.mkdir(parents=True, exist_ok=True)
    os.chmod(run, 0o700)
    approval_text = unquote(env.pop('ORACLE_PRODUCTION_APPROVAL_JSON', ''))
    if approval_text:
        env['ORACLE_PRODUCTION_APPROVAL'] = str(write_private(run / 'production-approval.json', approval_text))
    if not env.get('ORACLE_PRODUCTION_APPROVAL', '').strip():
        raise ConfigError('missing variables: ORACLE_PRODUCTION_APPROVAL_JSON')
    from food_trends.production_access import ProductionRefused, approval
    try:
        approval(env)
    except ProductionRefused as exc:
        raise ConfigError('ORACLE_PRODUCTION_APPROVAL_JSON: %s' % exc.code) from None
    registry_text = unquote(env.pop('MZ_EXECUTION_REGISTRY_JSON', ''))
    if registry_text:
        env['MZ_EXECUTION_REGISTRY'] = str(write_private(run / 'registry.json', registry_text))
    return env


def write_private(path, text):
    try:
        json.loads(text)
    except ValueError:
        raise ConfigError('%s is not valid JSON' % path.name) from None
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        handle.write(text)
    os.replace(tmp, path)
    return path


def link_data_dir(data_dir, root=ROOT):
    """root/data -> the volume, so project-anchored runtime paths land on it. An existing real directory is left alone."""
    link = root / 'data'
    if link.is_symlink():
        if Path(os.readlink(link)) != data_dir:
            link.unlink()
            link.symlink_to(data_dir, target_is_directory=True)
    elif not link.exists():
        link.symlink_to(data_dir, target_is_directory=True)
    (data_dir / 'foodsafety' / 'by_food').mkdir(parents=True, exist_ok=True)


def readiness(env, registry, account=None):
    """The existing read-only live readiness check (no HTTP, no writes) for the requested sources."""
    result = subprocess.run([PYTHON, '-B', '-m', 'food_trends', '--backend', 'oracle-production', '--execution-readiness', registry],
                            cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', timeout=180, **(account or {}))
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'ready': False, 'blockers': ['READINESS_CHECK_FAILED'], 'sources': {}}


def admin_command(env, check=readiness):
    """(argv, env, mode) of the admin server. Live only when asked and only with the sources the readiness check passes."""
    base = [PYTHON, '-B', '-m', 'food_trends', '--backend', 'oracle-production']
    requested = env.get('MZ_COLLECTION_MODE', 'off').strip().lower()
    off = (base + ['--no-schedulers'], env, 'off')
    if requested != 'live':
        if requested != 'off':
            log('collection_mode_unknown', requested=requested, using='off')
        return off
    registry = env.get('MZ_EXECUTION_REGISTRY', '')
    sources = [s.strip() for s in env.get('B3_EXCLUSIVE_SOURCES', '').split(',') if s.strip()]
    unknown = [s for s in sources if s not in LIVE_SOURCES]
    if not registry or not truthy(env.get('B3_LIVE_ENABLED')) or not sources or unknown:
        log('collection_not_started', reason='needs MZ_EXECUTION_REGISTRY_JSON, B3_LIVE_ENABLED=true and B3_EXCLUSIVE_SOURCES',
            unknown_sources=unknown)
        return off
    result = check(env, registry)
    ready = [s for s in sources if result.get('sources', {}).get(s, {}).get('ready')]
    excluded = {s: result.get('sources', {}).get(s, {}).get('blockers', ['NOT_CHECKED']) for s in sources if s not in ready}
    if result.get('blockers') or not ready:
        log('collection_not_started', blockers=result.get('blockers', []), sources=excluded)
        return off
    if excluded:
        log('collection_sources_excluded', sources=excluded)
    live_env = dict(env, B3_EXCLUSIVE_SOURCES=','.join(ready), **APPROVED_BUDGET)
    argv = base + ['--execution-mode', 'live', '--execution-registry', registry]
    automatic = truthy(env.get('B3_AUTOMATIC_ENABLED'))
    if automatic:  # as start-backend.ps1 -Collect: the daily 식품안전나라 ledger and the retention log, on the volume
        data = Path(env.get('MZ_DATA_DIR', '/data'))
        live_env.update(FOODSAFETY_LEDGER=str(data / 'run' / 'foodsafety-daily.json'),
                        NAVER_SEARCH_LEDGER=str(data / 'run' / 'naver-search-daily.json'),
                        MZ_RETENTION_LOG=str(data / 'logs' / 'retention.jsonl'))
    # Without automatic runs nothing is scheduled at all: the live RSS schedule is held back too (--no-schedulers).
    argv.append('--execution-automatic' if automatic else '--no-schedulers')
    return argv, live_env, 'live-automatic' if automatic else 'live-manual'


def app_command(env, mode, data_dir, port):
    """The B8 app API; with automatic collection also the detail screen's on-demand NAVER interest (start-backend.ps1 -Collect)."""
    argv = [PYTHON, '-B', '-m', 'food_trends.app_api', '--store', 'oracle-production', '--port', port,
            '--public-supply-dir', str(data_dir / 'foodsafety' / 'by_food')]
    if mode == 'live-automatic':
        argv += ['--naver-ondemand', '--naver-ledger', str(data_dir / 'run' / 'naver-ondemand.json')]
    return argv


def wait_for_database(env, account=None, timeout=None, pause=10, run=subprocess.run):
    """True once the production schema answers ready (read-only --runtime-status); False after MZ_DB_WAIT_SECONDS."""
    timeout = int(env.get('MZ_DB_WAIT_SECONDS', '900')) if timeout is None else timeout
    deadline = time.monotonic() + timeout
    while True:
        result = run([PYTHON, '-B', '-m', 'food_trends', '--runtime-status', 'oracle-production'], cwd=ROOT, env=env,
                     capture_output=True, text=True, encoding='utf-8', timeout=120, **(account or {}))
        try:
            if json.loads(result.stdout.strip().splitlines()[-1]).get('ready'):
                return True
        except (ValueError, IndexError, AttributeError):
            pass
        if time.monotonic() >= deadline:
            return False
        log('waiting_for_database')
        time.sleep(pause)


def service_account(name):
    """(uid, gid) of the unprivileged account the processes run as when the container starts as root (a fresh volume is
    owned by root), else None."""
    if not hasattr(os, 'geteuid') or os.geteuid() != 0:
        return None
    import pwd
    try:
        entry = pwd.getpwnam(name)
    except KeyError:
        return None
    return entry.pw_uid, entry.pw_gid


def hand_over(data_dir, account):
    """The volume's files belong to the service account (a fresh volume is root's)."""
    if account is None:
        return
    for folder, dirs, files in os.walk(data_dir):
        for name in [folder] + [os.path.join(folder, n) for n in dirs + files]:
            os.chown(name, *account, follow_symlinks=False)


class Supervisor:
    def __init__(self, environ=None):
        self.environ = dict(os.environ if environ is None else environ)
        self.children, self.stopping = {}, threading.Event()
        self.account = service_account(self.environ.get('MZ_RUN_AS', 'app'))

    def as_account(self):
        return {'user': self.account[0], 'group': self.account[1], 'extra_groups': []} if self.account else {}

    def start(self, name, argv, env):
        self.children[name] = subprocess.Popen(argv, cwd=ROOT, env=env, **self.as_account())
        log('started', process=name, pid=self.children[name].pid)

    def stop(self, *_):
        if self.stopping.is_set():
            return
        self.stopping.set()
        for child in self.children.values():
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
        deadline = time.monotonic() + STOP_GRACE
        for child in self.children.values():
            try:
                child.wait(max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()

    def run(self):
        data_dir = Path(self.environ.get('MZ_DATA_DIR', '/data')).resolve()
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / 'logs').mkdir(exist_ok=True)
            link_data_dir(data_dir)
            env = prepare_environment(self.environ, data_dir)
            hand_over(data_dir, self.account)
        except (ConfigError, OSError) as exc:
            log('configuration_refused', error=str(exc))
            return 2
        admin_port, app_port = env.get('MZ_INTERNAL_ADMIN_PORT', '8000'), env.get('MZ_INTERNAL_APP_PORT', '8020')
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        if not wait_for_database(env, self.as_account()):
            log('database_not_ready')
            return 1
        argv, admin_env, mode = admin_command(env, lambda e, r: readiness(e, r, self.as_account()))
        log('collection_mode', mode=mode, sources=admin_env.get('B3_EXCLUSIVE_SOURCES', '') if mode != 'off' else '')
        self.start('admin', argv, dict(admin_env, PORT=admin_port))
        self.start('app', app_command(env, mode, data_dir, app_port), admin_env if mode != 'off' else env)
        self.start('gateway', [PYTHON, '-B', str(ROOT / 'deploy' / 'app' / 'gateway.py')],
                   dict(env, MZ_INTERNAL_ADMIN_PORT=admin_port, MZ_INTERNAL_APP_PORT=app_port))
        while not self.stopping.is_set():
            for name, child in self.children.items():
                if child.poll() is not None:
                    log('process_exited', process=name, code=child.returncode)
                    self.stop()
                    return 1
            self.stopping.wait(2)
        return 0


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) == 3 and sys.argv[1] == '--approval-file':  # deploy/vm import.sh and backup.sh
        try:
            write_approval(os.environ, sys.argv[2])
        except ConfigError as exc:
            log('configuration_refused', error=str(exc))
            sys.exit(2)
        sys.exit(0)
    sys.exit(Supervisor().run())
