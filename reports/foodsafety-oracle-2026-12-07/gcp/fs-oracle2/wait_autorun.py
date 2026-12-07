"""Wait for the automatic 식품안전나라 run of the new KST day on production, GET only (public status endpoint).
Prints one line and exits when a run started after the KST day change is finished (any status), or at the deadline.
Usage: wait_autorun.py <site> <day change UTC, e.g. 2026-12-07T15:00:00Z> <deadline UTC>"""
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone

import ctypes
ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # Modern Standby would stop the wait
site, start, deadline = sys.argv[1].rstrip('/'), sys.argv[2], sys.argv[3]
parse = lambda s: datetime.fromisoformat(s.replace('Z', '+00:00'))  # noqa: E731
start_at, deadline_at = parse(start), parse(deadline)
while True:
    now = datetime.now(timezone.utc)
    if now > deadline_at:
        print('TIMEOUT no finished automatic run after %s by %s' % (start, deadline), flush=True)
        sys.exit(2)
    if now >= start_at:
        try:
            req = urllib.request.Request(site + '/api/v1/public-data/status', headers={'User-Agent': 'mz-audit-check'})
            data = json.load(urllib.request.urlopen(req, timeout=30))
            data = data.get('data', data)
            runs = [r for r in data.get('runs', []) if r.get('started_at') and parse(r['started_at']) >= start_at]
            done = [r for r in runs if r.get('status') != 'RUNNING']
            if any(r['status'] == 'RUNNING' for r in runs):
                print('RUNNING seen', json.dumps(runs, ensure_ascii=False), flush=True) if not getattr(sys, '_seen', False) else None
                sys._seen = True
            if done:
                print('DONE', json.dumps(done, ensure_ascii=False), flush=True)
                sys.exit(0)
        except Exception as exc:  # a failed poll is not the answer; try again
            print('poll error', type(exc).__name__, flush=True)
        time.sleep(120)
    else:
        time.sleep(min(300, max(5, (start_at - now).total_seconds())))
