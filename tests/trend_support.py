"""Fixtures for the TREND-UPGRADE tests: a SQLite stand-in target with the core and trend schemas, approved foods through the
real review commands, press runs and documents, and a fake NIM transport that answers from canned judgements."""
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from food_trends.target_db import SQLiteTarget
from food_trends.target_repository import TargetRepository
from food_trends.trend_store import TrendStore, digest

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at

    def advance(self, **kw):
        self.at += timedelta(**kw)


def target(directory):
    db = SQLiteTarget(Path(directory) / 'target.sqlite3')
    TargetRepository(db).migrate()
    return db


def backend(db, clock):
    from food_trends.runtime_storage import oracle_backend
    from food_trends.tracking_access import Account
    accounts = [Account('instagram_graph', 'ig-test', configured=True, permission_verified=True, policy_allowed=True, mode='mock')]
    return oracle_backend(TargetRepository(db), accounts, clock=clock)


def approve(foods, name, aliases=()):
    cand = foods.command('submit', {'request_key': 'seed-submit:' + name, 'name': name, 'aliases': list(aliases), 'entity_kind': 'DISH'})
    done = foods.command('review', {'request_key': 'seed-review:' + name, 'candidate_id': cand['candidate_id'],
                                    'expected_revision': cand['revision'], 'action': 'create', 'entity_kind': 'DISH', 'approved': True,
                                    'actor_ref': 'test', 'reason': 'seed'})
    return done['resolution']['food_id']


def press_runs(store, now, days=25, sources=('press_kfoodtimes', 'press_thinkfood')):
    with store.tx() as t:
        for source in sources:
            for h in range(0, days * 24, 6):
                at = now - timedelta(hours=h)
                t.insert('tr_runs', dict(run_id='RUN_%s_%d' % (source, h), source_code=source, feed_code='all', started_at=at,
                                         finished_at=at + timedelta(seconds=3), status='SUCCEEDED', http_status=200, items=20, new_docs=0,
                                         known_docs=20, error_kind=None, gap_possible=0, requests=1))


def doc(store, source, title, published, promo=0, outlet=None):
    doc_id = digest(source, title, published.isoformat())
    with store.tx() as t:
        t.insert('tr_documents', dict(doc_id=doc_id, source_code=source, feed_code='all', url='https://example.invalid/' + doc_id[:12],
                                      title=title, title_hash=digest(title), cluster_id=doc_id, outlet=outlet or source,
                                      published_at=published, collected_at=published + timedelta(minutes=30), last_seen_at=published,
                                      query_group=None, policy_version='trend-source-policy-v1', title_expires_at=published + timedelta(days=30),
                                      title_purged_at=None, status='ACTIVE', promo=promo, extraction_version=None, extracted_at=None))
    return doc_id


def verdict(name, **kw):
    """A canned model answer for one candidate name (the fake transport fills candidate_id and evidence ids)."""
    base = {'candidate_name': name, 'canonical_name': name, 'entity_type': 'FOOD', 'is_food': True, 'food_confidence': 92,
            'category': 'DESSERT', 'aliases': [], 'existing_food_id': None, 'trend_context': 'POSITIVE', 'trend_context_confidence': 80,
            'advertisement_risk': 'LOW', 'decision': 'PROVISIONAL_TRACKING', 'reason': '테스트 판정'}
    base.update(kw)
    return base


class FakeNim:
    """Answers chat completions from canned verdicts keyed by candidate name. Records every request (never the key)."""

    def __init__(self, verdicts=None, status=200, broken=None):
        self.verdicts, self.status, self.broken = dict(verdicts or {}), status, broken
        self.requests = []

    def __call__(self, url, body, headers, timeout):
        assert headers['Authorization'].startswith('Bearer ')
        payload = json.loads(body['messages'][1]['content'])
        self.requests.append({'url': url, 'model': body['model'], 'candidates': payload['candidates'], 'body': body})
        if self.status != 200:
            return self.status, '{"error":"x"}', {'Retry-After': '5'} if self.status == 429 else {}
        if self.broken == 'not_json':
            content = '{"results": [ {"candidate_id": '
        else:
            results = []
            for c in payload['candidates']:
                v = dict(self.verdicts.get(c['candidate_name']) or verdict(c['candidate_name'], decision='UNCERTAIN', entity_type='UNCERTAIN',
                                                                            is_food=False, food_confidence=40))
                ids = [e['evidence_id'] for e in c['evidence']]
                v.setdefault('evidence_ids', ids[:2])
                if v.get('existing_food_id') == '@first' and c['existing_foods']:
                    v['existing_food_id'] = c['existing_foods'][0]['food_id']
                results.append(dict(v, candidate_id=c['candidate_id']))
            content = json.dumps({'results': results}, ensure_ascii=False)
        reply = {'choices': [{'message': {'content': content}, 'finish_reason': 'stop'}],
                 'usage': {'prompt_tokens': 900, 'completion_tokens': 300, 'completion_tokens_details': {'reasoning_tokens': 0}}}
        return 200, json.dumps(reply, ensure_ascii=False), {}


LLM_ENV = {'TREND_ENVIRONMENT': 'isolated-test', 'LLM_ENABLED': 'true', 'NVIDIA_API_KEY': 'nvapi-test-not-a-key', 'LLM_PRIMARY_MODEL': 'z-ai/glm-5.3-flash',
           'LLM_FALLBACK_MODEL': 'nvidia/nemotron-3.5-lightning-30b-a3b', 'LLM_MAX_RPM': '10', 'LLM_DAILY_REQUEST_LIMIT': '50'}


class World:
    """One temporary target with everything the pipeline needs."""

    def __init__(self, environ=None, verdicts=None, transport=None, use_kiwi=True, db=None):
        from food_trends.discovery_engine import DiscoveryEngine
        from food_trends.llm_client import LlmClient, LlmConfig
        from food_trends.term_extract import Extractor
        from food_trends.trend_pipeline import TrendPipeline
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.clock = Clock()
        self.db = db if db is not None else target(self.tmp.name)  # db: a migrated real Oracle test target (test_trend_oracle)
        self.backend = backend(self.db, self.clock)
        self.store = TrendStore(self.db, self.clock)
        self.store.migrate()
        self.env = dict(LLM_ENV, **(environ or {}))
        self.nim = transport or FakeNim(verdicts)
        self.client = LlmClient(self.store, LlmConfig(self.env), transport=self.nim, sleep=lambda s: None, clock=self.clock)
        self.engine = DiscoveryEngine(self.store, Extractor([], use_kiwi=use_kiwi), environ=self.env)
        self.pipeline = TrendPipeline(self.store, self.engine, client=self.client, environ=self.env)

    def close(self):
        self.tmp.cleanup()

    def term(self, name):
        from food_trends.term_extract import flat
        with self.store.tx() as t:
            return t.one('SELECT * FROM tr_terms WHERE normalized_form=:b_n', {'b_n': flat(name)}, 'tr_terms')

    def decisions(self, term_id=None):
        with self.store.tx() as t:
            sql = 'SELECT * FROM tr_decisions' + (' WHERE term_id=:b_t' if term_id else '') + ' ORDER BY decided_at'
            return t.rows(sql, {'b_t': term_id} if term_id else {}, 'tr_decisions')
