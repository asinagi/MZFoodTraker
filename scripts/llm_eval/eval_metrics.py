"""Pure evaluation metrics for the empirical evaluation (2026-12-08 final validation round, request §6-§8).

No third-party packages: the production image and the PC venv run the same code. Every function returns None when the
metric is undefined on the given sample (no positives, no negatives, fewer than two pairs) instead of a misleading number.
"""
import math


def confusion(pairs):
    """pairs: iterable of (truth: bool, predicted: bool) -> {'tp','fp','tn','fn'}."""
    c = {'tp': 0, 'fp': 0, 'tn': 0, 'fn': 0}
    for truth, pred in pairs:
        c[('t' if truth == pred else 'f') + ('p' if pred else 'n')] += 1
    return c


def _div(a, b):
    return a / b if b else None


def classification(pairs):
    """Accuracy, precision, recall, F1, specificity, FPR, FNR with Wilson 95 % intervals for the proportions."""
    c = confusion(pairs)
    tp, fp, tn, fn = c['tp'], c['fp'], c['tn'], c['fn']
    n = tp + fp + tn + fn
    precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
    out = dict(c, n=n, positives=tp + fn, negatives=tn + fp,
               accuracy=_div(tp + tn, n), precision=precision, recall=recall, specificity=_div(tn, tn + fp),
               fpr=_div(fp, fp + tn), fnr=_div(fn, fn + tp),
               f1=(2 * precision * recall / (precision + recall)) if precision is not None and recall is not None and precision + recall else
               (0.0 if precision is not None and recall is not None else None))
    out['ci95'] = {'accuracy': wilson(tp + tn, n), 'precision': wilson(tp, tp + fp), 'recall': wilson(tp, tp + fn),
                   'specificity': wilson(tn, tn + fp)}
    return out


def wilson(k, n, z=1.96):
    """Wilson score interval of k successes in n trials, or None when n == 0."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def roc_auc(pos, neg):
    """Mann-Whitney AUC: P(score of a positive > score of a negative), ties count one half."""
    pos, neg = [x for x in pos if x is not None], [x for x in neg if x is not None]
    if not pos or not neg:
        return None
    ranked = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    rank_sum, i = 0.0, 0
    while i < len(ranked):
        j = i
        while j + 1 < len(ranked) and ranked[j + 1][0] == ranked[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        rank_sum += avg * sum(1 for k in range(i, j + 1) if ranked[k][1])
        i = j + 1
    return (rank_sum - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def average_precision(scored):
    """PR-AUC as average precision. scored: [(score, truth)]; higher score = more positive. Ties are broken pessimistically
    (negatives first inside a tie), so a constant score earns no credit."""
    items = [(s, t) for s, t in scored if s is not None]
    total = sum(1 for _, t in items if t)
    if not total or total == len(items):
        return None
    items.sort(key=lambda x: (-x[0], x[1]))
    hits, ap = 0, 0.0
    for k, (_, t) in enumerate(items, start=1):
        if t:
            hits += 1
            ap += hits / k
    return ap / total


def precision_at(ranked_rel, k):
    """ranked_rel: relevance (1/0/None) in rank order; None = unlabelled. -> (lower bound, labelled-only, labelled count)."""
    top = ranked_rel[:k]
    if not top:
        return None
    labelled = [r for r in top if r is not None]
    return {'lower': sum(r or 0 for r in top) / len(top), 'labelled_only': (sum(labelled) / len(labelled)) if labelled else None,
            'labelled': len(labelled), 'k': len(top)}


def recall_at(ranked_ids, positive_ids, k):
    positive_ids = set(positive_ids)
    if not positive_ids:
        return None
    return len(set(ranked_ids[:k]) & positive_ids) / len(positive_ids)


def ndcg_at(ranked_rel, k, total_relevant=None):
    """Binary NDCG@k; unlabelled (None) counts as 0. The ideal ranking holds min(k, total_relevant) relevant items, where
    total_relevant defaults to the relevant items present anywhere in the ranking."""
    rel = [r or 0 for r in ranked_rel]
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rel[:k]))
    n_rel = sum(rel) if total_relevant is None else total_relevant
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, n_rel)))
    return dcg / ideal if ideal else None


def _ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    rx, ry = _ranks([a for a, _ in pairs]), _ranks([b for _, b in pairs])
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sx, sy = math.sqrt(sum((a - mx) ** 2 for a in rx)), math.sqrt(sum((b - my) ** 2 for b in ry))
    return sxy / (sx * sy) if sx and sy else None


def kendall_tau_b(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None
    conc = disc = tx = ty = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx, dy = pairs[i][0] - pairs[j][0], pairs[i][1] - pairs[j][1]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                tx += 1
            elif dy == 0:
                ty += 1
            elif (dx > 0) == (dy > 0):
                conc += 1
            else:
                disc += 1
    denom = math.sqrt((conc + disc + tx) * (conc + disc + ty))
    return (conc - disc) / denom if denom else None


def summary(values):
    """mean / median / p90 / p95 / max of a list (None removed); p90/p95 only from 10 / 20 values up."""
    v = sorted(x for x in values if x is not None)
    if not v:
        return {'n': 0}

    def q(p):
        return v[min(len(v) - 1, int(math.ceil(p * len(v))) - 1)]
    out = {'n': len(v), 'mean': round(sum(v) / len(v), 2), 'median': round(q(0.5) if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2, 2),
           'min': round(v[0], 2), 'max': round(v[-1], 2)}
    if len(v) >= 10:
        out['p90'] = round(q(0.9), 2)
    if len(v) >= 20:
        out['p95'] = round(q(0.95), 2)
    return out
