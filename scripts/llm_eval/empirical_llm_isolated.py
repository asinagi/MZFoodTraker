"""Isolated LLM evaluation (2026-12-08 final validation, request §6.1, §12): the production prompt and validator on labelled
names, in a throw-away SQLite trend store. Nothing is written to the production database; the only external call is the
configured LLM provider (NVIDIA NIM, internal evaluation under its trial terms), purpose='EVALUATION'.

Two input conditions, never mixed in one batch:
  production_input  the exact CandidateInput production would build now (empirical_eval_prod.py exported it with
                    llm_judge.build_inputs, so the transfer policy is already applied: extracted names and own counts only)
  name_only         the candidate name with no evidence and no existing foods. Used for labelled names production could not
                    send (Instagram-only, not extracted, or never collected): it measures what the model knows from the name
                    alone, and whether it claims a trend context (POSITIVE) with nothing to base it on. The names come from
                    the public evaluation set (press, public rankings), never from Instagram, YouTube or NAVER data.

Usage (in a one-off app container, so the key stays in the server's environment):
    python -B empirical_llm_isolated.py cases.json out.json
cases.json: [{"case_id", "name", "condition", "items"?, "existing"?, "lexicon_match"?}]
out.json:   per case the checked judgement (or the validation errors) and per call the model, status, latency and tokens.
The API key and account id are never written: LlmConfig.public() is the only configuration that goes into the output.
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


def main(cases_path, out_path, environ=None, transport=None, sleep=time.sleep):
    from food_trends.llm_client import LlmClient, LlmConfig, LlmUnavailable
    from food_trends.llm_judge import CandidateInput, judge_batch, PROMPT_VERSION
    from food_trends.target_db import SQLiteTarget
    from food_trends.target_repository import TargetRepository
    from food_trends.trend_store import TrendStore

    cases = json.loads(Path(cases_path).read_text(encoding='utf-8'))
    env = dict(os.environ if environ is None else environ)
    env.update(LLM_ENABLED='true', LLM_FALLBACK_MODEL='', LLM_MAX_RPM=env.get('EVAL_LLM_MAX_RPM', '5'),
               LLM_DAILY_REQUEST_LIMIT=env.get('EVAL_LLM_MAX_CALLS', '40'))
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db = SQLiteTarget(Path(tmp.name) / 'isolated.sqlite3')
    TargetRepository(db).migrate()
    store = TrendStore(db)
    store.migrate()
    config = LlmConfig(env)
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'prompt_version': PROMPT_VERSION, 'llm': config.public(),
           'isolated_store': 'sqlite (temporary, deleted)', 'results': {}, 'calls': [], 'errors': []}
    if config.problems():
        out['errors'].append('CONFIG:' + ','.join(config.problems()))
        Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
        return out
    client = LlmClient(store, config, transport=transport) if transport else LlmClient(store, config)
    by_condition = {}
    gap, last_start = 60.0 / max(1, config.max_rpm) + 1, 0.0
    for i, c in enumerate(cases):
        term = {'term_id': 'EVAL_%04d' % i, 'surface_form': c['name']}
        ci = CandidateInput(term, c.get('items') or [], c.get('existing') or [], c.get('lexicon_match'), 'c%d' % (i % 5 + 1))
        by_condition.setdefault(c['condition'], []).append((c, ci))
    for condition, rows in by_condition.items():
        for k in range(0, len(rows), 5):
            chunk = rows[k:k + 5]
            for j, (_, ci) in enumerate(chunk):
                ci.label = 'c%d' % (j + 1)
            # pace below the provider's per-minute limit; one retry after a minute when the client's own rpm guard refuses
            wait = gap - (time.time() - last_start)
            if wait > 0:
                sleep(wait)
            started = last_start = time.time()
            res = None
            for attempt in (1, 2):
                try:
                    res, call = judge_batch(store, client, [ci for _, ci in chunk], datetime.now(timezone.utc), purpose='EVALUATION')
                    break
                except LlmUnavailable as exc:
                    if attempt == 1 and exc.kind == 'RATE_LIMITED':
                        sleep(61)
                        continue
                    out['errors'].append('%s batch %d: UNAVAILABLE %s' % (condition, k // 5, exc))
            if res is None:
                for c, _ in chunk:
                    out['results'][c['case_id']] = {'condition': condition, 'valid': False, 'errors': ['UNAVAILABLE']}
                continue
            for c, ci in chunk:
                got, errors, _ = res[ci.term['term_id']]
                rec = {'condition': condition, 'name': c['name'], 'valid': got is not None, 'errors': errors, 'call_id': call['call_id'],
                       'evidence_sent': len(ci.items)}
                if got:
                    rec.update({k2: got[k2] for k2 in ('decision', 'entity_type', 'is_food', 'food_confidence', 'canonical_name',
                                                        'canonical_grounded', 'category', 'trend_context', 'trend_context_confidence',
                                                        'advertisement_risk', 'merge_grounded', 'reason')})
                    rec['evidence_cited'] = len(got['evidence'])
                out['results'][c['case_id']] = rec
            out.setdefault('batch_seconds', []).append(round(time.time() - started, 1))
    with store.tx() as t:
        out['calls'] = t.rows('SELECT call_id, model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, '
                              'valid_items, error_kind FROM tr_llm_calls', table='tr_llm_calls')
    for row in out['calls']:
        for k, v in list(row.items()):
            if hasattr(v, 'isoformat'):
                row[k] = v.isoformat()
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    tmp.cleanup()
    return out


def build_cases(export, labels, splits=('DEV', 'HOLDOUT')):
    """(cases, meta) on the PC: production_input for every labelled external name whose production term has a sendable
    payload in the export, name_only for every labelled external name. meta maps case_id -> label name (kept local)."""
    from food_trends.term_extract import flat
    by_norm = {r['norm']: r for r in export['terms']}
    payloads = export.get('payloads') or {}
    cases, meta, seen = [], {}, set()
    for L in labels:
        if L.get('split') not in splits:
            continue
        key = flat(L['name'])
        if not key or key in seen:
            continue
        seen.add(key)
        info = (export.get('names') or {}).get(L['name']) or {}
        ids = info.get('terms') or [by_norm[k]['id'] for k in [key] if k in by_norm]
        for tid in ids:
            p = payloads.get(tid) or {}
            if p.get('payload'):
                cid = 'P%03d' % len(cases)
                cases.append({'case_id': cid, 'name': p['surface'], 'condition': 'production_input', 'items': p['items'],
                              'existing': p['existing'], 'lexicon_match': p['lexicon_match']})
                meta[cid] = {'label': L['name'], 'term_id': tid}
                break
        cid = 'N%03d' % len(cases)
        cases.append({'case_id': cid, 'name': L['name'], 'condition': 'name_only'})
        meta[cid] = {'label': L['name'], 'term_id': None}
    return cases, meta


if __name__ == '__main__':
    if sys.argv[1] == 'cases':   # python empirical_llm_isolated.py cases export.json.gz labels.json cases.json meta.json
        import gzip
        opener = gzip.open if sys.argv[2].endswith('.gz') else open
        with opener(sys.argv[2], 'rt', encoding='utf-8') as fh:
            exp = json.load(fh)
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        cs, mt = build_cases(exp, json.loads(Path(sys.argv[3]).read_text(encoding='utf-8')))
        Path(sys.argv[4]).write_text(json.dumps(cs, ensure_ascii=False), encoding='utf-8')
        Path(sys.argv[5]).write_text(json.dumps(mt, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps({'cases': len(cs), 'production_input': sum(1 for c in cs if c['condition'] == 'production_input')}))
        sys.exit(0)
    result = main(sys.argv[1], sys.argv[2])
    print(json.dumps({'results': len(result['results']), 'calls': len(result['calls']), 'errors': result['errors']}, ensure_ascii=False))
