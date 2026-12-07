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

from . import food_judge, source_policy
from . import food_lexicon as lex
from .term_extract import EXTRACTOR_VERSION, Extractor, flat, hashtag_terms
from .trend_settings import TrendSettings
from .trend_store import digest, new_id

KST = timezone(timedelta(hours=9))
FOODISH = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'UNCERTAIN')
ACTIVE_STATES = ('DISCOVERED', 'VALIDATING', 'WATCHLIST', 'REACTIVATED')
DOC_SOURCES = ('press_kfoodtimes', 'press_thinkfood', 'google_trends_rss')


def kst_day(moment):
    return moment.astimezone(KST).date()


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
            self.lexicon = {r['normalized_form']: r['category'] for r in t.rows('SELECT normalized_form, category FROM tr_lexicon')}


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
        out = {s: observed_days(self.store, s, start, end) for s in ('press_kfoodtimes', 'press_thinkfood')}
        with self.store.tx() as t:
            days = defaultdict(int)
            for r in t.rows('SELECT started_at FROM rss_runs WHERE success=1 AND started_at>=:b_s', {'b_s': now - timedelta(days=41)}):
                days[kst_day(_aware(r['started_at']))] += 1
            out['google_trends_rss'] = {d: 'COMPLETE' if n >= 40 else 'PARTIAL' for d, n in days.items() if d <= end}
            foods_days = defaultdict(set)
            for r in t.rows("SELECT food_id, observed_at FROM metric_observations WHERE metric_code='instagram.observed_posts' AND status='ACTIVE' "
                            "AND observed_at>=:b_s", {'b_s': now - timedelta(days=41)}):
                foods_days[r['food_id']].add(kst_day(_aware(r['observed_at'])))
        out['instagram_by_food'] = foods_days
        return out

    def aggregate(self, now):
        horizon = now - timedelta(days=31)
        with self.store.tx() as t:
            rows = t.rows("SELECT e.term_id, e.source_code, e.evidence_kind, e.doc_id, e.cluster_id, e.signal_key, e.observed_at, e.outlet, "
                          "e.context_json, d.promo, d.status doc_status FROM tr_evidence e LEFT JOIN tr_documents d ON d.doc_id=e.doc_id "
                          "WHERE e.status='ACTIVE' AND e.observed_at>=:b_h", {'b_h': horizon})
        terms = defaultdict(lambda: {'events': [], 'sources': set(), 'clusters': set(), 'docs': set(), 'outlets': set(), 'quoted_docs': 0,
                                     'contexts': defaultdict(int), 'brands': set(), 'promo_docs': 0, 'parts': 0, 'mentions': 0,
                                     'proper_noun': False, 'reports': 0, 'makers': 0, 'last': None, 'found_by': set(), 'outlet_events': []})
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
        return terms

    def run(self, now=None, ingest=True):
        from .trend_scoring import discovery_score
        now = now or self.store.now()
        settings = self.settings.load()
        view = CoreView(self.store)
        report = {'at': now.isoformat(), 'extractor': None}
        if ingest:
            report['google_trends_rss'] = self.ingest_google_trends_rss(view, now)
            report['documents'] = self.ingest_documents(view, now)
            report['instagram'] = self.ingest_instagram(view, now)
            report['reports'] = self.ingest_reports(view, now)
        report['extractor'] = self.extractor.engine if self.extractor else None
        observed = self._observed(now)
        aggregates = self.aggregate(now)
        with self.store.tx() as t:
            terms = {r['term_id']: r for r in t.rows('SELECT * FROM tr_terms', table='tr_terms')}
        transitions = defaultdict(int)
        for term_id, term in terms.items():
            a = aggregates.get(term_id)
            info = {'normalized': term['normalized_form'], 'surface': term['surface_form'], 'head': lex.dish_head(term['normalized_form']),
                    'docs': len(a['docs']) if a else 0, 'clusters': len(a['clusters']) if a else 0, 'sources': sorted(a['sources']) if a else [],
                    'outlets': len(a['outlets']) if a else 0, 'quoted_docs': a['quoted_docs'] if a else 0,
                    'contexts': dict(a['contexts']) if a else {}, 'brands': sorted(a['brands']) if a else [], 'promo_docs': a['promo_docs'] if a else 0,
                    'parts_only': bool(a) and a['mentions'] > 0 and a['parts'] == a['mentions'], 'proper_noun': bool(a and a['proper_noun'])}
            verdict = food_judge.judge(info, view.known, view.rejected, view.lexicon)
            info['evidence_confidence'] = food_judge.evidence_confidence(info)
            score, parts = (None, None)
            if a and verdict['term_class'] in FOODISH:
                score, parts = discovery_score(info, verdict, a, observed, term, now, settings)
            new_state, reason, extra = self._next_state(term, verdict, info, score, a, view, now, settings)
            if parts is not None or a:
                parts = dict(parts or {}, clusters=info['clusters'], sources=info['sources'], outlets=info['outlets'])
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
        report.update(terms=len(terms), transitions=dict(transitions))
        return report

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
        if cls not in FOODISH:
            return 'REJECTED', '규칙 분류: %s' % cls, extra
        if info['clusters'] >= 1 and state in ('DISCOVERED', 'VALIDATING'):
            return 'NLP_FILTERED', '규칙 필터 통과(음식 후보, 근거 %d건)' % info['clusters'], extra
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
