"""TREND-UPGRADE-1 Discovery pipeline: from allowed documents to reviewed-candidate proposals, without naming foods first.

  1. documents   press RSS titles (tr_documents), Google Trends RSS keywords + news titles already stored by the existing
                 collector, Instagram co-hashtags inside the 30-day caption window, 식품안전나라 new-report names (files the
                 core runtime writes once a day). Each source is checked against source_policy before use.
  2. extraction  term_extract (Kiwi + rules); every name found is one tr_evidence row (term, signal), idempotent.
  3. judgement   food_judge: class + food confidence + relation to approved foods (never merged here).
  4. scoring     Discovery Score (trend_scoring.discovery_score) from food confidence, observed mention growth, independent
                 evidence, recency and novelty; a source's unobserved baseline is unknown, never zero.
  5. states      the rule side of the candidate state machine (DISCOVERED -> NLP_FILTERED, REJECTED by rule, MERGED with an
                 approved name, DORMANT / REACTIVATED by evidence age); trend_pipeline owns the LLM check, provisional tracking,
                 the quantitative gates and the approval decision. Nothing is approved here.
"""
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import food_judge, semantic_refine, simple_trend, source_policy
from .candidate_filter import prefilter, queue_priority
from . import food_lexicon as lex
from .term_extract import EXTRACTOR_VERSION, Extractor, flat, hashtag_terms
from .trend_settings import TrendSettings
from .trend_store import digest, new_id

KST = timezone(timedelta(hours=9))
FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'UNCERTAIN')
# trend-v2.2 (2026-12-15): a food brand or a food store is a candidate subject too (its class is metadata); only names that are
# no food subject at all (GENERAL_KEYWORD incl. platforms, PERSON, NON_FOOD) are rejected by rule
SUBJECT_CLASSES = FOODISH + ('BRAND', 'RESTAURANT')
ACTIVE_STATES = ('DISCOVERED', 'VALIDATING', 'WATCHLIST', 'REACTIVATED')
DOC_SOURCES = source_policy.PRESS_SOURCES + ('google_trends_rss',)


def kst_day(moment):
    return moment.astimezone(KST).date()


PROBE_KEY = 'probe:'   # a candidate probe in found_by and the instagram_by_food coverage (round 4)
OK_JOB_STATES = ('SUCCEEDED', 'LIMITED', 'PARTIAL')


def _limited(job):
    return job['status'] == 'LIMITED' or job.get('result_coverage') == 'LIMITED'


def read_spans(jobs, oldest):
    """The merged time spans the successful searches really read, oldest first: a search reads the 24 hours before it
    (Instagram's recent media), a search stopped by the page cap (LIMITED) only back to the oldest post it returned
    (nothing, when that is not known)."""
    spans = []
    for j in jobs:
        at = _aware(j['observed_at']) or _aware(j['finished_at'])
        if j['status'] not in OK_JOB_STATES or at is None:
            continue
        lo = at - timedelta(hours=24)
        if _limited(j):
            first = (oldest or {}).get(j['job_id'])
            lo = max(lo, _aware(first)) if first is not None else at
        spans.append([min(lo, at), at])
    merged = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return merged


def probe_stats(jobs, lookups, posts, selected, now, oldest=None):
    """stats_json of one probe: its searches since it was selected and its own posts by publication time (KST days). A day
    is complete only when the spans the searches really read (read_spans: a page-capped search reads back to its oldest
    returned post, not the full 24 hours) cover all of it, so a day the first search read only in part -- its count a lower
    bound -- never enters the growth. `oldest` is {job_id: publication time of the oldest post the search returned}."""
    ok = sorted((_aware(j['observed_at']) or _aware(j['finished_at'])) for j in jobs
                if j['status'] in OK_JOB_STATES and (_aware(j['observed_at']) or _aware(j['finished_at'])))
    found = not_found = 0
    for calls in lookups.values():
        got = [c for c in calls if c['status'] == 'SUCCEEDED']
        if got and any((c['returned_count'] or 0) > 0 for c in got):
            found += 1
        elif got:
            not_found += 1
    days = defaultdict(int)
    for at in posts.values():
        if at and now - at <= timedelta(days=8):
            days[kst_day(at).isoformat()] += 1
    complete = []
    spans = read_spans(jobs, oldest)
    for d in range(8, 0, -1):
        day = kst_day(now) - timedelta(days=d)
        start = datetime.combine(day, datetime.min.time(), KST)
        end = start + timedelta(days=1)
        if any(lo <= start and end <= hi for lo, hi in spans):
            complete.append(day.isoformat())
    within = lambda h: sum(1 for at in posts.values() if at and now - at <= timedelta(hours=h))  # noqa: E731
    return {'version': 'probe-v1', 'runs_ok': len(ok), 'runs_failed': sum(1 for j in jobs if j['status'] in ('FAILED', 'BLOCKED')),
            'runs_waiting': sum(1 for j in jobs if j['status'] not in OK_JOB_STATES + ('FAILED', 'BLOCKED', 'CANCELLED')),
            'first_run_at': ok[0].isoformat() if ok else None, 'last_run_at': ok[-1].isoformat() if ok else None,
            'observed_hours': round((now - ok[0]).total_seconds() / 3600, 1) if ok else 0,
            'hashtag_found': bool(found), 'not_found_runs': not_found,
            'limited_runs': sum(1 for j in jobs if _limited(j)),
            'posts_24h': within(24), 'posts_72h': within(72), 'posts_7d': within(168), 'posts_total': len(posts),
            'posts_by_day': dict(days), 'complete_days': complete, 'selected_at': _aware(selected).isoformat()}


def _json(value):
    if hasattr(value, 'read'):
        value = value.read()
    return json.loads(value) if isinstance(value, str) else (value or {})


def _aware(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace('Z', '+00:00'))
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def since_coverage(coverage, since):
    """The reads of a _coverage() result at or after `since` (what _coverage(now, days) returns for a shorter span)."""
    out = {src: [r for r in runs if r[0] >= since] for src, runs in coverage.items() if src != 'instagram_by_food'}
    out = {src: runs for src, runs in out.items() if runs}
    out['instagram_by_food'] = {f: kept for f, kept in ((f, [r for r in runs if r[0] >= since])
                                                        for f, runs in coverage.get('instagram_by_food', {}).items()) if kept}
    return out


def entity_merge(aggregates, members):
    """The aggregate of one food entity (semantic-rules-v2): the evidence of all its names, each mention counted once (a
    document naming the entity two ways is one mention; its earliest observation), Instagram searches that found any of
    them, the semantic rows of all of them. Momentum and popularity are then computed again from these combined
    observations, never averaged over the names (request §1 of the defect round)."""
    have = [aggregates[m] for m in members if m in aggregates]
    if len(have) == 1:
        return have[0]
    first = {}
    for a in have:
        for src, at, key, promo in a['events']:
            k = (src, key)
            if k not in first or at < first[k][1]:
                first[k] = (src, at, key, promo)
    out = dict(have[0])
    out['events'] = sorted(first.values(), key=lambda e: (e[1], e[0], str(e[2])))
    out['found_by'] = set().union(*(a.get('found_by') or set() for a in have))
    out['srows'] = [r for a in have for r in a.get('srows') or ()]
    out['probe_keys'] = set().union(*(a.get('probe_keys') or set() for a in have))
    return out


def constant_scope(agg):
    """The aggregate as the collection that ran alike before and after: the candidate probes' searches left out of found_by
    (their posts are left out of the mentions by the caller, through probe_keys)."""
    if not agg:
        return agg
    return dict(agg, found_by={f for f in agg.get('found_by') or () if not str(f).startswith(PROBE_KEY)})


RELEVANCE_ORDER = {True: 2, None: 1, False: 0}


def strongest(relevances):
    """The entity's food relevance: its strongest member's (food over unknown over not food); None when none is known."""
    got = [r for r in relevances if r]
    return max(got, key=lambda r: RELEVANCE_ORDER.get(r.get('relevant'), 0)) if got else None


def term_info(term, a, extractor=None):
    """What the judge, the filter and the scores read about one term (its aggregate `a` may be None)."""
    info = {'normalized': term['normalized_form'], 'surface': term['surface_form'], 'head': lex.dish_head(term['normalized_form']),
            'docs': len(a['docs']) if a else 0, 'clusters': len(a['clusters']) if a else 0, 'sources': sorted(a['sources']) if a else [],
            'outlets': len(a['outlets']) if a else 0, 'quoted_docs': a['quoted_docs'] if a else 0,
            'contexts': dict(a['contexts']) if a else {}, 'brands': sorted(a['brands']) if a else [], 'promo_docs': a['promo_docs'] if a else 0,
            'parts_only': bool(a) and a['mentions'] > 0 and a['parts'] == a['mentions'], 'proper_noun': bool(a and a['proper_noun'])}
    if extractor is not None and a and len(term['normalized_form']) <= 4:
        info['rare_word'] = bool(extractor.rare_word(term['surface_form']))
    return info


class CoreView:
    """Read-only view of the reviewed registry the judge needs (approved names, rejections, candidates, lexicon)."""

    def __init__(self, store):
        with store.tx() as t:
            foods = {r['food_id']: r['canonical_name'] for r in t.rows("SELECT food_id, canonical_name FROM food_entities WHERE status='ACTIVE'")}
            self.known = {flat(n): fid for fid, n in foods.items()}
            for r in t.rows("SELECT food_id, normalized_form FROM food_aliases WHERE status='ACTIVE'"):
                if r['food_id'] in foods:
                    self.known.setdefault(flat(r['normalized_form']), r['food_id'])
            self.names = foods
            self.candidates = {}
            for r in t.rows('SELECT candidate_id, normalized_form, status, source_code, resolved_food_id FROM food_candidates'):
                self.candidates.setdefault(flat(r['normalized_form']), []).append(r)
            self.rejected = {k for k, rows in self.candidates.items() if any(r['status'] == 'REJECTED' for r in rows)}
            best = {}
            for r in t.rows('SELECT normalized_form, category, lexicon_source FROM tr_lexicon'):
                rank = lex.lexicon_rank(r['lexicon_source'], r['category'])
                if r['normalized_form'] not in best or rank < best[r['normalized_form']][0]:
                    best[r['normalized_form']] = (rank, r['category'])
            self.lexicon = {k: v[1] for k, v in best.items()}


class DiscoveryEngine:
    def __init__(self, store, extractor=None, environ=None, report_dir=None, settings=None):
        self.store, self.environ = store, environ
        self.extractor = extractor
        self.report_dir = Path(report_dir) if report_dir else None
        self.settings = settings or TrendSettings(store)

    def _extractor(self, view):
        if self.extractor is None:
            self.extractor = Extractor(view.names.values())
        else:
            for name in view.names.values():
                self.extractor.add_word(name)
        return self.extractor

    # 1-2. documents -> evidence

    def _term(self, t, norm, surface, now):
        row = t.one('SELECT term_id, state, last_seen_at FROM tr_terms WHERE normalized_form=:b_n', {'b_n': norm}, 'tr_terms')
        if row:
            return row['term_id'], False
        term_id = new_id('TERM')
        t.insert('tr_terms', dict(term_id=term_id, normalized_form=norm, surface_form=surface[:1000], first_seen_at=now, last_seen_at=now,
                                  term_class='UNCERTAIN', food_confidence=0.0, class_reasons_json=[], state='DISCOVERED', state_changed_at=now,
                                  food_id=None, candidate_id=None, merged_into=None, alias_of_food_id=None, discovery_score=None,
                                  discovery_parts_json=None, evidence_confidence='INSUFFICIENT', classifier_version=food_judge.JUDGE_VERSION,
                                  revision=1, updated_at=now, llm_judgement_id=None, llm_input_hash=None, llm_entity_type=None,
                                  llm_food_confidence=None, canonical_name=None, category=None, trend_context=None, ad_risk=None, llm_attempts=0,
                                  next_review_at=None, provisional_since=None, gates_json=None, override_json=None))
        self.store.event(t, 'TERM', term_id, 'DISCOVERED', 'discovery', '새 이름 발견', to_state='DISCOVERED', details={'name': surface})
        return term_id, True

    def _evidence(self, t, cand, ctx, *, source, kind, signal, observed, now, doc=None, outlet=None, expires=None):
        term_id, created = self._term(t, cand['normalized'], cand['surface'], now)
        context = {'head': cand['head'], 'quoted': cand['quoted'], 'brands': sorted(set(cand['brands']) | set(ctx.get('brands', []))),
                   'part_of': cand['part_of'], 'food_words': ctx.get('food_words', []), 'trend_words': ctx.get('trend_words', []),
                   'person_cue': ctx.get('person_cue', False), 'product_cue': any(w in (ctx.get('raw') or '') for w in food_judge.PRODUCT_CUES),
                   'proper_noun': cand.get('proper_noun', False), 'promo': bool(doc and doc.get('promo'))}
        context.update(ctx.get('extra') or {})
        inserted = t.insert_ignore('tr_evidence', dict(
            evidence_id=digest(term_id, signal), term_id=term_id, source_code=source, evidence_kind=kind, doc_id=doc['doc_id'] if doc else None,
            cluster_id=doc['cluster_id'] if doc else None, signal_key=signal[:512], observed_at=observed, collected_at=now,
            outlet=(outlet or '')[:1000] or None, context_json=context, extractor=(self.extractor.engine if self.extractor else 'none') + ':' +
            EXTRACTOR_VERSION, status='ACTIVE', expires_at=expires))
        if inserted:
            t.execute('UPDATE tr_terms SET last_seen_at=:b_n WHERE term_id=:b_t AND last_seen_at<:b_n', {'b_n': observed, 'b_t': term_id})
        return inserted, created

    def _extract_text(self, extractor, text):
        found = extractor.extract(text)
        proper = set()
        if extractor.kiwi is not None:
            proper = {flat(tok.form) for tok in extractor.kiwi.tokenize(text) if tok.tag == 'NNP'}
        for cand in found:
            cand['proper_noun'] = cand['normalized'] in proper and not cand['known']
        ctx = extractor.context(text)
        ctx['raw'] = text
        return found, ctx

    def ingest_documents(self, view, now, limit=500):
        """Titles of press documents not yet read (and still inside their title window)."""
        extractor = self._extractor(view)
        counts = defaultdict(int)
        with self.store.tx() as t:
            docs = t.rows('SELECT * FROM tr_documents WHERE extracted_at IS NULL AND title IS NOT NULL ORDER BY collected_at' + t.limit(limit),
                          table='tr_documents')
        for doc in docs:
            if not source_policy.allowed(doc['source_code'], 'extract_terms', self.environ):
                continue
            found, ctx = self._extract_text(extractor, doc['title'])
            with self.store.tx() as t:
                for cand in found:
                    inserted, created = self._evidence(t, cand, ctx, source=doc['source_code'], kind='TITLE_MENTION',
                                                       signal='doc:' + doc['doc_id'], observed=doc['published_at'] or doc['collected_at'],
                                                       now=now, doc=doc, outlet=doc['outlet'])
                    counts['evidence'] += inserted
                    counts['new_terms'] += created
                t.execute('UPDATE tr_documents SET extracted_at=:b_n, extraction_version=:b_v WHERE doc_id=:b_d',
                          {'b_n': now, 'b_v': extractor.engine + ':' + EXTRACTOR_VERSION, 'b_d': doc['doc_id']})
            counts['documents'] += 1
        return dict(counts)

    def ingest_google_trends_rss(self, view, now, days=30):
        """Keywords and news titles the existing RSS collector stored (no new request). News items become tr_documents
        (title kept 30 days like the press feeds; the existing rows keep their own policy)."""
        if not source_policy.allowed('google_trends_rss', 'extract_terms', self.environ):
            return {'skipped': 'policy'}
        from .press_rss import canonical_link, normalize_title
        extractor = self._extractor(view)
        counts = defaultdict(int)
        with self.store.tx() as t:
            rows = t.rows("SELECT c.item_key, c.content_json, c.captured_at, s.published_at FROM source_contents c JOIN source_items s "
                          "ON s.item_key=c.item_key WHERE c.source_code='google_trends_rss' AND c.captured_at>=:b_c",
                          {'b_c': now - timedelta(days=days)})
        for r in rows:
            body = _json(r['content_json'])
            published = _aware(r['published_at']) or _aware(r['captured_at'])
            keyword = (body.get('keyword') or body.get('title') or '').strip()
            texts = []
            if keyword:
                texts.append(('kw:' + flat(keyword) + ':' + kst_day(published).isoformat(), keyword, None, None))
            for n in body.get('news') or []:
                if n.get('title') and n.get('url'):
                    texts.append(('news:' + canonical_link(n['url']), n['title'], n['url'], n.get('source')))
            for key, text, url, outlet in texts:
                doc_id = digest('google_trends_rss', key)
                with self.store.tx() as t:
                    if t.scalar('SELECT count(*) n FROM tr_documents WHERE doc_id=:b_d', {'b_d': doc_id}):
                        continue
                    title_hash = digest(normalize_title(text))
                    same = t.one('SELECT cluster_id FROM tr_documents WHERE title_hash=:b_h', {'b_h': title_hash})
                    doc = dict(doc_id=doc_id, source_code='google_trends_rss', feed_code='news' if url else 'keyword',
                               url=(url or 'https://trends.google.com/trending/rss?geo=KR')[:512], title=text[:1000], title_hash=title_hash,
                               cluster_id=same['cluster_id'] if same else doc_id, outlet=(outlet or 'Google 트렌드')[:1000], published_at=published,
                               collected_at=_aware(r['captured_at']), last_seen_at=now, query_group=None,
                               policy_version=source_policy.POLICY_VERSION, title_expires_at=now + timedelta(days=30), title_purged_at=None,
                               status='DUPLICATE' if same else 'ACTIVE', promo=0, extraction_version=None, extracted_at=None)
                    t.insert_ignore('tr_documents', doc)
                    counts['documents'] += 1
        return dict(counts)

    def ingest_explore_related(self, view, now, days=30):
        """Related and rising search queries of Google Trends Explore batches (request §7 / the Explore handover). The gt_*
        pipeline is the only Explore collector and store; this reads gt_store.related() (policy-ACTIVE methods only) and
        makes each query string one tr_documents row (feed 'keyword', like a trending query) so the same Kiwi extraction
        and LLM transfer rules apply. No request is made here; without gt_store or its schema nothing happens."""
        if not source_policy.allowed('trends_explore_related', 'extract_terms', self.environ):
            return {'skipped': 'policy'}
        try:
            from .gt_store import GtStore
        except ImportError:
            return {'skipped': 'gt_store_unavailable'}
        try:
            rows = GtStore(self.store.db, environ=self.environ).related(now - timedelta(days=days), sections=('TOP', 'RISING'),
                                                                     kinds=('QUERY',))
        except Exception as e:  # gt schema not migrated yet, storage down: discovery goes on without it
            return {'skipped': 'gt_unavailable:' + type(e).__name__}
        from .press_rss import normalize_title
        counts = defaultdict(int)
        for r in rows or []:
            text = str(r.get('text') or r.get('query_text') or '').strip()
            if not text:
                continue
            section = str(r.get('section') or '').upper()
            collected = _aware(r.get('collected_at')) or now
            doc_id = digest('trends_explore_related', r.get('batch_id'), section, flat(text))
            with self.store.tx() as t:
                if t.scalar('SELECT count(*) n FROM tr_documents WHERE doc_id=:b_d', {'b_d': doc_id}):
                    continue
                title_hash = digest(normalize_title(text))
                same = t.one('SELECT cluster_id FROM tr_documents WHERE title_hash=:b_h', {'b_h': title_hash})
                t.insert_ignore('tr_documents', dict(
                    doc_id=doc_id, source_code='trends_explore_related', feed_code='keyword',
                    url='https://trends.google.com/trends/explore?geo=KR', title=text[:1000], title_hash=title_hash,
                    cluster_id=same['cluster_id'] if same else doc_id, outlet='Google 트렌드 탐색(%s)' % (section or 'RELATED'),
                    published_at=collected, collected_at=collected, last_seen_at=now, query_group=(section or None),
                    policy_version=source_policy.POLICY_VERSION, title_expires_at=now + timedelta(days=30), title_purged_at=None,
                    status='DUPLICATE' if same else 'ACTIVE', promo=0, extraction_version=None, extracted_at=None))
                counts['documents'] += 1
                counts[section.lower() or 'related'] += 1
        return dict(counts)

    def ingest_instagram(self, view, now):
        """Co-hashtags of posts that a tracked food's search found, while their captions are kept (30 days)."""
        if not source_policy.allowed('instagram_cotag', 'extract_terms', self.environ):
            return {'skipped': 'policy'}
        counts = defaultdict(int)
        with self.store.tx() as t:
            mentions = defaultdict(set)
            for r in t.rows("SELECT item_key, food_id FROM food_mentions WHERE source_code='instagram_graph' AND status='ACTIVE'"):
                mentions[r['item_key']].add(r['food_id'])
            rows = t.rows("SELECT c.item_key, c.content_json, c.captured_at, c.field_expires_at, c.field_purged_at, s.published_at "
                          "FROM source_contents c JOIN source_items s ON s.item_key=c.item_key WHERE c.source_code='instagram_graph' "
                          "AND c.field_purged_at IS NULL AND c.field_expires_at>:b_n", {'b_n': now})
        for r in rows:
            if not mentions.get(r['item_key']):
                continue
            body = _json(r['content_json'])
            tags = [x for x in body.get('caption_tags') or [] if isinstance(x, str)]
            if not tags:
                continue
            observed = _aware(r['published_at']) or _aware(r['captured_at'])
            foods = sorted(mentions[r['item_key']])
            with self.store.tx() as t:
                for tag in set(tags):
                    for cand in hashtag_terms(tag):
                        if cand['normalized'] in view.known and view.known[cand['normalized']] in foods:
                            continue  # the searched food's own tag is not a discovery
                        inserted, created = self._evidence(t, cand, {'food_words': [], 'trend_words': [], 'brands': [],
                                                                     'extra': {'found_by_foods': foods}},
                                                           source='instagram_cotag', kind='HASHTAG', signal='ig:' + r['item_key'],
                                                           observed=observed, now=now, expires=_aware(r['field_expires_at']))
                        counts['evidence'] += inserted
                        counts['new_terms'] += created
        return dict(counts)

    def _probe_jobs(self, t, since):
        """{tag: [job rows]} of the core runtime's candidate-probe searches (planner_queries.query_kind PROBE) created since
        `since`; {} when the core tables are not there (an isolated trend store)."""
        try:
            queries = t.rows("SELECT query_id, canonical_json FROM planner_queries WHERE query_kind='PROBE'")
        except Exception:
            return {}
        out = defaultdict(list)
        for q in queries:
            tag = (_json(q['canonical_json']).get('parameters') or {}).get('q')
            if not tag:
                continue
            for j in t.rows("SELECT j.job_id, j.status, j.created_at, j.finished_at, r.observed_at, r.result_coverage FROM execution_jobs j "
                            "JOIN execution_runs r ON r.run_id=j.run_id WHERE j.query_id=:b_q AND j.created_at>=:b_s",
                            {'b_q': q['query_id'], 'b_s': since}):
                out[tag].append(dict(j, query_id=q['query_id']))
        return out

    def probe_runs(self, since):
        """{PROBE_KEY + term_id: [observed time of each successful search]} of the probes: their read coverage, so a name a
        probe's posts carry is counted only over windows the probe really read (as an approved food's searches)."""
        out = defaultdict(list)
        try:
            with self.store.tx() as t:
                probes = t.rows('SELECT term_id, tag FROM tr_probes', table='tr_probes')
                if not probes:
                    return {}
                jobs = self._probe_jobs(t, since)
        except Exception:
            return {}
        for p in probes:
            for j in jobs.get(p['tag'], ()):
                at = _aware(j['observed_at']) or _aware(j['finished_at'])
                if j['status'] in OK_JOB_STATES and at:
                    out[PROBE_KEY + p['term_id']].append(at)
        return {k: sorted(set(v)) for k, v in out.items()}

    def tracking_stats(self):
        """{term_id: stats_json} of the ACTIVE candidate probes (their own searches' observation); {} without tr_probes."""
        try:
            with self.store.tx() as t:
                return {p['term_id']: _json(p['stats_json']) for p in
                        t.rows("SELECT term_id, stats_json FROM tr_probes WHERE status='ACTIVE'", table='tr_probes')}
        except Exception:
            return {}

    def ingest_probes(self, view, now):
        """Posts of the candidate probes (round 4): co-hashtags as evidence found by the probe (source instagram_cotag, the same
        caption window and expiry as the approved foods' co-tags; the probe's own tag is never a discovery), and each probe's
        own observation (counts of its posts by publication time, searches, coverage) in tr_probes.stats_json. The posts make
        no food mention (food_observations): an approved food's series never grows because a candidate was searched."""
        if not source_policy.allowed('instagram_cotag', 'extract_terms', self.environ):
            return {'skipped': 'policy'}
        counts = defaultdict(int)
        horizon = now - timedelta(days=31)
        with self.store.tx() as t:
            probes = t.rows("SELECT * FROM tr_probes WHERE status='ACTIVE' OR released_at>=:b_h ORDER BY selected_at", {'b_h': horizon},
                            'tr_probes')
            if not probes:
                return {'probes': 0}
            jobs = self._probe_jobs(t, horizon)
        counts['probes'] = len(probes)
        for p in probes:
            mine = jobs.get(p['tag'], [])
            selected = _aware(p['selected_at'])
            current = [j for j in mine if _aware(j['created_at']) >= selected]
            posts, cotag_rows, oldest = {}, [], {}
            with self.store.tx() as t:
                lookups = defaultdict(list)
                for q in {j['query_id'] for j in current}:
                    for c in t.rows("SELECT c.job_id, c.returned_count, c.status FROM execution_calls c JOIN execution_jobs j ON j.job_id=c.job_id "
                                    "WHERE j.query_id=:b_q AND c.endpoint='hashtag_lookup' AND j.created_at>=:b_s", {'b_q': q, 'b_s': selected}):
                        lookups[c['job_id']].append(c)
                ids = defaultdict(set)
                for q in {j['query_id'] for j in mine}:
                    for r in t.rows("SELECT r.job_id, r.item_id FROM execution_item_receipts r JOIN execution_jobs j ON j.job_id=r.job_id "
                                    "WHERE j.query_id=:b_q AND j.created_at>=:b_s", {'b_q': q, 'b_s': horizon}):
                        ids[r['item_id']].add(r['job_id'])
                current_jobs = {j['job_id'] for j in current}
                refs = sorted('instagram_media:' + i for i in ids)
                for n in range(0, len(refs), 500):
                    chunk = refs[n:n + 500]
                    marks = {'b_r%d' % k: v for k, v in enumerate(chunk)}
                    for r in t.rows('SELECT payload_ref, item_key, content_json, captured_at, field_expires_at, field_purged_at FROM source_contents '
                                    'WHERE payload_ref IN (%s)' % ','.join(':' + k for k in marks), marks):
                        body = _json(r['content_json'])
                        media = r['payload_ref'].split(':', 1)[1]
                        at = _aware(body.get('published_at')) or _aware(r['captured_at'])
                        if ids[media] & current_jobs:
                            posts[media] = at
                            for job in ids[media] & current_jobs:   # how far back each search really read
                                if at is not None and (job not in oldest or at < oldest[job]):
                                    oldest[job] = at
                        live =r['field_purged_at'] is None and _aware(r['field_expires_at']) and _aware(r['field_expires_at']) > now
                        tags = [x for x in body.get('caption_tags') or [] if isinstance(x, str)] if live else []
                        if tags:
                            cotag_rows.append((r['item_key'], at, _aware(r['field_expires_at']), tags))
            own = flat(p['tag'])
            for key, at, expires, tags in cotag_rows:
                with self.store.tx() as t:
                    for tag in set(tags):
                        if flat(tag) == own:
                            continue   # the probe's own hashtag is what was searched, never a discovery
                        for cand in hashtag_terms(tag):
                            if cand['normalized'] == own:
                                continue
                            inserted, created = self._evidence(t, cand, {'food_words': [], 'trend_words': [], 'brands': [],
                                                                         'extra': {'found_by_probes': [p['term_id']]}},
                                                               source='instagram_cotag', kind='HASHTAG', signal='ig:' + key,
                                                               observed=at, now=now, expires=expires)
                            counts['evidence'] += inserted
                            counts['new_terms'] += created
            if p['status'] == 'ACTIVE' or not p.get('stats_json'):
                stats = probe_stats(current, lookups, posts, selected, now, oldest)
                with self.store.tx() as t:
                    t.update('tr_probes', {'probe_id': p['probe_id']}, {'stats_json': stats, 'observed_at': now, 'updated_at': now})
                counts['posts'] += stats['posts_7d'] or 0
                counts['searches'] += stats['runs_ok']
        return dict(counts)

    def ingest_reports(self, view, now):
        """식품안전나라 new-report names (files the core runtime writes daily). A product signal, never a mention."""
        if self.report_dir is None or not self.report_dir.is_dir() or not source_policy.allowed('foodsafety_reports', 'extract_terms', self.environ):
            return {'skipped': 'no_reports'}
        counts = defaultdict(int)
        for path in sorted(self.report_dir.glob('*.json'))[-14:]:
            try:
                report = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            at = _aware(report.get('at')) or now
            with self.store.tx() as t:
                for n in report.get('names') or []:
                    norm = flat(n.get('name'))
                    if not norm:
                        continue
                    cand = {'surface': n['name'], 'normalized': norm, 'head': lex.dish_head(norm), 'quoted': False, 'brands': [], 'part_of': None,
                            'known': norm in view.known}
                    inserted, created = self._evidence(t, cand, {'extra': {'reports': n.get('reports'), 'makers': n.get('makers'),
                                                                           'food_types': n.get('food_types', [])}},
                                                       source='foodsafety_reports', kind='PRODUCT_REPORT', signal='fs:' + path.stem + ':' + norm,
                                                       observed=at, now=now)
                    counts['evidence'] += inserted
                    counts['new_terms'] += created
        return dict(counts)

    # 3-5. aggregate, judge, score, transition

    def _observed(self, now):
        """{source: {KST day: coverage}} for the document sources, from their own run logs."""
        from .press_rss import observed_days
        end = kst_day(now) - timedelta(days=1)
        start = end - timedelta(days=40)
        out = {s: observed_days(self.store, s, start, end) for s in source_policy.PRESS_SOURCES}
        with self.store.tx() as t:
            days = defaultdict(int)
            for r in t.rows('SELECT started_at FROM rss_runs WHERE success=1 AND started_at>=:b_s', {'b_s': now - timedelta(days=41)}):
                days[kst_day(_aware(r['started_at']))] += 1
            out['google_trends_rss'] = {d: 'COMPLETE' if n >= 40 else 'PARTIAL' for d, n in days.items() if d <= end}
            foods_days = defaultdict(set)
            for r in t.rows("SELECT food_id, observed_at FROM metric_observations WHERE metric_code='instagram.observed_posts' AND status='ACTIVE' "
                            "AND observed_at>=:b_s", {'b_s': now - timedelta(days=41)}):
                foods_days[r['food_id']].add(kst_day(_aware(r['observed_at'])))
        for key, runs in self.probe_runs(now - timedelta(days=41)).items():
            foods_days[key].update(kst_day(at) for at in runs)
        out['instagram_by_food'] = foods_days
        return out

    def _coverage(self, now, days=7):
        """{source: sorted [(read time, gap_possible)]} of successful reads in the last `days` (short-term momentum windows):
        press feeds from tr_runs (the 'all' feed), the trending RSS from rss_runs, Instagram per tracked food from its
        observations (a recent-media search reaches back 24 h)."""
        since = now - timedelta(days=days)
        out = {}
        with self.store.tx() as t:
            for src in source_policy.PRESS_SOURCES:
                rows = t.rows("SELECT started_at, gap_possible FROM tr_runs WHERE source_code=:b_s AND feed_code='all' AND started_at>=:b_a "
                              "AND status IN ('SUCCEEDED','NOT_MODIFIED') ORDER BY started_at", {'b_s': src, 'b_a': since}, 'tr_runs')
                if rows:
                    out[src] = [(_aware(r['started_at']), bool(r['gap_possible'])) for r in rows]
            rows = t.rows('SELECT started_at FROM rss_runs WHERE success=1 AND started_at>=:b_s ORDER BY started_at', {'b_s': since})
            if rows:
                out['google_trends_rss'] = [(_aware(r['started_at']), False) for r in rows]
            by_food = defaultdict(list)
            for r in t.rows("SELECT food_id, observed_at FROM metric_observations WHERE metric_code='instagram.observed_posts' AND status='ACTIVE' "
                            "AND observed_at>=:b_s ORDER BY observed_at", {'b_s': since}):
                by_food[r['food_id']].append((_aware(r['observed_at']), False))
        for key, runs in self.probe_runs(since).items():
            by_food[key] = [(at, False) for at in runs]
        out['instagram_by_food'] = dict(by_food)
        return out

    def aggregate(self, now, index=None):
        """{term_id: aggregate} of the active evidence of the last 31 days. With `index` (a semantic_refine.DocIndex, the
        semantic refinement round of 2026-12-09) the same rows also fill the document index: which names share a document
        and the document's own context cues, read from its title here and dropped (titles stay on this server); each
        aggregate then carries the compact rows semantic_refine.refine reads ('srows')."""
        horizon = now - timedelta(days=31)
        title = ', d.title' if index is not None else ''
        with self.store.tx() as t:
            rows = t.rows("SELECT e.term_id, e.source_code, e.evidence_kind, e.doc_id, e.cluster_id, e.signal_key, e.observed_at, e.outlet, "
                          "e.context_json, d.promo, d.status doc_status" + title + " FROM tr_evidence e LEFT JOIN tr_documents d "
                          "ON d.doc_id=e.doc_id WHERE e.status='ACTIVE' AND e.observed_at>=:b_h", {'b_h': horizon})
        terms = defaultdict(lambda: {'events': [], 'sources': set(), 'clusters': set(), 'docs': set(), 'outlets': set(), 'quoted_docs': 0,
                                     'contexts': defaultdict(int), 'brands': set(), 'promo_docs': 0, 'parts': 0, 'mentions': 0,
                                     'proper_noun': False, 'reports': 0, 'makers': 0, 'last': None, 'found_by': set(), 'outlet_events': [],
                                     'srows': [], 'probe_keys': set()})
        for r in rows:
            a = terms[r['term_id']]
            ctx = _json(r['context_json'])
            at = _aware(r['observed_at'])
            a['events'].append((r['source_code'], at, r['cluster_id'] or r['signal_key'], bool(r['promo'])))
            a['last'] = max(a['last'] or at, at)
            if r['evidence_kind'] == 'PRODUCT_REPORT':
                a['reports'] = max(a['reports'], ctx.get('reports') or 0)
                a['makers'] = max(a['makers'], ctx.get('makers') or 0)
                a['sources'].add(r['source_code'])
                continue
            a['mentions'] += 1
            a['sources'].add(r['source_code'])
            if index is not None:
                row = {'term_id': r['term_id'], 'source_code': r['source_code'], 'evidence_kind': r['evidence_kind'], 'doc_id': r['doc_id'],
                       'signal_key': r['signal_key'], 'cluster_id': r['cluster_id'], 'observed_at': at, 'context': ctx, 'promo': r['promo']}
                index.add(row, title=r.get('title'), cues=index.kw_cues.get(r['doc_id']) if r['doc_id'] else None)
                a['srows'].append(semantic_refine.agg_row(row))
            key = r['cluster_id'] or r['signal_key']
            a['clusters'].add(key)
            a['docs'].add(r['doc_id'] or r['signal_key'])
            if r['promo']:
                a['promo_docs'] += 1
            elif r['outlet']:
                a['outlets'].add(r['outlet'])
                a['outlet_events'].append((at, r['outlet']))
            a['quoted_docs'] += bool(ctx.get('quoted'))
            a['contexts']['food'] += bool(ctx.get('food_words'))
            a['contexts']['trend'] += bool(ctx.get('trend_words'))
            a['contexts']['person'] += bool(ctx.get('person_cue'))
            a['contexts']['product'] += bool(ctx.get('product_cue'))
            a['brands'].update(ctx.get('brands') or [])
            a['parts'] += bool(ctx.get('part_of'))
            a['proper_noun'] = a['proper_noun'] or bool(ctx.get('proper_noun'))
            a['found_by'].update(ctx.get('found_by_foods') or [])
            a['found_by'].update(PROBE_KEY + x for x in ctx.get('found_by_probes') or [])   # a candidate probe's search (round 4)
            if ctx.get('found_by_probes') and not ctx.get('found_by_foods'):
                # a post only a candidate probe's search found: how much is seen changes when a probe starts or stops, so
                # the constant-scope view (own 'base', rise) leaves it out (2026-12-11, final spec F04 re-check)
                a['probe_keys'].add(key)
        return terms

    def _keyword_cues(self, now, days=31):
        """{trending-keyword document id: semantic_refine cues}: a trending query is read by its own news titles, from the RSS
        items the existing collector stored (the ids ingest_google_trends_rss gives the keyword documents; local only)."""
        out = {}
        if not source_policy.allowed('google_trends_rss', 'extract_terms', self.environ):
            return out
        with self.store.tx() as t:
            rows = t.rows("SELECT c.content_json, c.captured_at, s.published_at FROM source_contents c JOIN source_items s "
                          "ON s.item_key=c.item_key WHERE c.source_code='google_trends_rss' AND c.captured_at>=:b_c",
                          {'b_c': now - timedelta(days=days)})
        for r in rows:
            body = _json(r['content_json'])
            keyword = (body.get('keyword') or body.get('title') or '').strip()
            if not keyword:
                continue
            published = _aware(r['published_at']) or _aware(r['captured_at'])
            doc_id = digest('google_trends_rss', 'kw:' + flat(keyword) + ':' + kst_day(published).isoformat())
            cues = semantic_refine.keyword_cues(keyword, [n.get('title') for n in body.get('news') or [] if n.get('title')])
            out[doc_id] = semantic_refine.merge_cues([out[doc_id], cues]) if doc_id in out else cues
        return out

    def _semantic_names(self, index, view):
        """The form and stored class of every name in the document index (what the document roles read about co-occurring
        names), a chunk of ids at a time."""
        ids = sorted(set().union(*index.members.values())) if index.members else []
        forms, classes, blocked = {}, {}, set()
        with self.store.tx() as t:
            for start in range(0, len(ids), 500):
                marks = {'b_s%d' % n: v for n, v in enumerate(ids[start:start + 500])}
                for r in t.rows('SELECT term_id, normalized_form, term_class, CASE WHEN override_json IS NULL THEN 0 ELSE 1 END '
                                'admin FROM tr_terms WHERE term_id IN (%s)' % ','.join(':' + k for k in marks), marks):
                    forms[r['term_id']], classes[r['term_id']] = r['normalized_form'], r['term_class']
                    if r['admin']:   # an admin decision on the name (override_json): never grouped with another
                        blocked.add(r['term_id'])
        names = semantic_refine.Names(forms, classes, view.lexicon)
        names.blocked = blocked
        return names

    def _entities(self, aggregates, names, view, settings):
        """Semantic-rules-v2 entity groups of this run (semantic_refine.entity_groups) and, for each grouped name, the rule
        relevance its own verdict gives (the representative is read with its strongest member's: a spelling variant or a
        co-named synonym with food evidence makes the entity food even when the representative's own form is unknown to the
        rule, the defect of the semantic round). Few names are grouped, so their rows are read here once."""
        groups = semantic_refine.entity_groups({tid: a['srows'] for tid, a in aggregates.items() if a.get('srows')}, names,
                                               blocked=getattr(names, 'blocked', ()))
        relevance = {}
        if not groups:
            return groups, relevance
        ss = simple_trend.settings_of(settings)
        ids = sorted(groups)
        marks = {'b_eg%d' % n: v for n, v in enumerate(ids)}
        for batch in self.store.term_batches('term_id IN (%s)' % ','.join(':' + k for k in marks), marks):
            for term in batch:
                a = aggregates.get(term['term_id'])
                info = term_info(term, a, self.extractor)
                verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
                filt = prefilter(term, info, verdict, view, settings)
                relevance[term['term_id']] = simple_trend.rule_relevance(
                    term['normalized_form'], verdict, filt, view.lexicon.get(term['normalized_form']), _json(term.get('override_json')),
                    strict=ss['strict_relevance'], min_confidence=(settings.get('watchlist') or {}).get('min_food_confidence', 60))
        return groups, relevance

    def run(self, now=None, ingest=True):
        from .trend_scoring import discovery_score, early_discovery, early_discovery_v2, short_momentum
        now = now or self.store.now()
        settings = self.settings.load()
        view = CoreView(self.store)
        report = {'at': now.isoformat(), 'extractor': None}
        if ingest:
            report['google_trends_rss'] = self.ingest_google_trends_rss(view, now)
            report['explore_related'] = self.ingest_explore_related(view, now)   # before the title extraction below
            report['documents'] = self.ingest_documents(view, now)
            report['instagram'] = self.ingest_instagram(view, now)
            report['probes'] = self.ingest_probes(view, now)
            report['reports'] = self.ingest_reports(view, now)
        report['extractor'] = self.extractor.engine if self.extractor else None
        observed = self._observed(now)
        # 15 days of reads: simple-v1 compares 7 d with the 7 d before; momentum-v1 keeps its 7 days (the same rows)
        coverage_15 = self._coverage(now, days=15)
        coverage = since_coverage(coverage_15, now - timedelta(days=7))
        simple_cov, simple_memo = simple_trend.fresh_coverage(coverage_15, now, settings), {}
        tracking = self.tracking_stats()   # the ACTIVE probes' own observations: a tracked name's rise (2026-12-11)
        # semantic refinement (2026-12-09): document roles and specificity of every name, rule-only (simple.semantic)
        index = semantic_refine.DocIndex() if simple_trend.settings_of(settings)['semantic'] else None
        if index is not None:
            index.kw_cues = self._keyword_cues(now)
        aggregates = self.aggregate(now, index=index)
        names = self._semantic_names(index, view) if index is not None else None
        if index is not None:
            index.kw_cues = {}
        # semantic-rules-v2 (2026-12-09): names of one food entity (spelling variants; head synonyms the documents name both
        # ways) are read as one: the representative carries the entity's deduplicated evidence, the others are merged into it
        groups, member_rel = self._entities(aggregates, names, view, settings) if names is not None else ({}, {})
        ss = simple_trend.settings_of(settings)
        semantic_counts = defaultdict(int)
        search = self._search_context(now)
        report['tracks'] = {'search_terms_with_batch': len(search['ids']) if search['ids'] is not None else None,
                            'search_reason': search['reason'], 'related_rows': len(search['related'] or ())}
        # Every term, a batch at a time (2026-12-09): holding the whole table grew the worker's peak with tr_terms.
        transitions = defaultdict(int)
        walked = 0
        for term in (row for batch in self.store.term_batches() for row in batch):
            walked += 1
            term_id = term['term_id']
            a = aggregates.get(term_id)
            info = term_info(term, a, self.extractor)
            verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
            info['evidence_confidence'] = food_judge.evidence_confidence(info)
            score, parts = (None, None)
            early = momentum = None
            if a and verdict['term_class'] in FOODISH:
                score, parts = discovery_score(info, verdict, a, observed, term, now, settings)
                # request §4: three separate scores. discovery_score/growth stay the long-term (7 d vs 23 d) ones.
                early, early_parts = early_discovery(info, verdict, a, term, now, settings)
                momentum, momentum_parts = short_momentum(a, coverage, observed, now, settings)
                parts.update(early_discovery_score=early, early=early_parts, short_term_momentum=momentum, momentum=momentum_parts,
                             long_term={'discovery_score': score, 'growth': parts.get('growth'),
                                        'missing': None if score is not None else 'NOT_ENOUGH_OBSERVED_DAYS'})
                # 2026-12-08 round: experimental early-v2 beside v1 (used by nothing) and the three evidence tracks (request §3)
                try:
                    v2, v2_parts = early_discovery_v2(info, verdict, a, term, now, settings, observed)
                    parts['early_v2'] = dict(v2_parts, score=v2)
                except Exception as exc:   # an experiment never stops the real scores
                    parts['early_v2'] = {'version': 'early-v2-experimental', 'error': type(exc).__name__}
                parts['tracks'] = self._tracks(term, a, parts, now, settings, search)
            new_state, reason, extra = self._next_state(term, verdict, info, score, a, view, now, settings)
            if parts is not None or a:
                parts = dict(parts or {}, clusters=info['clusters'], sources=info['sources'], outlets=info['outlets'])
                parts['filter'] = prefilter(term, info, verdict, view, settings)
                parts['queue_priority'] = queue_priority(info, verdict, early, parts['filter'])
                # an everyday dish name or a lexicon food name is a known name: never a rule-only public "new" candidate (§8)
                parts['generic'] = bool(verdict.get('generic'))
                parts['lexicon'] = view.lexicon.get(term['normalized_form'])
                # simple-v1 (2026-12-08 simplification round): every name with evidence, whatever its class (a food brand,
                # a food store); the public tier reads no LLM output, 'internal' (admin only) uses the LLM's entity type.
                group = groups.get(term_id)
                rep = bool(group) and group['rep'] == term_id
                entity_agg = entity_merge(aggregates, group['members']) if rep else a
                entity_rel = strongest(member_rel.get(m) for m in group['members']) if rep else None
                # simple.context_filter: documents about another domain (sport, politics, markets) are no mention of the name
                unrelated = semantic_refine.unrelated_signals(term_id, entity_agg['srows'], index, names) \
                    if names is not None and ss['context_filter'] and entity_agg else None
                try:
                    llm = {'entity_type': term.get('llm_entity_type'), 'food_confidence': term.get('llm_food_confidence')} \
                        if term.get('llm_entity_type') else None
                    parts['simple'] = simple_trend.evaluate(
                        term['normalized_form'], verdict, parts['filter'], entity_agg if ss['entity_merge'] else a, simple_cov, now, settings,
                        parts['lexicon'], previous=(_json(term.get('discovery_parts_json')) or {}).get('simple'), llm=llm,
                        override=_json(term.get('override_json')), memo=simple_memo, exclude=unrelated,
                        relevance=entity_rel if ss['entity_merge'] else None)
                    if group and not rep and ss['entity_merge']:
                        # one entity, one entry: a merged name's evidence is its representative's
                        parts['simple']['merged_into'] = names.forms.get(group['rep'])
                except Exception as exc:   # never stops the legacy scores
                    parts['simple'] = {'version': simple_trend.VERSION, 'error': type(exc).__name__}
                if names is not None:
                    try:
                        relation = verdict.get('relation') or (None, None)
                        rel_in = dict(parts['simple'], **entity_rel) if entity_rel else parts['simple']
                        sem = semantic_refine.refine(
                            term, verdict, rel_in, a['srows'] if a else [], index, names, now, lexicon_category=parts['lexicon'],
                            rare=bool(info.get('rare_word')), approved_name=view.names.get(relation[1]) if len(relation) > 1 else None,
                            members={m: aggregates[m]['srows'] for m in group['members'] if m != term_id and m in aggregates} if rep else None,
                            entity=group)
                        own = set(sem.pop('_own', ()))
                        own_independent = set(sem.pop('_own_independent', ()))
                        if sem['decision'] in ('KEEP', 'GENERIC'):
                            # the name's own evidence: the documents where it (or another name of its entity) is the subject
                            # (an everyday name's: those not through the approved foods' Instagram searches)
                            o = simple_trend.evaluate(term['normalized_form'], verdict, parts['filter'], entity_agg, simple_cov, now, settings,
                                                      parts['lexicon'], memo=simple_memo, exclude=unrelated, relevance=entity_rel,
                                                      only=own if sem['decision'] == 'KEEP' else own_independent)
                            sem['own'] = {k: o.get(k) for k in ('mentions_7d', 'mentions_30d', 'popularity', 'momentum', 'momentum_basis', 'score')}
                            sem['own']['window'] = (o.get('windows') or {}).get(o.get('momentum_basis') or '', {})
                            # the same mentions as the collection that ran alike before and after (2026-12-11, final spec F04
                            # re-check): a candidate probe's own search shows more of a name the moment it starts, which is no
                            # new interest, so the lists' level and rise leave those posts out
                            base_agg = constant_scope(entity_agg)
                            b = simple_trend.evaluate(term['normalized_form'], verdict, parts['filter'], base_agg, simple_cov, now, settings,
                                                      parts['lexicon'], memo=simple_memo, exclude=unrelated, relevance=entity_rel,
                                                      only=(own if sem['decision'] == 'KEEP' else own_independent) - set((base_agg or {}).get('probe_keys') or ()))
                            sem['own']['base'] = {k: b.get(k) for k in ('mentions_7d', 'mentions_30d', 'popularity', 'momentum', 'momentum_basis')}
                            prev_own = (((_json(term.get('discovery_parts_json')) or {}).get('semantic') or {}).get('own') or {})
                            # a name under active tracking: once its own search has read two whole periods, the rise compares
                            # them (one scope: the search's start is never inside them, what it observes later is)
                            tw = simple_trend.tracking_window(tracking.get(term_id), now, settings) if term_id in tracking else None
                            sem['own']['rise'] = simple_trend.rise_view(dict(tw, mentions_7d=b.get('mentions_7d')) if tw else b,
                                                                        prev_own.get('rise'), now, settings)
                            # an everyday name, an ingredient or a brand with growing interest of its own may trend again
                            if (b.get('momentum') or 0) > 50 and (b.get('mentions_7d') or 0) >= ss['rank_min_docs']:
                                sem['interest'] = True
                        parts['semantic'] = sem
                        semantic_counts[sem['decision']] += 1
                    except Exception as exc:   # never stops the scores
                        parts['semantic'] = {'version': semantic_refine.VERSION, 'error': type(exc).__name__}
            changes = {'term_class': verdict['term_class'], 'food_confidence': verdict['food_confidence'],
                       'class_reasons_json': verdict['reasons'][:30], 'discovery_score': score, 'discovery_parts_json': parts,
                       'evidence_confidence': info['evidence_confidence'], 'classifier_version': food_judge.JUDGE_VERSION, 'updated_at': now}
            changes.update(extra)
            with self.store.tx() as t:
                if new_state != term['state']:
                    changes.update(state=new_state, state_changed_at=now)
                    self.store.event(t, 'TERM', term_id, 'STATE', 'discovery', reason, from_state=term['state'], to_state=new_state,
                                     details={'score': score, 'food_confidence': verdict['food_confidence'], 'class': verdict['term_class']})
                    transitions[new_state] += 1
                changes['revision'] = term['revision'] + 1
                t.update('tr_terms', {'term_id': term_id}, changes)
        report.update(terms=walked, transitions=dict(transitions))
        if names is not None:
            report['semantic'] = dict(semantic_counts, version=semantic_refine.VERSION, documents=len(index.members))
        return report

    def _search_context(self, now):
        """Once per run: which TERM subjects have a stored gt_* time series, and the related-query rows of the last 30 days
        (track A). The reason says why there is none (no gt schema, automatic collection off)."""
        from . import trend_tracks
        ids = trend_tracks.term_ids_with_search(self.store.db, self.environ)
        related = None
        reason = None
        if ids is None:
            reason = 'GT_SCHEMA_NOT_READY'
        else:
            try:
                from .gt_store import GtStore
                related = GtStore(self.store.db, environ=self.environ).related((now - timedelta(days=30)).date().isoformat())
            except Exception as exc:
                reason = 'RELATED_READ_FAILED:%s' % type(exc).__name__
            if not ids:
                env = os.environ if self.environ is None else self.environ
                jobs = str(env.get('GT_JOBS_ENABLED') or '').strip().lower() == 'true'
                reason = reason or ('NO_TERM_BATCH' if jobs else 'NO_TERM_BATCH:AUTOMATIC_COLLECTION_OFF')
        return {'ids': ids, 'related': related, 'reason': reason}

    def _tracks(self, term, a, parts, now, settings, search):
        from . import trend_tracks
        names = [term['surface_form']] + ([term['canonical_name']] if term.get('canonical_name') else [])
        batches, reason = None, search['reason']
        if search['ids'] is not None and term['term_id'] in search['ids']:
            try:
                batches, reason = trend_tracks.term_search_batches(self.store.db, term['term_id'], self.environ), None
            except Exception as exc:
                reason = 'SEARCH_READ_FAILED:%s' % type(exc).__name__
        elif search['ids'] is not None and not reason:
            reason = 'NO_TERM_BATCH'
        return trend_tracks.tracks(a, parts, now, settings, search_batches=batches, names=names, related=search['related'],
                                   search_reason=reason)

    def _next_state(self, term, verdict, info, score, a, view, now, s):
        """Rule-side transitions only (request 2 §8). The LLM step, the quantitative gates and the admin bridge own the rest."""
        state, cls = term['state'], verdict['term_class']
        rel = verdict.get('relation')
        last = a['last'] if a else None
        if term.get('override_json') or state in ('AUTO_APPROVED', 'MANUALLY_APPROVED', 'TRACKING', 'MERGED', 'PENDING_APPROVAL',
                                                    'LLM_PENDING', 'LLM_VALIDATED'):
            return state, '', {}
        if state == 'REJECTED' and (term['candidate_id'] or term.get('llm_judgement_id')):
            return state, '', {}  # an LLM or admin decision; new evidence brings it back through the LLM re-check
        if rel and rel[0] == 'EXISTING':
            return 'MERGED', '승인된 음식 이름·별칭과 같음', {'food_id': rel[1], 'merged_into': rel[1]}
        extra = {'alias_of_food_id': rel[1]} if rel and rel[0] == 'ALIAS' else {}
        quiet = last is None or (now - last).days >= s['dormant_days']
        if state == 'DORMANT':
            if last is not None and last > term['state_changed_at'] and not quiet:
                return 'REACTIVATED', '휴면 후 새 근거', extra
            return state, '', extra
        if state in ('PROVISIONAL_TRACKING', 'WATCHLIST', 'NLP_FILTERED', 'VALIDATING', 'DISCOVERED', 'REACTIVATED') and quiet and last is not None:
            return 'DORMANT', '%d일 동안 새 근거 없음' % s['dormant_days'], extra
        if state in ('PROVISIONAL_TRACKING', 'WATCHLIST'):
            return state, '', extra
        if cls not in SUBJECT_CLASSES:
            return 'REJECTED', '규칙 분류: %s' % cls, extra
        if info['clusters'] >= 1 and state in ('DISCOVERED', 'VALIDATING'):
            return 'NLP_FILTERED', '규칙 필터 통과(음식 후보, 근거 %d건)' % info['clusters'], extra
        if info['clusters'] >= 1 and state == 'REJECTED' and cls in ('BRAND', 'RESTAURANT'):
            # rejected by an earlier rule only (an LLM or admin decision returned above): a food brand or store is a subject now
            return 'NLP_FILTERED', '규칙 재분류: 식품 관련 개체(%s, 유형은 메타데이터)' % cls, extra
        return state, '', extra


def write_report_file(report, directory, now=None):
    """Used by the core runtime: keep each daily 식품안전나라 new-report list as a file (it was memory only)."""
    if not report or 'names' not in report:
        return None
    now = now or datetime.now(timezone.utc)
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    target = path / ('%s.json' % now.astimezone(KST).date().isoformat())
    target.write_text(json.dumps({k: report.get(k) for k in ('at', 'since_days', 'changed_rows', 'new_reports', 'names', 'note')},
                                 ensure_ascii=False, indent=1), encoding='utf-8')
    return target
