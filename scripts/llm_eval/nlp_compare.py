"""Candidate extraction: Kiwi (production) vs soynlp vs KR-WordRank (follow-up verification, 2026-12-07).

Corpus: the headline templates of both evaluation sets (dataset.py, real_scenarios.py), written for the evaluation; no
collected text. A name counts as found when its spacing-free form is among the method's candidates.
  kiwi      food_trends.term_extract.Extractor (kiwi-rules-v2), one title at a time, as in production
  soynlp    LRNounExtractor_v2 (noun scores, trained on the whole corpus) + WordExtractor cohesion (left subwords)
  wordrank  KR-WordRank keywords (trained on the whole corpus)
soynlp and KR-WordRank are corpus-level and unsupervised: they need many repetitions and see one eojeol at a time, so a
name written with a space (피스타치오 크림빵) can only be found by Kiwi. Recall is reported for all names and for names
without a space. Run locally only; neither library is installed on the server.
"""
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

import dataset  # noqa: E402
import real_scenarios  # noqa: E402
from food_trends.term_extract import Extractor, flat  # noqa: E402


def corpus():
    names, titles = {}, []
    for it in dataset.items():
        names[flat(it['name'])] = (it['name'], it['category'], 'synthetic', it['food'])
        titles += it['day1'] + it['day2']
    for it in real_scenarios.items():
        names.setdefault(flat(it['name']), (it['name'], it['category'], 'real', it['food']))
        titles += [d[0] for d in it['docs']] + [d[0] for d in it['day2']]
    return names, list(dict.fromkeys(titles))


def kiwi_candidates(titles):
    ex = Extractor([], use_kiwi=True)
    found = set()
    for t in titles:
        found.update(c['normalized'] for c in ex.extract(t))
    return found


def soynlp_candidates(titles):
    from soynlp.noun import LRNounExtractor_v2
    from soynlp.word import WordExtractor
    nouns = LRNounExtractor_v2(verbose=False).train_extract(titles, min_noun_score=0.3, min_noun_frequency=2)
    we = WordExtractor(min_frequency=2)
    we.train(titles)
    words = we.extract()
    cohesive = {w for w, s in words.items() if s.cohesion_forward >= 0.1 and len(w) >= 2}
    return {flat(n) for n in nouns} | {flat(w) for w in cohesive}


def wordrank_candidates(titles):
    from krwordrank.word import KRWordRank
    wr = KRWordRank(min_count=2, max_length=12, verbose=False)
    keywords, _, _ = wr.extract(titles, beta=0.85, max_iter=10)
    return {flat(k) for k in keywords}


def main():
    names, titles = corpus()
    res = {'titles': len(titles), 'names': len(names), 'methods': {}}
    for method, fn in (('kiwi', kiwi_candidates), ('soynlp', soynlp_candidates), ('wordrank', wordrank_candidates)):
        t0 = time.time()
        found = fn(titles)
        secs = round(time.time() - t0, 2)
        rows = {}
        for key, (name, cat, origin, food) in names.items():
            rows[name] = {'found': key in found, 'spaced': ' ' in name, 'category': cat, 'origin': origin, 'food': food}

        def rate(sel):
            sel = list(sel)
            return round(sum(r['found'] for r in sel) / len(sel), 3) if sel else None
        foods = [r for r in rows.values() if r['food']]
        res['methods'][method] = {
            'seconds': secs, 'candidates': len(found),
            'recall_all_names': rate(rows.values()), 'recall_food_names': rate(foods),
            'recall_food_names_without_space': rate(r for r in foods if not r['spaced']),
            'recall_food_names_with_space': rate(r for r in foods if r['spaced']),
            'recall_real_food_names': rate(r for r in foods if r['origin'] == 'real'),
            'missed_real_food_names': sorted(n for n, r in rows.items() if r['food'] and r['origin'] == 'real' and not r['found'])}
        print(json.dumps({method: {k: v for k, v in res['methods'][method].items() if k != 'missed_real_food_names'}}, ensure_ascii=False), flush=True)
    out = ROOT / 'data' / 'eval' / 'nlp_compare_20261207.json'
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'written': str(out)}))


if __name__ == '__main__':
    main()
