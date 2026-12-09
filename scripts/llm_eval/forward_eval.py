"""Forward measurement of the discovery service (reports/trend-upgrade/SEMANTIC_V2_PREREG.md §6), for the 12-15 and
12-22 read-only exports (semantic_export_prod.py, with the discovery ledger).

From the ledger (trend_ranking.ledger: the first entry of a term in a candidate list, public or shadow, with its path) and
the evidence of the same export it counts, per list:
  discoveries            first entries per KST day; independent of the approved foods (press / trending feed in 7 days)
                         or only through the approved foods' Instagram searches
  known vs new           already known name (the public food lexicon, an approved name) or a name new to both
  first seen -> listed   hours from the term's first evidence to its first entry (median, p90)
  follow-up              independent mentions in the 24 h / 72 h / 7 d after the entry against the same span before it;
                         spread = >= 3 mentions in the 7 days after and no fewer than in the 7 days before (measurable
                         only for entries >= 7 days before the export)
  probes                 PROBE_SELECTED / PROBE_RELEASED by mode (SHADOW before 2026-12-09: nothing was searched; LIVE since
                         round 4: a real Instagram search), and the export's tr_probes rows by path, status and release reason
  admin                  manual term decisions in the export window (MANUAL_APPROVE / REJECT, OVERRIDE, ...)
  external lead          with --external FILE ([{"name", "first_public_at", "service"}], times read by a person from
                         the public screen of the service; never scraped): their first time minus ours, matched by name
The ledger began with the deploy of 2026-12-09 08:02Z: every name already on a list then got its row in that first
snapshot. Those rows (within an hour of the ledger's first row) are counted apart as 'at_ledger_start', never as new
discoveries. Semantic precision needs labels (semantic_v2_eval.py); this script counts only what the data says.

    python scripts/llm_eval/forward_eval.py EXPORT.json.gz [--external FILE] [--json OUT]
"""
import argparse
import gzip
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def _at(v):
    return datetime.fromisoformat(str(v).replace('Z', '+00:00')) if v else None


def _flat(s):
    return ''.join(str(s or '').split()).lower()


def mentions(events, start, end):
    return len({k for at, k in events if start < at <= end})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('export')
    ap.add_argument('--external')
    ap.add_argument('--json')
    args = ap.parse_args(argv)
    with gzip.open(args.export, 'rt', encoding='utf-8') as fh:
        d = json.load(fh)
    T = _at(d['generated_at'])
    ledger = d.get('ledger')
    if ledger is None:
        raise SystemExit('this export has no ledger (exported before 2026-12-09)')
    ev = defaultdict(list)
    first_seen = {}
    for e in d['evidence']:
        at = _at(e['observed_at'])
        first_seen[e['term_id']] = min(first_seen.get(e['term_id']) or at, at)
        if e['kind'] != 'PRODUCT_REPORT' and not e['promo']:
            ev[e['term_id']].append((at, e['cluster_id'] or e['signal_key']))
    known = set(d['view'].get('lexicon') or {}) | {_flat(n) for n in (d['view'].get('names') or {}).values()}
    out = {'at': T.isoformat(), 'lists': {}, 'probes': Counter(), 'admin_decisions': Counter()}
    rows = defaultdict(list)
    for x in ledger:
        if x['action'] == 'DISCOVERY':
            rows[x['reason']].append(x)
        elif x['action'].startswith('PROBE_'):
            out['probes']['%s:%s' % (x['action'], (x.get('details') or {}).get('mode') or 'SHADOW')] += 1
        else:
            out['admin_decisions'][x['action']] += 1
    detail = {}
    starts = [_at(x['at']) for x in ledger if x['action'] == 'DISCOVERY']
    ledger_start = min(starts) if starts else None
    out['ledger_start'] = ledger_start.isoformat() if ledger_start else None
    for name, items in list(rows.items()):
        early = [x for x in items if _at(x['at']) <= ledger_start + timedelta(hours=1)]
        rows[name] = [x for x in items if _at(x['at']) > ledger_start + timedelta(hours=1)]
        out.setdefault('at_ledger_start', {})[name] = len(early)
    for name, items in rows.items():
        per_day, paths, kinds, lag = Counter(), Counter(), Counter(), []
        follow = {'24h': [], '72h': [], '7d': []}
        spread = {'measurable': 0, 'spread': 0}
        detail[name] = []
        for x in items:
            at, tid = _at(x['at']), x['term_id']
            term = d['terms'].get(tid) or {}
            form = term.get('normalized_form') or ''
            per_day[at.astimezone(KST).date().isoformat()] += 1
            path = (x.get('details') or {}).get('path') or 'UNKNOWN'
            paths[path] += 1
            kind = 'KNOWN' if form in known else 'NEW'
            kinds[kind] += 1
            if tid in first_seen:
                lag.append((at - first_seen[tid]).total_seconds() / 3600)
            row = {'term_id': tid, 'form': form, 'at': x['at'], 'path': path, 'kind': kind}
            for label, h in (('24h', 24), ('72h', 72), ('7d', 168)):
                if T - at >= timedelta(hours=h):
                    after, before = mentions(ev[tid], at, at + timedelta(hours=h)), mentions(ev[tid], at - timedelta(hours=h), at)
                    follow[label].append(after - before)
                    row[label] = [before, after]
            if T - at >= timedelta(days=7):
                spread['measurable'] += 1
                after, before = mentions(ev[tid], at, at + timedelta(days=7)), mentions(ev[tid], at - timedelta(days=7), at)
                if after >= 3 and after >= before:
                    spread['spread'] += 1
            detail[name].append(row)
        q = sorted(lag)
        out['lists'][name] = {
            'discoveries': len(items), 'per_kst_day': dict(sorted(per_day.items())), 'paths': dict(paths), 'known_vs_new': dict(kinds),
            'first_seen_to_listed_hours': {'median': round(statistics.median(q), 1) if q else None,
                                           'p90': round(q[int(0.9 * (len(q) - 1))], 1) if q else None},
            'follow_up_change': {k: {'n': len(v), 'median': statistics.median(v) if v else None} for k, v in follow.items()},
            'spread_7d': spread}
    if args.external:
        ext = json.loads(open(args.external, encoding='utf-8').read())
        ours = {}
        for name, items in rows.items():
            for x in items:
                form = _flat((d['terms'].get(x['term_id']) or {}).get('normalized_form'))
                ours.setdefault(form, _at(x['at']))
                ours[form] = min(ours[form], _at(x['at']))
        leads = []
        for e in ext:
            form = _flat(e['name'])
            if form in ours:
                leads.append({'service': e.get('service'), 'lead_hours': round((_at(e['first_public_at']) - ours[form]).total_seconds() / 3600, 1)})
        out['external'] = {'names': len(ext), 'matched': len(leads),
                           'lead_hours_median': statistics.median([x['lead_hours'] for x in leads]) if leads else None}
    out['probes'] = dict(out['probes'])
    rows_p = d.get('probes') or []
    out['probe_rows'] = {'total': len(rows_p), 'by_path': dict(Counter(p['found_path'] for p in rows_p)),
                         'by_status': dict(Counter(p['status'] for p in rows_p)),
                         'release_reasons': dict(Counter(p['release_reason'] for p in rows_p if p['release_reason'])),
                         'searched': sum(1 for p in rows_p if (p.get('stats') or {}).get('runs_ok')),
                         'posts_total': sum((p.get('stats') or {}).get('posts_total') or 0 for p in rows_p)}
    out['admin_decisions'] = dict(out['admin_decisions'])
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fh:
            json.dump({'summary': out, 'detail': detail}, fh, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
