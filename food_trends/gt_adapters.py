"""GT-PIPELINE-1: acquisition adapters of the Explore pipeline and the gate every automated one must pass.

An automated adapter may send a request only when ALL of these hold, checked right before the request:
  1. its source_policy entry is ACTIVE (a reviewed code change; an environment flag cannot turn a BLOCKED_POLICY,
     PENDING_VERIFICATION or NOT_CONFIGURED source on);
  2. the operator switch GT_ADAPTER_<NAME>=true is set;
  3. the adapter has a request implementation (the blocked ones have none in this code base);
  4. its circuit is CLOSED (a 429, a CAPTCHA / "unusual traffic" page, a 403 or a login demand opens it, and only an admin
     closes it again: there is no automatic retry after a block);
  5. today's request count is below GT_DAILY_REQUESTS (default 0: no request at all until a limit is set from the
     provider's documented quota);
  6. the host's robots.txt, fetched for that run, allows the path for every user agent.

Today no automated adapter passes 1: trendspyg (identity disguise), a direct client of /trends/api/* (unofficial, owner
approval missing) and any browser automation of /trends/explore (robots.txt "Disallow: /explore?") are BLOCKED_POLICY;
the official Trends API (alpha) is NOT_CONFIGURED. The manual CSV is the only acquisition: an operator downloads from
the Explore page in a browser and uploads on the admin screen; jobs wait as WAITING_PROVIDER and are fulfilled by those
imports. Nothing in this module ever opens a connection.
"""
import os
import re
from datetime import datetime, timezone

from . import source_policy

ADAPTERS = {
    'manual_csv': {'name': '관리자 수동 CSV(Explore 화면에서 내려받기)', 'method': 'MANUAL_CSV', 'policy': 'trends_explore_manual',
                   'automated': False, 'implemented': True, 'host': None, 'path': None},
    'official_api': {'name': 'Google Trends API (공식, 알파)', 'method': 'OFFICIAL_API', 'policy': 'trends_api_official',
                     'automated': True, 'implemented': False, 'host': None, 'path': None,
                     'needs': '알파 테스터 승인과 API 키, 공개된 요청 규격(승인 후 구현)'},
    'trendspyg_http': {'name': 'trendspyg HTTP 엔진', 'method': 'TRENDSPYG_HTTP', 'policy': 'trends_explore_trendspyg',
                       'automated': True, 'implemented': False, 'host': 'trends.google.com', 'path': '/trends/api/explore'},
    'direct_http': {'name': '자체 HTTP 클라이언트(/trends/api/*)', 'method': 'DIRECT_HTTP', 'policy': 'trends_explore_direct_http',
                    'automated': True, 'implemented': False, 'host': 'trends.google.com', 'path': '/trends/api/explore'},
    'browser': {'name': '브라우저 자동화(Playwright·Selenium, /trends/explore)', 'method': 'BROWSER', 'policy': 'trends_explore_browser',
                'automated': True, 'implemented': False, 'host': 'trends.google.com', 'path': '/trends/explore?q=x'},
}
BLOCK_OUTCOMES = ('RATE_LIMITED', 'CAPTCHA', 'BLOCKED', 'AUTH_REQUIRED')


class AdapterRefused(Exception):
    def __init__(self, adapter, code, message):
        super().__init__('%s:%s' % (adapter, code))
        self.adapter, self.code, self.message = adapter, code, message


def _truthy(value):
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _flag(adapter):
    return 'GT_ADAPTER_%s' % adapter.upper()


def robots_allows(text, path, agent='*'):
    """True when robots.txt lets `agent` fetch `path` (longest match wins, Allow wins a tie; * and $ patterns). A group
    for the exact agent replaces the * group; no matching group means allowed."""
    groups, current, seen_rule = [], None, False
    for raw in (text or '').splitlines():
        line = raw.split('#', 1)[0].strip()
        if ':' not in line:
            continue
        field, value = (x.strip() for x in line.split(':', 1))
        field = field.lower()
        if field == 'user-agent':
            if current is None or seen_rule:
                current, seen_rule = {'agents': [], 'rules': []}, False
                groups.append(current)
            current['agents'].append(value.lower())
        elif field in ('allow', 'disallow') and current is not None:
            seen_rule = True
            if value:
                current['rules'].append((field == 'allow', value))
    agent = agent.lower()
    chosen = [g for g in groups if agent != '*' and agent in g['agents']] or [g for g in groups if '*' in g['agents']]
    best = None
    for group in chosen:
        for allow, pattern in group['rules']:
            regex = '^' + re.escape(pattern).replace(r'\*', '.*')
            if regex.endswith(r'\$'):
                regex = regex[:-2] + '$'
            if re.match(regex, path):
                key = (len(pattern), allow)
                if best is None or key > best:
                    best = key
    return True if best is None else best[1]


def classify_response(status, body):
    """OK, or the block that must stop the run: RATE_LIMITED (429), CAPTCHA (a /sorry/ or "unusual traffic" page),
    BLOCKED (403), AUTH_REQUIRED (401 or a sign-in page); ERROR for anything else that failed."""
    text = (body or '')[:20000].lower() if isinstance(body, str) else ''
    if status == 429:
        return 'RATE_LIMITED'
    if '/sorry/' in text or 'unusual traffic' in text or 'captcha' in text:
        return 'CAPTCHA'
    if status == 403:
        return 'BLOCKED'
    if status == 401 or 'accounts.google.com/signin' in text or 'servicelogin' in text:
        return 'AUTH_REQUIRED'
    return 'OK' if status == 200 else 'ERROR'


def _policy(adapter, environ):
    entry = ADAPTERS[adapter]
    try:
        return source_policy.status(entry['policy'], environ), source_policy.SOURCES[entry['policy']].get('evidence', '')
    except KeyError:
        return 'UNKNOWN', '정책 항목 없음'


def authorize(store, adapter, environ=None, robots_text=None, now=None):
    """Raise AdapterRefused unless the adapter may send one request now (see the module docstring). Returns its entry."""
    env = os.environ if environ is None else environ
    entry = ADAPTERS.get(adapter)
    if entry is None:
        raise AdapterRefused(adapter, 'UNKNOWN', '등록되지 않은 어댑터')
    status, evidence = _policy(adapter, env)
    if status != 'ACTIVE':
        raise AdapterRefused(adapter, 'POLICY_' + status, evidence)
    if not entry['automated']:
        return entry
    if not _truthy(env.get(_flag(adapter))):
        raise AdapterRefused(adapter, 'DISABLED', '운영자 스위치 %s가 꺼져 있습니다.' % _flag(adapter))
    if not entry['implemented']:
        raise AdapterRefused(adapter, 'NOT_IMPLEMENTED', '요청 구현이 없습니다(승인 후 별도 검토로 추가).')
    state = store.adapter_state(adapter) if store is not None else None
    if state and state['circuit'] == 'OPEN':
        raise AdapterRefused(adapter, 'CIRCUIT_OPEN', '차단·한도 초과 뒤 열린 회로입니다. 관리자가 확인 후 닫아야 합니다: %s' % (state.get('reason') or ''))
    limit = int(env.get('GT_DAILY_REQUESTS') or 0)
    today = (now or datetime.now(timezone.utc)).date().isoformat()
    used = state['requests_today'] if state and state['request_day'] == today else 0
    if used >= limit:
        raise AdapterRefused(adapter, 'BUDGET', '오늘 요청 한도(%d)를 다 썼거나 한도가 정해지지 않았습니다.' % limit)
    if entry['host']:
        if robots_text is None or not robots_allows(robots_text, entry['path']):
            raise AdapterRefused(adapter, 'ROBOTS_DISALLOWED', '%s robots.txt가 %s를 허용하지 않습니다.' % (entry['host'], entry['path']))
    return entry


def statuses(store, environ=None, now=None):
    """Every adapter for the admin screen. `connected` is True only when authorize() would let a request through, so an
    adapter without permission is never shown as connected."""
    env = os.environ if environ is None else environ
    states = {s['adapter']: s for s in (store.adapter_states() if store is not None else [])}
    out = []
    for code, entry in ADAPTERS.items():
        status, evidence = _policy(code, env)
        try:
            authorize(store, code, env, robots_text=None if entry['host'] else '', now=now)
            refusal = None
        except AdapterRefused as exc:
            refusal = {'code': exc.code, 'message': exc.message}
        state = states.get(code)
        out.append({'adapter': code, 'name': entry['name'], 'method': entry['method'], 'policy_source': entry['policy'],
                    'policy_status': status, 'policy_evidence': evidence, 'automated': entry['automated'],
                    'switch': _flag(code) if entry['automated'] else None,
                    'switch_on': _truthy(env.get(_flag(code))) if entry['automated'] else None,
                    'implemented': entry['implemented'], 'needs': entry.get('needs'),
                    'circuit': state['circuit'] if state else 'CLOSED', 'circuit_reason': state['reason'] if state else None,
                    'circuit_opened_at': state['opened_at'] if state else None,
                    'requests_today': state['requests_today'] if state else 0,
                    'connected': refusal is None and entry['automated'],
                    'usable': refusal is None, 'refusal': refusal})
    return out


def usable_automated(store, environ=None, robots=None, now=None):
    """The automated adapters that pass the gate now (robots: {host: robots.txt text} fetched by the caller for this run)."""
    out = []
    for code, entry in ADAPTERS.items():
        if not entry['automated']:
            continue
        try:
            authorize(store, code, environ, robots_text=(robots or {}).get(entry['host']) if entry['host'] else '', now=now)
            out.append(code)
        except AdapterRefused:
            continue
    return out
