#!/bin/bash
# FS-ORACLE-1 (mz-16), read only: the counts of the by_food files the app served before the migration (still on disk).
cd /srv/mzfoodtraker/repo
sg docker -c "deploy/vm/mz exec -T app python -c \"
import json, glob
for p in sorted(glob.glob('/data/foodsafety/by_food/*.json')):
    d = json.load(open(p, encoding='utf-8'))
    m = d.get('monthly_permits') or []
    print(json.dumps({'food_id': d.get('food_id') or p.rsplit('/', 1)[1][:-5], 'fetched_at': d.get('fetched_at'), 'record_version': d.get('record_version'),
                      'counts': d.get('counts'), 'monthly_core_sum': sum(x.get('core_products', 0) for x in m), 'months': len(m),
                      'top3': [(t.get('ingredient'), t.get('products')) for t in (d.get('top_ingredients') or [])[:3]]}, ensure_ascii=False))
\""
git log --oneline -1
