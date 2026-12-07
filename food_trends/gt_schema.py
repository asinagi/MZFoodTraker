"""GT-PIPELINE-1: the Google Trends Explore tables (gt_*), versioned apart from the core schema and from the trend tables.

Same pattern as trend_schema: added beside the core B6 schema (MZ_APP in production) under their own migration record
(gt_schema_migrations), every statement additive, nothing dropped or rewritten. Created only by the explicit command
`python -m food_trends.gt_store --migrate` (never at a server start, never by the trend worker while GT_JOBS_ENABLED is off).

  gt_batches           one Explore request of one kind as Google answered it (common model, gt_model); payload_hash unique
  gt_points            raw time-series values of a batch (relative_value NULL for "<1" and no data, never 0)
  gt_regions           raw region values of a batch
  gt_related           related queries / topics of a batch (TOP value, RISING growth text), rank kept
  gt_batch_subjects    which food (FOOD) or trend candidate (TERM) each term stands for (term_no -1: linked, term unknown)
  gt_loads             every load of a batch (CSV import, adapter response): NEW or DUPLICATE of an existing payload_hash
  gt_stitch_runs       long series built from several daily batches (gt_stitch): method, inputs, metrics, status, reason
  gt_stitched_points   the ESTIMATED values of a successful stitch run (kept apart from gt_points)
  gt_jobs              planned acquisitions (backfill, incremental, long-term, comparison, related, region) with leases
  gt_events            adapter refusals, blocks, 429s, job failures, imports, circuit changes
  gt_adapter_state     per adapter: circuit (OPEN after a block or 429 until an admin closes it), daily request count
  gt_suggestions       related queries that name no known food, offered to the admin (never approved here)
"""
import hashlib

from .target_schema import C, NN, Table, ddl as _ddl

GT_SCHEMA_VERSION = 1
MIGRATIONS_TABLE = 'gt_schema_migrations'


def _in(col, values):
    return "%s IN (%s)" % (col, ','.join("'%s'" % v for v in values))


KINDS = ('TIME_SERIES', 'GEO', 'RELATED_QUERIES', 'RELATED_TOPICS')
METHODS = ('MANUAL_CSV', 'OFFICIAL_API', 'TRENDSPYG_HTTP', 'DIRECT_HTTP', 'BROWSER')
VALUE_STATES = ('OBSERVED', 'ZERO', 'BELOW_ONE', 'NO_DATA')
JOB_TYPES = ('NEW_FOOD_BACKFILL', 'INCREMENTAL', 'LONG_TERM', 'COMPARISON', 'RELATED', 'REGION', 'CANDIDATE_CHECK')
SUBJECT_KINDS = ('FOOD', 'TERM', 'GROUP')
JOB_STATUS = ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'BLOCKED', 'WAITING_PROVIDER', 'CANCELLED')
QUALITY = ('OK', 'LOW_VOLUME', 'EMPTY')

TABLES = (
    Table('gt_batches', (NN('batch_id', 'id'), NN('payload_hash', 'hash'), NN('kind', 'code'), NN('provider', 'code'),
          NN('acquisition_method', 'code'), NN('adapter_version', 'code'), NN('source_schema_version', 'code'),
          NN('keywords_json', 'json'), NN('keyword_group', 'text'), C('term_foods_json', 'json'), NN('food_ids_json', 'json'),
          NN('geo', 'code'), C('category', 'text'), NN('search_property', 'code'), NN('period_code', 'code'), C('period_label', 'text'),
          C('period_start', 'code'), C('period_end', 'code'), C('period_basis', 'code'), C('resolution', 'code'),
          NN('collected_on', 'code'), C('collected_at', 'ts'), NN('normalization', 'code'), NN('normalization_group', 'code'),
          NN('quality_state', 'code'), NN('quality_json', 'json'), NN('is_empty', 'int'), NN('row_count', 'int'),
          NN('provenance_json', 'json'), C('origin_ref', 'key'), NN('status', 'code'), NN('loaded_at', 'ts'), NN('updated_at', 'ts')),
          ('batch_id',), unique=(('payload_hash',),),
          checks=(_in('kind', KINDS), _in('acquisition_method', METHODS), _in('quality_state', QUALITY), 'is_empty IN (0,1)',
                  _in('status', ('STORED', 'WITHDRAWN')), _in('period_code', ('30d', '90d', '12m', '5y', 'custom'))),
          indexes=(('kind', 'collected_on'), ('normalization_group',)),
          mutable=('status', 'updated_at', 'term_foods_json', 'food_ids_json')),
    Table('gt_points', (NN('batch_id', 'id'), NN('term_no', 'int'), NN('obs_date', 'code'), NN('obs_end', 'code'),
          C('relative_value', 'int'), C('value_text', 'code'), NN('value_state', 'code'), NN('is_partial', 'int')),
          ('batch_id', 'term_no', 'obs_date'), fks=((('batch_id',), 'gt_batches', ('batch_id',)),),
          checks=(_in('value_state', VALUE_STATES), 'is_partial IN (0,1)',
                  'relative_value IS NULL OR (relative_value>=0 AND relative_value<=100)')),
    Table('gt_regions', (NN('batch_id', 'id'), NN('term_no', 'int'), NN('region_key', 'code'), NN('region_name', 'text'),
          C('relative_value', 'int'), C('value_text', 'code'), NN('value_state', 'code')),
          ('batch_id', 'term_no', 'region_key'), fks=((('batch_id',), 'gt_batches', ('batch_id',)),),
          checks=(_in('value_state', VALUE_STATES), 'relative_value IS NULL OR (relative_value>=0 AND relative_value<=100)')),
    Table('gt_related', (NN('batch_id', 'id'), NN('term_no', 'int'), NN('section', 'code'), NN('rank_no', 'int'), NN('label', 'text'),
          NN('label_key', 'hash'), C('topic_mid', 'code'), C('topic_type', 'text'), C('relative_value', 'int'), C('value_text', 'code'),
          NN('breakout', 'int')), ('batch_id', 'term_no', 'section', 'rank_no'), fks=((('batch_id',), 'gt_batches', ('batch_id',)),),
          checks=(_in('section', ('TOP', 'RISING')), 'breakout IN (0,1)'), indexes=(('label_key',),)),
    Table('gt_batch_subjects', (NN('batch_id', 'id'), NN('subject_kind', 'code'), NN('subject_id', 'id'), NN('term_no', 'int')),
          ('batch_id', 'subject_kind', 'subject_id', 'term_no'), fks=((('batch_id',), 'gt_batches', ('batch_id',)),),
          checks=(_in('subject_kind', ('FOOD', 'TERM')),), indexes=(('subject_kind', 'subject_id'),)),
    Table('gt_loads', (NN('load_id', 'id'), NN('batch_id', 'id'), NN('payload_hash', 'hash'), NN('acquisition_method', 'code'),
          NN('origin_ref', 'key'), NN('outcome', 'code'), NN('status', 'code'), NN('loaded_at', 'ts'), C('withdrawn_at', 'ts'),
          NN('details_json', 'json')), ('load_id',), unique=(('acquisition_method', 'origin_ref'),),
          fks=((('batch_id',), 'gt_batches', ('batch_id',)),),
          checks=(_in('outcome', ('NEW', 'DUPLICATE')), _in('status', ('ACTIVE', 'WITHDRAWN'))),
          indexes=(('loaded_at',),), mutable=('status', 'withdrawn_at')),
    Table('gt_stitch_runs', (NN('stitch_id', 'id'), NN('input_hash', 'hash'), NN('food_id', 'id'), NN('keyword', 'text'), NN('geo', 'code'),
          C('period_start', 'code'), C('period_end', 'code'), NN('method', 'code'), NN('status', 'code'), C('failure_reason', 'code'),
          NN('chunk_batch_ids_json', 'json'), C('reference_batch_id', 'id'), NN('metrics_json', 'json'), NN('created_at', 'ts')),
          ('stitch_id',), unique=(('input_hash',),), checks=(_in('status', ('SUCCEEDED', 'FAILED')),),
          indexes=(('food_id', 'created_at'),)),
    Table('gt_stitched_points', (NN('stitch_id', 'id'), NN('obs_date', 'code'), C('estimated_value', 'real'), NN('value_state', 'code'),
          NN('windows', 'int')), ('stitch_id', 'obs_date'), fks=((('stitch_id',), 'gt_stitch_runs', ('stitch_id',)),),
          checks=(_in('value_state', VALUE_STATES),)),
    Table('gt_jobs', (NN('job_id', 'id'), NN('job_key', 'hash'), NN('job_type', 'code'), NN('kind', 'code'), NN('subject_kind', 'code'),
          NN('subject_id', 'id'), NN('food_ids_json', 'json'),
          NN('keywords_json', 'json'), NN('geo', 'code'), NN('period_code', 'code'), C('window_start', 'code'), C('window_end', 'code'),
          NN('params_json', 'json'), NN('status', 'code'), C('provider', 'code'), NN('priority', 'int'), NN('attempts', 'int'),
          NN('max_attempts', 'int'), C('next_attempt_at', 'ts'), C('last_error', 'text'), C('lease_owner', 'code'), C('lease_until', 'ts'),
          C('last_success_at', 'ts'), C('result_batch_id', 'id'), NN('created_at', 'ts'), NN('updated_at', 'ts'), C('finished_at', 'ts')),
          ('job_id',), unique=(('job_key',),), checks=(_in('job_type', JOB_TYPES), _in('status', JOB_STATUS), _in('kind', KINDS),
                                                      _in('subject_kind', SUBJECT_KINDS)),
          indexes=(('status', 'next_attempt_at'), ('subject_kind', 'subject_id')),
          mutable=('status', 'provider', 'attempts', 'next_attempt_at', 'last_error', 'lease_owner', 'lease_until', 'last_success_at',
                   'result_batch_id', 'updated_at', 'finished_at', 'params_json', 'priority')),
    Table('gt_events', (NN('event_id', 'id'), NN('occurred_at', 'ts'), NN('scope', 'code'), C('subject', 'text'), NN('action', 'code'),
          C('adapter', 'code'), NN('detail_json', 'json')), ('event_id',),
          checks=(_in('scope', ('ADAPTER', 'JOB', 'IMPORT', 'STITCH', 'CIRCUIT', 'SUGGESTION')),), indexes=(('occurred_at',),)),
    Table('gt_adapter_state', (NN('adapter', 'code'), NN('circuit', 'code'), C('opened_at', 'ts'), C('reason', 'text'),
          C('last_request_at', 'ts'), NN('request_day', 'code'), NN('requests_today', 'int'), NN('updated_at', 'ts'),
          NN('updated_by', 'text')), ('adapter',), checks=(_in('circuit', ('OPEN', 'CLOSED')),),
          mutable=('circuit', 'opened_at', 'reason', 'last_request_at', 'request_day', 'requests_today', 'updated_at', 'updated_by')),
    Table('gt_suggestions', (NN('suggestion_key', 'hash'), NN('label', 'text'), NN('source_keyword', 'text'), C('source_food_id', 'id'),
          NN('section', 'code'), NN('first_batch_id', 'id'), NN('last_batch_id', 'id'), NN('times_seen', 'int'), NN('first_seen_on', 'code'),
          NN('last_seen_on', 'code'), NN('status', 'code'), C('candidate_ref', 'id'), NN('updated_at', 'ts'), C('updated_by', 'text')),
          ('suggestion_key',), checks=(_in('status', ('SUGGESTED', 'SUBMITTED', 'DISMISSED')),), indexes=(('status', 'last_seen_on'),),
          mutable=('last_batch_id', 'times_seen', 'last_seen_on', 'status', 'candidate_ref', 'updated_at', 'updated_by', 'section')),
)
BY_NAME = {t.name: t for t in TABLES}


def ddl(dialect):
    return _ddl(dialect, TABLES)


def checksum(dialect):
    return hashlib.sha256('\n'.join(ddl(dialect)).encode()).hexdigest()
