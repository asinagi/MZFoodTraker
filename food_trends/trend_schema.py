"""TREND-UPGRADE-1: the trend-detection tables, versioned apart from the core B6 target schema.

The core schema (target_schema, version 10, one checksum over its 52 tables) is what every collector and the app API check
before they start. These tables are added beside it in the same schema (MZ_APP in production) under their own migration
record (tr_schema_migrations), so a change here can never make the core runtime refuse to start, and the trend worker can
create what it needs without touching a core table. Every statement is additive (CREATE TABLE/INDEX when missing,
ALTER TABLE ADD for a later column); nothing is dropped or rewritten.

Logical structures of the request (§12) and where they live:
  SOURCE_DOCUMENT  tr_documents         allowed document metadata (title kept only for its retention window)
  FOOD_CANDIDATE   tr_terms             extracted names with class, confidence, state machine, link to food_candidates/FOOD_ID
  FOOD_EVIDENCE    tr_evidence          one row per (term, document or signal)
  FOOD_LEXICON     tr_lexicon           public / curated food vocabulary with its licence note
  COLLECTION_JOB   tr_jobs              queued work (search-interest backfill, refreshes) with lease and retries
  TREND_QUERY_BATCH tr_query_batches    one search-interest request: keywords, geo, timeframe, resolution, normalisation
  TREND_SERIES     tr_series_points     points of one batch (never stitched across batches unless linked and validated)
                   tr_related_queries   related / rising queries of one batch
  (collection log) tr_runs              each fetch of a discovery source: observed days come from here, never from absence
  FOOD_SCORE       tr_scores            every score with its parts and normalisation basis
  FOOD_RANK_HISTORY tr_rank_history     ranking snapshots with the previous rank
  FOOD_LIFECYCLE   tr_lifecycle         current lifecycle state per subject; transitions in tr_events
  (audit)          tr_events            state changes of terms, foods and settings
  (settings)       tr_settings          admin overrides of weights and thresholds (defaults live in trend_settings.py)
  (active tracking) tr_probes           candidate probes (version 2, 2026-12-09): an unapproved name given its own Instagram hashtag
                                        search by the core planner (query_planner PROBE_KIND), with its observation summary
  (trend-v2.0, version 3, 2026-12-14; trend_v2.py)
                   tr_food_days         one evaluation per approved food, completed KST day and policy: the day's protocol
                                        count and state, P G A B R S, D, T, the rising gate, the lifecycle and public status
                   tr_food_state        current collection lifecycle (ACTIVE / COOLING / DORMANT), public status, sustained
                                        flag, streaks and episode of each approved food; the scheduler's interval for it
                   tr_food_episodes     tracking episodes (a DORMANT food that comes back starts a new one, same FOOD_ID)
                   tr_top_snapshots     the public TOP lists (rising by D, sustained by P), one payload per snapshot
SOURCE_POLICY is code (source_policy.py, versioned) because it is reviewed configuration, not data.
"""
import hashlib

from .target_schema import C, NN, Table, ddl as _ddl

TREND_SCHEMA_VERSION = 3   # 2: tr_probes (round 4); 3: trend-v2.0 daily evaluation, food state, episodes, TOP snapshots (2026-12-14)
MIGRATIONS_TABLE = 'tr_schema_migrations'


def _in(col, values):
    return "%s IN (%s)" % (col, ','.join("'%s'" % v for v in values))


DOC_STATUS = ('ACTIVE', 'DUPLICATE', 'EXCLUDED')
TERM_CLASSES = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'BRAND', 'RESTAURANT', 'PERSON', 'GENERAL_KEYWORD', 'NON_FOOD', 'UNCERTAIN')
# Candidate state machine (request 2 §8). PENDING_APPROVAL: every gate passed while real auto-approval is off (shadow mode
# records WOULD_APPROVE and the term waits here for an admin); VALIDATING is kept for rows of the first draft.
TERM_STATES = ('DISCOVERED', 'NLP_FILTERED', 'LLM_PENDING', 'LLM_VALIDATED', 'PROVISIONAL_TRACKING', 'WATCHLIST', 'PENDING_APPROVAL',
               'AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING', 'REJECTED', 'MERGED', 'DORMANT', 'REACTIVATED', 'VALIDATING')
LLM_DECISIONS = ('PROVISIONAL_TRACKING', 'MERGE_EXISTING', 'WATCHLIST', 'REJECT', 'UNCERTAIN')
CALL_STATUS = ('SUCCEEDED', 'HTTP_ERROR', 'TIMEOUT', 'NETWORK', 'RATE_LIMITED', 'INVALID_RESPONSE', 'BUDGET', 'CIRCUIT_OPEN', 'DISABLED')
DECISION_OUTCOMES = ('WOULD_APPROVE', 'APPROVE', 'HOLD', 'MANUAL_APPROVE', 'MANUAL_REJECT', 'REVOKE', 'UNDO_MERGE', 'OVERRIDE')
DECISION_STATUS = ('RECORDED', 'PENDING_EXECUTION', 'EXECUTED', 'FAILED', 'CANCELLED')
LIFECYCLE = ('NEW', 'EMERGING', 'RISING', 'HOT', 'SUSTAINED', 'PEAKING', 'COOLING', 'DECLINING', 'DORMANT', 'RESURGENT',
             'INSUFFICIENT_DATA')
JOB_STATUS = ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'BLOCKED', 'WAITING_PROVIDER', 'CANCELLED')
VALUE_STATES = ('OBSERVED', 'ZERO_OR_LOW', 'PARTIAL', 'NOT_OBSERVED')
CONFIDENCE = ('HIGH', 'MEDIUM', 'LOW', 'INSUFFICIENT')
PROBE_STATUS = ('ACTIVE', 'RELEASED')
V2_DAY_STATES = ('COMPLETE', 'LIMITED', 'NOT_OBSERVED')
V2_LIFECYCLE = ('PROVISIONAL', 'ACTIVE', 'COOLING', 'DORMANT')
V2_PUBLIC = ('RISING', 'SUSTAINED', 'NONE', 'UNKNOWN')
V2_VERIFICATION = ('CANDIDATE', 'VERIFIED', 'REJECTED')

TABLES = (
    Table('tr_documents', (NN('doc_id', 'hash'), NN('source_code', 'code'), NN('feed_code', 'code'), NN('url', 'key'),
          C('title', 'text'), NN('title_hash', 'hash'), NN('cluster_id', 'hash'), C('outlet', 'text'), C('published_at', 'ts'),
          NN('collected_at', 'ts'), NN('last_seen_at', 'ts'), C('query_group', 'code'), NN('policy_version', 'code'),
          C('title_expires_at', 'ts'), C('title_purged_at', 'ts'), NN('status', 'code'), NN('promo', 'int'),
          C('extraction_version', 'code'), C('extracted_at', 'ts')), ('doc_id',),
          checks=(_in('status', DOC_STATUS), 'promo IN (0,1)'),
          indexes=(('source_code', 'published_at'), ('title_hash',), ('extracted_at',), ('title_expires_at',)),
          mutable=('title', 'last_seen_at', 'title_purged_at', 'status', 'promo', 'extraction_version', 'extracted_at', 'cluster_id')),
    Table('tr_runs', (NN('run_id', 'id'), NN('source_code', 'code'), NN('feed_code', 'code'), NN('started_at', 'ts'), C('finished_at', 'ts'),
          NN('status', 'code'), C('http_status', 'int'), NN('items', 'int'), NN('new_docs', 'int'), NN('known_docs', 'int'),
          C('error_kind', 'code'), NN('gap_possible', 'int'), NN('requests', 'int')), ('run_id',),
          checks=(_in('status', ('RUNNING', 'SUCCEEDED', 'NOT_MODIFIED', 'FAILED', 'BLOCKED', 'SKIPPED_POLICY', 'SKIPPED_BUDGET')),
                  'gap_possible IN (0,1)'),
          indexes=(('source_code', 'started_at'),)),
    Table('tr_terms', (NN('term_id', 'id'), NN('normalized_form', 'text'), NN('surface_form', 'text'), NN('first_seen_at', 'ts'),
          NN('last_seen_at', 'ts'), NN('term_class', 'code'), NN('food_confidence', 'real'), NN('class_reasons_json', 'json'),
          NN('state', 'code'), NN('state_changed_at', 'ts'), C('food_id', 'id'), C('candidate_id', 'id'), C('merged_into', 'id'),
          C('alias_of_food_id', 'id'), C('discovery_score', 'real'), C('discovery_parts_json', 'json'), C('evidence_confidence', 'code'),
          NN('classifier_version', 'code'), NN('revision', 'int'), NN('updated_at', 'ts'),
          # LLM semantic check (request 2 §4): the latest valid judgement, copied for the lists; the full record is tr_llm_judgements
          C('llm_judgement_id', 'id'), C('llm_input_hash', 'hash'), C('llm_entity_type', 'code'), C('llm_food_confidence', 'real'),
          C('canonical_name', 'text'), C('category', 'code'), C('trend_context', 'code'), C('ad_risk', 'code'), NN('llm_attempts', 'int'),
          C('next_review_at', 'ts'), C('provisional_since', 'ts'), C('gates_json', 'json'), C('override_json', 'json')), ('term_id',),
          unique=(('normalized_form',),),
          checks=(_in('term_class', TERM_CLASSES), _in('state', TERM_STATES), 'food_confidence>=0 AND food_confidence<=100',
                  'revision>0', 'llm_attempts>=0'),
          indexes=(('state', 'discovery_score'), ('food_id',), ('candidate_id',), ('state', 'next_review_at')),
          mutable=('surface_form', 'last_seen_at', 'term_class', 'food_confidence', 'class_reasons_json', 'state', 'state_changed_at',
                   'food_id', 'candidate_id', 'merged_into', 'alias_of_food_id', 'discovery_score', 'discovery_parts_json',
                   'evidence_confidence', 'classifier_version', 'revision', 'updated_at', 'llm_judgement_id', 'llm_input_hash',
                   'llm_entity_type', 'llm_food_confidence', 'canonical_name', 'category', 'trend_context', 'ad_risk', 'llm_attempts',
                   'next_review_at', 'provisional_since', 'gates_json', 'override_json')),
    Table('tr_evidence', (NN('evidence_id', 'hash'), NN('term_id', 'id'), NN('source_code', 'code'), NN('evidence_kind', 'code'),
          C('doc_id', 'hash'), C('cluster_id', 'hash'), NN('signal_key', 'key'), NN('observed_at', 'ts'), NN('collected_at', 'ts'),
          C('outlet', 'text'), NN('context_json', 'json'), NN('extractor', 'code'), NN('status', 'code'), C('expires_at', 'ts')),
          ('evidence_id',), unique=(('term_id', 'signal_key'),),
          checks=(_in('status', ('ACTIVE', 'EXPIRED', 'EXCLUDED')),),
          indexes=(('term_id', 'observed_at'), ('doc_id',), ('expires_at',))),
    Table('tr_lexicon', (NN('entry_id', 'hash'), NN('normalized_form', 'text'), NN('surface_form', 'text'), NN('category', 'code'),
          NN('lexicon_source', 'code'), NN('licence_note', 'text'), NN('added_at', 'ts')), ('entry_id',),
          unique=(('normalized_form', 'lexicon_source'),), indexes=(('normalized_form',),)),
    Table('tr_jobs', (NN('job_id', 'id'), NN('job_key', 'hash'), NN('job_kind', 'code'), NN('subject_kind', 'code'), NN('subject_id', 'id'),
          NN('subject_name', 'text'), NN('params_json', 'json'), NN('status', 'code'), NN('priority', 'int'), NN('due_at', 'ts'),
          NN('attempts', 'int'), C('last_error', 'code'), C('lease_owner', 'text'), C('lease_until', 'ts'), C('batch_id', 'id'),
          NN('created_at', 'ts'), C('started_at', 'ts'), C('finished_at', 'ts'), NN('updated_at', 'ts')), ('job_id',),
          unique=(('job_key',),), checks=(_in('status', JOB_STATUS), 'attempts>=0'),
          indexes=(('status', 'due_at'), ('subject_kind', 'subject_id')),
          mutable=('status', 'priority', 'due_at', 'attempts', 'last_error', 'lease_owner', 'lease_until', 'batch_id', 'started_at',
                   'finished_at', 'updated_at', 'params_json')),
    Table('tr_query_batches', (NN('batch_id', 'id'), NN('provider', 'code'), NN('provider_version', 'code'), NN('keywords_json', 'json'),
          NN('comparison_json', 'json'), NN('geo', 'code'), NN('timeframe', 'code'), NN('resolution', 'code'), NN('search_type', 'code'),
          NN('fetched_at', 'ts'), NN('normalization', 'code'), NN('complete', 'int'), NN('status', 'code'), C('job_id', 'id'),
          C('source_ref', 'key'), C('anchor_keyword', 'text'), NN('notes_json', 'json')), ('batch_id',),
          checks=('complete IN (0,1)', _in('status', ('STORED', 'REJECTED_UNRELATED', 'EMPTY'))),
          indexes=(('fetched_at',),)),
    # Oracle refuses TIMESTAMP WITH TIME ZONE in a primary or unique key (ORA-02329), so the point is keyed by
    # point_key: point_start as a UTC ISO-8601 string, e.g. 2026-12-01T15:00:00Z.
    Table('tr_series_points', (NN('batch_id', 'id'), NN('keyword', 'text'), NN('point_key', 'code'), NN('point_start', 'ts'),
          NN('point_end', 'ts'), C('value', 'real'), NN('value_state', 'code'), NN('is_partial', 'int')), ('batch_id', 'keyword', 'point_key'),
          fks=((('batch_id',), 'tr_query_batches', ('batch_id',)),),
          checks=(_in('value_state', VALUE_STATES), 'is_partial IN (0,1)', 'value IS NULL OR (value>=0 AND value<=100)')),
    Table('tr_related_queries', (NN('batch_id', 'id'), NN('keyword', 'text'), NN('kind', 'code'), NN('rank_no', 'int'),
          NN('query_text', 'text'), C('value_text', 'code')), ('batch_id', 'keyword', 'kind', 'rank_no'),
          fks=((('batch_id',), 'tr_query_batches', ('batch_id',)),),
          checks=(_in('kind', ('TOP', 'RISING', 'REGION')),)),
    Table('tr_scores', (NN('score_id', 'id'), NN('calculated_at', 'ts'), NN('subject_kind', 'code'), NN('subject_id', 'id'),
          NN('subject_name', 'text'), NN('algorithm_version', 'code'), C('popularity', 'real'), C('growth', 'real'), C('acceleration', 'real'),
          C('diffusion', 'real'), C('recency', 'real'), C('persistence', 'real'), C('trend_score', 'real'), C('momentum', 'real'),
          C('discovery_score', 'real'), C('food_confidence', 'real'), C('market_expansion', 'real'), NN('evidence_confidence', 'code'),
          NN('lifecycle_state', 'code'), NN('components_json', 'json')), ('score_id',),
          checks=(_in('subject_kind', ('FOOD', 'TERM')), _in('evidence_confidence', CONFIDENCE), _in('lifecycle_state', LIFECYCLE)),
          indexes=(('subject_kind', 'subject_id', 'calculated_at'), ('calculated_at',))),
    Table('tr_rank_history', (NN('entry_id', 'id'), NN('snapshot_id', 'id'), NN('calculated_at', 'ts'), NN('rank_type', 'code'),
          NN('subject_kind', 'code'), NN('subject_id', 'id'), NN('subject_name', 'text'), NN('rank_no', 'int'), C('previous_rank', 'int'),
          C('rank_change', 'int'), NN('movement', 'code'), C('score', 'real'), NN('components_json', 'json'), NN('evidence_confidence', 'code'),
          NN('lifecycle_state', 'code'), NN('verified', 'int'), NN('algorithm_version', 'code')), ('entry_id',),
          unique=(('snapshot_id', 'rank_type', 'subject_kind', 'subject_id'),),
          checks=(_in('movement', ('NEW', 'UP', 'DOWN', 'SAME', 'RETURNING')), 'verified IN (0,1)'),
          indexes=(('rank_type', 'calculated_at'),)),
    Table('tr_lifecycle', (NN('subject_kind', 'code'), NN('subject_id', 'id'), NN('subject_name', 'text'), NN('state', 'code'),
          NN('since', 'ts'), C('previous_state', 'code'), C('peak_at', 'ts'), NN('updated_at', 'ts')), ('subject_kind', 'subject_id'),
          checks=(_in('state', LIFECYCLE),), mutable=('subject_name', 'state', 'since', 'previous_state', 'peak_at', 'updated_at')),
    Table('tr_events', (NN('event_id', 'id'), NN('subject_kind', 'code'), NN('subject_id', 'id'), NN('action', 'code'),
          C('from_state', 'code'), C('to_state', 'code'), NN('actor_ref', 'text'), NN('reason', 'text'), NN('occurred_at', 'ts'),
          NN('details_json', 'json')), ('event_id',), indexes=(('subject_kind', 'subject_id', 'occurred_at'),)),
    # LLM calls (request 2 §10): one row per HTTP request, tokens per model; never the key, never the prompt text.
    Table('tr_llm_calls', (NN('call_id', 'id'), NN('purpose', 'code'), NN('provider', 'code'), NN('model', 'code'), NN('started_at', 'ts'),
          C('finished_at', 'ts'), C('latency_ms', 'int'), NN('status', 'code'), C('http_status', 'int'), C('prompt_tokens', 'int'),
          C('completion_tokens', 'int'), C('reasoning_tokens', 'int'), NN('candidates', 'int'), NN('valid_items', 'int'),
          C('error_kind', 'code'), C('fallback_of', 'id'), NN('prompt_version', 'code')), ('call_id',),
          checks=(_in('status', CALL_STATUS),), indexes=(('started_at',), ('model', 'started_at'))),
    Table('tr_llm_judgements', (NN('judgement_id', 'id'), NN('term_id', 'id'), NN('input_hash', 'hash'), NN('prompt_version', 'code'),
          NN('model', 'code'), C('call_id', 'id'), NN('created_at', 'ts'), NN('valid', 'int'), NN('errors_json', 'json'),
          C('decision', 'code'), C('entity_type', 'code'), C('is_food', 'int'), C('food_confidence', 'real'), C('canonical_name', 'text'),
          C('canonical_grounded', 'int'), C('category', 'code'), NN('aliases_json', 'json'), C('existing_food_id', 'id'),
          C('trend_context', 'code'), C('trend_context_confidence', 'real'), C('advertisement_risk', 'code'), NN('evidence_ids_json', 'json'),
          C('reason', 'text'), NN('input_json', 'json'), C('superseded_at', 'ts')), ('judgement_id',),
          checks=('valid IN (0,1)', 'decision IS NULL OR ' + _in('decision', LLM_DECISIONS)),
          indexes=(('term_id', 'created_at'), ('input_hash',)), mutable=('superseded_at',)),
    # Approval decisions (request 2 §7-8, §12): shadow, automatic and manual ones, and what the core bridge did with them.
    Table('tr_decisions', (NN('decision_id', 'id'), NN('term_id', 'id'), NN('decided_at', 'ts'), NN('stage', 'code'), NN('outcome', 'code'),
          NN('gates_json', 'json'), NN('status', 'code'), NN('request_key', 'key'), C('food_id', 'id'), C('candidate_id', 'id'),
          C('target_id', 'id'), NN('actor_ref', 'text'), NN('reason', 'text'), C('executed_at', 'ts'), C('error', 'text'),
          NN('result_json', 'json')), ('decision_id',), unique=(('request_key',),),
          checks=(_in('outcome', DECISION_OUTCOMES), _in('status', DECISION_STATUS), _in('stage', ('SHADOW', 'LIMITED', 'ON', 'MANUAL'))),
          indexes=(('term_id', 'decided_at'), ('status', 'decided_at')),
          mutable=('status', 'food_id', 'candidate_id', 'target_id', 'executed_at', 'error', 'result_json')),
    # Candidate probes (round 4, owner decision 2026-12-09): the trend worker writes them (candidate_probe), the core planner reads
    # the ACTIVE ones and plans one target-less Instagram search each; stats_json is the observation summary of its posts.
    Table('tr_probes', (NN('probe_id', 'id'), NN('term_id', 'id'), NN('tag', 'text'), NN('status', 'code'), NN('selected_at', 'ts'),
          C('released_at', 'ts'), C('release_reason', 'code'), NN('found_path', 'code'), NN('reason_json', 'json'), NN('stats_json', 'json'),
          C('observed_at', 'ts'), NN('revision', 'int'), NN('updated_at', 'ts')), ('probe_id',),
          checks=(_in('status', PROBE_STATUS),), indexes=(('status', 'selected_at'), ('term_id', 'selected_at'), ('tag',)),
          mutable=('status', 'released_at', 'release_reason', 'stats_json', 'observed_at', 'revision', 'updated_at')),
    Table('tr_settings', (NN('setting_key', 'code'), NN('value_json', 'json'), NN('updated_at', 'ts'), NN('updated_by', 'text'),
          NN('reason', 'text'), NN('revision', 'int')), ('setting_key',),
          mutable=('value_json', 'updated_at', 'updated_by', 'reason', 'revision')),
    # trend-v2.0 (version 3, 2026-12-14). Day keys are 'YYYY-MM-DD' strings (a KST date): Oracle refuses a timestamp with
    # time zone in a key (ORA-02329), and a KST day is not a UTC instant.
    Table('tr_food_days', (NN('food_id', 'id'), NN('day_key', 'code'), NN('policy_version', 'code'), NN('evaluated_at', 'ts'),
          NN('day_state', 'code'), C('posts', 'int'), C('posts_7d', 'real'), C('popularity', 'real'), C('growth', 'real'),
          C('acceleration', 'real'), C('diffusion', 'real'), C('recency', 'real'), C('sustain', 'real'), C('detection', 'real'),
          C('tracking', 'real'), NN('rising', 'int'), NN('lifecycle', 'code'), NN('public_status', 'code'), NN('episode_no', 'int'),
          NN('components_json', 'json')), ('food_id', 'day_key', 'policy_version'),
          checks=(_in('day_state', V2_DAY_STATES), _in('lifecycle', V2_LIFECYCLE), _in('public_status', V2_PUBLIC), 'rising IN (0,1)',
                  'posts IS NULL OR posts>=0', 'episode_no>0'),
          indexes=(('day_key',),)),
    Table('tr_food_state', (NN('food_id', 'id'), NN('food_name', 'text'), NN('verification', 'code'), NN('lifecycle', 'code'),
          NN('lifecycle_since', 'ts'), NN('public_status', 'code'), NN('sustained', 'int'), NN('episode_no', 'int'),
          NN('last_day_key', 'code'), C('cadence_seconds', 'int'), NN('state_json', 'json'), NN('policy_version', 'code'),
          NN('revision', 'int'), NN('created_at', 'ts'), NN('updated_at', 'ts')), ('food_id',),
          checks=(_in('verification', V2_VERIFICATION), _in('lifecycle', V2_LIFECYCLE), _in('public_status', V2_PUBLIC),
                  'sustained IN (0,1)', 'episode_no>0', 'revision>0'),
          mutable=('food_name', 'verification', 'lifecycle', 'lifecycle_since', 'public_status', 'sustained', 'episode_no', 'last_day_key',
                   'cadence_seconds', 'state_json', 'policy_version', 'revision', 'updated_at')),
    Table('tr_food_episodes', (NN('episode_id', 'id'), NN('food_id', 'id'), NN('episode_no', 'int'), NN('started_day', 'code'),
          C('ended_day', 'code'), NN('start_reason', 'text'), C('end_reason', 'text'), NN('created_at', 'ts'), NN('updated_at', 'ts')),
          ('episode_id',), unique=(('food_id', 'episode_no'),), checks=('episode_no>0',),
          mutable=('ended_day', 'end_reason', 'updated_at')),
    Table('tr_top_snapshots', (NN('snapshot_id', 'id'), NN('snapshot_key', 'hash'), C('as_of_day', 'code'), NN('calculated_at', 'ts'),
          NN('policy_version', 'code'), NN('payload_json', 'json')), ('snapshot_id',),
          indexes=(('calculated_at',),)),
)
BY_NAME = {t.name: t for t in TABLES}


def ddl(dialect):
    return _ddl(dialect, TABLES)


def checksum(dialect):
    return hashlib.sha256('\n'.join(ddl(dialect)).encode()).hexdigest()
