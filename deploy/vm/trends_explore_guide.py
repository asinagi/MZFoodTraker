"""Google 트렌드 Explore CSV 가져오기 도우미 (운영자 PC에서 실행). Google 페이지를 읽거나 조작하지 않는다.

    python deploy/vm/trends_explore_guide.py --env data/deploy-gcp/app.env            # 남은 행을 차례로(Windows 운영자 PC)
    python deploy/vm/trends_explore_guide.py --env data/deploy-gcp/app.env --list     # 계획과 상태만 보기

흐름(행마다):
  1. 관리 API(/admin/api/trends-explore/plan, Basic 인증)에서 조회 계획을 읽는다.
  2. Enter를 누르면 그 행의 Explore 링크를 운영자의 기본 브라우저에 연다(링크를 누른 것과 같음).
  3. 운영자가 차트마다 있는 내려받기(↓)를 누른다. 도우미는 내려받기 폴더에 새로 생긴 CSV만 본다.
  4. 새 CSV를 그 행의 plan_id로 관리 API에 올린다. 서버가 검색어·기간·종류를 대조해 받거나 거절한다.
  5. 결과를 보여 주고, Enter로 다음 행, s로 건너뛰기, q로 끝낸다.

Google의 서비스 약관은 robots.txt를 어기는 자동 접근을 금지하고, trends.google.com/robots.txt는 /explore?를 막는다.
그래서 이 도우미는 Explore에 요청을 보내지 않고, 페이지 내용을 읽지 않고, 클릭을 대신하지 않는다. 운영자의 브라우저가
여는 링크와 운영자가 저장한 파일만 다룬다. 비밀번호·토큰은 출력하지 않는다.
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
KIND_LABELS = {'TIME_SERIES': '시간별 관심도', 'GEO': '지역별 관심도', 'RELATED_QUERIES': '연관 검색어', 'RELATED_TOPICS': '연관 주제'}
MAX_BYTES = 512 * 1024
PARTIAL = ('.crdownload', '.part', '.tmp', '.download')


def decode(data):
    """Same order as the admin page: UTF-16 by BOM, UTF-8, EUC-KR; anything else is sent as-is and refused as 'encoding'."""
    if data[:2] == b'\xff\xfe':
        return data[2:].decode('utf-16-le'), 'utf-16le'
    if data[:2] == b'\xfe\xff':
        return data[2:].decode('utf-16-be'), 'utf-16be'
    for enc, name in (('utf-8-sig', 'utf-8'), ('euc-kr', 'euc-kr')):
        try:
            return data.decode(enc), name
        except UnicodeDecodeError:
            pass
    return data.decode('utf-8', errors='replace'), 'unknown'


def snapshot(folder):
    """{path: (size, mtime)} of the finished CSV files in the downloads folder."""
    out = {}
    for p in Path(folder).glob('*.csv'):
        try:
            st = p.stat()
        except OSError:
            continue
        out[str(p)] = (st.st_size, st.st_mtime)
    return out


def new_files(before, now, settle_seconds=0.5, clock=time.time):
    """CSV files that appeared or changed since `before`. Browsers write to .crdownload/.part and rename when done, so a
    .csv is complete when it appears; the short settle only skips a file still being copied by other means."""
    ready = []
    for path, (size, mtime) in now.items():
        if before.get(path) == (size, mtime) or path.lower().endswith(PARTIAL):
            continue
        if clock() - mtime >= settle_seconds:
            ready.append(path)
    return sorted(ready, key=lambda p: now[p][1])


class Admin:
    def __init__(self, site, env_path, opener=urlopen):
        env = dict(l.split('=', 1) for l in Path(env_path).read_text(encoding='utf-8').splitlines() if '=' in l and not l.startswith('#'))
        cred = '%s:%s' % (env['MZ_ADMIN_USER'].strip('\'"'), env['MZ_ADMIN_PASSWORD'].strip('\'"'))
        self.site, self.auth, self.opener, self.token = site.rstrip('/'), 'Basic ' + base64.b64encode(cred.encode()).decode(), opener, None

    def _call(self, path, body=None):
        headers = {'Accept': 'application/json', 'Authorization': self.auth}
        data = None
        if body is not None:
            headers.update({'Content-Type': 'application/json', 'Origin': self.site, 'X-MZ-Admin-Token': self.page_token()})
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        try:
            with self.opener(Request(self.site + path, data=data, headers=headers, method='POST' if body is not None else 'GET'), timeout=120) as r:
                raw, status = r.read(), r.status
        except HTTPError as e:
            raw, status = e.read(), e.code
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, raw

    def page_token(self):
        if self.token is None:
            status, page = self._call('/admin/')
            m = re.search(rb'<meta name="mz-admin-token" content="([^"]+)">', page if isinstance(page, bytes) else b'')
            if status != 200 or not m:
                raise SystemExit('관리 화면 토큰을 읽지 못했습니다(HTTP %s). --env 계정을 확인하세요.' % status)
            self.token = m.group(1).decode()
        return self.token

    def plan(self):
        status, body = self._call('/admin/api/trends-explore/plan')
        if status != 200 or not isinstance(body, dict):
            raise SystemExit('조회 계획을 읽지 못했습니다(HTTP %s).' % status)
        return body

    def upload(self, row, path, retrieved_on):
        data = Path(path).read_bytes()
        if len(data) > MAX_BYTES:
            return False, '512KB를 넘습니다'
        text, encoding = decode(data)
        status, body = self._call('/admin/api/trends-explore/import', {'csv_text': text, 'file_name': Path(path).name, 'retrieved_on': retrieved_on,
                                                                       'plan_id': row['plan_id'], 'encoding': encoding})
        if status == 200:
            imp = body['imported']
            warn = (' · ' + ' '.join(imp['warnings'])) if imp.get('warnings') else ''
            return True, '%s %s행 → %s%s' % (KIND_LABELS.get(imp['kind'], imp['kind']), imp['rows'], imp['file']['normalized_name'], warn)
        reason = body.get('reason') if isinstance(body, dict) else None
        return False, '거절(%s) %s' % (reason or status, body.get('error', '') if isinstance(body, dict) else '')


def missing_kinds(row):
    got = {k for k, v in (row.get('imported') or {}).items() if v}
    return [k for k in row['recommended'] if k not in got], [k for k in row['accepts'] if k not in row['recommended'] and k not in got]


def show(row, index, total):
    need, optional = missing_kinds(row)
    print('\n[%d/%d] %s  (%s)' % (index, total, row['title'], row['plan_id']))
    print('  검색어: ' + ' , '.join(row['terms']))
    print('  받을 파일: ' + (', '.join(KIND_LABELS[k] for k in need) or '없음(필수 완료)')
          + (' / 선택: ' + ', '.join(KIND_LABELS[k] for k in optional) if optional else ''))


def main(argv=None, *, ask=input, poll=None, opener=urlopen, open_url=webbrowser.open, sleep=time.sleep, clock=time.time):
    """ask: blocking prompt; poll: returns the line typed since the last call or None (non-blocking, about 1 s)."""
    poll = poll or (lambda: _poll_enter(sleep))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--site', default='https://34-64-236-178.sslip.io')
    parser.add_argument('--env', required=True, help='MZ_ADMIN_USER / MZ_ADMIN_PASSWORD가 든 app env 파일')
    parser.add_argument('--downloads', default=str(Path.home() / 'Downloads'), help='브라우저 내려받기 폴더')
    parser.add_argument('--list', action='store_true', help='계획과 상태만 출력')
    parser.add_argument('--rows', help='이 plan_id들만(쉼표로 구분)')
    parser.add_argument('--retrieved-on', help='조회일 YYYY-MM-DD(기본: 오늘, KST)')
    args = parser.parse_args(argv)
    admin = Admin(args.site, args.env, opener=opener)
    plan = admin.plan()
    rows = [r for r in plan['rows'] if not args.rows or r['plan_id'] in args.rows.split(',')]
    print('조회 계획 %d행 중 필수 파일을 다 받은 행 %d개.' % (plan['total'], plan['done']))
    if args.list:
        for i, row in enumerate(rows, 1):
            need, _ = missing_kinds(row)
            print('%s %-24s %s' % ('✓' if not need else '·', row['plan_id'], row['title']))
        return 0
    if not Path(args.downloads).is_dir():
        raise SystemExit('내려받기 폴더가 없습니다: %s' % args.downloads)
    retrieved = args.retrieved_on or datetime.now(KST).strftime('%Y-%m-%d')
    todo = [r for r in rows if missing_kinds(r)[0]]
    print('남은 행 %d개, 조회일 %s, 내려받기 폴더 %s' % (len(todo), retrieved, args.downloads))
    for i, row in enumerate(todo, 1):
        show(row, i, len(todo))
        answer = ask('  Enter: 브라우저에서 열기 / s: 건너뛰기 / q: 끝내기 > ').strip().lower()
        if answer == 'q':
            break
        if answer == 's':
            continue
        before = snapshot(args.downloads)
        open_url(row['explore_url'])
        print('  브라우저에서 차트마다 내려받기(↓)를 누르세요. 파일이 생기면 바로 올립니다. 끝나면 Enter(q: 끝내기).')
        seen = set()
        while True:
            for path in new_files(before, snapshot(args.downloads), clock=clock):
                if path in seen:
                    continue
                seen.add(path)
                ok, message = admin.upload(row, path, retrieved)
                print('  %s %s: %s' % ('✓' if ok else '✗', Path(path).name, message), flush=True)
            answer = poll()
            if answer is not None:
                sleep(1.0)      # a download finishing as Enter is pressed
                for path in new_files(before, snapshot(args.downloads), settle_seconds=0, clock=clock):
                    if path not in seen:
                        seen.add(path)
                        ok, message = admin.upload(row, path, retrieved)
                        print('  %s %s: %s' % ('✓' if ok else '✗', Path(path).name, message), flush=True)
                break
        if answer == 'q':
            break
        fresh = next((r for r in admin.plan()['rows'] if r['plan_id'] == row['plan_id']), row)
        need, _ = missing_kinds(fresh)
        print('  이 행: ' + ('필수 파일 완료' if not need else '아직 없음 → ' + ', '.join(KIND_LABELS[k] for k in need)))
    final = admin.plan()
    print('\n필수 파일을 다 받은 행 %d / %d.' % (final['done'], final['total']))
    return 0


def _poll_enter(sleep):
    """Non-blocking Enter on Windows (msvcrt); elsewhere a short blocking wait is not possible, so return after a pause."""
    try:
        import msvcrt
    except ImportError:  # pragma: no cover - the operator PC is Windows
        sleep(1.0)
        line = sys.stdin.readline()
        return line.strip().lower()
    deadline = time.time() + 1.0
    buf = ''
    while time.time() < deadline:
        if msvcrt.kbhit():
            ch = msvcrt.getwche()
            if ch in '\r\n':
                print()
                return buf.strip().lower()
            buf += ch
        else:
            time.sleep(0.05)
    return None


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')    # ✓/✗ and Korean on a cp949 pipe
    sys.exit(main())
