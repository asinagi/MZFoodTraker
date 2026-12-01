"""APP-CONTAINER-1: write the app container's env file (/etc/mzfoodtraker/app.env on the server) from this PC's private files.

Reads .env (provider keys), data/oracle-prod/oracle-prod.env (schema, account password), the production approval record and
the reviewed registry, and writes data/deploy-gcp/app.env (Git ignores data/). Prints variable NAMES only, never a value.
The compose file sets ORACLE_DSN and PORT. MZ_APP keeps the password it has on this PC: Data Pump carries the account with it.
A new admin password (MZ_ADMIN_PASSWORD) is generated unless --keep-admin-from names an existing env file.

Collection stays off in the output (MZ_COLLECTION_MODE=off, B3_AUTOMATIC_ENABLED=false): switching it on is a separate,
explicit change on the server (docs/deploy/GCP.md, "자동 수집 활성화").

    .venv\\Scripts\\python.exe -B deploy\\app\\make_variables.py --public-host 34-64-236-178.sslip.io
"""
import argparse
import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROVIDER = ('INSTAGRAM_GRAPH_API_VERSION', 'INSTAGRAM_ACCESS_TOKEN', 'INSTAGRAM_USER_ID', 'FACEBOOK_PAGE_ID', 'META_APP_ID',
            'META_APP_SECRET', 'INSTAGRAM_TIMEOUT_SECONDS', 'INSTAGRAM_CAPTION_RETENTION_DAYS', 'NAVER_DATALAB_CLIENT_ID',
            'NAVER_DATALAB_CLIENT_SECRET', 'NAVER_DATALAB_TIMEOUT_SECONDS', 'NAVER_ONDEMAND_DEBOUNCE_SECONDS', 'YOUTUBE_API_KEY',
            'YOUTUBE_DATA_API_V3_KEY', 'YOUTUBE_DISCOVERY_QUERIES', 'YOUTUBE_QUERIES_PER_RUN', 'YOUTUBE_DAILY_VIDEO_LIMIT',
            'YOUTUBE_TIMEOUT_SECONDS', 'FOODSAFETY_API_KEY', 'FOODSAFETY_I1250_KEY', 'FOODSAFETY_C002_KEY',
            'DISCOVERY_WINDOW_DAYS', 'DISCOVERY_MIN_POSTS', 'DISCOVERY_MIN_SCORE', 'DISCOVERY_MAX_CANDIDATES',
            'DISCOVERY_MIN_POSTS_PLAIN')
# Budget settings are not copied: in live mode the supervisor applies the approved budget (supervisor.APPROVED_BUDGET).


def read_env(path):
    values = {}
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        text = line.strip()
        if not text or text.startswith('#') or '=' not in text:
            continue
        key, value = text.split('=', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        values[key.strip()] = value
    return values


def compact(value):
    """One-line JSON without apostrophes (written as the JSON escape \\u0027, the same JSON), so it can be single-quoted."""
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace("'", '\\u0027')


def build(root=ROOT, public_host=None, admin_password=None):
    local = read_env(root / '.env')
    prod = read_env(root / 'data' / 'oracle-prod' / 'oracle-prod.env')
    approval = json.loads(Path(prod['ORACLE_PRODUCTION_APPROVAL']).read_text(encoding='utf-8-sig'))
    registry = json.loads((root / 'data' / 'ops-prod' / 'registry.json').read_text(encoding='utf-8-sig'))
    out = {
        'ORACLE_USER': prod['ORACLE_USER'],
        'ORACLE_PASSWORD': prod['ORACLE_PASSWORD'],
        'ORACLE_PRODUCTION_SCHEMA': prod['ORACLE_PRODUCTION_SCHEMA'],
        'ORACLE_PRODUCTION_APPROVAL_JSON': compact(approval),
        'MZ_ADMIN_USER': 'mzadmin',
        'MZ_ADMIN_PASSWORD': admin_password or secrets.token_urlsafe(24),
        'MZ_EXECUTION_REGISTRY_JSON': compact(registry),
        'MZ_COLLECTION_MODE': 'off',
        'B3_LIVE_ENABLED': 'false',
        'B3_AUTOMATIC_ENABLED': 'false',
        'B3_EXCLUSIVE_SOURCES': 'google_trends_rss,instagram_graph,youtube,naver_datalab',
    }
    if public_host:
        out['MZ_PUBLIC_HOSTS'] = public_host
    for name in PROVIDER:
        if local.get(name, '').strip():
            out[name] = local[name]
    return out


def render(values):
    """KEY=value lines for docker compose env_file; values with spaces, quotes or JSON are single-quoted as a whole."""
    lines = []
    for key, value in values.items():
        if '\n' in value or "'" in value:
            raise ValueError('%s: a line break or an apostrophe cannot be written safely' % key)
        if any(c in value for c in ' "{}[]#$'):
            value = "'" + value + "'"
        lines.append('%s=%s' % (key, value))
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--public-host', help='the site host name (MZ_PUBLIC_HOSTS), e.g. 34-64-236-178.sslip.io')
    parser.add_argument('--keep-admin-from', help='an existing app.env whose MZ_ADMIN_PASSWORD is kept')
    parser.add_argument('--output')
    parser.add_argument('--root', default=str(ROOT), help='the checkout holding .env and data/ (default: this one)')
    args = parser.parse_args(argv)
    root = Path(args.root)
    admin = read_env(args.keep_admin_from).get('MZ_ADMIN_PASSWORD') if args.keep_admin_from else None
    values = build(root, public_host=args.public_host, admin_password=admin)
    output = Path(args.output or root / 'data' / 'deploy-gcp' / 'app.env')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(values), encoding='utf-8', newline='\n')  # LF: docker and podman env files
    print(json.dumps({'written': str(output), 'variables': list(values)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
