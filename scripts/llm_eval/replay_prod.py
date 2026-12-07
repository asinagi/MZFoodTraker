"""Replay of real production LLM inputs (follow-up verification, 2026-12-07).

The production trend worker stores, for every candidate it sent, the exact payload (tr_llm_judgements.input_json: the name,
our own counts, cue words, names that appeared in the same documents, similar approved foods; no title, URL or caption).
A read-only audit (deploy-side script, SET TRANSACTION READ ONLY) copied those rows into a git-ignored JSON file. This script
sends the same payloads again with the current prompt to one model at a time, from a temporary SQLite store, and compares:
  - is_food against labels written by the assistant (Claude) from the payload alone (a human should check them)
  - trend_context against the value prompt rule 12 prescribes for that payload (computed here, deterministically)
  - the answer stored in production (the earlier prompt), as a before/after
Nothing is written to any production store. The key is read from the env file and never printed.

Usage:
  python scripts/llm_eval/replay_prod.py --env <app.env> --audit data/eval/prod_audit/<audit>.json \
      --labels data/eval/prod_labels.json --models glm,nemotron
"""
import argparse
import collections
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

from run_eval import load_env, prf  # noqa: E402

FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')


def parse_ts(v):
    d = datetime.fromisoformat(str(v))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def expected_context(payload, as_of, is_food):
    """Rule 12 of the prompt applied to the payload (first match wins)."""
    ev = payload['evidence']
    days = [(as_of - datetime.fromisoformat(e['published_date']).date()).days for e in ev if e.get('published_date')]
    if not is_food:
        return 'UNRELATED'
    if ev and sum(1 for e in ev if e.get('promotional')) * 2 >= len(ev):
        return 'PROMOTIONAL'
    for e in ev:
        d = (as_of - datetime.fromisoformat(e['published_date']).date()).days if e.get('published_date') else None
        if e.get('source_type') == 'SEARCH_TREND_QUERY' or (d is not None and d <= 14 and e.get('cue_words')):
            return 'POSITIVE'
    if days and all(d > 30 for d in days):
        return 'RETROSPECTIVE'
    if any(e.get('product_cue') for e in ev) and not any(e.get('cue_words') for e in ev):
        return 'NEW_PRODUCT'
    if any(e.get('food_context_words') for e in ev) and not any(e.get('cue_words') for e in ev):
        return 'NEUTRAL'
    return 'UNKNOWN'


def candidate(row, label):
    from food_trends.llm_judge import CandidateInput
    p = row['input_json'] if isinstance(row['input_json'], dict) else json.loads(row['input_json'])
    items = [dict(e, _signal=e['evidence_id']) for e in p['evidence']]
    existing = [dict(f, _food_id=f['food_id']) for f in p.get('existing_foods', [])]
    term = {'term_id': row['term_id'], 'surface_form': row['surface_form']}
    return CandidateInput(term, items, existing, bool(p.get('lexicon_match')), label), p


def run_model(rows, env, model, batch_size, budget):
    import tempfile
    from food_trends.llm_client import LlmClient, LlmConfig, LlmUnavailable
    from food_trends.llm_judge import JUDGEMENT_SCHEMA, PROMPT_VERSION, interpret, messages, validate
    from food_trends.trend_store import TrendStore
    from trend_support import target
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    store = TrendStore(target(tmp.name))
    store.migrate()
    cfg = dict(env, LLM_ENABLED='true', LLM_PRIMARY_MODEL=model, LLM_FALLBACK_MODEL='', LLM_DAILY_REQUEST_LIMIT=str(budget), LLM_MAX_RPM='10')
    client = LlmClient(store, LlmConfig(cfg))
    out = {}
    # one batch = rows judged on the same day in production, in their production order
    groups = collections.defaultdict(list)
    for r in rows:
        groups[parse_ts(r['created_at']).date()].append(r)
    for day, rs in sorted(groups.items()):
        now = max(parse_ts(r['created_at']) for r in rs)
        for i in range(0, len(rs), batch_size):
            chunk = rs[i:i + batch_size]
            inputs = [candidate(r, 'C%d' % (k + 1))[0] for k, r in enumerate(chunk)]
            holder = {}

            def count(parsed, inputs=inputs, holder=holder):
                holder['v'] = validate(parsed, inputs)
                return sum(1 for item, _ in holder['v'].values() if item is not None)
            try:
                parsed, call = client.complete(messages(inputs, now), JUDGEMENT_SCHEMA, purpose='EVALUATION', candidates=len(inputs),
                                               prompt_version=PROMPT_VERSION, validate=count)
            except LlmUnavailable as exc:
                for r in chunk:
                    out[r['surface_form']] = {'valid': False, 'errors': ['UNAVAILABLE:' + exc.kind]}
                continue
            checked = holder.get('v') or validate(parsed, inputs)
            for c, r in zip(inputs, chunk):
                item, errors = checked[c.label]
                got = interpret(item, c) if item else None
                rec = {'valid': got is not None, 'errors': errors}
                if got:
                    rec.update({k: got[k] for k in ('decision', 'entity_type', 'is_food', 'food_confidence', 'trend_context',
                                                     'trend_context_confidence', 'advertisement_risk', 'merge_grounded')})
                    rec['existing_food'] = got['existing_food_id']
                out[r['surface_form']] = rec
    with store.tx() as t:
        calls = t.rows('SELECT model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, valid_items, error_kind '
                       'FROM tr_llm_calls', table='tr_llm_calls')
    tmp.cleanup()
    return out, calls


def call_stats(calls):
    ok = [c for c in calls if c['status'] == 'SUCCEEDED']
    lat = sorted(c['latency_ms'] for c in calls if c['latency_ms'] is not None)
    return {'requests': len(calls), 'succeeded': len(ok), 'success_rate': round(len(ok) / len(calls), 3) if calls else None,
            'errors': dict(collections.Counter(c['error_kind'] for c in calls if c['error_kind'])),
            'latency_ms_mean': round(statistics.mean(lat)) if lat else None, 'latency_ms_p50': lat[len(lat) // 2] if lat else None,
            'prompt_tokens': sum(c['prompt_tokens'] or 0 for c in calls), 'completion_tokens': sum(c['completion_tokens'] or 0 for c in calls),
            'reasoning_tokens': sum(c['reasoning_tokens'] or 0 for c in calls), 'candidates': sum(c['candidates'] or 0 for c in calls)}


def score(rows, labels, preds, name):
    pairs, ctx_ok, ctx_n, conf, valid = [], 0, 0, collections.Counter(), 0
    wrong = []
    for r in rows:
        n = r['surface_form']
        truth = labels[n]['food']
        p = preds.get(n) or {}
        valid += bool(p.get('valid'))
        pred = bool(p.get('valid') and p.get('is_food') and p.get('entity_type') in FOODISH)
        pairs.append((truth, pred))
        if truth != pred:
            wrong.append(n)
        if p.get('valid'):
            payload = r['input_json'] if isinstance(r['input_json'], dict) else json.loads(r['input_json'])
            exp = expected_context(payload, parse_ts(r['created_at']).astimezone(timezone.utc).date(), truth)
            ctx_n += 1
            ctx_ok += exp == p.get('trend_context')
            conf[(exp, p.get('trend_context'))] += 1
    return {'method': name, 'n': len(rows), 'valid_rate': round(valid / len(rows), 3), 'food': prf(pairs),
            'food_errors': sorted(wrong), 'trend_context_rule_agreement': round(ctx_ok / ctx_n, 3) if ctx_n else None,
            'trend_context_confusion': {'%s->%s' % k: v for k, v in sorted(conf.items())}}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--env', required=True)
    p.add_argument('--audit', required=True)
    p.add_argument('--labels', required=True)
    p.add_argument('--models', default='glm,nemotron')
    p.add_argument('--batch', type=int, default=5)
    p.add_argument('--budget', type=int, default=60)
    p.add_argument('--out', default=str(ROOT / 'data' / 'eval'))
    a = p.parse_args(argv)
    env = load_env(a.env)
    audit = json.loads(Path(a.audit).read_text(encoding='utf-8'))
    labels = json.loads(Path(a.labels).read_text(encoding='utf-8'))
    rows = [r for r in audit['judgements'] if r['surface_form'] in labels]
    from food_trends.llm_judge import PROMPT_VERSION
    result = {'at': datetime.now(timezone.utc).isoformat(), 'prompt_version': PROMPT_VERSION, 'n': len(rows),
              'models': {'glm': env.get('LLM_PRIMARY_MODEL'), 'nemotron': env.get('LLM_FALLBACK_MODEL')}, 'methods': {}, 'predictions': {}}
    prod = {r['surface_form']: {'valid': bool(r['valid']), 'is_food': bool(r['is_food']), 'entity_type': r['entity_type'],
                                'trend_context': r['trend_context'], 'decision': r['decision']} for r in rows}
    result['methods']['production_stored'] = score(rows, labels, prod, 'production_stored(%s)' % ','.join(sorted({r['prompt_version'] for r in rows})))
    result['predictions']['production_stored'] = prod
    for m in a.models.split(','):
        t0 = time.time()
        model = env['LLM_PRIMARY_MODEL'] if m == 'glm' else env['LLM_FALLBACK_MODEL']
        preds, calls = run_model(rows, env, model, a.batch, a.budget)
        result['methods'][m] = dict(score(rows, labels, preds, m), calls=call_stats(calls), seconds=round(time.time() - t0))
        result['predictions'][m] = preds
        print(json.dumps({m: {k: v for k, v in result['methods'][m].items() if k != 'trend_context_confusion'}}, ensure_ascii=False), flush=True)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ('replay_prod_%s.json' % datetime.now().strftime('%Y%m%d_%H%M%S'))
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'written': str(path), 'production_stored': {k: v for k, v in result['methods']['production_stored'].items()
                                                                   if k != 'trend_context_confusion'}}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
