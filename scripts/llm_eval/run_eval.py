"""TREND-UPGRADE-2 evaluation harness (request 2 §13). Local and offline except the model calls, which go to the NVIDIA
endpoint the brief names, within the evaluation budget (the trial terms allow evaluation). No collected data is used:
every name and headline comes from dataset.py, written for this evaluation.

Methods, all on temporary SQLite stand-ins with the production code:
  rules        rule tokenizer + rule judge (food_judge), LLM off
  kiwi         Kiwi tokenizer + rule judge, LLM off
  glm          the Kiwi terms -> llm_judge.build_inputs (production transfer policy) -> GLM alone, no fallback
  nemotron     same with Nemotron alone
  integrated   the production pipeline: Kiwi -> routing -> GLM (Nemotron fallback) -> provisional -> quantitative gates,
               SHADOW mode, two days of documents; positive = WOULD_APPROVE
Usage:
  python scripts/llm_eval/run_eval.py --env data/deploy-gcp/app.env --split tune --methods rules,kiwi,glm,nemotron
  python scripts/llm_eval/run_eval.py --env data/deploy-gcp/app.env --split all --methods all
The key is read from the env file and never printed; output goes to data/eval/ (git-ignored).
"""
import argparse
import collections
import json
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

import dataset  # noqa: E402
from trend_support import NOW, Clock, approve, backend, doc, press_runs, target  # noqa: E402

FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')
KEYS = ('NVIDIA_API_KEY', 'LLM_BASE_URL', 'LLM_PRIMARY_MODEL', 'LLM_FALLBACK_MODEL', 'LLM_PROVIDER',
        'CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID', 'GROQ_API_KEY')   # llm_client.PROVIDERS: the same evaluation for any provider


def load_env(path):
    env = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            if k.strip() in KEYS:
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class Arena:
    """One temporary target: the existing foods approved through the real review command, the items' documents."""

    def __init__(self, items, env, use_kiwi, client=None):
        import tempfile
        from food_trends.discovery_engine import DiscoveryEngine
        from food_trends.term_extract import Extractor
        from food_trends.trend_pipeline import TrendPipeline
        from food_trends.trend_store import TrendStore
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.clock = Clock()
        self.db = target(self.tmp.name)
        self.backend = backend(self.db, self.clock)
        self.food_ids = {n: approve(self.backend.foods, n) for n in dataset.EXISTING}
        self.store = TrendStore(self.db, self.clock)
        self.store.migrate()
        press_runs(self.store, NOW, days=25)
        self.env, self.items = env, items
        self.engine = DiscoveryEngine(self.store, Extractor([], use_kiwi=use_kiwi), environ=env)
        self.pipeline = TrendPipeline(self.store, self.engine, client=client, environ=env)
        sources = ('press_kfoodtimes', 'press_thinkfood', 'press_kfoodtimes')
        for it in items:
            hours = (50,) if it['scenario'] == 'quiet' else (40, 20, 6)
            for k, (title, h) in enumerate(zip(it['day1'], hours)):
                doc(self.store, sources[k % 3], title, NOW - timedelta(hours=h), promo=1 if it['promo'] else 0)

    def ingest(self):
        from food_trends.discovery_engine import CoreView
        self.engine.ingest_documents(CoreView(self.store), self.clock(), limit=100000)

    def day2(self):
        self.clock.advance(hours=30)
        for it in self.items:
            for title in it['day2']:
                doc(self.store, 'press_thinkfood', title, self.clock() - timedelta(hours=3))

    def term(self, name):
        from food_trends.term_extract import flat
        with self.store.tx() as t:
            return t.one('SELECT * FROM tr_terms WHERE normalized_form=:b_n', {'b_n': flat(name)}, 'tr_terms')

    def close(self):
        self.tmp.cleanup()


def worlds(items):
    """Wrong-context items get their own arena: their food words would otherwise share terms with food items."""
    return [[i for i in items if i['category'] != 'wrong_context'], [i for i in items if i['category'] == 'wrong_context']]


def offline_env():
    return {'LLM_ENABLED': 'false'}


def run_rules(items, use_kiwi):
    out = {}
    for group in worlds(items):
        if not group:
            continue
        a = Arena(group, offline_env(), use_kiwi)
        try:
            a.ingest()
            a.pipeline.run(a.clock())
            for it in group:
                term = a.term(it['name'])
                out[it['name']] = {'extracted': term is not None, 'term_class': term and term['term_class'],
                                   'rule_confidence': term and term['food_confidence'], 'state': term and term['state'],
                                   'pred': bool(term and term['term_class'] in FOODISH and term['food_confidence'] >= 60)}
        finally:
            a.close()
    return out


def run_llm(items, env, model, budget):
    """The model alone on the Kiwi terms, through the production input builder and validator."""
    from food_trends.discovery_engine import CoreView
    from food_trends.llm_client import LlmClient, LlmConfig, LlmUnavailable
    from food_trends.llm_judge import build_inputs, judge_batch
    from food_trends.trend_settings import TrendSettings
    out, calls = {}, []
    cfg_env = dict(env, LLM_ENABLED='true', LLM_PRIMARY_MODEL=model, LLM_FALLBACK_MODEL='', LLM_DAILY_REQUEST_LIMIT=str(budget),
                   LLM_MAX_RPM='10')
    for group in worlds(items):
        if not group:
            continue
        a = Arena(group, offline_env(), True)
        try:
            a.ingest()
            a.pipeline.run(a.clock())
            client = LlmClient(a.store, LlmConfig(cfg_env))
            s = TrendSettings(a.store).load()
            present = [(it, a.term(it['name'])) for it in group]
            for it, term in present:
                if term is None:
                    out[it['name']] = {'sent': False, 'reason': 'NOT_EXTRACTED'}
            todo = [(it, term) for it, term in present if term is not None]
            built = build_inputs(a.store, CoreView(a.store), [t for _, t in todo], s, cfg_env)
            sendable = []
            for (it, term), (inp, why) in zip(todo, built):
                if inp is None:
                    out[it['name']] = {'sent': False, 'reason': why}
                else:
                    sendable.append((it, term, inp))
            for i in range(0, len(sendable), s['llm']['batch_size']):
                chunk = sendable[i:i + s['llm']['batch_size']]
                try:
                    res, _ = judge_batch(a.store, client, [c for _, _, c in chunk], a.clock(), purpose='EVALUATION')
                except LlmUnavailable as exc:
                    for it, _, _ in chunk:
                        out[it['name']] = {'sent': True, 'valid': False, 'errors': ['UNAVAILABLE:' + exc.kind]}
                    continue
                for it, term, inp in chunk:
                    got, errors, _ = res[term['term_id']]
                    rec = {'sent': True, 'valid': got is not None, 'errors': errors}
                    if got:
                        rec.update({k: got[k] for k in ('decision', 'entity_type', 'is_food', 'food_confidence', 'canonical_name',
                                                         'canonical_grounded', 'trend_context', 'advertisement_risk', 'merge_grounded')})
                        rec['existing_food'] = next((n for n, f in a.food_ids.items() if f == got['existing_food_id']), None)
                        rec['aliases'] = [x['alias'] for x in got['aliases']]
                    out[it['name']] = rec
            with a.store.tx() as t:
                calls += t.rows('SELECT model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, valid_items, '
                                'error_kind FROM tr_llm_calls', table='tr_llm_calls')
        finally:
            a.close()
    for name, rec in out.items():
        rec['pred'] = bool(rec.get('valid') and rec.get('is_food') and rec.get('food_confidence', 0) >= 80)
    return out, calls


def run_integrated(items, env, budget):
    """The production pipeline in SHADOW mode over two days (GLM primary, Nemotron fallback)."""
    from food_trends.llm_client import LlmClient, LlmConfig
    cfg_env = dict(env, LLM_ENABLED='true', LLM_DAILY_REQUEST_LIMIT=str(budget), LLM_MAX_RPM='10', AUTO_APPROVAL_ENABLED='false')
    out, calls, reports = {}, [], []
    for group in worlds(items):
        if not group:
            continue
        a = Arena(group, cfg_env, True)
        try:
            a.pipeline.client = LlmClient(a.store, LlmConfig(cfg_env))
            a.ingest()
            reports.append(a.pipeline.run(a.clock()))
            a.day2()
            a.ingest()
            reports.append(a.pipeline.run(a.clock()))
            with a.store.tx() as t:
                decided = {r['term_id']: r for r in t.rows("SELECT term_id, outcome FROM tr_decisions WHERE outcome='WOULD_APPROVE'",
                                                            table='tr_decisions')}
                calls += t.rows('SELECT model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, valid_items, '
                                'error_kind FROM tr_llm_calls', table='tr_llm_calls')
            for it in group:
                term = a.term(it['name'])
                merged_into = next((n for n, f in a.food_ids.items() if term and f == term['alias_of_food_id']), None)
                out[it['name']] = {'extracted': term is not None, 'state': term and term['state'], 'would_approve': bool(term and term['term_id'] in decided),
                                   'merged_into': merged_into, 'gates_failed': term and (term['gates_json'] or {}).get('failed'),
                                   'llm_entity_type': term and term['llm_entity_type'], 'llm_food_confidence': term and term['llm_food_confidence']}
                out[it['name']]['pred'] = out[it['name']]['would_approve']
        finally:
            a.close()
    return out, calls, reports


def prf(pairs):
    tp = sum(1 for y, p in pairs if y and p)
    fp = sum(1 for y, p in pairs if not y and p)
    fn = sum(1 for y, p in pairs if y and not p)
    tn = sum(1 for y, p in pairs if not y and not p)
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else None
    return {'tp': tp, 'fp': fp, 'fn': fn, 'tn': tn, 'precision': p and round(p, 3), 'recall': r and round(r, 3), 'f1': f and round(f, 3)}


def summarize(items, method, preds, calls=None):
    by = {i['name']: i for i in items}
    res = {}
    for split in ('tune', 'test', 'all'):
        group = [i for i in items if split == 'all' or i['split'] == split]
        g = [i for i in group if i['name'] in preds]
        food = prf([(i['food'] and not i['merge'] if method == 'integrated' else i['food'], preds[i['name']]['pred']) for i in g]) \
            if method != 'integrated' else None
        row = {'n': len(g)}
        if method == 'integrated':
            row['approval'] = prf([(i['approve'], preds[i['name']]['pred']) for i in g])
            row['non_food_false_approvals'] = sorted(i['name'] for i in g if not i['food'] and preds[i['name']]['pred'])
            row['non_trend_false_approvals'] = sorted(i['name'] for i in g if i['food'] and not i['approve'] and not i['merge'] and preds[i['name']]['pred'])
            m = [i for i in g if i['merge']]
            row['merge_accuracy'] = round(sum(1 for i in m if preds[i['name']]['merged_into'] == i['merge']) / len(m), 3) if m else None
            nm = [i for i in g if i['not_merge']]
            row['wrong_merges'] = sorted(i['name'] for i in nm if preds[i['name']]['merged_into'])
        else:
            row['food'] = food
            new = [i for i in g if i['category'] in ('new_food', 'neologism', 'compound')]
            row['new_name_recall'] = round(sum(1 for i in new if preds[i['name']]['pred']) / len(new), 3) if new else None
            row['non_food_false_positives'] = sorted(i['name'] for i in g if not i['food'] and preds[i['name']]['pred'])
            row['missed_foods'] = sorted(i['name'] for i in g if i['food'] and not preds[i['name']]['pred'])
            if method in ('glm', 'nemotron'):
                sent = [i for i in g if preds[i['name']].get('sent')]
                row['sent'] = len(sent)
                row['valid_rate'] = round(sum(1 for i in sent if preds[i['name']].get('valid')) / len(sent), 3) if sent else None
                m = [i for i in g if i['merge'] and preds[i['name']].get('valid')]
                row['alias_accuracy'] = round(sum(1 for i in m if preds[i['name']].get('decision') == 'MERGE_EXISTING'
                                                  and preds[i['name']].get('existing_food') == i['merge']) / len(m), 3) if m else None
                nm = [i for i in g if i['not_merge'] and preds[i['name']].get('valid')]
                row['wrong_merge_proposals'] = sorted(i['name'] for i in nm if preds[i['name']].get('existing_food') == i['not_merge']
                                                      and preds[i['name']].get('decision') == 'MERGE_EXISTING')
                row['wrong_merges_after_grounding'] = sorted(i['name'] for i in nm if preds[i['name']].get('existing_food') == i['not_merge']
                                                             and preds[i['name']].get('decision') == 'MERGE_EXISTING' and preds[i['name']].get('merge_grounded'))
            ex = [i for i in g if preds[i['name']].get('extracted') is not None]
            if ex:
                row['extraction_recall'] = round(sum(1 for i in ex if preds[i['name']]['extracted']) / len(ex), 3)
        cats = collections.defaultdict(lambda: [0, 0])
        for i in g:
            truth = i['approve'] if method == 'integrated' else i['food']
            cats[i['category']][0] += truth == preds[i['name']]['pred']
            cats[i['category']][1] += 1
        row['accuracy_by_category'] = {k: '%d/%d' % tuple(v) for k, v in sorted(cats.items())}
        res[split] = row
    if calls is not None:
        ok = [c for c in calls if c['status'] == 'SUCCEEDED']
        lat = sorted(c['latency_ms'] for c in calls if c['latency_ms'] is not None)
        res['calls'] = {'requests': len(calls), 'succeeded': len(ok), 'success_rate': round(len(ok) / len(calls), 3) if calls else None,
                        'by_model': dict(collections.Counter(c['model'] for c in calls)),
                        'errors': dict(collections.Counter(c['error_kind'] for c in calls if c['error_kind'])),
                        'latency_ms_mean': round(statistics.mean(lat)) if lat else None,
                        'latency_ms_p50': lat[len(lat) // 2] if lat else None, 'latency_ms_p95': lat[int(len(lat) * 0.95) - 1] if lat else None,
                        'prompt_tokens': sum(c['prompt_tokens'] or 0 for c in calls), 'completion_tokens': sum(c['completion_tokens'] or 0 for c in calls),
                        'reasoning_tokens': sum(c['reasoning_tokens'] or 0 for c in calls),
                        'candidates': sum(c['candidates'] or 0 for c in calls), 'valid_items': sum(c['valid_items'] or 0 for c in calls)}
    return res


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--env', required=True, help='env file holding NVIDIA_API_KEY (read, never printed)')
    p.add_argument('--split', choices=('tune', 'test', 'all'), default='tune')
    p.add_argument('--methods', default='rules,kiwi,glm,nemotron')
    p.add_argument('--budget', type=int, default=300, help='request ceiling per method')
    p.add_argument('--out', default=str(ROOT / 'data' / 'eval'))
    args = p.parse_args(argv)
    env = load_env(args.env)
    methods = ['rules', 'kiwi', 'glm', 'nemotron', 'integrated'] if args.methods == 'all' else args.methods.split(',')
    items = [i for i in dataset.items() if args.split == 'all' or i['split'] == args.split]
    from food_trends.llm_judge import PROMPT_VERSION
    result = {'at': datetime.now(timezone.utc).isoformat(), 'split': args.split, 'items': len(items), 'prompt_version': PROMPT_VERSION,
              'models': {'glm': env.get('LLM_PRIMARY_MODEL'), 'nemotron': env.get('LLM_FALLBACK_MODEL')}, 'methods': {}, 'predictions': {}}
    for m in methods:
        t0 = time.time()
        if m in ('rules', 'kiwi'):
            preds, calls = run_rules(items, m == 'kiwi'), None
        elif m in ('glm', 'nemotron'):
            preds, calls = run_llm(items, env, env['LLM_PRIMARY_MODEL'] if m == 'glm' else env['LLM_FALLBACK_MODEL'], args.budget)
        else:
            preds, calls, reports = run_integrated(items, env, args.budget)
            result['integrated_reports'] = [{k: r.get(k) for k in ('llm', 'decisions', 'pre_llm')} for r in reports]
        result['methods'][m] = dict(summarize(items, m, preds, calls), seconds=round(time.time() - t0))
        result['predictions'][m] = preds
        print(json.dumps({m: {k: v for k, v in result['methods'][m].items() if k in ('tune', 'test', 'all', 'calls', 'seconds')}},
                         ensure_ascii=False, default=str)[:3000], flush=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ('llm_eval_%s_%s.json' % (args.split, datetime.now().strftime('%Y%m%d_%H%M%S')))
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'written': str(path)}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
