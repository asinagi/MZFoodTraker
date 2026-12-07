"""FS-ORACLE-1: the 식품안전나라 public-data tables (I1250 품목제조보고, C002 원재료) in the same target schema (MZ_APP).

They are specified with the target schema's own Table/Column machinery (same kinds, same converters, same short
constraint names) but versioned separately in fs_schema_migrations, so the core target schema (TARGET_SCHEMA_VERSION,
its checksum and every runtime check on it) is unchanged and a deploy never depends on the order of the two migrations.
An application that finds these tables missing keeps working on the files it used before (public_supply.FilePublicSupply).

Tables (all prefixed fs_):
  fs_collection_runs        one row per collection run (legacy import or API sync): requests, rows, outcome
  fs_source_rows            the latest row exactly as the provider returned it, per (service, report_no), with its hash
  fs_source_row_history     every earlier version of a source row (append-only), so a change is never lost
  fs_makers                 manufacturers by 인허가번호 (LCNS_NO); 1:N products
  fs_food_types             식품유형 (PRDLST_DCNM); 1:N products
  fs_products               one row per 품목제조보고번호 (PRDLST_REPORT_NO), I1250 and C002 joined on it
  fs_ingredients            distinct raw-material label segments (NFC, whitespace removed); never merged by synonym
  fs_product_ingredients    product x ingredient in label order (M:N), with the original segment text
  fs_food_links             approved FOOD_ID x product found by its name search, with the rule-based match kind
  fs_food_sync              per approved food: names searched, sync state, provider totals and the app record
"""
import hashlib
from .target_schema import C, NN, Table, ddl as _ddl

PUBLIC_DATA_SCHEMA_VERSION = 1
MIGRATIONS_TABLE = 'fs_schema_migrations'
SERVICES = "('I1250','C002','LEGACY')"
ORIGINS = "('live_api','legacy_cache','mock')"   # mock: the mock server's synthetic rows (food_trends.app_mock), never on a real target


def _in(col, values):
    return "%s IN (%s)" % (col, ','.join("'%s'" % v for v in values))


TABLES = (
    Table('fs_collection_runs', (NN('run_id', 'id'), NN('run_kind', 'code'), NN('trigger_kind', 'code'), NN('started_at', 'ts'),
          C('finished_at', 'ts'), NN('status', 'code'), NN('requests', 'int'), NN('rows_fetched', 'int'), NN('products_new', 'int'),
          NN('products_changed', 'int'), NN('products_unchanged', 'int'), C('error_kind', 'code'), NN('details_json', 'json')),
          ('run_id',), checks=(_in('run_kind', ('LEGACY_IMPORT', 'SYNC', 'REBUILD')), _in('trigger_kind', ('AUTOMATIC', 'MANUAL')),
                               _in('status', ('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED')), 'requests>=0', 'rows_fetched>=0'),
          indexes=(('started_at',),),
          mutable=('finished_at', 'status', 'requests', 'rows_fetched', 'products_new', 'products_changed', 'products_unchanged',
                   'error_kind', 'details_json')),
    # The provider row as received (canonical JSON). LEGACY holds a product kept by the earlier file cache, which saved a
    # projection of I1250+C002 (no license number, no change date) before this schema existed.
    Table('fs_source_rows', (NN('service', 'code'), NN('report_no', 'code'), NN('payload_json', 'json'), NN('payload_hash', 'hash'),
          NN('origin', 'code'), C('source_changed_on', 'code'), NN('version_no', 'int'), NN('first_seen_at', 'ts'), NN('last_seen_at', 'ts'),
          NN('changed_at', 'ts'), NN('first_run_id', 'id'), NN('last_run_id', 'id')), ('service', 'report_no'),
          fks=((('first_run_id',), 'fs_collection_runs', ('run_id',)), (('last_run_id',), 'fs_collection_runs', ('run_id',))),
          checks=('service IN ' + SERVICES, 'origin IN ' + ORIGINS, 'version_no>=1'), indexes=(('report_no',),),
          mutable=('payload_json', 'payload_hash', 'origin', 'source_changed_on', 'version_no', 'last_seen_at', 'changed_at', 'last_run_id')),
    Table('fs_source_row_history', (NN('service', 'code'), NN('report_no', 'code'), NN('version_no', 'int'), NN('payload_json', 'json'),
          NN('payload_hash', 'hash'), NN('origin', 'code'), NN('valid_from', 'ts'), NN('replaced_at', 'ts'), NN('replaced_by_run', 'id')),
          ('service', 'report_no', 'version_no'), fks=((('replaced_by_run',), 'fs_collection_runs', ('run_id',)),),
          checks=('service IN ' + SERVICES, 'origin IN ' + ORIGINS)),
    Table('fs_makers', (NN('maker_id', 'id'), NN('license_no', 'code'), NN('maker_name', 'text'), C('industry', 'text'),
          NN('first_seen_at', 'ts'), NN('updated_at', 'ts')), ('maker_id',), unique=(('license_no',),),
          mutable=('maker_name', 'industry', 'updated_at')),
    Table('fs_food_types', (NN('food_type_id', 'id'), NN('type_name', 'text'), NN('first_seen_at', 'ts')), ('food_type_id',),
          unique=(('type_name',),)),
    Table('fs_products', (NN('report_no', 'code'), C('product_name', 'text'), C('maker_id', 'id'), C('maker_name', 'text'),
          C('license_no', 'code'), C('food_type_id', 'id'), C('reported_on', 'code'), C('reported_month', 'code'), C('last_updated_on', 'code'),
          C('production_ended', 'code'), C('industry', 'text'), C('shelf_life', 'text'), C('quality_keep_days', 'text'),
          C('usage_text', 'clob'), C('purpose_text', 'text'), C('product_form', 'text'), C('packaging', 'text'),
          C('high_cal_low_nutrition', 'code'), C('child_certified', 'code'), C('domestic_export', 'code'), C('raw_materials_text', 'clob'),
          C('raw_materials_order', 'text'), NN('has_i1250', 'int'), NN('has_c002', 'int'), NN('origin', 'code'), NN('source_status', 'code'),
          NN('content_hash', 'hash'), NN('first_seen_at', 'ts'), NN('last_seen_at', 'ts'), NN('updated_at', 'ts'), NN('last_run_id', 'id')),
          ('report_no',),
          fks=((('maker_id',), 'fs_makers', ('maker_id',)), (('food_type_id',), 'fs_food_types', ('food_type_id',)),
               (('last_run_id',), 'fs_collection_runs', ('run_id',))),
          checks=('has_i1250 IN (0,1)', 'has_c002 IN (0,1)', 'origin IN ' + ORIGINS, _in('source_status', ('ACTIVE', 'NOT_SEEN')),
                  "production_ended IS NULL OR production_ended IN ('Y','N')"),
          indexes=(('reported_month',), ('license_no',)),
          mutable=('product_name', 'maker_id', 'maker_name', 'license_no', 'food_type_id', 'reported_on', 'reported_month',
                   'last_updated_on', 'production_ended', 'industry', 'shelf_life', 'quality_keep_days', 'usage_text', 'purpose_text',
                   'product_form', 'packaging', 'high_cal_low_nutrition', 'child_certified', 'domestic_export', 'raw_materials_text',
                   'raw_materials_order', 'has_i1250', 'has_c002', 'origin', 'source_status', 'content_hash', 'last_seen_at', 'updated_at',
                   'last_run_id')),
    # One row per distinct label segment after NFC and whitespace removal only ('채종유(유채유 또는 카놀라유)' and
    # '채종유(유채유또는카놀라유)' are one row; '중력분' and '밀가루' are two). rule_group is a separate, versioned label.
    Table('fs_ingredients', (NN('ingredient_id', 'id'), NN('normalized_name', 'text'), NN('display_name', 'text'), NN('base_name', 'text'),
          C('detail_text', 'text'), NN('kind', 'code'), C('rule_group', 'text'), NN('rule_version', 'code'), NN('first_seen_at', 'ts')),
          ('ingredient_id',), unique=(('normalized_name',),),
          checks=(_in('kind', ('INGREDIENT', 'ADDITIVE', 'WATER', 'COMPOSITE_LABEL')),), indexes=(('base_name',),),
          mutable=('kind', 'rule_group', 'rule_version')),
    Table('fs_product_ingredients', (NN('report_no', 'code'), NN('position', 'int'), NN('ingredient_id', 'id'), NN('raw_segment', 'text'),
          C('order_no', 'int'), NN('parse_version', 'code')), ('report_no', 'position'),
          fks=((('report_no',), 'fs_products', ('report_no',)), (('ingredient_id',), 'fs_ingredients', ('ingredient_id',))),
          checks=('position>=1',)),
    Table('fs_food_links', (NN('food_id', 'id'), NN('report_no', 'code'), NN('matched_name', 'text'), NN('match_kind', 'code'),
          NN('match_version', 'code'), NN('status', 'code'), NN('first_linked_at', 'ts'), NN('last_confirmed_at', 'ts'), C('revoked_at', 'ts')),
          ('food_id', 'report_no'),
          fks=((('food_id',), 'food_entities', ('food_id',)), (('report_no',), 'fs_products', ('report_no',))),
          checks=(_in('match_kind', ('core', 'derived', 'other')), _in('status', ('ACTIVE', 'REVOKED'))),
          mutable=('matched_name', 'match_kind', 'match_version', 'status', 'last_confirmed_at', 'revoked_at')),
    Table('fs_food_sync', (NN('food_id', 'id'), NN('canonical_name', 'text'), NN('searched_names_json', 'json'), C('last_mode', 'code'),
          C('last_attempt_at', 'ts'), C('last_success_at', 'ts'), C('last_full_success_at', 'ts'), C('last_run_id', 'id'),
          C('last_error_kind', 'code'), C('source_totals_json', 'json'), C('record_json', 'json'), C('record_version', 'int'),
          C('record_computed_at', 'ts')), ('food_id',),
          fks=((('food_id',), 'food_entities', ('food_id',)), (('last_run_id',), 'fs_collection_runs', ('run_id',))),
          checks=("last_mode IS NULL OR last_mode IN ('FULL','INCREMENTAL','LEGACY')",),
          mutable=('canonical_name', 'searched_names_json', 'last_mode', 'last_attempt_at', 'last_success_at', 'last_full_success_at',
                   'last_run_id', 'last_error_kind', 'source_totals_json', 'record_json', 'record_version', 'record_computed_at')),
)
BY_NAME = {t.name: t for t in TABLES}


def ddl(dialect):
    return _ddl(dialect, TABLES)


def checksum(dialect):
    return hashlib.sha256('\n'.join(ddl(dialect)).encode()).hexdigest()


def owned_tables():
    """Upper-case table names this module creates (for the test schema's reset guard)."""
    return {t.name.upper() for t in TABLES} | {MIGRATIONS_TABLE.upper()}
