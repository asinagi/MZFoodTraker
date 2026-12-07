"""TREND-UPGRADE-1 Phase 0: read-only facts the trend scoring can rely on (one JSON out).

Runs inside the app image with the production environment, like data_audit.py:

    python -B deploy/vm/trend_audit.py --output trend_audit.json [--days 45]

SELECT only, in one SET TRANSACTION READ ONLY transaction, plus the read-only B8 analytics (FoodAnalytics.timeline).
Output: approved food names/aliases, discovery candidate names (hashtags / public keywords), counts, coverage states and
timestamps. No caption, video text, news text or credential is output.
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

QUERIES = {
    'foods': "SELECT food_id, canonical_name, entity_kind, status, created_at FROM food_entities ORDER BY created_at",
    'aliases': "SELECT f.canonical_name food, a.surface_form alias, a.status FROM food_aliases a JOIN food_entities f ON f.food_id = a.food_id ORDER BY 1, 2",
    'targets': "SELECT f.canonical_name food, t.source_id, t.status, t.interval_seconds, t.last_success_at, t.created_at FROM tracking_targets t "
               "JOIN food_entities f ON f.food_id = t.food_id ORDER BY 1, 2",
    'candidates_by_source': "SELECT source_code, status, proposed_kind, COUNT(*) n, MIN(created_at) first_at, MAX(created_at) last_at "
                            "FROM food_candidates GROUP BY source_code, status, proposed_kind ORDER BY 1, 2, 3",
    'candidates': "SELECT surface_form, source_code, status, proposed_kind, created_at FROM food_candidates ORDER BY created_at",
    'metrics': "SELECT source_code, metric_code, subject_kind, value_state, coverage, status, COUNT(*) n, MIN(observed_at) first_at, MAX(observed_at) last_at "
               "FROM metric_observations GROUP BY source_code, metric_code, subject_kind, value_state, coverage, status ORDER BY 1, 2, 3, 4, 5, 6",
    'mentions': "SELECT source_code, status, COUNT(*) n, COUNT(DISTINCT item_key) items, MIN(created_at) first_at, MAX(created_at) last_at "
                "FROM food_mentions GROUP BY source_code, status ORDER BY 1, 2",
    'contents': "SELECT source_code, COUNT(*) n, SUM(CASE WHEN field_purged_at IS NULL THEN 1 ELSE 0 END) fields_kept, MIN(captured_at) first_at, "
                "MAX(captured_at) last_at FROM source_contents GROUP BY source_code ORDER BY 1",
    'rss_classes': "SELECT classification, entity_type, COUNT(*) n FROM rss_classifications GROUP BY classification, entity_type ORDER BY 1, 2",
    'rss_runs': "SELECT COUNT(*) runs, SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) ok, MIN(started_at) first_at, MAX(started_at) last_at FROM rss_runs",
    'tables': "SELECT table_name FROM user_tables ORDER BY 1",
}


def rows(cur, sql):
    out = []
    for r in cur.rows(sql):
        out.append({k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items()})
    return out


def rss_payload_shape(cur, limit=400):
    """How many stored RSS items carry news entries, and how many news entries (counts only, no text)."""
    n_items = n_news = 0
    fields = Counter()
    for r in cur.rows("SELECT content_json FROM source_contents WHERE source_code='google_trends_rss' FETCH FIRST %d ROWS ONLY" % limit):
        body = r['content_json']
        body = body.read() if hasattr(body, 'read') else body
        body = json.loads(body) if isinstance(body, str) else (body or {})
        news = body.get('news') or []
        n_items += 1
        n_news += len(news)
        for n in news[:1]:
            fields.update(n.keys())
    return {'items_read': n_items, 'news_entries': n_news, 'news_fields': sorted(fields)}


def caption_tags(cur, now):
    """Instagram posts whose 30-day caption window is still open, and how many carry hashtags (no text)."""
    open_posts = tagged = 0
    for r in cur.rows("SELECT content_json, field_expires_at, field_purged_at FROM source_contents WHERE source_code='instagram_graph'"):
        exp = r['field_expires_at']
        if r['field_purged_at'] is not None or exp is None:
            continue
        exp = exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            continue
        body = r['content_json']
        body = body.read() if hasattr(body, 'read') else body
        body = json.loads(body) if isinstance(body, str) else (body or {})
        if body.get('caption') is None:
            continue
        open_posts += 1
        tagged += bool(body.get('caption_tags'))
    return {'caption_window_open': open_posts, 'with_tags': tagged}


def timelines(repo, days):
    from food_trends.analytics_reader import TargetAnalyticsStore
    from food_trends.analytics_service import FoodAnalytics
    fa = FoodAnalytics(TargetAnalyticsStore(repo))
    end = fa.default_end()
    out = {}
    for f in fa.foods():
        tl = fa.timeline(f['food_id'], days, end)
        out[f['canonical_name']] = {s['source_code']: [[p['start_date'], p['value'], p['value_state'][:3], p['coverage'][:3]] for p in s['points']]
                                    for s in tl['series'] if s.get('points')}
    return {'end': end.isoformat(), 'days': days, 'foods': out}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--days', type=int, default=45)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from food_trends.runtime_storage import select
    repo = select('oracle-production', dict(os.environ))
    now = datetime.now(timezone.utc)
    result = {'generated_at': now.isoformat(), 'read_only': True}
    try:
        with repo.db.transaction() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            for name, sql in QUERIES.items():
                try:
                    result[name] = rows(cur, sql)
                except Exception as exc:  # one failing query never hides the others
                    result[name] = {'error': type(exc).__name__}
            result['rss_payload'] = rss_payload_shape(cur)
            result['instagram_captions'] = caption_tags(cur, now)
        try:
            result['timelines'] = timelines(repo, args.days)
        except Exception as exc:
            result['timelines'] = {'error': '%s: %s' % (type(exc).__name__, str(exc)[:200])}
    finally:
        repo.db.close()
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({k: (len(v) if isinstance(v, list) else 'ok') for k, v in result.items()}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
