"""FS-ORACLE-2 (mz-16), read only: every fs_* row (one SET TRANSACTION READ ONLY, SELECT only) plus the approved foods
and their aliases, as one JSON document on stdout, for the scope / time-series / ingredient audits done off the server."""
import json
from food_trends.public_data import _open
from food_trends.public_data_schema import TABLES, MIGRATIONS_TABLE


def plain(v):
    return v.read() if hasattr(v, 'read') else v


store, close = _open('oracle-production', None)
out = {}
try:
    with store.db.transaction() as tx:
        tx.execute('SET TRANSACTION READ ONLY')
        out['as_of'] = plain(tx.scalar("SELECT TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') FROM dual"))
        for t in TABLES:
            out[t.name] = [{k: plain(v) for k, v in r.items()} for r in tx.rows('SELECT * FROM %s' % t.name)]
        out[MIGRATIONS_TABLE] = [{k: plain(v) for k, v in r.items()} for r in tx.rows('SELECT * FROM %s' % MIGRATIONS_TABLE)]
        out['food_entities'] = [{k: plain(v) for k, v in r.items()} for r in tx.rows(
            'SELECT food_id, canonical_name, entity_kind, status, merged_into, created_at, updated_at FROM food_entities')]
        out['food_aliases'] = [{k: plain(v) for k, v in r.items()} for r in tx.rows(
            'SELECT food_id, surface_form, normalized_form, scope, status, created_at FROM food_aliases')]
finally:
    close()
print(json.dumps(out, ensure_ascii=False, default=str))
