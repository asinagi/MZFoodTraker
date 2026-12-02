"""FINAL-AUDIT-1: read-only audit facts from MZ_APP, run inside a one-off app container (deploy/vm/audit_gcp.sh).

Writes one JSON: tracking targets with last success and next due, recent jobs and provider calls per source, blocks, quota
accounts, review-queue counts, the discovery analysis as of now (discovery.run with submit=False: analyses the collected
captions, submits nothing, sends nothing) and, with --check-instagram-token, one Graph debug_token request for the expiry of
the token in use (no hashtag search, no budget). Every query runs in a READ ONLY transaction; no caption text is output.
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def rows(cur, sql, **binds):
    return [{k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items()} for r in cur.rows(sql, binds or None)]


def facts(db, now):
    since_1d, since_7d = now - timedelta(days=1), now - timedelta(days=7)
    with db.transaction() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        out = {
            'tracking_targets': rows(cur, """SELECT f.canonical_name food, t.source_id source, t.status, t.interval_seconds, t.last_success_at,
                t.next_due_at, t.registration_method FROM tracking_targets t JOIN food_entities f ON f.food_id=t.food_id ORDER BY 1, 2"""),
            'jobs_by_source_24h': rows(cur, """SELECT source_id source, status, COUNT(*) n FROM execution_jobs WHERE created_at >= :s
                GROUP BY source_id, status ORDER BY 1, 2""", s=since_1d),
            'calls_by_source_24h': rows(cur, """SELECT j.source_id source, c.status, c.http_status, COUNT(*) n FROM execution_calls c
                JOIN execution_jobs j ON j.job_id=c.job_id WHERE c.started_at >= :s GROUP BY j.source_id, c.status, c.http_status ORDER BY 1, 2, 3""",
                s=since_1d),
            'calls_by_source_7d': rows(cur, """SELECT j.source_id source, COUNT(*) n FROM execution_calls c JOIN execution_jobs j ON j.job_id=c.job_id
                WHERE c.started_at >= :s GROUP BY j.source_id ORDER BY 1""", s=since_7d),
            'rss_runs_24h': rows(cur, """SELECT COUNT(*) runs, SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) ok, MAX(started_at) last_started
                FROM rss_runs WHERE origin='live_api' AND started_at >= :s""", s=since_1d),
            'execution_blocks': rows(cur, 'SELECT source_id, account_scope, error_kind, blocked_at, until_at FROM execution_blocks'),
            'quota_accounts': rows(cur, 'SELECT source_id, account_scope, usage_status FROM quota_accounts ORDER BY 1'),
            'candidates_by_source_status': rows(cur, """SELECT source_code source, status, proposed_kind kind, COUNT(*) n FROM food_candidates
                GROUP BY source_code, status, proposed_kind ORDER BY 1, 2, 3"""),
            'review_events': rows(cur, """SELECT subject_type, action, COUNT(*) n, MIN(occurred_at) first_at, MAX(occurred_at) last_at
                FROM food_events GROUP BY subject_type, action ORDER BY 1, 2"""),
            'foods': rows(cur, 'SELECT canonical_name, entity_kind, status, created_at FROM food_entities ORDER BY created_at'),
            'aliases': rows(cur, """SELECT f.canonical_name food, a.surface_form, a.normalized_form, a.status FROM food_aliases a
                JOIN food_entities f ON f.food_id=a.food_id ORDER BY 1, 2"""),
            'observations_per_food': rows(cur, """SELECT f.canonical_name food, m.source_code source, COUNT(*) n, MAX(m.observed_at) last_observed
                FROM metric_observations m JOIN food_entities f ON f.food_id=m.food_id WHERE m.subject_kind='FOOD' GROUP BY f.canonical_name, m.source_code
                ORDER BY 1, 2"""),
        }
    return out


def discovery(db, now):
    from food_trends.discovery import DiscoverySettings, analyse, read_target
    settings = DiscoverySettings.from_env()
    posts, known, candidates = read_target(db, now)
    report = analyse(posts, known, candidates, now, settings)
    tags = Counter(t for p in posts for t in set(p['tags']))
    return {'settings': {k: getattr(settings, k) for k in ('window_days', 'min_posts', 'min_score', 'max_candidates', 'min_posts_plain')},
            'posts_analysed': len(posts), 'distinct_tags': len(tags), 'tag_occurrences': sum(tags.values()),
            'dropped_by_reason': report.get('dropped', {}), 'proposals': len(report['proposals']), 'over_limit': report.get('over_limit', 0),
            'proposals_by_kind': dict(Counter(p['kind'] for p in report['proposals'])),
            'top_proposals': [{k: p.get(k) for k in ('tag', 'kind', 'posts', 'previous_posts', 'last_24h', 'foods', 'score')}
                              for p in report['proposals'][:15]],
            'known_names': len(known), 'existing_candidates': len(candidates)}


def instagram_token():
    """One Graph debug_token request for the token the collector uses (expiry and scopes only)."""
    from food_trends.config import InstagramConfig
    from food_trends.instagram_graph import GraphClient
    config = InstagramConfig.from_env()
    data = GraphClient(config).get('debug_token', {'input_token': config.token}, bearer='%s|%s' % (config.app_id, config.app_secret)).get('data', {})
    stamp = lambda v: datetime.fromtimestamp(v, timezone.utc).isoformat() if isinstance(v, int) and v > 0 else None  # noqa: E731
    scopes = data.get('scopes') or []
    return {'is_valid': bool(data.get('is_valid')), 'type': data.get('type'), 'expires_at': stamp(data.get('expires_at')),
            'data_access_expires_at': stamp(data.get('data_access_expires_at')),
            'required_scopes': {s: s in scopes for s in ('instagram_basic', 'pages_show_list', 'pages_read_engagement')},
            'app_matches': str(data.get('app_id', '')) == str(config.app_id)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--check-instagram-token', action='store_true')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from food_trends.runtime_storage import select
    now = datetime.now(timezone.utc)
    repo = select('oracle-production', os.environ)
    try:
        out = {'taken_at': now.replace(microsecond=0).isoformat(), 'db': facts(repo.db, now), 'discovery_now': discovery(repo.db, now)}
    finally:
        repo.db.close()
    if args.check_instagram_token:
        try:
            out['instagram_token'] = instagram_token()
        except Exception as exc:  # the kind of error only, never the token
            out['instagram_token'] = {'error': type(exc).__name__, 'kind': getattr(exc, 'kind', None)}
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'targets': len(out['db']['tracking_targets']), 'posts_analysed': out['discovery_now']['posts_analysed'],
                      'proposals': out['discovery_now']['proposals'], 'token': out.get('instagram_token', {}).get('expires_at')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
