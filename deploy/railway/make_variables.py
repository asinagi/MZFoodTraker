"""RAILWAY-DEPLOY-1: build the text to paste into Railway's Variables "Raw Editor" from this PC's private files.

Reads .env (provider keys), data/oracle-prod/oracle-prod.env (schema name), the production approval record and the reviewed
registry, and writes data/deploy-railway/railway-variables.env (Git ignores data/). Prints variable NAMES only, never a value.
The Oracle address and password of the Railway database are left as placeholders unless --oracle-dsn/--oracle-password-file
are given, because they are not the local container's.

Collection stays off in the output (MZ_COLLECTION_MODE=off, B3_AUTOMATIC_ENABLED=false): switching it on is a separate,
explicit change in Railway (docs/deploy/RAILWAY.md, "자동 수집 활성화").

    .venv\\Scripts\\python.exe -B deploy\\railway\\make_variables.py
"""
import argparse
import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROVIDER = ('INSTAGRAM_GRAPH_API_VERSION', 'INSTAGRAM_ACCESS_TOKEN', 'INSTAGRAM_USER_ID', 'FACEBOOK_PAGE_ID', 'META_APP_ID',
            'META_APP_SECRET', 'INSTAGRAM_TIMEOUT_SECONDS', 'INSTAGRAM_MAX_PAGES', 'INSTAGRAM_SEARCH_SOFT_LIMIT',
            'INSTAGRAM_CAPTION_RETENTION_DAYS', 'NAVER_DATALAB_CLIENT_ID', 'NAVER_DATALAB_CLIENT_SECRET', 'NAVER_DATALAB_DAILY_LIMIT',
            'NAVER_DATALAB_TIMEOUT_SECONDS', 'YOUTUBE_API_KEY', 'YOUTUBE_DATA_API_V3_KEY', 'YOUTUBE_DISCOVERY_QUERIES',
            'YOUTUBE_QUERIES_PER_RUN', 'YOUTUBE_MAX_PAGES', 'YOUTUBE_DAILY_SEARCH_LIMIT', 'YOUTUBE_DAILY_VIDEO_LIMIT',
            'YOUTUBE_TIMEOUT_SECONDS', 'FOODSAFETY_API_KEY', 'FOODSAFETY_I1250_KEY', 'FOODSAFETY_C002_KEY')
PLACEHOLDER_DSN = '${{oracle.RAILWAY_PRIVATE_DOMAIN}}:1521/FREEPDB1'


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


def build(root=ROOT, oracle_dsn=None, oracle_password=None, admin_password=None):
    local = read_env(root / '.env')
    prod = read_env(root / 'data' / 'oracle-prod' / 'oracle-prod.env')
    approval = json.loads(Path(prod['ORACLE_PRODUCTION_APPROVAL']).read_text(encoding='utf-8-sig'))
    registry = json.loads((root / 'data' / 'ops-prod' / 'registry.json').read_text(encoding='utf-8-sig'))
    out = {
        'PORT': '8080',
        'ORACLE_DSN': oracle_dsn or PLACEHOLDER_DSN,
        'ORACLE_USER': prod['ORACLE_USER'],
        'ORACLE_PASSWORD': oracle_password or 'REPLACE_WITH_THE_RAILWAY_ORACLE_MZ_APP_PASSWORD',
        'ORACLE_PRODUCTION_SCHEMA': prod['ORACLE_PRODUCTION_SCHEMA'],
        'ORACLE_PRODUCTION_APPROVAL_JSON': compact(approval),
        'MZ_ADMIN_USER': 'mzadmin',
        'MZ_ADMIN_PASSWORD': admin_password or secrets.token_urlsafe(24),
        'MZ_EXECUTION_REGISTRY_JSON': compact(registry),
        'MZ_COLLECTION_MODE': 'off',
        'B3_LIVE_ENABLED': 'false',
        'B3_AUTOMATIC_ENABLED': 'false',
        'B3_EXCLUSIVE_SOURCES': 'google_trends_rss,instagram_graph,youtube,naver_datalab',
        'MZ_FOODSAFETY_AUTO': 'false',
        'MZ_FOODSAFETY_INTERVAL_HOURS': '24',
    }
    for name in PROVIDER:
        if local.get(name, '').strip():
            out[name] = local[name]
    return out


def compact(value):
    """One-line JSON without apostrophes (written as the JSON escape \\u0027, the same JSON), so it can be single-quoted."""
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace("'", '\\u0027')


def render(values):
    """Railway's Raw Editor takes KEY=value lines; values with spaces, quotes or JSON are single-quoted as a whole."""
    lines = []
    for key, value in values.items():
        if '\n' in value or "'" in value:
            raise ValueError('%s: a line break or an apostrophe cannot be pasted safely' % key)
        if any(c in value for c in ' "{}[]#$') and not value.startswith('${{'):
            value = "'" + value + "'"
        lines.append('%s=%s' % (key, value))
    return '\n'.join(lines) + '\n'


def build_oci(root=ROOT, public_host=None, admin_password=None):
    """/etc/mzfoodtraker/app.env of the OCI server (deploy/oci). The compose file sets ORACLE_DSN and PORT. MZ_APP keeps the
    password it has here: Data Pump carries the account with it, so the imported account answers to the same one."""
    values = build(root, admin_password=admin_password)
    for name in ('PORT', 'ORACLE_DSN'):
        values.pop(name)
    values['ORACLE_PASSWORD'] = read_env(root / 'data' / 'oracle-prod' / 'oracle-prod.env')['ORACLE_PASSWORD']
    if public_host:
        values['MZ_PUBLIC_HOSTS'] = public_host
    return values


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', choices=('railway', 'oci'), default='railway')
    parser.add_argument('--public-host', help='oci: the site host name (MZ_PUBLIC_HOSTS), e.g. 203-0-113-10.sslip.io')
    parser.add_argument('--oracle-dsn', help='railway: the Oracle address (default: a reference to the oracle service)')
    parser.add_argument('--oracle-password-file', help='railway: a file holding the Railway MZ_APP password')
    parser.add_argument('--output')
    parser.add_argument('--root', default=str(ROOT), help='the checkout holding .env and data/ (default: this one)')
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.target == 'oci':
        values = build_oci(root, public_host=args.public_host)
        default = root / 'data' / 'deploy-oci' / 'app.env'
    else:
        password = Path(args.oracle_password_file).read_text(encoding='utf-8').strip() if args.oracle_password_file else None
        values = build(root, oracle_dsn=args.oracle_dsn, oracle_password=password)
        default = root / 'data' / 'deploy-railway' / 'railway-variables.env'
    output = Path(args.output or default)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(values), encoding='utf-8', newline='\n')  # LF: docker and podman env files
    print(json.dumps({'written': str(output), 'variables': list(values),
                      'placeholders': [k for k in ('ORACLE_DSN', 'ORACLE_PASSWORD') if values.get(k, '').startswith(('REPLACE', '${{'))]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
