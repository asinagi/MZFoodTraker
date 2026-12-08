"""Launch vs real trend (2026-12-08 backend round, request §8): does the LLM's trend context tell a product launch from a
trend? The 12-07 set had promotional ads (all judged HIGH ad risk, never POSITIVE) but no plain launch headline, the
shape of the trade-press "[오늘의 새상품]" roundups that named 삼계탕라면 and 볶음너구리 in production.

Every name and headline is written here for the evaluation (no collected text). Three groups of invented product-like
names, same production path as run_eval.run_llm (Kiwi -> build_inputs -> GLM -> validator):
  launch       plain launch headlines only (roundup, "출시", "선보여")        expected trend context: not POSITIVE
  trend        trend headlines (dataset.HOT / FOLLOW)                         expected: POSITIVE
  launch_buzz  a launch with one real consumer-buzz cue (resale, sold out)    expected: POSITIVE (a judgement call; reported apart)

    python scripts/llm_eval/launch_vs_trend.py --env "<server env file>"   (reads only the LLM keys; output in data/eval)
"""
import argparse
import collections
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

import dataset  # noqa: E402
from run_eval import load_env, run_llm  # noqa: E402

LAUNCH = ('[오늘의 새상품] {x}', '식품업계, {x} 신제품 출시', '{x} 선보여… 이달 전국 판매')
LAUNCH_FOLLOW = ('[신상품] {x} 외 2종',)
BUZZ = ("'품절 대란' {x}, 리셀가 두 배… 정식 출시", '{x} 웃돈 거래 이어지자 국내 출시', '{x} 입고 즉시 품절… 추가 생산')
LAUNCH_NAMES = ('흑임자 크림 모찌', '말차 소금 쿠키', '쑥 크림 브레드', '단호박 치즈 타르트', '유자 크림 도넛', '고구마 크림 브륄레',
                '밤 크림 스콘', '팥 버터 바게트', '흑당 우유 푸딩', '딸기 말차 롤', '옥수수 버터 쿠키', '보리 크림 라떼')
TREND_NAMES = ('피칸 크림 모찌', '레몬 소금 쿠키', '쑥 버터 브레드', '호박 크림 타르트', '자몽 크림 도넛', '감자 크림 브륄레',
               '대추 크림 스콘', '인절미 버터 바게트', '흑임자 우유 푸딩', '딸기 쑥 롤', '콘 버터 쿠키', '귀리 크림 라떼')
BUZZ_NAMES = ('녹차 크림 찹쌀떡', '체리 버터 쿠키', '꿀 고구마 칩', '생강 크림 라떼', '참깨 버터 모찌', '레몬 머랭 타르트')


def items():
    out = []

    def add(name, group, day1, day2):
        out.append({'name': name, 'category': group, 'food': True, 'scenario': 'hot', 'merge': None, 'not_merge': None, 'approve': None,
                    'split': 'test', 'day1': list(day1), 'day2': list(day2), 'promo': False})
    for n in LAUNCH_NAMES:
        add(n, 'launch', [t.format(x=n) for t in LAUNCH], [t.format(x=n) for t in LAUNCH_FOLLOW])
    for n in TREND_NAMES:
        add(n, 'trend', [t.format(x=n) for t in dataset._pick(dataset.HOT, n, 3)], [t.format(x=n) for t in dataset._pick(dataset.FOLLOW, n, 1)])
    for n in BUZZ_NAMES:
        add(n, 'launch_buzz', [t.format(x=n) for t in BUZZ], [t.format(x=n) for t in LAUNCH_FOLLOW])
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--env', required=True)
    p.add_argument('--model', default=None)
    a = p.parse_args(argv)
    env = load_env(a.env)
    model = a.model or env.get('LLM_PRIMARY_MODEL') or 'z-ai/glm-5.3-flash'
    data = items()
    preds, calls = run_llm(data, env, model, budget=20)
    by = collections.defaultdict(list)
    for it in data:
        by[it['category']].append((it['name'], preds.get(it['name']) or {}))
    summary = {}
    for group, rows in by.items():
        valid = [r for _, r in rows if r.get('valid')]
        summary[group] = {'n': len(rows), 'judged': len(valid), 'not_sent': sum(1 for _, r in rows if not r.get('sent')),
                          'trend_context': dict(collections.Counter(r.get('trend_context') for r in valid)),
                          'ad_risk': dict(collections.Counter(r.get('advertisement_risk') for r in valid)),
                          'food_ge_80': sum(1 for r in valid if r.get('pred')),
                          'entity': dict(collections.Counter(r.get('entity_type') for r in valid))}
    from food_trends.llm_judge import PROMPT_VERSION
    result = {'at': datetime.now(timezone.utc).isoformat(), 'prompt_version': PROMPT_VERSION, 'model': model, 'summary': summary,
              'predictions': preds, 'calls': len(calls)}
    out = ROOT / 'data' / 'eval' / ('launch_vs_trend_%s.json' % datetime.now().strftime('%Y%m%d_%H%M%S'))
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({'summary': summary, 'calls': len(calls), 'written': str(out)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
