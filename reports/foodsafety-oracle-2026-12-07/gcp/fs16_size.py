"""FS-ORACLE-1 (mz-16), read only: fs_* row counts, segment sizes (tables, LOBs, indexes), constraints, schema quota."""
import json
from food_trends.public_data import _open
from food_trends.public_data_schema import TABLES, MIGRATIONS_TABLE

store, close = _open('oracle-production', None)
try:
    with store.db.transaction() as tx:
        tx.execute('SET TRANSACTION READ ONLY')
        names = [t.name.upper() for t in TABLES] + [MIGRATIONS_TABLE.upper()]
        marks = ','.join("'%s'" % n for n in names)
        rows = {n: int(tx.scalar('SELECT count(*) FROM %s' % n)) for n in names}
        tables = {r['segment_name']: float(r['mb']) for r in tx.rows(
            "SELECT segment_name, ROUND(bytes/1048576,3) AS mb FROM user_segments WHERE segment_type='TABLE' AND segment_name IN (%s)" % marks)}
        lobs = {r['table_name'] + '.' + r['column_name']: float(r['mb']) for r in tx.rows(
            """SELECT l.table_name, l.column_name, ROUND(s.bytes/1048576,3) AS mb FROM user_lobs l
               JOIN user_segments s ON s.segment_name=l.segment_name WHERE l.table_name IN (%s)""" % marks)}
        indexes = [dict(r) for r in tx.rows(
            """SELECT i.table_name, i.index_name, i.uniqueness, ROUND(NVL(s.bytes,0)/1048576,3) AS mb FROM user_indexes i
               LEFT JOIN user_segments s ON s.segment_name=i.index_name WHERE i.table_name IN (%s) AND i.index_type <> 'LOB'
               ORDER BY i.table_name, i.index_name""" % marks)]
        constraints = [dict(r) for r in tx.rows(
            """SELECT table_name, constraint_type, count(*) AS n FROM user_constraints WHERE table_name IN (%s)
               GROUP BY table_name, constraint_type ORDER BY table_name, constraint_type""" % marks)]
        fks = [dict(r) for r in tx.rows(
            """SELECT c.table_name, c.constraint_name, p.table_name AS references_table FROM user_constraints c
               JOIN user_constraints p ON p.constraint_name=c.r_constraint_name WHERE c.constraint_type='R' AND c.table_name IN (%s)
               ORDER BY 1, 3""" % marks)]
        schema_total = float(tx.scalar('SELECT ROUND(SUM(bytes)/1048576,2) FROM user_segments'))
        quota = [dict(r) for r in tx.rows('SELECT tablespace_name, ROUND(bytes/1048576,2) AS used_mb, ROUND(max_bytes/1048576,2) AS max_mb FROM user_ts_quotas')]
finally:
    close()
fs_total = round(sum(tables.values()) + sum(lobs.values()) + sum(float(i['mb']) for i in indexes), 3)
print(json.dumps({'rows': rows, 'table_mb': tables, 'lob_mb': lobs, 'index_count': len(indexes),
                  'index_mb': round(sum(float(i['mb']) for i in indexes), 3), 'indexes': indexes, 'constraints': constraints,
                  'foreign_keys': fks, 'fs_total_mb': fs_total, 'schema_total_mb': schema_total, 'quota': quota},
                 ensure_ascii=False, indent=1, default=str))
