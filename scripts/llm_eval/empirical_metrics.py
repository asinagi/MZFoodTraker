"""Empirical evaluation of the trend detector on real production data and evidence-based proxy labels (2026-12-08 final
validation round, request §4-§12). Offline: reads files only, calls nothing.

Inputs (all in git-ignored data/eval/final; production candidate names and labels never go to git):
  --export     empirical_eval_prod.py output (.json or .json.gz): every candidate's features, the eval names' source matches
  --labels     merged labels (merge_labels() below writes it from the labelling files): per name entity, is_food, type,
               trending YES/NO/UNCERTAIN, trend_state, evidence URLs, first public evidence, group (BASELINE19, SAMPLE18,
               HOLDOUT, AUDIT) and split (DEV = names earlier rounds looked at, HOLDOUT = never used to tune, AUDIT = system outputs)
  --state      prod_state.py output (LLM calls, queue events), optional
  --competitor competitor rankings (public pages read by hand), optional
  --llm        isolated LLM run on the eval names (empirical_llm_isolated.py) and --llm-meta its case map, optional
Output: --out results JSON (aggregates; the per-name tables stay in the same git-ignored folder).

Definitions are in reports/trend-upgrade/EMPIRICAL_EVALUATION.md §2. Labels are PROXY labels built from public evidence,
not human-verified; UNCERTAIN is kept out of every binary metric and reported apart.
"""
import argparse
import gzip
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import eval_metrics as M  # noqa: E402
from food_trends.term_extract import flat  # noqa: E402

KST = timezone(timedelta(hours=9))
FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'UNCERTAIN')
FOOD_ENTITIES = ('DISH', 'FOOD_PRODUCT', 'INGREDIENT')
PROVISIONAL_STATES = ('PROVISIONAL_TRACKING', 'PENDING_APPROVAL', 'AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING')
STAGES = ('s01_source', 's02_extracted', 's03_rule_filter', 's04_llm_queue', 's05_llm_food', 's06_trend_context', 's07_provisional',
          's08_quant_score', 's09_approval_conditions', 's10_would_approve', 's11_isolated_registration')
LLM_GATES = ('llm_food_confidence', 'llm_primary_model', 'trend_context', 'advertisement_risk')


def load(path):
    if not path:
        return None
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)


def ts(v):
    if not v:
        return None
    if isinstance(v, datetime):
        return v
    s = str(v).replace('Z', '+00:00')
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        try:
            d = datetime.fromisoformat(s[:10]).replace(tzinfo=KST)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=KST)


def hours(a, b):
    return round((b - a).total_seconds() / 3600, 1) if a and b else None


def r3(v):
    return round(v, 3) if isinstance(v, float) else v


# ---------------------------------------------------------------- labels

GROUP_SPLIT = {'BASELINE19': 'DEV', 'SAMPLE18': 'DEV', 'HOLDOUT': 'HOLDOUT', 'AUDIT': 'AUDIT'}


def merge_labels(files):
    """files: [(path, group or None)] in priority order (an earlier file wins a duplicate name). group None = take the
    item's own 'group' (A -> BASELINE19, B -> SAMPLE18, HOLDOUT)."""
    out, seen = [], {}
    for path, group in files:
        for x in load(path) or []:
            g = group or {'A': 'BASELINE19', 'B': 'SAMPLE18'}.get(x.get('group'), x.get('group') or 'HOLDOUT')
            entity = (x.get('entity') or '').upper()
            item = {'name': x['name'], 'canonical': x.get('canonical') or x['name'], 'variants': x.get('variants') or [],
                    'entity': entity, 'is_food': bool(x['is_food']) if 'is_food' in x else entity in FOOD_ENTITIES,
                    'type': x.get('type'), 'trending': (x.get('trending') or 'UNCERTAIN').upper(), 'trend_state': x.get('trend_state'),
                    'first_public_evidence': x.get('first_public_evidence'), 'confidence': x.get('confidence'),
                    'evidence': [{k: e.get(k) for k in ('url', 'publisher', 'date', 'kind', 'independent', 'verified')} for e in x.get('evidence') or []],
                    'researched': x.get('researched', True), 'group': g, 'split': GROUP_SPLIT.get(g, 'HOLDOUT')}
            key = flat(item['name'])
            if key in seen:
                seen[key]['also_in'] = sorted(set(seen[key].get('also_in', [])) | {g})
                continue
            seen[key] = item
            out.append(item)
    return out


# ---------------------------------------------------------------- joining labels to the production export

class Data:
    def __init__(self, exp, labels):
        self.exp, self.labels = exp, labels
        self.T = exp['terms']
        self.by_id = {r['id']: r for r in self.T}
        self.by_norm = {r['norm']: r for r in self.T}
        self.settings = exp['meta']['settings']
        self.now = ts(exp['generated_at'])
        self.queue_rank = {q['id']: q['rank'] for q in exp['queue']}
        self.public_early = [i['subject_name'] for i in exp['lists'].get('early_candidates', {}).get('items', [])]
        surf = defaultdict(list)
        for r in self.T:
            surf[r['surface']].append(r)
        self.by_surface = surf
        for L in labels:
            keys = sorted({flat(x) for x in [L['name'], L['canonical']] + list(L['variants']) if x and flat(x)})
            info = exp['names'].get(L['name'])
            ids = (info or {}).get('terms') or [self.by_norm[k]['id'] for k in keys if k in self.by_norm]
            rows = [self.by_id[i] for i in ids if i in self.by_id]
            # the matching term that got furthest through the pipeline stands for the name (others are spellings of it):
            # provisional, then judged, then queued (better rank first), then sendable; then the exact name; then evidence
            exact = flat(L['name'])
            def progress(r, exact=exact):
                times = r.get('times') or {}
                return (r['state'] in PROVISIONAL_STATES or 'PROVISIONAL_TRACKING' in times, bool(r.get('llm')),
                        -(self.queue_rank.get(r['id']) or 10 ** 6), bool((r.get('filter') or {}).get('sendable')), r['norm'] == exact,
                        r.get('events') or 0)
            L['row'] = max(rows, key=progress) if rows else None
            L['rows'] = [r['id'] for r in rows]
            L['source_match'] = info
            L['keys'] = keys

    def rel(self, norm):
        """1 trending, 0 not, None unlabelled / uncertain."""
        L = self.label_by_norm.get(norm)
        if not L or L['trending'] == 'UNCERTAIN':
            return None
        return 1 if L['trending'] == 'YES' else 0

    @property
    def label_by_norm(self):
        if not hasattr(self, '_lbn'):
            self._lbn = {}
            for L in self.labels:
                for k in L['keys']:
                    self._lbn.setdefault(k, L)
                if L['row']:
                    self._lbn.setdefault(L['row']['norm'], L)
        return self._lbn


# ---------------------------------------------------------------- stage funnel (request §5)

def funnel_one(L, d):
    """Cumulative 11-stage funnel of one labelled name: (reached stages, first miss, its reason category, detail)."""
    r, info, s = L['row'], L['source_match'] or {}, d.settings
    g = s['auto_approval_gates']
    reached = {}
    in_source = bool(r) or bool(info.get('title_sources')) or bool(info.get('instagram_tag'))
    steps = [('s01_source', in_source, 'NO_SOURCE_EVIDENCE', None)]
    if r is None:
        detail = 'longer names: %s' % ','.join(info.get('longer_terms') or []) if info.get('longer_terms') else None
        steps.append(('s02_extracted', False, 'EXTRACTION_FAILED', detail))
    else:
        steps.append(('s02_extracted', True, None, None))
        foodish = r['rule']['class'] in FOODISH
        steps.append(('s03_rule_filter', foodish and bool(r['filter'].get('high_recall')), 'RULE_FILTER',
                      r['filter'].get('noise') or ('RULE_CLASS_' + r['rule']['class'] if not foodish else None)))
        queued = bool(r.get('llm')) or 'LLM_PENDING' in (r.get('times') or {})
        if queued and not r.get('llm'):
            why = 'LLM_POLICY_BLOCKED' if not r['filter'].get('sendable') else 'LLM_BUDGET'
        elif not r['filter'].get('sendable'):
            why = 'LLM_POLICY_BLOCKED'
        elif r['id'] in d.queue_rank:
            why = 'LLM_BUDGET'
        else:
            why = 'LLM_LOW_PRIORITY'
        steps.append(('s04_llm_queue', bool(r.get('llm')), why,
                      'queue rank %s of %d' % (d.queue_rank.get(r['id']), len(d.queue_rank)) if r['id'] in d.queue_rank else
                      'priority %s' % r.get('priority')))
        j = r.get('llm') or {}
        steps.append(('s05_llm_food', bool(j.get('is_food')) and (j.get('food_conf') or 0) >= g['min_llm_food_confidence'], 'LLM_FOOD_FAILED',
                      '%s/%s' % (j.get('entity_type'), j.get('food_conf'))))
        steps.append(('s06_trend_context', j.get('trend_context') == 'POSITIVE' and (j.get('trend_conf') or 0) >= g['min_trend_context_confidence'],
                      'TREND_CONTEXT_FAILED', '%s/%s' % (j.get('trend_context'), j.get('trend_conf'))))
        prov = 'PROVISIONAL_TRACKING' in (r.get('times') or {}) or r['state'] in PROVISIONAL_STATES
        steps.append(('s07_provisional', prov, 'NOT_PROVISIONAL', '%s (LLM decision %s)' % (r['state'], j.get('decision'))))
        long_ = r.get('long') or {}
        steps.append(('s08_quant_score', long_.get('score') is not None, 'OBSERVATION_PERIOD' if 'growth' in (long_.get('incomplete') or []) else 'QUANT_DATA_LACK',
                      'growth not computable: %s' % long_.get('incomplete')))
        gates = r.get('gates') or {}
        failed = [k for k, v in gates.items() if not v]
        cat = ('ALIAS_CONFLICT' if 'not_existing_food' in failed else 'OBSERVATION_PERIOD' if set(failed) <= {'provisional_hours', 'growth', 'discovery_score'}
               else 'SCORE_THRESHOLD')
        steps.append(('s09_approval_conditions', bool(gates) and not failed, cat, ','.join(failed)))
        would = any(x['outcome'] in ('WOULD_APPROVE', 'APPROVE') for x in r.get('decisions') or [])
        steps.append(('s10_would_approve', would, 'NO_SHADOW_DECISION', None))
        steps.append(('s11_isolated_registration', False, 'NOT_REACHED', None))
    ok, miss = True, None
    for stage, passed, why, detail in steps:
        ok = ok and passed
        reached[stage] = ok
        if not ok and miss is None:
            miss = (stage, why, detail)
    for stage in STAGES:
        reached.setdefault(stage, False)
    return reached, miss


def approved_food(L, d):
    """The name is already an approved food (merged into it, or an alias of it): tracked since an admin approved it, so it
    is neither a hit nor a miss of automatic discovery and is reported apart."""
    rows = [d.by_id[i] for i in L.get('rows') or [] if i in d.by_id]
    return any(r.get('food_id') or r.get('merged_into') or (r.get('alias_of_food_id') and r['norm'] in L['keys']) for r in rows)


def funnel(labels, d, select):
    chosen = [L for L in labels if select(L)]
    rows = [L for L in chosen if not approved_food(L, d)]
    approved = [L['name'] for L in chosen if approved_food(L, d)]
    per = []
    for L in rows:
        reached, miss = funnel_one(L, d)
        per.append({'name': L['name'], 'group': L['group'], 'type': L['type'], 'trending': L['trending'], 'reached': reached,
                    'first_miss': miss and miss[0], 'reason': miss and miss[1], 'detail': miss and miss[2]})
    n = len(per)
    table = []
    prev = n
    for s in STAGES:
        k = sum(1 for x in per if x['reached'][s])
        table.append({'stage': s, 'input': prev, 'passed': k, 'dropped': prev - k, 'recall': r3(k / n) if n else None})
        prev = k
    return {'n': n, 'already_approved_food': approved, 'table': table, 'first_miss': dict(Counter(x['first_miss'] or 'NONE' for x in per)),
            'reasons': dict(Counter(x['reason'] or 'NONE' for x in per)), 'names': per}


# ---------------------------------------------------------------- classification (request §6.1)

def classify(labels, d):
    out = {}
    lab = [L for L in labels if L['row'] is not None]
    # food: production LLM verdicts and the rule judge, against the label's entity
    judged = [L for L in lab if (L['row'].get('llm') or {}).get('valid')]
    pairs = [(L['is_food'], bool(L['row']['llm']['is_food'])) for L in judged]
    out['food_llm_production'] = dict(M.classification(pairs), roc_auc=r3(M.roc_auc([L['row']['llm']['food_conf'] for L in judged if L['is_food']],
                                                                                    [L['row']['llm']['food_conf'] for L in judged if not L['is_food']])),
                                      pr_auc=r3(M.average_precision([(L['row']['llm']['food_conf'], L['is_food']) for L in judged])),
                                      by_split=dict(Counter(L['split'] for L in judged)))
    pairs = [(L['is_food'], L['row']['rule']['class'] in ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT')) for L in lab]
    out['food_rule_judge'] = dict(M.classification(pairs), roc_auc=r3(M.roc_auc([L['row']['rule']['conf'] for L in lab if L['is_food']],
                                                                                [L['row']['rule']['conf'] for L in lab if not L['is_food']])),
                                  pr_auc=r3(M.average_precision([(L['row']['rule']['conf'], L['is_food']) for L in lab])))
    # entity confusion (LLM entity vs label entity) on judged names
    conf = Counter()
    for L in judged:
        conf['%s>%s' % (L['entity'], L['row']['llm']['entity_type'])] += 1
    out['entity_confusion_llm'] = dict(conf.most_common())
    # trend: YES vs NO only
    bin_ = [L for L in labels if L['trending'] in ('YES', 'NO') and not approved_food(L, d)]   # approved foods: reported apart
    jt = [L for L in bin_ if L['row'] and (L['row'].get('llm') or {}).get('valid')]
    g = d.settings['auto_approval_gates']
    pos_llm = lambda L: L['row']['llm']['trend_context'] == 'POSITIVE' and (L['row']['llm'].get('trend_conf') or 0) >= g['min_trend_context_confidence']  # noqa: E731
    out['trend_llm_production'] = dict(M.classification([(L['trending'] == 'YES', pos_llm(L)) for L in jt]),
                                       roc_auc=r3(M.roc_auc([L['row']['llm'].get('trend_conf') if L['row']['llm']['trend_context'] == 'POSITIVE' else 0 for L in jt if L['trending'] == 'YES'],
                                                            [L['row']['llm'].get('trend_conf') if L['row']['llm']['trend_context'] == 'POSITIVE' else 0 for L in jt if L['trending'] == 'NO'])),
                                       contexts_of_positives=dict(Counter(L['row']['llm']['trend_context'] for L in jt if L['trending'] == 'YES')),
                                       contexts_of_negatives=dict(Counter(L['row']['llm']['trend_context'] for L in jt if L['trending'] == 'NO')))
    prov = lambda L: bool(L['row']) and ('PROVISIONAL_TRACKING' in (L['row'].get('times') or {}) or L['row']['state'] in PROVISIONAL_STATES)  # noqa: E731
    out['trend_system_provisional_end_to_end'] = M.classification([(L['trending'] == 'YES', prov(L)) for L in bin_])
    out['trend_system_provisional_end_to_end']['by_split'] = {
        sp: M.classification([(L['trending'] == 'YES', prov(L)) for L in bin_ if L['split'] == sp]) for sp in ('DEV', 'HOLDOUT', 'AUDIT')}
    would = lambda L: bool(L['row']) and any(x['outcome'] in ('WOULD_APPROVE', 'APPROVE') for x in L['row'].get('decisions') or [])  # noqa: E731
    out['trend_system_would_approve'] = M.classification([(L['trending'] == 'YES', would(L)) for L in bin_])
    pub = {flat(n) for n in d.public_early}
    out['trend_public_early_list'] = M.classification([(L['trending'] == 'YES', bool(L['row']) and L['row']['norm'] in pub) for L in bin_])
    scored = {}
    for key, get in (('early_v1', lambda r: (r.get('early') or {}).get('score')), ('early_v2', lambda r: (r.get('early_v2') or {}).get('score')),
                     ('queue_priority', lambda r: r.get('priority')), ('momentum', lambda r: (r.get('momentum') or {}).get('score')),
                     ('long_discovery', lambda r: (r.get('long') or {}).get('score')), ('mentions_7d', lambda r: (r.get('windows') or {}).get('7d', 0))):
        rows = [(get(L['row']), L['trending'] == 'YES') for L in bin_ if L['row'] and get(L['row']) is not None]
        scored[key] = {'n': len(rows), 'positives': sum(1 for _, t in rows if t), 'roc_auc': r3(M.roc_auc([v for v, t in rows if t], [v for v, t in rows if not t])),
                       'pr_auc': r3(M.average_precision(rows))}
    out['trend_scores'] = scored
    out['sample'] = {'labels': len(labels), 'with_term': len(lab), 'binary_trend': len(bin_), 'yes': sum(1 for L in bin_ if L['trending'] == 'YES'),
                     'no': sum(1 for L in bin_ if L['trending'] == 'NO'), 'uncertain': sum(1 for L in labels if L['trending'] == 'UNCERTAIN'),
                     'food': sum(1 for L in labels if L['is_food']), 'not_food': sum(1 for L in labels if not L['is_food'])}
    return out


# ---------------------------------------------------------------- rankings (request §6.2, §8)

def methods(d):
    """Each method's ordered candidate list (rows), all computed from the same export (same data, same moment)."""
    T = d.T
    w = lambda r, k: (r.get('windows') or {}).get(k, 0)  # noqa: E731
    fd = [r for r in T if r['rule']['class'] in FOODISH and r.get('windows')]
    early = lambda r: (r.get('early') or {}).get('score')  # noqa: E731
    pub = {n: i for i, n in enumerate(d.public_early)}
    out = {
        'M1_rule_judge': sorted([r for r in fd if r['rule']['class'] in ('FOOD', 'FOOD_PRODUCT') and w(r, '7d') > 0], key=lambda r: (-r['rule']['conf'], -w(r, '7d'))),
        'M2_mention_count': sorted([r for r in fd if w(r, '7d') > 0], key=lambda r: (-w(r, '7d'), -w(r, '72h'))),
        'M3_simple_growth': sorted([r for r in fd if w(r, '72h') >= 2], key=lambda r: (-(w(r, '72h') + 1) / (w(r, 'prev72h') + 1), -w(r, '72h'))),
        'M4_kiwi_strict_filter': sorted([r for r in fd if r['filter'].get('strict') and w(r, '7d') > 0], key=lambda r: (-w(r, '7d'),)),
        'M5_kiwi_high_recall': sorted([r for r in fd if r['filter'].get('high_recall') and w(r, '7d') > 0], key=lambda r: (-w(r, '7d'),)),
        'M6_high_recall_no_lexicon': sorted([r for r in fd if r['filter_nolex'].get('high_recall') and w(r, '7d') > 0], key=lambda r: (-w(r, '7d'),)),
        'M7_llm_food_trend': sorted([r for r in T if (r.get('llm') or {}).get('is_food') and (r['llm'].get('food_conf') or 0) >= 80
                                     and r['llm'].get('trend_context') == 'POSITIVE'], key=lambda r: -(early(r) or 0)),
        'M8_early_score_high_recall': sorted([r for r in fd if r['filter'].get('high_recall') and early(r) is not None], key=lambda r: -early(r)),
        'M8p_early_public_list': sorted([r for s_ in d.public_early for r in d.by_surface.get(s_, [])[:1]], key=lambda r: pub.get(r['surface'], 99)),
        'M9_early_plus_momentum': sorted([r for r in fd if r['filter'].get('high_recall') and early(r) is not None
                                          and (r.get('momentum') or {}).get('score') is not None and r['momentum']['score'] >= 65], key=lambda r: -early(r)),
        'M10_full_provisional': sorted([r for r in T if 'PROVISIONAL_TRACKING' in (r.get('times') or {}) or r['state'] in PROVISIONAL_STATES],
                                       key=lambda r: -(early(r) or 0)),
        'M10b_full_would_approve': [r for r in T if any(x['outcome'] in ('WOULD_APPROVE', 'APPROVE') for x in r.get('decisions') or [])],
        'Q_llm_queue_order': [d.by_id[q['id']] for q in d.exp['queue']],
    }
    return out


def ranking(d, lists, positives_all):
    """P@K (lower bound and labelled-only), R@K, NDCG@K per method; positives_all = norms of every labelled YES name."""
    pos_in_universe = {n for n in positives_all if n in d.by_norm}
    res = {}
    for name, rows in lists.items():
        norms = [r['norm'] for r in rows]
        rel = [d.rel(n) for n in norms]
        entry = {'size': len(rows), 'labelled_in_top20': sum(1 for x in rel[:20] if x is not None)}
        for k in (5, 10, 20):
            p = M.precision_at(rel, k)
            entry['P@%d' % k] = p and {kk: r3(v) for kk, v in p.items()}
        for k in (10, 20):
            entry['R@%d_all_positives' % k] = r3(M.recall_at(norms, positives_all, k))
            entry['R@%d_extracted_positives' % k] = r3(M.recall_at(norms, pos_in_universe, k))
            entry['NDCG@%d' % k] = r3(M.ndcg_at(rel, k, total_relevant=len(pos_in_universe)))
        entry['positives_anywhere_in_list'] = sum(1 for n in norms if n in positives_all)
        entry['labelled_negatives_in_list'] = sum(1 for n in norms if d.rel(n) == 0)
        res[name] = entry
    return res


# ---------------------------------------------------------------- latency (request §6.3)

def latency(labels, d):
    rows = []
    for L in labels:
        r = L['row']
        if L['trending'] != 'YES' or r is None:
            continue
        fpe = (L.get('first_public_evidence') or {}).get('date')
        t = r.get('times') or {}
        x = {'name': L['name'], 'group': L['group'],
             'external_first': ts(fpe), 'source_first': ts(r.get('first_evidence_observed_at')), 'collected_first': ts(r.get('first_evidence_collected_at')),
             'term_first': ts(r.get('first_seen_at')), 'queued': ts(t.get('LLM_PENDING')), 'judged': ts((r.get('llm') or {}).get('at')),
             'provisional': ts(t.get('PROVISIONAL_TRACKING')),
             'gates_met': None, 'would_approve': next((ts(z['decided_at']) for z in r.get('decisions') or [] if z['outcome'] == 'WOULD_APPROVE'), None)}
        x['d_external_to_source_h'] = hours(x['external_first'], x['source_first'])
        x['d_collection_h'] = hours(x['source_first'], x['collected_first'])
        x['d_extraction_h'] = hours(x['collected_first'], x['term_first'])
        x['d_term_to_queue_h'] = hours(x['term_first'], x['queued'])
        x['d_llm_processing_h'] = hours(x['queued'], x['judged'])
        x['d_term_to_provisional_h'] = hours(x['term_first'], x['provisional'])
        x['d_term_to_decision_h'] = hours(x['term_first'], x['would_approve'])
        x['completed'] = x['would_approve'] is not None
        x['term_created_at_worker_start'] = bool(x['term_first'] and x['term_first'] < datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc))
        rows.append(x)
    keys = [k for k in rows[0] if k.startswith('d_')] if rows else []
    return {'n': len(rows), 'completed': sum(1 for x in rows if x['completed']), 'summary_hours': {k: M.summary([x[k] for x in rows]) for k in keys},
            'left_censored_at_worker_start': sum(1 for x in rows if x['term_created_at_worker_start']),
            'rows': [{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in x.items()} for x in rows]}


# ---------------------------------------------------------------- components (request §7)

COMPONENTS = {
    'food_confidence_rule': lambda r: r['rule']['conf'],
    'evidence_confidence': lambda r: {'HIGH': 3, 'MEDIUM': 2, 'LOW': 1, 'INSUFFICIENT': 0}.get(r.get('evidence_confidence')),
    'early_v1': lambda r: (r.get('early') or {}).get('score'),
    'early_v2': lambda r: (r.get('early_v2') or {}).get('score'),
    'short_momentum': lambda r: (r.get('momentum') or {}).get('score'),
    'long_growth': lambda r: (r.get('long') or {}).get('growth'),
    'newness_v1': lambda r: (r.get('early') or {}).get('newness'),
    'newness_v2': lambda r: (r.get('early_v2') or {}).get('newness'),
    'popularity_mentions_7d': lambda r: (r.get('windows') or {}).get('7d'),
    'surge_burst': lambda r: (r.get('early') or {}).get('burst'),
    'spread_sources_outlets': lambda r: (r.get('early') or {}).get('spread'),
    'diffusion_metric': lambda r: (r.get('metrics') or {}).get('diffusion'),
    'persistence_evidence_days': lambda r: (r.get('metrics') or {}).get('evidence_days'),
    'trend_context_cues': lambda r: (r.get('early') or {}).get('context'),
    'llm_trend_positive': lambda r: (1 if r['llm']['trend_context'] == 'POSITIVE' else 0) if r.get('llm') else None,
    'market_reports': lambda r: ((r.get('tracks') or {}).get('market') or {}).get('reports'),
    'top_source_share': lambda r: r.get('source_share_max'),
}


def components(labels, d):
    foods = [L for L in labels if L['is_food'] and L['row'] is not None and L['trending'] in ('YES', 'NO') and not approved_food(L, d)]
    out = {'n_food_labels_with_term': len(foods), 'auc_trend_vs_not': {}, 'auc_trend_vs_type': {}}
    for name, get in COMPONENTS.items():
        pos = [get(L['row']) for L in foods if L['trending'] == 'YES']
        neg = [get(L['row']) for L in foods if L['trending'] == 'NO']
        out['auc_trend_vs_not'][name] = {'auc': r3(M.roc_auc(pos, neg)), 'n_pos': sum(1 for v in pos if v is not None),
                                         'n_neg': sum(1 for v in neg if v is not None)}
        out['auc_trend_vs_type'][name] = {}
        for typ in ('GENERAL_FOOD', 'SEASONAL', 'NEW_PRODUCT', 'PAST_TREND', 'INGREDIENT'):
            neg_t = [get(L['row']) for L in foods if L['type'] == typ and L['trending'] == 'NO']
            out['auc_trend_vs_type'][name][typ] = r3(M.roc_auc(pos, neg_t))
    # redundancy: Spearman between components over every foodish term with an early score
    fd = [r for r in d.T if (r.get('early') or {}).get('score') is not None]
    keys = ['food_confidence_rule', 'early_v1', 'newness_v1', 'surge_burst', 'spread_sources_outlets', 'trend_context_cues',
            'popularity_mentions_7d', 'diffusion_metric', 'persistence_evidence_days', 'top_source_share']
    cols = {k: [COMPONENTS[k](r) for r in fd] for k in keys}
    out['spearman_matrix_n'] = len(fd)
    out['spearman_matrix'] = {a: {b: r3(M.spearman(cols[a], cols[b])) for b in keys} for a in keys}
    # Q1: how much of early-v1 is its food part
    w = d.settings['early_weights']
    shares = [w['food'] * r['early']['food'] / r['early']['score'] for r in fd if r['early'].get('score')]
    out['q1_food_part_share_of_early'] = M.summary(shares)
    out['q1_spearman_food_vs_early'] = r3(M.spearman(cols['food_confidence_rule'], cols['early_v1']))
    # Q2: newness
    out['q2_newness_ge99'] = {'v1': sum(1 for r in fd if (r['early'].get('newness') or 0) >= 99), 'v2': sum(1 for r in fd if ((r.get('early_v2') or {}).get('newness') or 0) >= 99),
                              'of': len(fd)}
    out['q2_newness_by_label_type'] = {typ: M.summary([L['row']['early'].get('newness') for L in foods if L['type'] == typ and L['row'].get('early')])
                                       for typ in ('NEW_TREND', 'ONGOING_TREND', 'PAST_TREND', 'GENERAL_FOOD', 'SEASONAL', 'NEW_PRODUCT')}
    first_seen = Counter((r.get('first_seen_at') or '')[:13] for r in fd)
    out['q2_first_seen_top_hours'] = dict(first_seen.most_common(5))
    # Q3-Q4: everyday foods and launches vs trends on mention count and early score
    for q, typs in (('q3_general_vs_trend', ('GENERAL_FOOD',)), ('q4_launch_promo_vs_trend', ('NEW_PRODUCT', 'PROMO_BRAND'))):
        out[q] = {'trend': {'mentions_7d': M.summary([(L['row'].get('windows') or {}).get('7d') for L in foods if L['trending'] == 'YES']),
                            'early_v1': M.summary([(L['row'].get('early') or {}).get('score') for L in foods if L['trending'] == 'YES'])},
                  'contrast': {'mentions_7d': M.summary([(L['row'].get('windows') or {}).get('7d') for L in labels if L['row'] and L['type'] in typs]),
                               'early_v1': M.summary([(L['row'].get('early') or {}).get('score') for L in labels if L['row'] and L['type'] in typs])}}
    # Q5: syndication — outlets counted beyond independent clusters
    infl = [r for r in fd if (r.get('metrics') or {}).get('outlets_7d', 0) > (r.get('metrics') or {}).get('independent_docs', 0)]
    out['q5_outlets_exceed_clusters'] = {'terms': len(infl), 'of': len(fd),
                                         'repeated_headline_share': M.summary([((r.get('tracks') or {}).get('mentions') or {}).get('repeated_headline_share') for r in fd])}
    # Q6: small samples
    out['q6_momentum_missing'] = dict(Counter(((r.get('momentum') or {}).get('missing') or {}).get('short_term_momentum', 'COMPUTED') for r in fd))
    out['q6_simple_growth_from_two_or_fewer'] = sum(1 for r in fd if 0 < (r.get('windows') or {}).get('72h', 0) <= 2 and not (r.get('windows') or {}).get('prev72h'))
    # Q7: source dominance
    out['q7_top_source_share'] = {'all': M.summary([r.get('source_share_max') for r in fd]),
                                  'trend_labels': M.summary([L['row'].get('source_share_max') for L in foods if L['trending'] == 'YES']),
                                  'instagram_dominant_trend_labels': sum(1 for L in foods if L['trending'] == 'YES' and (L['row'].get('source_share_max') or 0) >= 0.75
                                                                         and 'instagram_cotag' in L['row']['info']['sources'])}
    # Q8: observation window
    out['q8_observed_days'] = d.exp['meta']['observed_days']
    out['q8_long_score_computable'] = sum(1 for r in fd if (r.get('long') or {}).get('score') is not None)
    # Q9-Q10: seasonal and market
    out['q9_seasonal'] = [{'name': L['name'], 'early_v1': (L['row'].get('early') or {}).get('score'), 'state': L['row']['state'],
                           'llm_trend': (L['row'].get('llm') or {}).get('trend_context')} for L in labels if L['type'] == 'SEASONAL' and L['row']]
    out['q10_market_available'] = {'trend': sum(1 for L in foods if L['trending'] == 'YES' and ((L['row'].get('tracks') or {}).get('market') or {}).get('available')),
                                   'not_trend': sum(1 for L in foods if L['trending'] == 'NO' and ((L['row'].get('tracks') or {}).get('market') or {}).get('available')),
                                   'used_by_gates': False}
    return out


# ---------------------------------------------------------------- comparison and ablation (request §8)

def comparison(labels, d, lists):
    bin_ = [L for L in labels if L['trending'] in ('YES', 'NO') and not approved_food(L, d)]
    out = {}
    for name, rows in lists.items():
        top = {r['norm'] for r in rows[:30]}
        full = {r['norm'] for r in rows}
        det = lambda L, s: bool(L['row']) and L['row']['norm'] in s  # noqa: E731
        out[name] = {'size': len(rows),
                     'top30': M.classification([(L['trending'] == 'YES', det(L, top)) for L in bin_]),
                     'whole_set': M.classification([(L['trending'] == 'YES', det(L, full)) for L in bin_])}
        for v in out[name].values():
            if isinstance(v, dict):
                v.pop('ci95', None)
    return out


def ablation(labels, d):
    """Offline, on exported features only (isolated): the approval gates with one component removed, and the early score
    with one part removed (remaining weights renormalised)."""
    out = {'gates': {}, 'early': {}}
    bin_ = {L['row']['norm']: L for L in labels if L['row'] is not None and L['trending'] in ('YES', 'NO') and not approved_food(L, d)}
    gated = [r for r in d.T if r.get('gates')]
    variants = {
        'production_gates': (), 'minus_growth_gate': ('growth', 'discovery_score'),
        'minus_growth_and_provisional_hours': ('growth', 'discovery_score', 'provisional_hours'),
        'minus_growth_minus_llm': ('growth', 'discovery_score', 'provisional_hours') + LLM_GATES,
        'minus_growth_minus_trend_context': ('growth', 'discovery_score', 'provisional_hours', 'trend_context'),
        'minus_growth_minus_diffusion': ('growth', 'discovery_score', 'provisional_hours', 'diffusion'),
        'minus_growth_minus_independent': ('growth', 'discovery_score', 'provisional_hours', 'independent_docs', 'independent_sources'),
        'minus_growth_minus_recent': ('growth', 'discovery_score', 'provisional_hours', 'recent_evidence'),
    }
    for name, drop in variants.items():
        passed = [r for r in gated if all(v for k, v in r['gates'].items() if k not in drop)]
        lab = [bin_[r['norm']] for r in passed if r['norm'] in bin_]
        out['gates'][name] = {'passed': len(passed), 'labelled_passed': len(lab), 'true_trends': sum(1 for L in lab if L['trending'] == 'YES'),
                              'precision_labelled': r3(M._div(sum(1 for L in lab if L['trending'] == 'YES'), len(lab))),
                              'recall_of_labelled_trends': r3(M._div(sum(1 for L in lab if L['trending'] == 'YES'),
                                                                     sum(1 for L in bin_.values() if L['trending'] == 'YES'))),
                              'passed_unlabelled': len(passed) - len(lab)}
    w = d.settings['early_weights']
    parts = ('food', 'burst', 'spread', 'newness', 'context')
    fd = [r for r in d.T if (r.get('early') or {}).get('score') is not None and r['filter'].get('high_recall')]

    def score_without(r, drop):
        keep = [p for p in parts if p not in drop]
        tot = sum(w[p] for p in keep)
        return sum(w[p] * (r['early'].get(p) or 0) for p in keep) / tot if tot else None
    positives = {k for k, L in bin_.items() if L['trending'] == 'YES'}
    for name, drop in (('early_v1', ()), ('minus_newness', ('newness',)), ('minus_surge', ('burst',)), ('minus_spread', ('spread',)),
                       ('minus_context', ('context',)), ('minus_food', ('food',)), ('food_only', ('burst', 'spread', 'newness', 'context'))):
        ranked = sorted(fd, key=lambda r: -score_without(r, drop))
        rel = [d.rel(r['norm']) for r in ranked]
        lab = [(score_without(r, drop), bin_[r['norm']]['trending'] == 'YES') for r in fd if r['norm'] in bin_]
        out['early'][name] = {'n': len(lab), 'n_pos': sum(1 for _, t in lab if t),
                              'roc_auc': r3(M.roc_auc([s for s, t in lab if t], [s for s, t in lab if not t])), 'pr_auc': r3(M.average_precision(lab)),
                              'P@20': M.precision_at(rel, 20), 'R@20_extracted': r3(M.recall_at([r['norm'] for r in ranked], positives, 20)),
                              'NDCG@20': r3(M.ndcg_at(rel, 20, total_relevant=len(positives)))}
    # the public lexicon: what the high-recall filter and the queue lose or gain without it
    lex = [r for r in d.T if r['rule']['class'] in FOODISH or r['rule_nolex']['class'] in FOODISH]
    out['lexicon'] = {
        'high_recall_with': sum(1 for r in lex if r['filter'].get('high_recall')), 'high_recall_without': sum(1 for r in lex if r['filter_nolex'].get('high_recall')),
        'labelled_trends_kept_with': sum(1 for r in lex if r['filter'].get('high_recall') and d.rel(r['norm']) == 1),
        'labelled_trends_kept_without': sum(1 for r in lex if r['filter_nolex'].get('high_recall') and d.rel(r['norm']) == 1),
        'labelled_non_trends_kept_with': sum(1 for r in lex if r['filter'].get('high_recall') and d.rel(r['norm']) == 0),
        'labelled_non_trends_kept_without': sum(1 for r in lex if r['filter_nolex'].get('high_recall') and d.rel(r['norm']) == 0),
        'rule_class_changed': sum(1 for r in lex if r['rule']['class'] != r['rule_nolex']['class']),
        'generic_flag_with': sum(1 for r in lex if r['rule']['generic']), 'generic_flag_without': sum(1 for r in lex if r['rule_nolex']['generic']),
        'priority_auc_with': r3(M.roc_auc([r['priority'] for r in lex if d.rel(r['norm']) == 1 and r.get('priority') is not None],
                                          [r['priority'] for r in lex if d.rel(r['norm']) == 0 and r.get('priority') is not None])),
        'priority_auc_without': r3(M.roc_auc([r['priority_nolex'] for r in lex if d.rel(r['norm']) == 1 and r.get('priority_nolex') is not None],
                                             [r['priority_nolex'] for r in lex if d.rel(r['norm']) == 0 and r.get('priority_nolex') is not None]))}
    # momentum inside the experimental early gate set: how many judged terms fail only because of it
    js = [r for r in d.T if r.get('experimental')]
    out['early_gate_set'] = {'judged': len(js), 'passed': sum(1 for r in js if r['experimental']['early_passed']),
                             'fail_only_momentum': sum(1 for r in js if r['experimental']['early_failed'] == ['short_term_momentum']),
                             'failed_counts': dict(Counter(f for r in js for f in r['experimental']['early_failed']).most_common())}
    return out


# ---------------------------------------------------------------- LLM operations (request §12)

def llm_ops(d, state, labels):
    out = {}
    if state:
        out['calls'] = state.get('llm')
    T = d.T
    pend_no_call = [r for r in T if 'LLM_PENDING' in (r.get('times') or {}) and not r.get('llm')]
    out['queued_without_llm_call'] = {'n': len(pend_no_call), 'states': dict(Counter(r['state'] for r in pend_no_call)),
                                      'not_sendable': sum(1 for r in pend_no_call if not r['filter'].get('sendable'))}
    q = d.exp['queue']
    head = [d.by_id[x['id']] for x in q[:30]]
    lab = [(r, d.label_by_norm.get(r['norm'])) for r in head]
    out['queue'] = {'eligible': len(q), 'head30_labelled': sum(1 for _, L in lab if L), 'head30_food': sum(1 for _, L in lab if L and L['is_food']),
                    'head30_trend': sum(1 for _, L in lab if L and L['trending'] == 'YES'),
                    'eligible_general_only_sources': sum(1 for x in q if d.by_id[x['id']]['filter'].get('general_only')),
                    'eligible_general_only_without_food_signal': sum(1 for x in q if d.by_id[x['id']]['filter'].get('general_only')
                                                                     and not d.by_id[x['id']]['filter'].get('food_signal')),
                    'oldest_eligible_hours': max((hours(ts(d.by_id[x['id']]['first_seen_at']), d.now) or 0 for x in q), default=None)}
    # offline check of one proposal: GT-only names with no food signal leave the queue
    alt = [x for x in q if not (d.by_id[x['id']]['filter'].get('general_only') and not d.by_id[x['id']]['filter'].get('food_signal'))]
    lab2 = [d.label_by_norm.get(d.by_id[x['id']]['norm']) for x in alt[:30]]
    out['proposal_drop_general_only_without_food_signal'] = {'eligible_after': len(alt), 'head30_labelled': sum(1 for L in lab2 if L),
                                                             'head30_food': sum(1 for L in lab2 if L and L['is_food']),
                                                             'head30_trend': sum(1 for L in lab2 if L and L['trending'] == 'YES'),
                                                             'labelled_trends_removed': sum(1 for x in q if x not in alt and d.rel(d.by_id[x['id']]['norm']) == 1)}
    return out


# ---------------------------------------------------------------- competitor (request §9)

def competitor(d, comp):
    if not comp:
        return None
    out = []
    for ranking_ in comp:
        rows = []
        for item in ranking_['items']:
            k = flat(item['name'])
            L = d.label_by_norm.get(k)
            r = d.by_norm.get(k) or (L and L['row'])
            info = (L or {}).get('source_match') or {}
            rows.append({'rank': item['rank'], 'name': item['name'], 'label_trending': L and L['trending'], 'label_type': L and L['type'],
                         'in_our_sources': bool(r) or bool(info.get('title_sources')) or bool(info.get('instagram_tag')),
                         'term': bool(r), 'state': r and r['state'], 'llm': r and (r.get('llm') or {}).get('trend_context'),
                         'provisional': bool(r) and ('PROVISIONAL_TRACKING' in (r.get('times') or {}) or r['state'] in PROVISIONAL_STATES),
                         'our_first_evidence': r and r.get('first_evidence_observed_at'), 'early_v1': r and (r.get('early') or {}).get('score'),
                         'in_public_early_list': bool(r) and r['surface'] in d.public_early, 'reason': None})
        common = [x for x in rows if x['early_v1'] is not None]
        out.append({'ranking': ranking_['ranking'], 'publisher': ranking_.get('publisher'), 'date': ranking_.get('date'), 'items': rows,
                    'coverage_source': sum(1 for x in rows if x['in_our_sources']), 'coverage_term': sum(1 for x in rows if x['term']),
                    'coverage_provisional': sum(1 for x in rows if x['provisional']), 'n': len(rows),
                    'spearman_rank_vs_early': r3(M.spearman([x['rank'] for x in common], [-x['early_v1'] for x in common])),
                    'kendall_rank_vs_early': r3(M.kendall_tau_b([x['rank'] for x in common], [-x['early_v1'] for x in common])),
                    'n_common_scored': len(common)})
    return out


# ---------------------------------------------------------------- isolated LLM run (empirical_llm_isolated.py)

def isolated_llm(labels, llm_out, meta):
    """Food and trend classification of the production prompt on labelled names, per input condition. A name counts as
    predicted food when the checked answer says is_food with confidence >= 80 (the production gate); as predicted trend
    when trend_context is POSITIVE with confidence >= 60 (the production gate). Invalid answers count as negatives and are
    reported. would_provisional = what the pipeline would do with the answer (§3.3 of ALGORITHM_FINAL_SPEC.md)."""
    if not llm_out or not meta:
        return None
    by_name = {L['name']: L for L in labels}
    out = {'prompt_version': llm_out.get('prompt_version'), 'model': (llm_out.get('llm') or {}).get('primary_model'),
           'errors': llm_out.get('errors'), 'conditions': {}}
    for cond in ('production_input', 'name_only'):
        rows = []
        for cid, rec in (llm_out.get('results') or {}).items():
            if rec.get('condition') != cond or cid not in meta:
                continue
            L = by_name.get(meta[cid]['label'])
            if L is None:
                continue
            rows.append((L, rec))
        if not rows:
            continue
        valid = [r for _, r in rows if r.get('valid')]
        pred_food = lambda r: bool(r.get('valid') and r.get('is_food') and (r.get('food_confidence') or 0) >= 80)  # noqa: E731
        pred_trend = lambda r: bool(r.get('valid') and r.get('trend_context') == 'POSITIVE' and (r.get('trend_context_confidence') or 0) >= 60)  # noqa: E731
        food = M.classification([(1 if L['is_food'] else 0, 1 if pred_food(r) else 0) for L, r in rows])
        score = lambda r: (r.get('food_confidence') or 0) if r.get('is_food') else 100 - (r.get('food_confidence') or 0)  # noqa: E731
        food['roc_auc'] = r3(M.roc_auc([score(r) for L, r in rows if r.get('valid') and L['is_food']],
                                       [score(r) for L, r in rows if r.get('valid') and not L['is_food']]))
        tr = [(L, r) for L, r in rows if L['trending'] in ('YES', 'NO')]
        trend = M.classification([(1 if L['trending'] == 'YES' else 0, 1 if pred_trend(r) else 0) for L, r in tr])
        trend_food_only = M.classification([(1 if L['trending'] == 'YES' else 0, 1 if pred_trend(r) else 0) for L, r in tr if L['is_food']])
        would = [(L, r) for L, r in rows if pred_food(r) and r.get('decision') in ('PROVISIONAL_TRACKING', 'WATCHLIST')]
        out['conditions'][cond] = {
            'n': len(rows), 'valid': len(valid), 'validity': r3(len(valid) / len(rows)),
            'errors': dict(Counter(e.split(':')[0] for _, r in rows for e in r.get('errors') or [])),
            'food': food, 'trend': trend, 'trend_among_labelled_foods': trend_food_only,
            'trend_context_counts': dict(Counter(r.get('trend_context') for r in valid)),
            'trend_context_by_label': {k: dict(Counter(r.get('trend_context') for L, r in rows if r.get('valid') and L['trending'] == k))
                                       for k in ('YES', 'NO', 'UNCERTAIN')},
            'positive_without_evidence': sum(1 for _, r in rows if pred_trend(r) and not r.get('evidence_sent')),
            'would_provisional': len(would), 'would_provisional_trending': sum(1 for L, _ in would if L['trending'] == 'YES'),
            'would_provisional_by_type': dict(Counter(L['type'] for L, _ in would)),
            'by_type_food_correct': {t: '%d/%d' % (sum(1 for L, r in rows if L['type'] == t and pred_food(r) == L['is_food']),
                                                   sum(1 for L, _ in rows if L['type'] == t)) for t in sorted({L['type'] for L, _ in rows if L['type']})},
            'false_food': sorted(L['name'] for L, r in rows if pred_food(r) and not L['is_food'])[:20],
            'missed_food': len([1 for L, r in rows if L['is_food'] and not pred_food(r)]),
            'trend_tp_names': sorted(L['name'] for L, r in tr if pred_trend(r) and L['trending'] == 'YES'),
            'trend_fp_types': dict(Counter(L['type'] for L, r in tr if pred_trend(r) and L['trending'] == 'NO')),
        }
    calls = llm_out.get('calls') or []
    lat = [c['latency_ms'] for c in calls if c.get('latency_ms') is not None]
    out['calls'] = {'n': len(calls), 'by_status': dict(Counter(c.get('status') for c in calls)), 'latency_ms': M.summary(lat),
                    'prompt_tokens': M.summary([c['prompt_tokens'] for c in calls if c.get('prompt_tokens') is not None]),
                    'completion_tokens': M.summary([c['completion_tokens'] for c in calls if c.get('completion_tokens') is not None]),
                    'batch': M.summary([c['candidates'] for c in calls if c.get('candidates') is not None])}
    return out


# ---------------------------------------------------------------- per-food dossiers (request §10)

def dossier(L, d):
    r = L['row']
    if r is None:
        return {'name': L['name'], 'term': None, 'label': {k: L[k] for k in ('type', 'trending', 'trend_state')}}
    reached, miss = funnel_one(L, d)
    j = r.get('llm') or {}
    gates = r.get('gates') or {}
    return {'name': L['name'], 'normalized': r['norm'], 'surface': r['surface'],
            'first_seen_kst': (ts(r['first_seen_at']).astimezone(KST).isoformat() if r.get('first_seen_at') else None),
            'first_evidence_kst': (ts(r['first_evidence_observed_at']).astimezone(KST).isoformat() if r.get('first_evidence_observed_at') else None),
            'sources': r['info']['sources'], 'independent_docs': (r.get('metrics') or {}).get('independent_docs'),
            'rule_food_confidence': r['rule']['conf'], 'llm_food': j and '%s (%s, %s)' % (j.get('is_food'), j.get('entity_type'), j.get('food_conf')),
            'llm_trend_context': j and '%s/%s' % (j.get('trend_context'), j.get('trend_conf')), 'early_v1': (r.get('early') or {}).get('score'),
            'momentum': (r.get('momentum') or {}).get('score'), 'momentum_missing': (r.get('momentum') or {}).get('missing'),
            'long_growth': (r.get('long') or {}).get('growth'), 'long_missing': (r.get('long') or {}).get('incomplete'),
            'search_growth': ((r.get('tracks') or {}).get('search') or {}).get('long_growth'),
            'search_missing': ((r.get('tracks') or {}).get('search') or {}).get('reason'), 'state': r['state'],
            'gates_met': sorted(k for k, v in gates.items() if v), 'gates_unmet': {k: (r.get('gate_values') or {}).get(k) for k, v in gates.items() if not v},
            'first_miss': miss, 'label': {k: L[k] for k in ('type', 'trending', 'trend_state', 'confidence')},
            'label_evidence': [e['url'] for e in L['evidence'] if e.get('verified')][:4]}


# ---------------------------------------------------------------- policy-safe summary for git (request §17)

SUMMARY_SECTIONS = ('dataset', 'funnel', 'classification', 'classification_external_only', 'ranking', 'comparison', 'ablation',
                    'ablation_external', 'latency', 'components_external', 'llm_ops', 'competitor', 'isolated_llm')
FIELD = re.compile(r'[a-z][a-z0-9_]*')
LABEL_FIELDS = ('name', 'canonical', 'variants', 'entity', 'is_food', 'type', 'trending', 'trend_state', 'first_public_evidence',
                'confidence', 'group', 'split')


def policy_safe_summary(res, labels, exp):
    """What may go to git: aggregate metrics and the externally researched labels (name, type, public evidence URL).
    Every production candidate name (all exported terms) and every AUDIT name is scrubbed wherever it appears as a value
    or a key, unless it is also an external label name; per-name dossiers and LLM answers are left out. Returns
    (summary, dropped) so the caller can review what the scrub removed."""
    ext = [L for L in labels if L['split'] in ('DEV', 'HOLDOUT') and L.get('entity') != 'PERSON']
    ext_ids = {id(L) for L in ext}
    allow = {flat(x) for L in ext for x in [L['name'], L['canonical']] + list(L['variants']) if x and flat(x)}
    deny = {flat(x) for r in exp['terms'] for x in (r.get('norm'), r.get('surface')) if x and flat(x)}
    deny |= {flat(x) for L in labels if id(L) not in ext_ids for x in [L['name'], L['canonical']] + list(L['variants']) if x and flat(x)}
    deny -= allow
    dropped = Counter()

    def bad(s):
        # a name on its own, or inside a list such as 'longer names: a,b,c'
        if isinstance(s, str) and any(flat(p) in deny for p in [s] + re.split(r'[:,;]\s*', s)):
            dropped[s] += 1
            return True
        return False

    def scrub(o):
        if isinstance(o, dict):  # snake_case keys are the result's own field names, not candidate names
            return {k: scrub(v) for k, v in o.items() if (FIELD.fullmatch(str(k)) or not bad(k)) and not bad(v)}
        if isinstance(o, (list, tuple)):
            return [scrub(v) for v in o if not bad(v)]
        return o

    out = {'note': 'Aggregates and externally researched PROXY labels only (see EMPIRICAL_EVALUATION.md §2). No production '
                   'candidate names, AUDIT names, person names, article text or LLM answers.',
           'generated_at': res.get('generated_at'), 'export_generated_at': res.get('export_generated_at'),
           'metrics': {k: scrub(res.get(k)) for k in SUMMARY_SECTIONS},
           # public ranking items are kept only where they are external labels (rankings also list people and brands)
           'competitor_items_kept': 'external labels only',
           'external_labels': [dict({k: L.get(k) for k in LABEL_FIELDS},
                                    evidence=[{k: e.get(k) for k in ('url', 'publisher', 'date', 'kind', 'independent')}
                                              for e in L['evidence'] if e.get('verified')]) for L in ext]}
    for ranking in out['metrics'].get('competitor') or []:
        items = ranking.get('items') or []
        ranking['items'] = [i for i in items if isinstance(i, dict) and flat(i.get('name') or '') in allow]
        ranking['items_total'] = len(items)
    return out, dropped


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--export', required=True)
    ap.add_argument('--labels', required=True)
    ap.add_argument('--state')
    ap.add_argument('--competitor')
    ap.add_argument('--llm', help='empirical_llm_isolated.py output')
    ap.add_argument('--llm-meta', help='case_id -> label name map written with the cases')
    ap.add_argument('--out', required=True)
    ap.add_argument('--dossier', nargs='*', default=['삼계탕라면', '머랭롤', '볶음너구리', '과일 찹쌀떡'])
    ap.add_argument('--summary', help='also write the policy-safe summary (for git) here; --summary-dropped lists what was scrubbed')
    ap.add_argument('--summary-dropped', help='git-ignored path for the scrubbed strings (review only)')
    a = ap.parse_args(argv)
    exp, labels = load(a.export), load(a.labels)
    d = Data(exp, labels)
    res = {'generated_at': datetime.now(timezone.utc).isoformat(), 'export_generated_at': exp['generated_at']}
    comp = {}
    for L in labels:
        comp[(L['group'], L['type'], L['trending'])] = comp.get((L['group'], L['type'], L['trending']), 0) + 1
    res['dataset'] = {'n': len(labels), 'by_group': dict(Counter(L['group'] for L in labels)), 'by_split': dict(Counter(L['split'] for L in labels)),
                      'by_type': dict(Counter(L['type'] for L in labels)), 'by_trending': dict(Counter(L['trending'] for L in labels)),
                      'by_split_trending': dict(Counter('%s|%s' % (L['split'], L['trending']) for L in labels)),
                      'evidence_items': sum(len(L['evidence']) for L in labels), 'verified_urls': sum(1 for L in labels for e in L['evidence'] if e.get('verified')),
                      'researched': sum(1 for L in labels if L.get('researched', True)), 'with_term': sum(1 for L in labels if L['row'])}
    ext = lambda L: L['split'] in ('DEV', 'HOLDOUT')  # noqa: E731
    res['funnel'] = {
        'baseline19_all': funnel(labels, d, lambda L: L['group'] == 'BASELINE19'),
        'baseline19_trending': funnel(labels, d, lambda L: L['group'] == 'BASELINE19' and L['trending'] == 'YES'),
        'dev_trending': funnel(labels, d, lambda L: L['split'] == 'DEV' and L['trending'] == 'YES'),
        'holdout_trending': funnel(labels, d, lambda L: L['split'] == 'HOLDOUT' and L['trending'] == 'YES'),
        'external_trending': funnel(labels, d, lambda L: ext(L) and L['trending'] == 'YES'),
        'external_not_trending': funnel(labels, d, lambda L: ext(L) and L['trending'] == 'NO'),
        'audit_trending': funnel(labels, d, lambda L: L['split'] == 'AUDIT' and L['trending'] == 'YES'),
    }
    res['classification'] = classify(labels, d)
    res['classification_external_only'] = classify([L for L in labels if ext(L)], d)
    lists = methods(d)
    positives = {k for L in labels if L['trending'] == 'YES' and not approved_food(L, d) for k in ([L['row']['norm']] if L['row'] else L['keys'][:1])}
    res['ranking'] = ranking(d, lists, positives)
    res['comparison'] = comparison(labels, d, lists)
    res['ablation'] = ablation(labels, d)
    res['latency'] = latency(labels, d)
    # AUDIT names were picked from each method's top 20, so their scores are high by construction (selection bias):
    # the external labels (DEV + HOLDOUT, chosen from public evidence, not from our outputs) are the primary population.
    res['components'] = components(labels, d)
    res['components_external'] = components([L for L in labels if ext(L)], d)
    res['ablation_external'] = ablation([L for L in labels if ext(L)], d)
    res['llm_ops'] = llm_ops(d, load(a.state), labels)
    res['competitor'] = competitor(d, load(a.competitor))
    res['isolated_llm'] = isolated_llm(labels, load(a.llm), load(a.llm_meta))
    want = {flat(n) for n in a.dossier}
    found = [L for L in labels if L['split'] == 'AUDIT' and L['trending'] == 'YES'] + [L for L in labels if L['split'] != 'AUDIT' and L['trending'] == 'YES'
                                                                                         and L['row'] and L['row'].get('llm')]
    res['dossiers'] = [dossier(L, d) for L in labels if flat(L['name']) in want] + [dossier(L, d) for L in found if flat(L['name']) not in want]
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    if a.summary:
        summ, dropped = policy_safe_summary(json.loads(json.dumps(res, default=str)), labels, exp)
        Path(a.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(a.summary).write_text(json.dumps(summ, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        if a.summary_dropped:
            Path(a.summary_dropped).write_text(json.dumps(dropped.most_common(), ensure_ascii=False, indent=0), encoding='utf-8')
    print(json.dumps({'dataset': res['dataset'], 'funnel_external_trending': res['funnel']['external_trending']['table']}, ensure_ascii=False, default=str)[:3000])


if __name__ == '__main__':
    main()
