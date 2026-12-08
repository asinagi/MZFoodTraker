"""Method B of the semantic refinement round (food_trends.semantic_llm): the LLM refines the labelled names of one split.

Two steps, never mixed:
  cases (on the PC)   python semantic_llm_eval.py cases DEV|HOLDOUT cases.json
                      Builds every labelled name's payload from the read-only export (data/eval/semantic) with
                      llm_judge.inputs_from_rows -- the production transfer policy: names and the service's own features for
                      press and trending news, query strings for trending searches, nothing from Instagram, YouTube or
                      NAVER, never a title. A name with nothing sendable is recorded as NO_TRANSFERABLE_EVIDENCE and not sent.
                      cases.json holds names and features only (git-ignored data/eval; never committed).
  run (on the server) python -B semantic_llm_eval.py run cases.json out.json
                      In a one-off app container (the key stays in the server's environment), a temporary SQLite store,
                      purpose EVALUATION, <= EVAL_LLM_MAX_RPM requests a minute, 5 names a request. No database connection;
                      the only external call is the configured provider (NVIDIA NIM: internal evaluation under its trial terms).
The API key and account id are never written: LlmConfig.public() is the only configuration in the output.
"""
import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

BATCH = 5


def _at(v):
    return datetime.fromisoformat(str(v).replace('Z', '+00:00')) if v else None


def build_cases(export, labels, split, environ=None):
    """(cases, skipped): cases [{case_id, term_id, name, items, existing, lexicon_match}] of the split's labelled names."""
    import copy
    from food_trends.llm_judge import inputs_from_rows
    from food_trends.trend_settings import DEFAULTS
    settings = copy.deepcopy(DEFAULTS)
    for k, v in (export.get('settings') or {}).items():
        if isinstance(v, dict) and isinstance(settings.get(k), dict):
            settings[k].update(v)
    items = [i for i in labels['items'] if i['split'] == split]
    want = {i['term_id'] for i in items}
    by_term, doc_names = defaultdict(list), defaultdict(set)
    terms = export['terms']
    for e in export['evidence']:
        doc = export['docs'].get(e['doc_id']) if e['doc_id'] else None
        if e['doc_id']:
            doc_names[e['doc_id']].add(terms[e['term_id']]['surface_form'])
        if e['term_id'] in want:
            by_term[e['term_id']].append({'term_id': e['term_id'], 'source_code': e['source'], 'evidence_kind': e['kind'], 'doc_id': e['doc_id'],
                                          'signal_key': e['signal_key'], 'observed_at': _at(e['observed_at']), 'outlet': e['outlet'],
                                          'context_json': e['ctx'] or {}, 'feed_code': e['feed'], 'title': (doc or {}).get('title'),
                                          'promo': e['promo'], 'doc_status': e['doc_status']})
    view = SimpleNamespace(known=export['view']['known'], names=export['view']['names'], lexicon=export['view']['lexicon'])
    sel = [dict(terms[i['term_id']], term_id=i['term_id']) for i in items]
    built = inputs_from_rows(view, sel, by_term, doc_names, settings, environ if environ is not None else {})
    cases, skipped = [], {}
    for term, (ci, reason) in zip(sel, built):
        if ci is None:
            skipped[term['term_id']] = reason
            continue
        cases.append({'case_id': 'S%03d' % len(cases), 'term_id': term['term_id'], 'name': term['surface_form'], 'items': ci.items,
                      'existing': ci.existing, 'lexicon_match': ci.lexicon_match})
    return cases, skipped


def run(cases_path, out_path, environ=None, transport=None, sleep=time.sleep):
    from food_trends.llm_client import LlmClient, LlmConfig, LlmUnavailable
    from food_trends.llm_judge import CandidateInput
    from food_trends.semantic_llm import PROMPT_VERSION, refine_batch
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
           'isolated_store': 'sqlite (temporary, deleted)', 'results': {}, 'calls': [], 'errors': [], 'batch_seconds': []}
    if config.problems():
        out['errors'].append('CONFIG:' + ','.join(config.problems()))
        Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
        return out
    client = LlmClient(store, config, transport=transport) if transport else LlmClient(store, config)
    gap, last_start = 60.0 / max(1, config.max_rpm) + 1, 0.0
    for k in range(0, len(cases), BATCH):
        chunk = cases[k:k + BATCH]
        inputs = [CandidateInput({'term_id': c['term_id'], 'surface_form': c['name']}, c['items'], c['existing'], c['lexicon_match'],
                                 'c%d' % (j + 1)) for j, c in enumerate(chunk)]
        wait = gap - (time.time() - last_start)
        if wait > 0:
            sleep(wait)
        started = last_start = time.time()
        res = None
        for attempt in (1, 2):
            try:
                res, call = refine_batch(client, inputs, datetime.now(timezone.utc), purpose='EVALUATION')
                break
            except LlmUnavailable as exc:
                if attempt == 1 and exc.kind == 'RATE_LIMITED':
                    sleep(61)
                    continue
                out['errors'].append('batch %d: UNAVAILABLE %s' % (k // BATCH, exc))
        for c in chunk:
            if res is None:
                out['results'][c['case_id']] = {'term_id': c['term_id'], 'valid': False, 'errors': ['UNAVAILABLE']}
                continue
            got, errors = res[c['term_id']]
            out['results'][c['case_id']] = {'term_id': c['term_id'], 'name': c['name'], 'valid': got is not None, 'errors': errors,
                                            'call_id': call['call_id'], 'evidence_sent': len(c['items']), 'record': got}
        out['batch_seconds'].append(round(time.time() - started, 1))
    with store.tx() as t:
        out['calls'] = t.rows('SELECT call_id, model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, '
                              'valid_items, error_kind FROM tr_llm_calls', table='tr_llm_calls')
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    tmp.cleanup()
    return out


if __name__ == '__main__':
    if sys.argv[1] == 'cases':   # on the PC, from the repository's scripts/llm_eval
        import gzip
        ROOT = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(ROOT))
        data = ROOT / 'data' / 'eval' / 'semantic'
        with gzip.open(sorted(data.glob('export_*.json.gz'))[-1], 'rt', encoding='utf-8') as fh:
            exp = json.load(fh)
        lab = json.loads((data / 'labels.json').read_text(encoding='utf-8'))
        cs, sk = build_cases(exp, lab, sys.argv[2])
        Path(sys.argv[3]).write_text(json.dumps(cs, ensure_ascii=False), encoding='utf-8')
        Path(sys.argv[3]).with_suffix('.skipped.json').write_text(json.dumps(sk, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps({'cases': len(cs), 'skipped': len(sk)}))
        sys.exit(0)
    result = run(sys.argv[2], sys.argv[3])
    print(json.dumps({'results': len(result['results']), 'valid': sum(1 for r in result['results'].values() if r.get('valid')),
                      'calls': len(result['calls']), 'errors': result['errors']}, ensure_ascii=False))
