"""NAVER news, blog and cafe search as an on-demand, independent check of a review candidate (admin button). Nothing stored.

Why not a discovery feed: the NAVER API HUB terms (7.3③) forbid storing (caching included), reprocessing or redistributing
results beyond what the API allows, and the search terms (2.1) require results to be shown independently and unaltered.
Mining food names out of article and blog text and keeping them would be exactly that, so it is not done. What is done:
when an admin reviews a candidate, one news, one blog and one cafe request return the API's own total counts and the first few
results, shown as returned (title, link, date) next to the candidate, then dropped. Only the day's request count is kept
(date + number) to hold the daily budget.
"""
import html
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

BASE = 'https://naverapihub.apigw.ntruss.com/search/v1/'
KINDS = ('news', 'blog', 'cafearticle')  # cafe added 2026-12-02 (verified HTTP 200 with the existing application)
SEARCH_WHERE = {'news': 'news', 'blog': 'blog', 'cafearticle': 'article'}
KST = timezone(timedelta(hours=9))
TAGS = re.compile(r'<[^>]+>')


class NaverSearchError(Exception):
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def _plain(text):
    """The API marks matches with <b>; showing the text unchanged means removing that markup only."""
    return html.unescape(TAGS.sub('', str(text or '')))


class NaverSearchCheck:
    def __init__(self, config, ledger_path, daily_limit=100, opener=None, clock=time.time):
        self.config, self.ledger, self.daily_limit, self.clock = config, Path(ledger_path), daily_limit, clock
        self.opener = opener or build_opener(ProxyHandler({}))
        self.lock = threading.Lock()

    def _today(self):
        return datetime.fromtimestamp(self.clock(), KST).date().isoformat()

    def _reserve(self, n):
        with self.lock:
            try:
                data = json.loads(self.ledger.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                data = {}
            used = data.get('count', 0) if data.get('day') == self._today() else 0
            if used + n > self.daily_limit:
                raise NaverSearchError('budget')
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            self.ledger.write_text(json.dumps({'day': self._today(), 'count': used + n}), encoding='utf-8')
            return used + n

    def check(self, name, display=3):
        name = str(name or '').strip()
        if not 1 <= len(name) <= 60:
            raise NaverSearchError('validation')
        if not self.config.configured:
            raise NaverSearchError('not_configured')
        used = self._reserve(len(KINDS))
        out = {'name': name, 'queried_at': datetime.fromtimestamp(self.clock(), timezone.utc).replace(microsecond=0).isoformat(),
               'stored': False, 'budget': {'daily_limit': self.daily_limit, 'used_today': used}, 'results': {},
               'note': 'NAVER 검색 결과를 그대로 보여주며 저장하지 않습니다. 건수는 NAVER가 준 검색 결과 수이며 관심도·판매량이 아닙니다.'}
        for kind in KINDS:
            url = BASE + kind + '?' + urlencode({'query': name, 'display': display, 'sort': 'date'})
            request = Request(url, headers={'X-NCP-APIGW-API-KEY-ID': self.config.client_id, 'X-NCP-APIGW-API-KEY': self.config.client_secret})
            try:
                with self.opener.open(request, timeout=self.config.timeout) as response:
                    body = json.loads(response.read())
            except HTTPError as e:
                raise NaverSearchError('authentication' if e.code in (401, 403) else 'rate_limit' if e.code == 429 else 'upstream') from None
            except (URLError, OSError, ValueError):
                raise NaverSearchError('network') from None
            items = body.get('items') or []
            out['results'][kind] = {
                'total': body.get('total'),
                'items': [{'title': _plain(i.get('title')), 'link': i.get('link') or i.get('originallink'),
                           'date': i.get('pubDate') or i.get('postdate'), 'source': _plain(i.get('bloggername') or i.get('cafename')) or None}
                          for i in items[:display]],
                'search_url': 'https://search.naver.com/search.naver?' + urlencode({'where': SEARCH_WHERE[kind], 'query': name})}
        return out
