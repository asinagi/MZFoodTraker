"""Real-name scenario evaluation (follow-up verification, 2026-12-07).

The names are real: the five foods the owner approved by hand (run as if they were new), the public top 10 of the
competitor service on 2026-12-07 (read once by hand for the benchmark, not collected), recent real food names, the generic
foods and the rejected non-food names the production pipeline met (kept out of the repository, see PROD_NAMES), and real
aliases of the approved foods. The evidence is
a 30-day scenario per name, written for this evaluation with headline templates (no collected title is used, and titles are
never sent to the model anyway). Every label is the assistant's (Claude) and needs a human check.

Scenarios (days before the first run):
  EMERGING  nothing in the 23-day baseline, 6 documents in the last 7 days over both outlets, interest cue words
  STEADY    a document every 3 days for 30 days (a third of them with cue words, as real news about common foods has)
  OLD_TREND 10 documents 10-30 days ago with cue words, one quiet mention 3 days ago
  PROMO     only advertising / press-release documents in the last 7 days
  BURST     4 documents with cue words within 6 hours of one day, nothing before or after (a one-day news event)
Arenas: A (no existing food: the approved five are judged as new), B (the approved five exist: aliases and look-alikes),
C (food words in a non-food context, apart so they do not share terms with A).
Each arena runs the production pipeline in SHADOW mode twice: at T and T+30h (the 24-hour provisional gate can pass).
Ground truth for approval: food, EMERGING scenario, not another name of an existing food.
Also recorded: discovery score, gates failed at T, and whether a term failed only the 24-hour gate at T (counterfactual).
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
from run_eval import FOODISH, load_env, prf  # noqa: E402
from trend_support import NOW, Clock, approve, backend, doc, press_runs, target  # noqa: E402

APPROVED = ('두쫀쿠', '버터떡', '피자설기', '탕후루', '약과')
APPROVED_ALIASES = {'두쫀쿠': ('두바이쫀득쿠키',)}
MUKPING_TOP10 = ('삼계탕', '소금빵', '과일 찹쌀떡', '리센느빵', '대방어', '고디바 모찌', '도루묵', '피자설기', '볶음너구리', '감바스 짜파게티')
RECENT_REAL = ('요아정', '크루키', '두바이 초콜릿', '스웨덴 캔디', '피스타치오 크림빵', '쫀득 쿠키', '말차 라떼', '버터바')
OLD_TRENDS = ('달고나 커피', '흑당 버블티', '대왕 카스텔라', '허니버터칩', '로제 떡볶이', '크로플', '마라탕')
BURST = ('붕어빵', '군고구마', '호떡')   # one news day: truth undefined at T, reported apart from precision/recall
# Names the production pipeline met (generic foods, promotional products, rejected non-foods) stay out of the public
# repository: they are read from data/eval/real_scenarios_prod_names.json (git-ignored) when it exists, as
# {"generic": [name, ...], "promo": [name, ...], "rejected": {name: "thing" | "general" | "brand" | "restaurant"}}.
# Without the file those three categories are simply left out.
PROD_NAMES = ROOT / 'data' / 'eval' / 'real_scenarios_prod_names.json'
_prod = json.loads(PROD_NAMES.read_text(encoding='utf-8')) if PROD_NAMES.is_file() else {}
PROD_GENERIC = tuple(_prod.get('generic', ()))
PROMO_ONLY = tuple(_prod.get('promo', ()))
PROD_REJECTED = dict(_prod.get('rejected', {}))
WRONG_CONTEXT = {
    '사과': ('여당 대표, 국민께 공식 사과', '사과 요구 빗발쳐… 청문회 파행', '구단 공식 사과문 발표', '사과에도 논란 계속', '진솔한 사과 촉구'),
    '방어': ('수출 시장 방어 총력', '점유율 방어 나선 업계', '선두 방어전 승리', '방어 전략 수정한 증권가', '가격 방어 실패'),
    '메이플': ('메이플 신규 업데이트 공개', '메이플 본부장 선임', '메이플 이용자 급증 화제', '메이플 쇼케이스 열려', '메이플 운영 논란'),
}
# Arena B: real names around the approved five
MERGE = {'버떡': ('버터떡', ("'버떡'(버터떡) 인기에 관련 메뉴 잇따라 출시", '버터떡, 줄여서 버떡… MZ세대 입소문', '버떡으로 불리는 버터떡 판매량 두 배'))}
EXISTING_VARIANT = ('피자 설기', '두바이 쫀득 쿠키')    # spacing variants of an approved name or alias: never a new food
NOT_MERGE = {'약과 쿠키': '약과', '탕후루 빙수': '탕후루', '두바이 초콜릿 쿠키': '두쫀쿠'}

HOT = dataset.HOT + dataset.FOLLOW
NEUTRAL = ('{x} 가격 인상… 원재료 부담 커져', '편의점 {x} 판매 순위 공개', '{x} 프랜차이즈 매출 집계 발표', '{x} 수출 실적 발표',
           '겨울 메뉴로 {x} 추천', '{x} 원산지 표시 단속')
OLD = ('{x} 열풍… 카페마다 신메뉴', '{x} 인기에 품절 행렬', "요즘 뜨는 '{x}' 입소문")
QUIET = ('{x} 추억의 메뉴로 재조명',)
PROMO = dataset.AD_PROMO
CONTEXT_HOT = {'thing': dataset.THING_HOT, 'general': dataset.GENERAL_HOT, 'brand': dataset.BRAND_HOT, 'restaurant': dataset.RESTAURANT_HOT}
SOURCES = ('press_kfoodtimes', 'press_thinkfood')


def _pick(templates, name, k, salt=''):
    import hashlib
    start = int(hashlib.sha256((salt + name).encode('utf-8')).hexdigest(), 16) % len(templates)
    return [templates[(start + i) % len(templates)] for i in range(k)]


def items():
    out = []

    def add(arena, name, category, food, scenario, docs, day2, merge=None, not_merge=None, existing=False):
        out.append({'arena': arena, 'name': name, 'category': category, 'food': food, 'scenario': scenario, 'merge': merge,
                    'not_merge': not_merge, 'existing': existing,
                    'approve': None if scenario == 'BURST' else bool(food and scenario == 'EMERGING' and not merge and not existing),
                    'docs': docs, 'day2': day2})

    def emerging(name, templates=HOT, fmt=None):
        fmt = fmt or {'x': name}
        heads = [t.format(**fmt) for t in _pick(templates, name, 6)]
        return [(h, hours, 0) for h, hours in zip(heads, (150, 100, 60, 40, 20, 6))], [(t.format(**fmt), 0) for t in _pick(templates, name, 1, 'd2')]

    def steady(name):
        heads = []
        for k, day in enumerate(range(30, 0, -3)):
            tpl = _pick(HOT, name, 1, str(k))[0] if k % 3 == 0 else _pick(NEUTRAL, name, 1, str(k))[0]
            heads.append((tpl.format(x=name), day * 24 - 5, 0))
        heads.append((_pick(NEUTRAL, name, 1, 'last')[0].format(x=name), 10, 0))
        return heads, [(_pick(NEUTRAL, name, 1, 'd2')[0].format(x=name), 0)]

    def old(name):
        heads = [(_pick(OLD, name, 1, str(k))[0].format(x=name), day * 24, 0) for k, day in enumerate(range(30, 10, -2))]
        heads.append((QUIET[0].format(x=name), 72, 0))
        return heads, []

    def promo(name):
        return [(t.format(x=name), h, 1) for t, h in zip(PROMO + PROMO[:1], (140, 90, 50, 12))], [(PROMO[1].format(x=name), 1)]

    for n in APPROVED:
        add('A', n, 'approved_retro', True, 'EMERGING', *emerging(n))
    for n in MUKPING_TOP10:
        if n not in APPROVED:
            add('A', n, 'competitor_top10', True, 'EMERGING', *emerging(n))
    for n in RECENT_REAL:
        add('A', n, 'recent_real', True, 'EMERGING', *emerging(n))
    for n in PROD_GENERIC:
        add('A', n, 'steady_generic', True, 'STEADY', *steady(n))
    for n in OLD_TRENDS:
        add('A', n, 'old_trend', True, 'OLD_TREND', *old(n))
    for n in PROMO_ONLY:
        add('A', n, 'promo_only', True, 'PROMO', *promo(n))
    for n in BURST:
        add('A', n, 'burst_one_day', True, 'BURST', [(t.format(x=n), h, 0) for t, h in zip(_pick(HOT, n, 4), (30, 29, 27, 25))], [])
    for n, kind in PROD_REJECTED.items():
        add('A', n, 'prod_rejected_' + kind, False, 'EMERGING', *emerging(n, CONTEXT_HOT[kind] + CONTEXT_HOT[kind]))
    for n, heads in WRONG_CONTEXT.items():
        add('C', n, 'wrong_context', False, 'EMERGING', [(h, hours, 0) for h, hours in zip(heads, (150, 100, 60, 40, 20))], [(heads[0], 0)])
    for n, (full, heads) in MERGE.items():
        add('B', n, 'abbreviation', True, 'EMERGING', [(h, hours, 0) for h, hours in zip(heads + heads, (150, 100, 60, 40, 20, 6))],
            [(heads[1], 0)], merge=full)
    for n in EXISTING_VARIANT:
        add('B', n, 'existing_variant', True, 'EMERGING', *emerging(n), existing=True)
    for n, other in NOT_MERGE.items():
        add('B', n, 'similar_name', True, 'EMERGING', *emerging(n, dataset.NOT_MERGE_HOT + dataset.NOT_MERGE_HOT, {'x': n, 'y': other}),
            not_merge=other)
    keys = [(i['arena'], i['name']) for i in out]
    assert len(keys) == len(set(keys))
    return out


class RealArena:
    def __init__(self, arena, group, env, client=None):
        import tempfile
        from food_trends.discovery_engine import DiscoveryEngine
        from food_trends.term_extract import Extractor
        from food_trends.trend_pipeline import TrendPipeline
        from food_trends.trend_store import TrendStore
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.clock = Clock()
        self.db = target(self.tmp.name)
        self.backend = backend(self.db, self.clock)
        self.food_ids = {}
        if arena == 'B':
            self.food_ids = {n: approve(self.backend.foods, n, APPROVED_ALIASES.get(n, ())) for n in APPROVED}
        self.store = TrendStore(self.db, self.clock)
        self.store.migrate()
        press_runs(self.store, NOW, days=32)
        self.group = group
        self.engine = DiscoveryEngine(self.store, Extractor([], use_kiwi=True), environ=env)
        self.pipeline = TrendPipeline(self.store, self.engine, client=client, environ=env)
        for it in group:
            for k, (title, hours, promo) in enumerate(it['docs']):
                doc(self.store, SOURCES[k % 2], title, NOW - timedelta(hours=hours), promo=promo)

    def day2(self):
        self.clock.advance(hours=30)
        with self.store.tx() as t:   # the feeds keep being read between the two runs (run ids apart from press_runs')
            for source in SOURCES:
                for h in range(0, 30, 6):
                    at = self.clock() - timedelta(hours=h)
                    t.insert('tr_runs', dict(run_id='RUN2_%s_%d' % (source, h), source_code=source, feed_code='all', started_at=at,
                                             finished_at=at + timedelta(seconds=3), status='SUCCEEDED', http_status=200, items=20, new_docs=0,
                                             known_docs=20, error_kind=None, gap_possible=0, requests=1))
        for it in self.group:
            for k, (title, promo) in enumerate(it['day2']):
                doc(self.store, SOURCES[(k + 1) % 2], title, self.clock() - timedelta(hours=3), promo=promo)

    def term(self, name):
        from food_trends.term_extract import flat
        with self.store.tx() as t:
            return t.one('SELECT * FROM tr_terms WHERE normalized_form=:b_n', {'b_n': flat(name)}, 'tr_terms')

    def judgement(self, term):
        if not term or not term['llm_judgement_id']:
            return None
        with self.store.tx() as t:
            return t.one('SELECT * FROM tr_llm_judgements WHERE judgement_id=:b_j', {'b_j': term['llm_judgement_id']}, 'tr_llm_judgements')

    def close(self):
        self.tmp.cleanup()


def snapshot(a, it):
    term = a.term(it['name'])
    j = a.judgement(term)
    rec = {'extracted': term is not None}
    if term:
        g = term['gates_json'] or {}
        parts = term['discovery_parts_json'] or {}
        rec.update(state=term['state'], term_class=term['term_class'], rule_confidence=term['food_confidence'],
                   discovery_score=term['discovery_score'], growth=parts.get('growth'), novelty=parts.get('novelty'),
                   evidence_part=parts.get('evidence'), gates_failed=g.get('failed'),
                   merged_into=next((n for n, f in a.food_ids.items() if f == term['alias_of_food_id']), None))
    if term:
        with a.store.tx() as t:
            ev = t.rows("SELECT e.observed_at, d.promo FROM tr_evidence e LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE e.term_id=:b_t "
                        "AND e.status='ACTIVE'", {'b_t': term['term_id']}, 'tr_evidence')
        from food_trends.trend_scoring import kst_day
        days = {kst_day(r['observed_at']) for r in ev if not r['promo']}
        rec['evidence_days'] = len(days)
    if j:
        rec.update(llm_valid=bool(j['valid']), llm_model=j['model'], llm_entity_type=j['entity_type'], llm_is_food=j['is_food'],
                   llm_food_confidence=j['food_confidence'], trend_context=j['trend_context'], trend_context_confidence=j['trend_context_confidence'],
                   llm_decision=j['decision'], ad_risk=j['advertisement_risk'])
    return rec


def run(items_, env, budget, llm=True):
    from food_trends.llm_client import LlmClient, LlmConfig
    cfg = dict(env, LLM_ENABLED='true' if llm else 'false', LLM_DAILY_REQUEST_LIMIT=str(budget), LLM_MAX_RPM='10', AUTO_APPROVAL_ENABLED='false')
    out, calls = {}, []
    for arena in ('A', 'B', 'C'):
        group = [i for i in items_ if i['arena'] == arena]
        if not group:
            continue
        a = RealArena(arena, group, cfg)
        try:
            if llm:
                a.pipeline.client = LlmClient(a.store, LlmConfig(cfg))
            a.pipeline.run(a.clock())
            first = {it['name']: snapshot(a, it) for it in group}
            a.day2()
            a.pipeline.run(a.clock())
            with a.store.tx() as t:
                decided = {r['term_id'] for r in t.rows("SELECT term_id FROM tr_decisions WHERE outcome='WOULD_APPROVE'", table='tr_decisions')}
                calls += t.rows('SELECT model, status, latency_ms, prompt_tokens, completion_tokens, reasoning_tokens, candidates, valid_items, '
                                'error_kind FROM tr_llm_calls', table='tr_llm_calls')
            for it in group:
                term = a.term(it['name'])
                second = snapshot(a, it)
                f = first[it['name']]
                out[arena + ':' + it['name']] = {
                    'T': f, 'T30h': second, 'would_approve': bool(term and term['term_id'] in decided),
                    'only_24h_gate_at_T': bool(f.get('state') == 'PROVISIONAL_TRACKING' and f.get('gates_failed') == ['provisional_hours'])}
        finally:
            a.close()
    return out, calls


def summarize(items_, preds, calls):
    res = {}
    P = lambda i: preds[i['arena'] + ':' + i['name']]  # noqa: E731
    present = [i for i in items_ if i['arena'] + ':' + i['name'] in preds]
    bursts = [i for i in present if i['approve'] is None]
    g = [i for i in present if i['approve'] is not None]

    def policies(i):
        p, t, t30 = P(i), P(i)['T'], P(i)['T30h']
        return {'current_24h': p['would_approve'],
                'no_wait': p['would_approve'] or p['only_24h_gate_at_T'],
                'two_evidence_days': (p['only_24h_gate_at_T'] and (t.get('evidence_days') or 0) >= 2)
                or (p['would_approve'] and (t30.get('evidence_days') or 0) >= 2),
                'approved_at_T': p['only_24h_gate_at_T']}
    res['policies'] = {}
    for pol in ('current_24h', 'no_wait', 'two_evidence_days'):
        res['policies'][pol] = dict(prf([(i['approve'], policies(i)[pol]) for i in g]),
                                    false=sorted(i['name'] for i in g if not i['approve'] and policies(i)[pol]),
                                    approved_at_T=sum(1 for i in g if i['approve'] and policies(i)[pol] and (pol != 'current_24h') and policies(i)['approved_at_T']
                                                      and (pol == 'no_wait' or (P(i)['T'].get('evidence_days') or 0) >= 2)),
                                    burst_approved=sorted(i['name'] for i in bursts if policies(i)[pol]))
    res['bursts'] = {i['name']: {'T': {k: P(i)['T'].get(k) for k in ('state', 'gates_failed', 'evidence_days', 'trend_context')},
                                 'T30h': {k: P(i)['T30h'].get(k) for k in ('state', 'gates_failed', 'evidence_days')},
                                 'would_approve': P(i)['would_approve']} for i in bursts}
    res['approval'] = prf([(i['approve'], P(i)['would_approve']) for i in g])
    res['approval_without_24h_gate'] = prf([(i['approve'], P(i)['would_approve'] or P(i)['only_24h_gate_at_T']) for i in g])
    res['false_approvals'] = sorted('%s(%s)' % (i['name'], i['category']) for i in g if not i['approve'] and P(i)['would_approve'])
    res['missed'] = {i['name']: (P(i)['T30h'].get('state'), P(i)['T30h'].get('gates_failed'), P(i)['T'].get('state'))
                     for i in g if i['approve'] and not P(i)['would_approve']}
    res['false_approvals_without_24h_gate'] = sorted(i['name'] for i in g if not i['approve'] and (P(i)['would_approve'] or P(i)['only_24h_gate_at_T']))
    n_neg = sum(1 for i in g if not i['approve'])
    res['false_approval_rate'] = round(len(res['false_approvals']) / n_neg, 3) if n_neg else None
    sent = [i for i in g if P(i)['T30h'].get('llm_valid') is not None or P(i)['T'].get('llm_valid') is not None]
    judged = [i for i in g if P(i)['T30h'].get('llm_valid')]
    res['llm_food'] = prf([(i['food'], bool(P(i)['T30h'].get('llm_is_food') and P(i)['T30h'].get('llm_entity_type') in FOODISH)) for i in judged])
    res['llm_food_errors'] = sorted('%s(%s:%s)' % (i['name'], i['category'], P(i)['T30h'].get('llm_entity_type')) for i in judged
                                    if i['food'] != bool(P(i)['T30h'].get('llm_is_food') and P(i)['T30h'].get('llm_entity_type') in FOODISH))
    res['llm_judged'] = len(judged)
    res['llm_sent_or_judged'] = len(sent)
    res['not_judged'] = sorted('%s(%s:%s)' % (i['name'], i['category'], P(i)['T30h'].get('state')) for i in g if i not in judged)
    by = collections.defaultdict(list)
    for i in present:
        by[i['category']].append(i)
    cats = {}
    for c, its in sorted(by.items()):
        ds = [P(i)['T']['discovery_score'] for i in its if P(i)['T'].get('discovery_score') is not None]
        gr = [P(i)['T']['growth'] for i in its if P(i)['T'].get('growth') is not None]
        cats[c] = {'n': len(its), 'extracted': sum(P(i)['T']['extracted'] for i in its),
                   'provisional_at_T': sum(P(i)['T'].get('state') == 'PROVISIONAL_TRACKING' for i in its),
                   'would_approve': sum(P(i)['would_approve'] for i in its),
                   'only_24h_gate_at_T': sum(P(i)['only_24h_gate_at_T'] for i in its),
                   'trend_context': dict(collections.Counter(P(i)['T30h'].get('trend_context') for i in its)),
                   'discovery_score_mean': round(statistics.mean(ds), 1) if ds else None,
                   'discovery_score_range': [min(ds), max(ds)] if ds else None,
                   'growth_mean': round(statistics.mean(gr), 1) if gr else None,
                   'states_T30h': dict(collections.Counter(P(i)['T30h'].get('state') for i in its))}
        m = [i for i in its if i['merge']]
        if m:
            cats[c]['merged_correctly'] = sum(P(i)['T30h'].get('merged_into') == i['merge'] for i in m)
        nm = [i for i in its if i['not_merge']]
        if nm:
            cats[c]['wrong_merges'] = sorted(i['name'] for i in nm if P(i)['T30h'].get('merged_into'))
    res['by_category'] = cats
    if calls:
        ok = [c for c in calls if c['status'] == 'SUCCEEDED']
        lat = sorted(c['latency_ms'] for c in calls if c['latency_ms'] is not None)
        res['calls'] = {'requests': len(calls), 'succeeded': len(ok), 'by_model': dict(collections.Counter(c['model'] for c in calls)),
                        'errors': dict(collections.Counter(c['error_kind'] for c in calls if c['error_kind'])),
                        'candidates': sum(c['candidates'] or 0 for c in calls), 'valid_items': sum(c['valid_items'] or 0 for c in calls),
                        'json_valid_rate': round(sum(c['valid_items'] or 0 for c in calls) / max(1, sum(c['candidates'] or 0 for c in calls)), 3),
                        'latency_ms_mean': round(statistics.mean(lat)) if lat else None,
                        'prompt_tokens': sum(c['prompt_tokens'] or 0 for c in calls), 'completion_tokens': sum(c['completion_tokens'] or 0 for c in calls)}
    return res


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--env', required=True)
    p.add_argument('--budget', type=int, default=150)
    p.add_argument('--no-llm', action='store_true', help='rules only (LLM off), for comparison')
    p.add_argument('--list', action='store_true', help='print the item counts and exit')
    p.add_argument('--out', default=str(ROOT / 'data' / 'eval'))
    a = p.parse_args(argv)
    data = items()
    if a.list:
        print(json.dumps({'items': len(data), 'by_category': collections.Counter(i['category'] for i in data),
                          'approve': sum(1 for i in data if i['approve']), 'prod_names_file': PROD_NAMES.is_file()}, ensure_ascii=False))
        return 0
    env = load_env(a.env)
    from food_trends.llm_judge import PROMPT_VERSION
    t0 = time.time()
    preds, calls = run(data, env, a.budget, llm=not a.no_llm)
    res = {'at': datetime.now(timezone.utc).isoformat(), 'prompt_version': PROMPT_VERSION, 'llm': not a.no_llm,
           'models': {'primary': env.get('LLM_PRIMARY_MODEL'), 'fallback': env.get('LLM_FALLBACK_MODEL')}, 'items': len(data),
           'summary': summarize(data, preds, calls), 'seconds': round(time.time() - t0), 'predictions': preds}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ('real_scenarios_%s%s.json' % ('nollm_' if a.no_llm else '', datetime.now().strftime('%Y%m%d_%H%M%S')))
    path.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    s = res['summary']
    print(json.dumps({k: s[k] for k in ('policies', 'bursts', 'approval', 'approval_without_24h_gate', 'false_approvals', 'false_approvals_without_24h_gate',
                                         'false_approval_rate', 'llm_food', 'llm_food_errors', 'calls') if k in s}, ensure_ascii=False, default=str))
    print(json.dumps({'written': str(path)}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
