"""OCI-DEPLOY-1: compare two integrity snapshots (scripts/ops/integrity_snapshot.py) of the same schema after a Data Pump move.

Equal must be: every table's row count and per-column fingerprints, the set of objects and each object's status, and the
account's privileges and roles. An object's last DDL time is expected to differ (Data Pump recreates the objects).
Prints a summary; exit 0 only when everything that must be equal is equal.

    python -B deploy/oci/verify_import.py SOURCE.json IMPORTED.json
"""
import json
import sys
from pathlib import Path


def differences(source, imported):
    found = []
    for name in sorted(set(source['tables']) | set(imported['tables'])):
        if source['tables'].get(name) != imported['tables'].get(name):
            found.append('table ' + name)
    for name in sorted(set(source['objects']) | set(imported['objects'])):
        a, b = source['objects'].get(name), imported['objects'].get(name)
        if a is None or b is None or a.get('status') != b.get('status'):
            found.append('object ' + name)
    if source.get('privileges') != imported.get('privileges'):
        found.append('privileges')
    if source.get('schema') != imported.get('schema'):
        found.append('schema')
    return found


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 2
    source, imported = (json.loads(Path(p).read_text(encoding='utf-8')) for p in argv)
    found = differences(source, imported)
    print(json.dumps({'tables': len(imported['tables']), 'rows': sum(t['rows'] for t in imported['tables'].values()),
                      'source_rows': sum(t['rows'] for t in source['tables'].values()), 'objects': len(imported['objects']),
                      'equal': not found, 'differences': found}, ensure_ascii=False))
    return 0 if not found else 1


if __name__ == '__main__':
    sys.exit(main())
