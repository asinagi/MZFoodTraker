"""Read-only integrity snapshot of an Oracle schema (default: the production schema MZ_APP).

Runs every query inside SET TRANSACTION READ ONLY, so it cannot change data. For each table it records the row count and a
fingerprint (per column SUM(ORA_HASH(value)); LOB columns by total length), plus every object's status and last DDL time
and the account's privileges. Two snapshots taken before and after a change are compared with --compare.

    python -B scripts/ops/integrity_snapshot.py --env-file data/oracle-prod/oracle-prod.env --output before.json
    python -B scripts/ops/integrity_snapshot.py --env-file data/oracle-prod/oracle-prod.env --output after.json --compare before.json

Secrets from the env file are never printed or written to the snapshot.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOB_TYPES = ('CLOB', 'NCLOB', 'BLOB')
UNHASHABLE = ('LONG', 'LONG RAW', 'BFILE', 'XMLTYPE', 'JSON')


def load_env(path):
    env = dict(os.environ)
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        text = line.strip()
        if not text or text.startswith('#') or '=' not in text:
            continue
        key, value = text.split('=', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        env[key.strip()] = value
    return env


def column_expr(name, data_type):
    quoted = '"%s"' % name.replace('"', '')
    if data_type in LOB_TYPES:
        return 'SUM(DBMS_LOB.GETLENGTH(%s))' % quoted
    if data_type in UNHASHABLE:
        return 'COUNT(%s)' % quoted
    return 'SUM(ORA_HASH(%s))' % quoted


def snapshot(db, as_of_scn=None):
    """as_of_scn: read every table as of that SCN (flashback query), e.g. the SCN a Data Pump export used, so the snapshot
    describes exactly the exported rows even while the runtime keeps writing."""
    out = {'taken_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
    if as_of_scn is not None:
        out['as_of_scn'] = int(as_of_scn)
    as_of = ' AS OF SCN %d' % int(as_of_scn) if as_of_scn is not None else ''
    with db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        out['schema'] = cur.scalar("SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') FROM dual")
        columns = {}
        for row in cur.rows('SELECT table_name, column_name, data_type FROM user_tab_columns ORDER BY table_name, column_id'):
            columns.setdefault(row['table_name'], []).append((row['column_name'], row['data_type']))
        tables = [r['table_name'] for r in cur.rows("SELECT table_name FROM user_tables WHERE table_name NOT LIKE 'BIN$%' ORDER BY table_name")]
        out['tables'] = {}
        for table in tables:
            cols = columns.get(table, [])
            exprs = ['COUNT(*)'] + [column_expr(name, kind) for name, kind in cols]
            values = list(cur.rows('SELECT %s FROM "%s"%s' % (', '.join(exprs), table, as_of))[0].values())
            out['tables'][table] = {'rows': int(values[0]),
                                    'fingerprint': {name: (None if v is None else str(v)) for (name, _), v in zip(cols, values[1:])}}
        out['objects'] = {'%s %s' % (r['object_type'], r['object_name']): {'status': r['status'], 'last_ddl_time': str(r['last_ddl_time'])}
                          for r in cur.rows("SELECT object_name, object_type, status, last_ddl_time FROM user_objects "
                                            "WHERE object_name NOT LIKE 'BIN$%' AND object_name NOT LIKE 'SYS_%'")}
        out['privileges'] = {
            'system': sorted(r['privilege'] for r in cur.rows('SELECT privilege FROM user_sys_privs')),
            'roles': sorted(r['granted_role'] for r in cur.rows('SELECT granted_role FROM user_role_privs')),
            'table_grants_received': sorted('%s %s.%s' % (r['privilege'], r['owner'], r['table_name'])
                                            for r in cur.rows('SELECT privilege, owner, table_name FROM user_tab_privs WHERE grantee = USER')),
        }
    return out


def compare(before, after):
    diff = []
    for key in ('schema', 'privileges'):
        if before.get(key) != after.get(key):
            diff.append(key)
    for table in sorted(set(before['tables']) | set(after['tables'])):
        if before['tables'].get(table) != after['tables'].get(table):
            diff.append('table ' + table)
    for name in sorted(set(before['objects']) | set(after['objects'])):
        if before['objects'].get(name) != after['objects'].get(name):
            diff.append('object ' + name)
    return diff


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--env-file', default=str(ROOT / 'data' / 'oracle-prod' / 'oracle-prod.env'))
    parser.add_argument('--mode', choices=('oracle-production', 'oracle-test'), default='oracle-production')
    parser.add_argument('--output', required=True)
    parser.add_argument('--compare', help='an earlier snapshot to compare with')
    parser.add_argument('--as-of-scn', type=int, help='read the tables as of this SCN (the flashback_scn of a Data Pump export)')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from food_trends.runtime_storage import select
    repo = select(args.mode, load_env(args.env_file))
    try:
        snap = snapshot(repo.db, args.as_of_scn)
    finally:
        repo.db.close()
    Path(args.output).write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {'schema': snap['schema'], 'tables': len(snap['tables']), 'rows': sum(t['rows'] for t in snap['tables'].values()),
               'objects': len(snap['objects']), 'privileges': snap['privileges']['system'] + snap['privileges']['roles']}
    if args.compare:
        summary['differences'] = compare(json.loads(Path(args.compare).read_text(encoding='utf-8')), snap)
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary.get('differences') else 0


if __name__ == '__main__':
    raise SystemExit(main())
