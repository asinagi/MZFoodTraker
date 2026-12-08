"""TREND-UPGRADE-1: official RSS feeds of Korean food / restaurant trade papers as a discovery source.

Only what source_policy allows is stored: title (for its 30-day retention window, admin use only), link, publication time,
byline/outlet. The description (article lead) is parsed for nothing and never stored. One honest User-Agent, the policy's
interval and daily request ceiling, no retry storm: a failure is recorded and the next interval tries again.

Duplicates: the same link is one document; the same or near-same title across outlets (wire copies, press releases) is one
cluster, so a release copied by five papers counts as one independent mention. Promotional items are flagged (promo=1)
and never count as an independent outlet.
"""
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

from . import source_policy
from .trend_store import digest, new_id

KST = timezone(timedelta(hours=9))
USER_AGENT = 'MZFoodTraker/1.0 (food trend research; RSS reader; +https://34-64-236-178.sslip.io)'
MAX_BYTES = 2 * 1024 * 1024
PROMO = re.compile(r'\[(?:광고|AD|보도자료|이벤트|프로모션|협찬|PR)\]|할인\s*이벤트|증정\s*이벤트|프로모션|쿠폰|\d+\s*%\s*할인|출시\s*기념\s*(?:할인|이벤트)', re.I)
PROMO_AUTHORS = ('보도자료', '홍보', '광고')
BRACKET_TAGS = re.compile(r'^\s*(?:\[[^\]]{1,20}\]\s*)+')


class FetchError(Exception):
    def __init__(self, kind, status=None):
        super().__init__(kind)
        self.kind, self.status = kind, status


def http_get(url, timeout=20, headers=None):
    request = Request(url, headers=dict({'User-Agent': USER_AGENT, 'Accept': 'application/rss+xml, application/xml;q=0.9, */*;q=0.5'},
                                        **(headers or {})))
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError('too_large', response.status)
            return response.status, body, dict(response.headers)
    except HTTPError as exc:
        if exc.code == 304:
            return 304, b'', dict(exc.headers or {})
        raise FetchError('rate_limited' if exc.code == 429 else 'blocked' if exc.code in (401, 403) else 'http_error', exc.code) from None
    except (URLError, TimeoutError, OSError) as exc:
        raise FetchError('network_' + type(getattr(exc, 'reason', exc)).__name__.lower()[:40]) from None


def parse_time(text):
    """RSS pubDate: RFC 822, ISO, or the Korean CMS form '2026-12-07 13:34:00' (no zone: the paper's local time, KST)."""
    text = (text or '').strip()
    if not text:
        return None
    from email.utils import parsedate_to_datetime
    try:
        moment = parsedate_to_datetime(text)
        return moment if moment.tzinfo else moment.replace(tzinfo=KST)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
        return moment if moment.tzinfo else moment.replace(tzinfo=KST)
    except ValueError:
        return None


def canonical_link(url):
    parts = urlsplit((url or '').strip())
    host = parts.netloc.lower()
    host = host[4:] if host.startswith('www.') else host
    keep = sorted((k, v) for k, v in parse_qsl(parts.query) if k.lower() not in ('utm_source', 'utm_medium', 'utm_campaign', 'from'))
    return '%s%s%s' % (host, parts.path, ('?' + urlencode(keep)) if keep else '')


def normalize_title(title):
    text = unicodedata.normalize('NFC', title or '')
    text = BRACKET_TAGS.sub('', text)
    text = re.sub(r'[\W_]+', '', text)
    return text.casefold()


def bigrams(text):
    return {text[i:i + 2] for i in range(len(text) - 1)} if len(text) > 1 else {text}


def similar(a, b, threshold=0.8):
    x, y = bigrams(a), bigrams(b)
    return bool(x and y) and len(x & y) / len(x | y) >= threshold


def parse(raw):
    """RSS 2.0 items -> [{title, link, published_at, author}]; description is deliberately not read."""
    root = ET.fromstring(raw)
    items = []
    for item in root.iter('item'):
        def text(tag):
            node = item.find(tag)
            return (node.text or '').strip() if node is not None and node.text else ''
        title, link = text('title'), text('link')
        if not title or not link:
            continue
        items.append({'title': unicodedata.normalize('NFC', re.sub(r'\s+', ' ', title)), 'link': link,
                      'published_at': parse_time(text('pubDate')), 'author': text('author') or None})
    return items


def is_promo(title, author):
    return bool(PROMO.search(title or '')) or any(w in (author or '') for w in PROMO_AUTHORS)


class PressCollector:
    """Fetches the ACTIVE press feeds when due and stores document metadata in tr_documents / tr_runs."""

    def __init__(self, store, fetch=http_get, environ=None):
        self.store, self.fetch, self.environ = store, fetch, environ
        self.validators = {}  # (source, feed) -> conditional-request headers seen last

    def sources(self):
        return [s for s, e in source_policy.SOURCES.items() if s.startswith('press_') and e.get('feeds')]

    def _last_run(self, t, source, feed):
        return t.one("SELECT * FROM tr_runs WHERE source_code=:b_s AND feed_code=:b_f AND status IN ('SUCCEEDED','NOT_MODIFIED','FAILED','BLOCKED') "
                     "ORDER BY started_at DESC" + t.limit(1), {'b_s': source, 'b_f': feed}, 'tr_runs')

    def _requests_today(self, t, source, now):
        day_start = now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
        return t.scalar('SELECT COALESCE(SUM(requests),0) n FROM tr_runs WHERE source_code=:b_s AND started_at>=:b_d',
                        {'b_s': source, 'b_d': day_start}) or 0

    def due(self, now=None):
        now = now or self.store.now()
        out = []
        with self.store.tx() as t:
            for source in self.sources():
                entry = source_policy.SOURCES[source]
                if not source_policy.allowed(source, 'fetch', self.environ):
                    continue
                for feed in entry['feeds']:
                    last = self._last_run(t, source, feed)
                    if last is None or (now - last['started_at']).total_seconds() >= entry['interval_seconds'] - 60:
                        out.append((source, feed))
        return out

    def collect(self, source, feed, now=None):
        """One fetch of one feed. Returns the run summary; never raises for a remote failure."""
        entry = source_policy.require(source, 'fetch', self.environ)
        now = now or self.store.now()
        run_id = new_id('TRRUN')
        with self.store.tx() as t:
            if self._requests_today(t, source, now) >= entry['daily_requests']:
                t.insert('tr_runs', dict(run_id=run_id, source_code=source, feed_code=feed, started_at=now, finished_at=now,
                                         status='SKIPPED_BUDGET', http_status=None, items=0, new_docs=0, known_docs=0, error_kind='daily_budget',
                                         gap_possible=0, requests=0))
                return {'run_id': run_id, 'status': 'SKIPPED_BUDGET'}
            t.insert('tr_runs', dict(run_id=run_id, source_code=source, feed_code=feed, started_at=now, finished_at=None, status='RUNNING',
                                     http_status=None, items=0, new_docs=0, known_docs=0, error_kind=None, gap_possible=0, requests=1))
        try:
            status, body, headers = self.fetch(entry['feeds'][feed], headers=self.validators.get((source, feed)))
        except FetchError as exc:
            final = 'BLOCKED' if exc.kind in ('rate_limited', 'blocked') else 'FAILED'
            with self.store.tx() as t:
                t.execute('UPDATE tr_runs SET status=:b_st, finished_at=:b_f, http_status=:b_h, error_kind=:b_e WHERE run_id=:b_r',
                          {'b_st': final, 'b_f': self.store.now(), 'b_h': exc.status, 'b_e': exc.kind, 'b_r': run_id})
            return {'run_id': run_id, 'status': final, 'error_kind': exc.kind, 'http_status': exc.status}
        validators = {k: headers[h] for k, h in (('If-None-Match', 'ETag'), ('If-Modified-Since', 'Last-Modified')) if headers.get(h)}
        if validators:
            self.validators[(source, feed)] = validators
        if status == 304:
            with self.store.tx() as t:
                t.execute("UPDATE tr_runs SET status='NOT_MODIFIED', finished_at=:b_f, http_status=304 WHERE run_id=:b_r",
                          {'b_f': self.store.now(), 'b_r': run_id})
            return {'run_id': run_id, 'status': 'NOT_MODIFIED'}
        try:
            items = parse(body)
        except ET.ParseError:
            with self.store.tx() as t:
                t.execute("UPDATE tr_runs SET status='FAILED', finished_at=:b_f, http_status=:b_h, error_kind='parse_error' WHERE run_id=:b_r",
                          {'b_f': self.store.now(), 'b_h': status, 'b_r': run_id})
            return {'run_id': run_id, 'status': 'FAILED', 'error_kind': 'parse_error'}
        new, known = self.store_items(source, feed, items, now)
        with self.store.tx() as t:
            had_previous = t.scalar("SELECT count(*) n FROM tr_runs WHERE source_code=:b_s AND feed_code=:b_f AND status IN ('SUCCEEDED','NOT_MODIFIED') "
                                    "AND run_id<>:b_r", {'b_s': source, 'b_f': feed, 'b_r': run_id})
            gap = 1 if had_previous and items and known == 0 else 0  # every item new: older ones may have scrolled out unseen
            t.execute("UPDATE tr_runs SET status='SUCCEEDED', finished_at=:b_f, http_status=:b_h, items=:b_i, new_docs=:b_n, known_docs=:b_k, "
                      "gap_possible=:b_g WHERE run_id=:b_r", {'b_f': self.store.now(), 'b_h': status, 'b_i': len(items), 'b_n': new,
                                                              'b_k': known, 'b_g': gap, 'b_r': run_id})
        return {'run_id': run_id, 'status': 'SUCCEEDED', 'items': len(items), 'new_docs': new, 'known_docs': known, 'gap_possible': bool(gap)}

    def store_items(self, source, feed, items, now):
        entry = source_policy.SOURCES[source]
        retention = timedelta(days=entry.get('title_retention_days', 30))
        new = known = 0
        with self.store.tx() as t:
            recent = t.rows("SELECT doc_id, title_hash, cluster_id, title, published_at FROM tr_documents WHERE collected_at>=:b_c",
                            {'b_c': now - timedelta(days=7)}, 'tr_documents')
            for item in items:
                doc_id = digest(source, canonical_link(item['link']))
                existing = t.one('SELECT doc_id FROM tr_documents WHERE doc_id=:b_d', {'b_d': doc_id})
                if existing:
                    known += 1
                    t.execute('UPDATE tr_documents SET last_seen_at=:b_n WHERE doc_id=:b_d', {'b_n': now, 'b_d': doc_id})
                    continue
                norm = normalize_title(item['title'])
                title_hash = digest(norm)
                cluster = next((r['cluster_id'] for r in recent if r['title_hash'] == title_hash), None)
                if cluster is None:
                    cluster = next((r['cluster_id'] for r in recent if r['title'] and similar(norm, normalize_title(r['title']))), None)
                published = item['published_at']
                row = dict(doc_id=doc_id, source_code=source, feed_code=feed, url=item['link'][:512], title=item['title'][:1000],
                           title_hash=title_hash, cluster_id=cluster or doc_id, outlet=(item['author'] or entry['name'])[:1000],
                           published_at=published, collected_at=now, last_seen_at=now, query_group=None,
                           policy_version=source_policy.POLICY_VERSION, title_expires_at=now + retention, title_purged_at=None,
                           status='DUPLICATE' if cluster else 'ACTIVE',
                           promo=1 if entry.get('owned_media') or is_promo(item['title'], item['author']) else 0,
                           extraction_version=None, extracted_at=None)
                if t.insert_ignore('tr_documents', row):
                    new += 1
                    recent.append({'doc_id': doc_id, 'title_hash': title_hash, 'cluster_id': row['cluster_id'], 'title': row['title'],
                                   'published_at': published})
                else:
                    known += 1
        return new, known

    def purge_titles(self, now=None):
        """Retention: titles past their window are cleared; link, time, outlet and the extracted evidence stay."""
        now = now or self.store.now()
        with self.store.tx() as t:
            cursor = t.execute('UPDATE tr_documents SET title=NULL, title_purged_at=:b_n WHERE title IS NOT NULL AND title_expires_at<=:b_n',
                               {'b_n': now})
            return cursor.rowcount


def observed_days(store, source, start_day, end_day):
    """{KST day: 'COMPLETE'|'PARTIAL'} for days the source's feeds were read; a missing day is NOT observed (never zero).

    A day counts as observed when a successful run happened that day or within the next 24 h (the feed still lists the
    day's items) and an earlier successful run exists (so the window reaches back). A possible gap makes it PARTIAL."""
    start = datetime.combine(start_day, datetime.min.time(), KST) - timedelta(days=1)
    end = datetime.combine(end_day, datetime.min.time(), KST) + timedelta(days=2)
    with store.tx() as t:
        runs = t.rows("SELECT started_at, status, gap_possible FROM tr_runs WHERE source_code=:b_s AND started_at>=:b_a AND started_at<:b_b "
                      "AND status IN ('SUCCEEDED','NOT_MODIFIED') ORDER BY started_at", {'b_s': source, 'b_a': start, 'b_b': end}, 'tr_runs')
        first = t.scalar("SELECT min(started_at) m FROM tr_runs WHERE source_code=:b_s AND status IN ('SUCCEEDED','NOT_MODIFIED')", {'b_s': source})
    if not runs or first is None:
        return {}
    first = first if isinstance(first, datetime) else datetime.fromisoformat(str(first))
    first = first if first.tzinfo else first.replace(tzinfo=timezone.utc)
    out = {}
    day = start_day
    while day <= end_day:
        day_start = datetime.combine(day, datetime.min.time(), KST)
        day_end = day_start + timedelta(days=1)
        covering = [r for r in runs if day_start <= r['started_at'] < day_end + timedelta(hours=24)]
        if covering and first < day_end:
            out[day] = 'PARTIAL' if any(r['gap_possible'] for r in covering) or first > day_start else 'COMPLETE'
        day += timedelta(days=1)
    return out
