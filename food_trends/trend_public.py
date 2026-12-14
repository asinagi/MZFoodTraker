"""TREND-UPGRADE public read side for the app API (/api/v1/trends/lists, /api/v1/foods/{food_id}/trend).

Reads what the trend worker stored (tr_rank_history snapshots, tr_scores, tr_lifecycle, tr_jobs, press evidence) in one
read-only transaction per request (SET TRANSACTION READ ONLY on Oracle); nothing is computed or written here and no external
API is called. What is public:
  - the lists and scores this service computed, each with its components, basis and algorithm version;
  - press evidence as outlet, date and link only (the papers' terms: no headline is shown);
  - new candidates only from the service's own rule judgement and scores. The LLM verdict stays admin-side while the
    NVIDIA trial terms allow evaluation use only (TREND_LLM_OUTPUT_PUBLIC=true once a provider permits it, trend_ranking);
  - nothing from Instagram, YouTube or NAVER beyond the derived scores (no post, caption, video or response); a searched
    candidate's observation (active_tracking, round 4) is counts of its posts by day only.
These two routes are a separate trend-score surface: /trends/rankings stays the single-source ranking (B8) and is unchanged.
"""
import os
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

from .analytics_reader import AnalyticsUnavailable
from .analytics_service import stamp
from .trend_schema import CONFIDENCE, LIFECYCLE, MIGRATIONS_TABLE, TREND_SCHEMA_VERSION
from .trend_store import Tx

TYPES = ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market', 'new_candidates', 'early_candidates',
         'candidate_rising', 'candidate_popular', 'candidate_tracked')
# trend-v2.0 (2026-12-14, request F06): unverified candidates are admin-only. The public /trends/lists serves the approved
# foods' legacy (trend-score-v2) lists only, superseded by /trends/top; the candidate lists and the candidate detail moved to
# the admin API (trend_http /api/trend-admin/candidate-lists, /api/trend-admin/candidate/<id>).
PUBLIC_TYPES = ('popular', 'rising', 'trend', 'sustained', 'resurgent', 'market')
V2_COMPONENTS = ('popularity', 'growth', 'acceleration', 'diffusion', 'recency', 'sustain', 'detection', 'tracking')
V2_LIST_STATUS = ('OK', 'EMPTY', 'INSUFFICIENT_DATA')
V2_PUBLIC = ('RISING', 'SUSTAINED', 'NONE', 'UNKNOWN')
V2_LIFECYCLE = ('PROVISIONAL', 'ACTIVE', 'COOLING', 'DORMANT')
V2_DAY_STATES = ('COMPLETE', 'LIMITED', 'NOT_OBSERVED')
# trend-v2.3 (2026-12-15): rising = two independent detectors (A new emergence, B surge over the usual level); sustained = the
# absolute level and its persistence. The tracked subject may be a food, a product, a brand, a store, an ingredient, a food
# type, a recipe or a way of eating (entity_type, metadata only).
TOP_BASIS = {
    'rising': '지금 뜨는 음식: 승인된 대상 중 두 탐지 중 하나를 만족한 것. (A 신규 등장, rising_basis NEW_INTEREST) 최근 3일을 모두 읽고 '
              '게시물 30건 이상(2일 이상)이며, 이 대상 자체 검색이 아닌 다른 검색의 게시물에서 그 이름이 그 7일 전까지 21일 중 읽은 날(5일 이상, 보관 30일 안) 하루 평균 0.25건 이하였고 '
              '최근 7일 다른 검색 게시물 3건 이상 또는 기사·Google 트렌드에 나온 것(처음 추적을 시작한 것만으로는 신규가 아님, 증가율은 만들지 않음). '
              '(B 관심 급증, rising_basis GROWTH) 최근 24시간·72시간·7일 중 하나가 그 앞 14일 동안 읽은 날의 평소 수준보다 '
              '24시간 10건·+8건·2배, 72시간 15건·+10건·1.5배, 7일 25건·+15건·1.3배 이상 늘어난 것(평소 0건이어도 비교, 읽지 못한 날은 제외). '
              '상승 점수(rising_score: 증가 비율 점수와 최근 규모 P의 평균) 순, 최대 10개, 채우지 않음. 브랜드·판매점도 같은 탐지를 쓰되 '
              '다른 음식 검색 게시물에 최근 7일 3건 이상 나와야 하고 최대 3개',
    'sustained': '꾸준한 인기 음식: 승인된 대상 중 인기도(P, 최근 7일 게시물의 로그 척도) 60 이상(7일 약 62건)이 3일 연속이면 들어오고, '
                 'P 50 이상(7일 약 31건)·7일 30건 이상인 동안 유지되며 처음 그 아래로 내려간 날 빠지는 것을 P 순으로(같으면 추적 점수 T, '
                 'ID 순). 증가율이 음수여도 수준이 높으면 유지. 읽은 날이 5일이 안 된 새 대상은 최근 3일(모두 읽은 날)의 가운데 날 기준으로 '
                 '같은 진입 조건을 3일 연속 만족하면 들어옴(sustained_basis EARLY). 지금 뜨는 음식과 겹치지 않음. 최대 10개'}
V2_ENTITY_TYPES = ('FOOD', 'FOOD_PRODUCT', 'INGREDIENT', 'BRAND', 'STORE', 'FOOD_TYPE', 'RECIPE', 'METHOD')
TOP_NOTES = ('게시물 수는 서비스가 그 음식 해시태그를 직접 검색해 읽은 Instagram 게시물(게시 시각, KST 하루 단위)이며 전체 게시물 수가 아닙니다.',
             '하루 전체를 읽지 못한 날은 값이 없으며(null) 0과 다릅니다. 오늘은 끝나지 않은 날이라 넣지 않습니다.',
             '점수는 고정 척도(0~100)이며 다른 음식과의 상대값이 아닙니다. 승인 전 후보는 공개 목록에 나오지 않습니다.')
SUFFICIENCY = ('INSUFFICIENT', 'PARTIAL', 'SUFFICIENT')
# A candidate's rise (2026-12-11, final spec F04 re-check; simple_trend.rise_view): read from its own mentions without the
# candidate probes' own searches, so a rise is never the effect of starting a search; a name under active tracking, once its
# own search has read two whole 3-day periods, from that search (scope TRACKING, simple_trend.tracking_window)
RISE_STATES = ('RISING', 'EARLY_SIGNAL', 'STEADY', 'FALLING', 'UNKNOWN')
RISE_SCOPES = ('OWN_MENTIONS', 'TRACKING')
RISE_REASONS = ('INCREASE_WITH_EVIDENCE', 'NO_BASELINE', 'FEW_MENTIONS', 'ONE_DAY', 'DECREASE_WITH_EVIDENCE', 'SMALL_CHANGE', 'NO_INCREASE',
                'TOO_FEW_EVENTS', 'WINDOW_NOT_OBSERVED', 'NO_RECENT_EVIDENCE')
FOUND_PATHS = ('INDEPENDENT', 'APPROVED_FOOD_INSTAGRAM', 'PROBE_COTAG', 'OTHER')
SEMANTIC_VERSIONS = ('semantic-rules-v2',)   # lists whose items carry the semantic fields (canonical_name, entity_type, ...)
COMPONENTS = ('trend_score', 'popularity', 'growth', 'acceleration', 'diffusion', 'recency', 'persistence', 'market_expansion',
              'discovery_score', 'early_discovery_score', 'short_term_momentum', 'candidate_score', 'mention_popularity', 'mention_momentum')
# Contract v2 (2026-12-07, decision 7): additive only. v1 fields keep their names, types and meaning; growth and
# discovery_score stay the long-term (7 d vs 23 d) values; early_discovery_score and short_term_momentum are new and
# candidate-only; missing_reasons says why a component is null (never a zero).
# 2026-12-08 simplification round (simple-v1), additive again: candidate_score, mention_popularity, mention_momentum
# (candidate-only components) and the item field candidate_type; new_candidates is ranked by candidate_score when the
# list's algorithm_version is simple-v1.
CANDIDATE_ONLY = ('discovery_score', 'early_discovery_score', 'short_term_momentum', 'candidate_score', 'mention_popularity', 'mention_momentum')
CANDIDATE_TYPES = ('DISH', 'GENERIC_DISH', 'FOOD_PRODUCT', 'INGREDIENT', 'BRAND', 'STORE', 'FOOD_RELATED')
MOVEMENTS = ('NEW', 'UP', 'DOWN', 'SAME', 'RETURNING')
# Candidate detail (2026-12-10, final service spec F05/F06): a name is public while it was on a public candidate list in the
# last CANDIDATE_DAYS days; its own mentions by KST day and source family for SERIES_DAYS days, never added across families.
CANDIDATE_LISTS = ('new_candidates', 'early_candidates', 'candidate_rising', 'candidate_popular', 'candidate_tracked')
CANDIDATE_DAYS = 30
SERIES_DAYS = 30
FAMILIES = {'press': '언론 기사 수(같은 사건 기사 묶음은 1건, 광고성 제외)',
            'google_trends_rss': 'Google 트렌드 인기 급상승 검색어 RSS 등장 수',
            'instagram_cotag': 'Instagram 게시물 수(승인 음식 해시태그 검색 결과에서 함께 쓰인 해시태그; 2026-12-01부터 같은 범위)',
            'instagram_probe': 'Instagram 게시물 수(서비스가 후보 해시태그를 직접 검색한 결과에서 함께 쓰인 해시태그; 검색을 시작·종료하면 '
                               '보이는 양이 달라져 시간 비교에 쓰지 않음)',
            'trends_explore_related': 'Google 트렌드 관련 검색어 등장 수(수동 내보내기)',
            'foodsafety_reports': '식품안전나라 품목제조보고 수'}
KST = timezone(timedelta(hours=9))


class CandidateNotFound(LookupError):
    """No public candidate list held the name in the last CANDIDATE_DAYS days."""


def family_of(source_code, context=None):
    """The source family of a mention. An Instagram co-tag only a candidate probe's own search found is 'instagram_probe'
    (2026-12-11): how many of those are seen depends on whether the service is searching, so they are never one series with
    the approved foods' searches, whose scope has been the same since 2026-12-01."""
    code = str(source_code or '')
    if code.startswith('press'):
        return 'press'
    if code == 'instagram_cotag' and isinstance(context, dict) and context.get('found_by_probes') and not context.get('found_by_foods'):
        return 'instagram_probe'
    return code
from .source_policy import PRESS_SOURCES, SOURCES  # noqa: E402  (links: outlet, date and link of every press feed)


def press_outlet(source_code, stored=None):
    """The publication a press link came from. Each press_* source is one paper (source_policy.SOURCES name without its
    ' RSS' suffix); the document's stored outlet is the feed's author field, often a reporter's byline, which the public
    contract (outlet, date and link only) never shows (post-deploy review 2026-12-08)."""
    entry = SOURCES.get(source_code or '')
    if entry and str(source_code).startswith('press_'):
        name = entry.get('outlet') or entry['name']
        return name[:-4] if name.endswith(' RSS') else name
    return stored
BASIS = {
    'popular': '승인 음식의 인기도(Instagram 최근 7일 일평균 게시물, 모든 음식 같은 기준, 로그 정규화 0~100)',
    'rising': '승인 음식의 성장률(최근 7일 대 그 앞 23일; 검색어 트렌드 → Instagram → 언론 언급 순으로 관측된 기준 하나). '
              '실제로 늘어난 음식(성장률 50 초과, 50=변화 없음)만 올립니다',
    'trend': '유행 점수: 인기도·성장률·가속도·확산도·최근성·지속성 6개 항목 가중합(한 항목이라도 없으면 산출하지 않음)',
    'sustained': '생애주기 SUSTAINED 음식의 지속성(최근 30일 중 언급이 있던 날의 비율)',
    'resurgent': '생애주기 RESURGENT(침체 후 재상승) 음식의 성장률',
    'market': '식품안전나라 품목제조보고로 본 시장 확장(신고 증가·제조사·식품유형; 소비자 관심 아님)',
    'new_candidates': '아직 승인되지 않은 새 음식명 후보의 발견 점수(독립 기사 수·출처 다양성·최근성·증가). 확정된 음식이 아닙니다.',
    'early_candidates': '최근 처음 나타난 새 음식명 후보의 조기 발견 점수(최근 72시간 독립 기사·출처 확산·새로움·유행 문맥; 장기 이력 불필요). '
                        '유행 순위나 승인이 아니며 확정된 음식이 아닙니다.',
    'candidate_rising': '승인 전 이름 가운데 자기 언급 증가가 확인된 이름(상승 확인 rise.status=RISING): 같은 수집 범위(서비스의 후보 직접 검색 '
                        '제외)에서 최근 창(72시간, 없으면 7일)의 언급이 직전 창보다 약 25% 이상(모멘텀 65 이상) 많고, 직전 창 3건 이상·최근 창 10건 '
                        '이상·최근 창에 이틀 이상 언급. 직접 추적 중인 이름은 그 검색이 하루 전체를 읽은 최근 3일과 그 앞 3일을 같은 기준으로 '
                        '비교합니다(rise.scope=TRACKING, 검색 첫날 제외). 언급이 적거나 처음 나타나 증가율을 계산할 수 없는 이름은 초기 신호(EARLY_SIGNAL)로 이 '
                        '목록에 올리지 않습니다. 모멘텀 순. 규칙 판정만 쓰며(LLM 판정 미사용) 확정된 음식이 아닙니다.',
    'candidate_popular': '승인 전 이름 가운데 지금 많이 언급되는 이름: 구체적인 새 음식 이름, 또는 자기 관심이 늘어난 일상 음식명·재료·브랜드. '
                         '그 이름이 주제인 최근 7일 독립 언급 3건 이상, 같은 수집 범위(서비스의 후보 직접 검색 제외)의 자기 언급 인기도 순. '
                         '인기도는 지금의 관심 수준이며 증가 여부는 각 항목의 rise에 있습니다. 규칙 판정만 쓰며 확정된 음식이 아닙니다.',
    'candidate_tracked': '서비스가 지금 Instagram 해시태그로 직접 검색하며 관측 중인 승인 전 후보(규칙으로 자동 선정, 최대 5개, '
                         '연속 완전 관측일 6일이 지나면 기다리는 후보와 교대하되 증가가 확인된 이름은 유지). '
                         '최근 24시간 게시물 수 순(로그 척도, 하루 1,000개=100). 관측 기간·완전 관측일·충분성은 active_tracking에 있습니다. '
                         '검색 대상일 뿐 유행 판정이나 승인 음식이 아니며, 게시물 수는 언론 언급과 수집 범위가 달라 서로 비교하지 않습니다.',
}
# basis of a list ranked by another algorithm than the default above (by tr_rank_history.algorithm_version)
BASIS_BY_VERSION = {
    ('new_candidates', 'semantic-rules-v1'): '새로 발견된 구체적인 음식 이름(승인 전): 문서마다 그 이름이 주제인지(더 긴 이름의 일부·제품 옆 브랜드·'
                                             '다른 분야 동음이의어가 아닌지) 규칙으로 가려, 일상 음식명·흔한 재료·대형 브랜드처럼 포괄적인 이름을 '
                                             '빼고 그 이름 자체의 최근 7일 독립 언급이 3건 이상인 이름을 후보 점수(언급 인기도 0.5 + 언급 모멘텀 '
                                             '0.5)로 정렬. 규칙 판정만 쓰며(LLM 판정 미사용) 확정된 음식이나 유행 판정이 아닙니다.',
    ('new_candidates', 'semantic-rules-v2'): '새로 발견된 구체적인 음식 이름(승인 전): 문서마다 그 이름이 주제인지(더 긴 이름의 일부·제품 옆 브랜드·'
                                             '다른 분야 동음이의어가 아닌지) 규칙으로 가려, 일상 음식명·흔한 재료·대형 브랜드처럼 포괄적인 이름을 '
                                             '빼고, 같은 음식의 다른 표기(표기 변형, 한 기사에서 함께 부른 이름)를 하나로 묶어 그 음식 자체의 '
                                             '최근 7일 독립 언급이 3건 이상인 이름을 자기 언급 점수(인기도 0.5 + 모멘텀 0.5)로 정렬(막 나타나 모멘텀이 '
                                             '아직 없는 이름은 자기 언급 인기도로). 지명·국가명은 음식이 아닙니다. 규칙 판정만 '
                                             '쓰며(LLM 판정 미사용) 확정된 음식이나 유행 판정이 아닙니다.',
    ('new_candidates', 'simple-v1'): '언급이 늘고 있는 음식 관련 이름(승인 전): 최근 7일 독립 언급 3건 이상이고 언급 모멘텀(최근 72시간 대 직전 72시간, '
                                     '없으면 7일 대 7일·24시간 대 24시간)이 50 초과인 이름을 후보 점수(언급 인기도 0.5 + 언급 모멘텀 0.5)로 '
                                     '정렬. 규칙 판정만 쓰며(LLM 판정 미사용) 확정된 음식이나 유행 판정이 아닙니다.',
}
NOTES = ('점수는 서버가 저장한 계산 결과이며 algorithm_version이 바뀌면 같은 값도 다르게 계산될 수 있습니다.',
         '값이 null인 항목은 관측이 부족해 계산하지 않은 것으로 0과 다릅니다.',
         '언론 근거는 매체명·날짜·원문 링크만 제공합니다(기사 제목·본문 없음).')


def _num(v):
    return None if v is None else round(float(v), 1)


class TrendPublic:
    def __init__(self, db, environ=None):
        self.db = db
        self.environ = os.environ if environ is None else environ

    @contextmanager
    def _read(self):
        from .target_db import TargetError
        try:
            with self.db.transaction() as cur:
                t = Tx(cur, self.db.dialect)
                if self.db.dialect == 'oracle':
                    t.execute('SET TRANSACTION READ ONLY')
                    present = t.scalar('SELECT count(*) n FROM user_tables WHERE table_name=UPPER(:b_n)', {'b_n': MIGRATIONS_TABLE})
                else:
                    present = t.scalar("SELECT count(*) n FROM sqlite_master WHERE type='table' AND lower(name)=lower(:b_n)", {'b_n': MIGRATIONS_TABLE})
                if not present or (t.scalar('SELECT max(version) v FROM %s' % MIGRATIONS_TABLE) or 0) != TREND_SCHEMA_VERSION:
                    raise AnalyticsUnavailable('schema_not_ready')
                yield t
        except TargetError:
            raise AnalyticsUnavailable('storage_unavailable') from None

    @staticmethod
    def _components(row):
        c = row.get('components_json') or {}
        return {k: _num(c.get(k)) for k in COMPONENTS}

    @staticmethod
    def _missing(row):
        c = row.get('components_json') or {}
        given = c.get('missing') if isinstance(c.get('missing'), dict) else {}
        return {k: str(given.get(k) or 'NOT_COMPUTED') for k in COMPONENTS if c.get(k) is None}

    def _links(self, t, where, binds, limit=5):
        rows = t.rows("SELECT DISTINCT d.outlet, d.published_at, d.url, d.source_code FROM tr_evidence e JOIN tr_documents d ON d.doc_id=e.doc_id "
                      "JOIN tr_terms m ON m.term_id=e.term_id WHERE " + where + " AND e.status='ACTIVE' AND d.status='ACTIVE' AND d.promo=0 "
                      "AND e.source_code LIKE 'press%' ORDER BY d.published_at DESC" + t.limit(limit),
                      binds, 'tr_documents')
        return [{'outlet': press_outlet(r['source_code'], r['outlet']), 'published_at': stamp(r['published_at']), 'url': r['url']}
                for r in rows if str(r['url'] or '').startswith('https://')]

    @staticmethod
    def _semantic(row, food):
        """canonical_name, entity_type, related_brand, aliases of a candidate on a list ranked by the rule-only semantic
        refinement (algorithm_version semantic-rules-v2); null on every other list, so a shadow record never shows."""
        sem = (row.get('components_json') or {}).get('semantic') or {}
        if food or row.get('algorithm_version') not in SEMANTIC_VERSIONS or not sem.get('decision'):
            return {'canonical_name': None, 'entity_type': None, 'related_brand': None, 'aliases': []}
        return {'canonical_name': sem.get('canonical_name'), 'entity_type': sem.get('entity_type'), 'related_brand': sem.get('related_brand'),
                'aliases': [str(a) for a in sem.get('aliases') or []][:10]}

    @staticmethod
    def _tracking(row):
        """The candidate's active Instagram search and its own observation (candidate_probe.tracking_block), or None."""
        block = (row.get('components_json') or {}).get('active_tracking')
        if not isinstance(block, dict):
            return None
        obs = block.get('observation') or {}
        when = lambda v: stamp(_parse(v)) if v else None  # noqa: E731
        return {'status': block.get('status'), 'started_at': when(block.get('started_at')), 'released_at': when(block.get('released_at')),
                'release_reason': block.get('release_reason'), 'found_path': block.get('found_path') if block.get('found_path') in FOUND_PATHS else None,
                'source': 'instagram_hashtag_recent_media',
                'observation': {'posts_24h': obs.get('posts_24h'), 'posts_72h': obs.get('posts_72h'), 'posts_7d': obs.get('posts_7d'),
                                'daily': [{'date': d.get('date'), 'posts': d.get('posts'), 'complete': bool(d.get('complete'))}
                                          for d in obs.get('daily') or []][-8:],
                                'complete_days': obs.get('complete_days') or 0, 'observed_hours': obs.get('observed_hours') or 0,
                                'searches': obs.get('searches') or 0, 'failed_searches': obs.get('failed_searches') or 0,
                                'last_observed_at': when(obs.get('last_observed_at')), 'hashtag_found': obs.get('hashtag_found'),
                                'lower_bound': bool(obs.get('lower_bound')), 'growth': obs.get('growth'),
                                'sufficiency': obs.get('sufficiency') if obs.get('sufficiency') in SUFFICIENCY else 'INSUFFICIENT'}}

    @staticmethod
    def _rise(row):
        """A candidate's rise (simple_trend.rise_view) as its rank row stored it, or None (a snapshot before 2026-12-11)."""
        r = (((row.get('components_json') or {}).get('semantic') or {}).get('own') or {}).get('rise')
        if not isinstance(r, dict) or r.get('status') not in RISE_STATES:
            return None
        when = lambda v: stamp(_parse(v)) if v else None  # noqa: E731
        num = lambda v: int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # noqa: E731
        return {'status': r['status'], 'reason': r.get('reason') if r.get('reason') in RISE_REASONS else None,
                'window': r.get('window') if r.get('window') in ('24h', '72h', '7d') else None,
                'recent': num(r.get('recent')), 'previous': num(r.get('previous')), 'active_days': num(r.get('active_days')),
                'change_pct': _num(r.get('change_pct')), 'momentum': _num(r.get('momentum')), 'mentions_7d': num(r.get('mentions_7d')),
                'since': when(r.get('since')), 'scope': r.get('scope') if r.get('scope') in RISE_SCOPES else 'OWN_MENTIONS',
                'periods': TrendPublic._periods(r.get('periods'))}

    @staticmethod
    def _periods(p):
        """The two compared periods of a TRACKING rise as KST dates, or None."""
        try:
            (pf, pt), (rf, rt) = p['previous'], p['recent']
            got = [date.fromisoformat(str(x)).isoformat() for x in (pf, pt, rf, rt)]
        except (KeyError, TypeError, ValueError):
            return None
        return dict(zip(('previous_from', 'previous_to', 'recent_from', 'recent_to'), got))

    @staticmethod
    def _timeline(block):
        """A candidate's stored timeline (trend_ranking.timeline_rows), or None for a snapshot computed before 2026-12-10."""
        if not isinstance(block, dict):
            return None
        when = lambda v: stamp(_parse(v)) if v else None  # noqa: E731
        age = block.get('age_days')
        return {'first_observed_at': when(block.get('first_observed_at')), 'discovered_at': when(block.get('discovered_at')),
                'first_rising_at': when(block.get('first_rising_at')), 'tracking_started_at': when(block.get('tracking_started_at')),
                'last_observed_at': when(block.get('last_observed_at')), 'age_days': int(age) if isinstance(age, (int, float)) else None}

    @staticmethod
    def _current(t):
        """calculated_at of the newest snapshot. Every list of one scores step shares it, and a list that came out empty writes
        no row: its newest rows are then an older step's, which is not what the list holds now (2026-12-11)."""
        from .trend_store import aware, utc
        marks = {'b_k%d' % n: v for n, v in enumerate(TYPES)}
        r = t.one('SELECT max(calculated_at) m FROM tr_rank_history WHERE rank_type IN (%s)' % ','.join(':' + k for k in marks), marks)
        v = (r or {}).get('m')
        return None if v is None else aware(v) if isinstance(v, datetime) else utc(v)

    @classmethod
    def _last(cls, t, rank_type, current):
        """The list's snapshot row (snapshot_id, calculated_at) if the newest snapshot holds the list, else None (empty now)."""
        last = t.one('SELECT snapshot_id, calculated_at FROM tr_rank_history WHERE rank_type=:b_r ORDER BY calculated_at DESC' + t.limit(1),
                     {'b_r': rank_type}, 'tr_rank_history')
        return last if last and (current is None or last['calculated_at'] >= current) else None

    def lists(self, rank_type, limit):
        with self._read() as t:
            current = self._current(t)
            last = self._last(t, rank_type, current)
            rows = []
            if last:
                rows = t.rows('SELECT * FROM tr_rank_history WHERE snapshot_id=:b_s AND rank_type=:b_r ORDER BY rank_no' + t.limit(limit),
                              {'b_s': last['snapshot_id'], 'b_r': rank_type}, 'tr_rank_history')
            items = []
            for r in rows:
                food = r['subject_kind'] == 'FOOD'
                kind = (r.get('components_json') or {}).get('candidate_type')
                items.append({'rank': r['rank_no'], 'previous_rank': r['previous_rank'], 'rank_change': r['rank_change'],
                              'movement': r['movement'], 'subject': 'FOOD' if food else 'CANDIDATE',
                              'food_id': r['subject_id'] if food else None, 'candidate_id': None if food else r['subject_id'],
                              'name': r['subject_name'], 'score': _num(r['score']),
                              'components': self._components(r), 'missing_reasons': self._missing(r),
                              'evidence_confidence': r['evidence_confidence'],
                              'lifecycle_state': r['lifecycle_state'], 'verified': bool(r['verified']),
                              'candidate_type': kind if not food and kind in CANDIDATE_TYPES else None,
                              **self._semantic(r, food),
                              'active_tracking': None if food else self._tracking(r),
                              'timeline': None if food else self._timeline((r.get('components_json') or {}).get('timeline')),
                              'rise': None if food else self._rise(r),
                              'links': [] if food else self._links(t, 'm.term_id=:b_t', {'b_t': r['subject_id']}, 3)})
        version = rows[0]['algorithm_version'] if rows else None
        at = last['calculated_at'] if last else current   # an empty list is empty as of the newest snapshot
        return {'type': rank_type, 'calculated_at': stamp(at) if at else None,
                'algorithm_version': version, 'basis': BASIS_BY_VERSION.get((rank_type, version), BASIS[rank_type]),
                'notes': list(NOTES), 'items': items}

    @staticmethod
    def _v2_item(it):
        c = it.get('components') or {}
        return {'rank': it['rank'], 'previous_rank': it.get('previous_rank'), 'rank_change': it.get('rank_change'), 'movement': it.get('movement'),
                'food_id': it['food_id'], 'name': it['name'], 'public_status': it['public_status'], 'lifecycle': it.get('lifecycle'),
                'components': {k: _num(c.get(k)) for k in V2_COMPONENTS},
                'posts_7d': _num(it.get('posts_7d')), 'posts_7d_estimated': bool(it.get('estimated_7d')),
                'recent_72h': it.get('recent_72h'), 'previous_72h': it.get('previous_72h'),
                'growth_rate': _num(it.get('growth_rate')) if it.get('previous_72h') else None,
                'rising_basis': it.get('rising_basis') if it.get('public_status') == 'RISING' else None,
                'sustained_basis': it.get('sustained_basis') if it.get('public_status') == 'SUSTAINED' else None,
                'new_interest_score': _num(c.get('detection_new')), 'posts_3d': it.get('posts_recent'),
                'rising_score': _num(c.get('rising_score')) if it.get('public_status') == 'RISING' else None,
                'surge_windows': it.get('surge_windows') if it.get('public_status') == 'RISING' else None,
                'entity_type': it.get('entity_type') or 'FOOD',
                'brand_context': it.get('brand_context') if it.get('entity_type') in ('BRAND', 'STORE') else None,
                'sparkline': [{'date': p['date'], 'value': p['value'], 'state': p['state']} for p in it.get('sparkline') or []]}

    def top(self, limit=10):
        """The two public lists (trend-v2.0, F06) from the newest TOP snapshot the trend worker wrote: verified foods only."""
        from .trend_v2 import POLICY_VERSION
        with self._read() as t:
            snap = t.one('SELECT * FROM tr_top_snapshots ORDER BY calculated_at DESC' + t.limit(1), table='tr_top_snapshots')
        p = (snap or {}).get('payload_json') or {}
        out = {'policy_version': p.get('policy_version') or POLICY_VERSION, 'snapshot_id': snap['snapshot_id'] if snap else None,
               'calculated_at': stamp(snap['calculated_at']) if snap else None, 'as_of_date': p.get('as_of_day'),
               'previous_as_of_date': p.get('previous_as_of_day'), 'foods_evaluated': int(p.get('foods_evaluated') or 0), 'notes': list(TOP_NOTES)}
        for name in ('rising', 'sustained'):
            block = p.get(name) or {}
            items = [self._v2_item(it) for it in (block.get('items') or [])][:limit]
            out[name] = {'status': block.get('status') or 'INSUFFICIENT_DATA', 'ranked_by': block.get('ranked_by') or ('rising_score' if name == 'rising' else 'popularity'),
                         'basis': TOP_BASIS[name], 'items': items}
        return out

    @staticmethod
    def _v2_food(t, fid):
        """The food's trend-v2.0 evaluation: its state and the last 90 evaluated days (null = not computed, never 0)."""
        from .trend_v2 import POLICY_VERSION
        try:
            state = t.one('SELECT * FROM tr_food_state WHERE food_id=:b_f', {'b_f': fid}, 'tr_food_state')
            days = t.rows('SELECT * FROM tr_food_days WHERE food_id=:b_f AND policy_version=:b_p ORDER BY day_key DESC' + t.limit(90),
                          {'b_f': fid, 'b_p': POLICY_VERSION}, 'tr_food_days')
        except Exception:
            return None
        if not state:
            return {'policy_version': POLICY_VERSION, 'state': 'NOT_EVALUATED', 'as_of_date': None, 'components': {k: None for k in V2_COMPONENTS},
                    'public_status': None, 'lifecycle': None, 'lifecycle_since': None, 'sustained': False, 'episode_no': None, 'missing': [],
                    'posts_7d': None, 'recent_72h': None, 'previous_72h': None, 'growth_rate': None, 'rising_basis': None, 'sustained_basis': None,
                    'entity_type': None, 'days': []}
        last = days[0] if days else None
        info = ((last or {}).get('components_json') or {}).get('info') or {}
        g = info.get('growth') or {}
        return {'policy_version': POLICY_VERSION, 'state': 'EVALUATED', 'as_of_date': last['day_key'] if last else None,
                'components': {k: _num((last or {}).get(k)) for k in V2_COMPONENTS},
                'missing': list(info.get('missing') or []),
                'public_status': state['public_status'], 'lifecycle': state['lifecycle'], 'lifecycle_since': stamp(state['lifecycle_since']),
                'sustained': bool(state['sustained']), 'episode_no': state['episode_no'],
                'posts_7d': _num((last or {}).get('posts_7d')), 'recent_72h': g.get('recent_72h'), 'previous_72h': g.get('previous_72h'),
                'growth_rate': _num(g.get('rate')),
                'rising_basis': ((last or {}).get('components_json') or {}).get('rising_basis') if state['public_status'] == 'RISING' else None,
                'sustained_basis': ((last or {}).get('components_json') or {}).get('sustained_basis') if state['public_status'] == 'SUSTAINED' else None,
                'entity_type': ((last or {}).get('components_json') or {}).get('entity_type') or ('FOOD' if last else None),
                'days': [{'date': d['day_key'], 'state': d['day_state'], 'posts': d['posts'], 'popularity': _num(d['popularity']),
                          'detection': _num(d['detection']), 'tracking': _num(d['tracking']), 'public_status': d['public_status']}
                         for d in reversed(days)]}

    def food(self, food_ref):
        """food_ref: the resolved app API food reference {food_id, canonical_name, entity_kind}."""
        fid = food_ref['food_id']
        with self._read() as t:
            v2 = self._v2_food(t, fid)
            score = t.one("SELECT * FROM tr_scores WHERE subject_kind='FOOD' AND subject_id=:b_f ORDER BY calculated_at DESC" + t.limit(1),
                          {'b_f': fid}, 'tr_scores')
            life = t.one("SELECT * FROM tr_lifecycle WHERE subject_kind='FOOD' AND subject_id=:b_f", {'b_f': fid}, 'tr_lifecycle')
            since = (score['calculated_at'] if score else None)
            history = t.rows("SELECT calculated_at, trend_score, popularity, growth, lifecycle_state FROM tr_scores WHERE subject_kind='FOOD' "
                             "AND subject_id=:b_f AND calculated_at>=:b_c ORDER BY calculated_at", {'b_f': fid, 'b_c': since - timedelta(days=90)},
                             'tr_scores') if since else []
            jobs = t.rows("SELECT job_kind, status, finished_at FROM tr_jobs WHERE subject_kind='FOOD' AND subject_id=:b_f ORDER BY job_kind",
                          {'b_f': fid}, 'tr_jobs')
            links = self._links(t, '(m.food_id=:b_f OR m.alias_of_food_id=:b_f)', {'b_f': fid}, 5)
        info = ((score or {}).get('components_json') or {}).get('info') or {}
        growth, diffusion, recency = info.get('growth') or {}, info.get('diffusion') or {}, info.get('recency') or {}
        components = {k: _num(score.get(k)) for k in COMPONENTS} if score else {k: None for k in COMPONENTS}
        components['discovery_score'] = None
        given = ((score or {}).get('components_json') or {}).get('missing') or {}
        missing = {k: str(given.get(k) or ('CANDIDATE_ONLY' if k in CANDIDATE_ONLY else 'NOT_COMPUTED'))
                   for k, v in components.items() if v is None} if score else {}
        return {'food': food_ref, 'state': 'SCORED' if score else 'NOT_SCORED',
                'calculated_at': stamp(score['calculated_at']) if score else None,
                'algorithm_version': score['algorithm_version'] if score else None, 'components': components, 'missing_reasons': missing,
                'evidence_confidence': score['evidence_confidence'] if score else None,
                'lifecycle': {'state': life['state'] if life else None, 'since': stamp(life['since']) if life else None,
                              'previous_state': life['previous_state'] if life else None},
                'basis': {'growth_basis': growth.get('basis'), 'growth_bound': growth.get('bound'),
                          'diffusion_sources': list(diffusion.get('sources') or []), 'press_outlets': int(diffusion.get('press_outlets') or 0),
                          'last_mention_at': recency.get('last_mention_at') and stamp(_parse(recency['last_mention_at'])),
                          'missing_components': list((info.get('trend_score') or {}).get('missing') or [])},
                'history': [{'calculated_at': stamp(h['calculated_at']), 'trend_score': _num(h['trend_score']), 'popularity': _num(h['popularity']),
                             'growth': _num(h['growth']), 'lifecycle_state': h['lifecycle_state']} for h in history][-120:],
                'search_backfill': [{'job_kind': j['job_kind'], 'status': j['status'], 'finished_at': stamp(j['finished_at'])} for j in jobs],
                'press_links': links, 'notes': list(NOTES), 'v2': v2}

    def candidate(self, term_id, now=None):
        """One candidate name (2026-12-10, final service spec F05/F06): its list entries, timeline, current interest from
        the latest snapshot that held it, and its own mentions by KST day per source family. Only a name a public candidate
        list held in the last CANDIDATE_DAYS days is served (CandidateNotFound otherwise): an extracted name the rules
        excluded (a person, a place) is never readable here."""
        from .trend_ranking import timeline_rows
        now = now or datetime.now(timezone.utc)
        types = {'b_l%d' % n: v for n, v in enumerate(CANDIDATE_LISTS)}
        marks = ','.join(':' + k for k in types)
        with self._read() as t:
            seen = t.rows("SELECT snapshot_id, rank_type, rank_no, score, calculated_at FROM tr_rank_history WHERE rank_type IN (%s) "
                          "AND calculated_at>=:b_c AND subject_kind='TERM' AND subject_id=:b_t ORDER BY calculated_at DESC" % marks,
                          dict(types, b_c=now - timedelta(days=CANDIDATE_DAYS), b_t=term_id), 'tr_rank_history')
            term = t.one('SELECT term_id, surface_form FROM tr_terms WHERE term_id=:b_t', {'b_t': term_id}, 'tr_terms') if seen else None
            if not term:
                raise CandidateNotFound(term_id)
            row = t.one("SELECT * FROM tr_rank_history WHERE snapshot_id=:b_s AND rank_type=:b_r AND subject_kind='TERM' AND subject_id=:b_t",
                        {'b_s': seen[0]['snapshot_id'], 'b_r': seen[0]['rank_type'], 'b_t': term_id}, 'tr_rank_history')
            current, newest = [], self._current(t)
            for rank_type in CANDIDATE_LISTS:
                last = self._last(t, rank_type, newest)
                hit = next((r for r in seen if last and r['snapshot_id'] == last['snapshot_id'] and r['rank_type'] == rank_type), None)
                if hit:
                    current.append({'type': rank_type, 'rank': hit['rank_no'], 'score': _num(hit['score']), 'calculated_at': stamp(hit['calculated_at'])})
            line = self._timeline(timeline_rows(t, [term_id], now)[term_id])
            series = self._series(t, term_id, now)
            links = self._links(t, 'm.term_id=:b_t', {'b_t': term_id}, 5)
        comp = row.get('components_json') or {}
        own = (comp.get('semantic') or {}).get('own') or {}
        sem = self._semantic(row, False)
        # 2026-12-11 (F04 re-check): level and mentions from the constant collection scope (own minus what the candidate's
        # own search found), the momentum only where the rise judged two observed windows; an older snapshot keeps its values
        rise = own.get('rise') if isinstance(own.get('rise'), dict) else None
        if rise is not None:   # the rank row keeps the rise (with the constant-scope mentions) and base_popularity
            momentum = rise.get('momentum') if rise.get('status') in ('RISING', 'STEADY', 'FALLING') else None
            popularity, mentions = own.get('base_popularity'), rise.get('mentions_7d')
        else:
            momentum = own.get('momentum') if own else comp.get('mention_momentum')
            popularity = own.get('popularity') if own else comp.get('mention_popularity')
            mentions = own.get('mentions_7d') if own else None
        first = _parse(line['first_observed_at']) if line['first_observed_at'] else None
        if momentum is not None and first is not None and now - first >= timedelta(days=7):
            sufficiency = 'SUFFICIENT'
        elif popularity is not None:
            sufficiency = 'PARTIAL'
        else:
            sufficiency = 'INSUFFICIENT'
        kind = comp.get('candidate_type')
        return {'candidate_id': term_id, 'name': term['surface_form'], 'canonical_name': sem['canonical_name'], 'entity_type': sem['entity_type'],
                'candidate_type': kind if kind in CANDIDATE_TYPES else None, 'approved': False,
                'calculated_at': stamp(row['calculated_at']), 'lifecycle_state': row['lifecycle_state'],
                'evidence_confidence': row['evidence_confidence'], 'timeline': line,
                'interest': {'popularity': _num(popularity), 'momentum': _num(momentum), 'mentions_7d': mentions,
                             'by_source': [{k: s[k] for k in ('source', 'last_7d', 'previous_7d', 'change_pct')} for s in series],
                             'last_observed_at': line['last_observed_at'], 'sufficiency': sufficiency, 'rise': self._rise(row)},
                'series': [{k: s[k] for k in ('source', 'unit', 'complete', 'daily')} for s in series],
                'active_tracking': self._tracking(row), 'lists': current, 'links': links,
                'notes': list(NOTES) + ['출처마다 수집 범위가 달라 서로 더하거나 비교하지 않습니다. 인기도는 수집한 표본 안의 상대 수준입니다.']}

    @staticmethod
    def _series(t, term_id, now):
        """[{source, unit, complete, daily, last_7d, previous_7d, change_pct}] of one name: its own mentions (tr_evidence; excluded
        evidence and promotional documents left out; one per document cluster) by KST day for SERIES_DAYS days, one entry per
        source family. complete: every listed day was collected (press: a day with a successful press feed run; a day
        without one is not listed), so a 0 is a 0; otherwise only days with mentions are listed and a missing day may simply
        not have been observed. change_pct: last 7 days against the 7 before, only where both weeks were fully observed."""
        today = now.astimezone(KST).date()
        start = today - timedelta(days=SERIES_DAYS - 1)
        since = datetime.combine(start, datetime.min.time(), KST)
        rows = t.rows("SELECT e.source_code, e.observed_at, e.doc_id, e.cluster_id, e.evidence_id, e.context_json FROM tr_evidence e "
                      "LEFT JOIN tr_documents d ON d.doc_id=e.doc_id WHERE e.term_id=:b_t AND e.observed_at>=:b_c "
                      "AND e.status<>'EXCLUDED' AND (d.promo IS NULL OR d.promo=0)", {'b_t': term_id, 'b_c': since}, 'tr_evidence')
        counts = {}
        for r in rows:
            day = r['observed_at'].astimezone(KST).date()
            counts.setdefault(family_of(r['source_code'], r.get('context_json')), {}).setdefault(day, set()).add(
                r['cluster_id'] or r['doc_id'] or r['evidence_id'])
        day_sql = ("TO_CHAR(SYS_EXTRACT_UTC(started_at) + INTERVAL '9' HOUR, 'YYYY-MM-DD')" if t.oracle
                   else "date(started_at, '+9 hours')")
        press_days = {str(r['d']) for r in t.rows("SELECT DISTINCT %s d FROM tr_runs WHERE source_code LIKE 'press%%' AND started_at>=:b_c "
                                                   "AND status IN ('SUCCEEDED','NOT_MODIFIED')" % day_sql, {'b_c': since})}
        out = []
        for fam in sorted(set(counts) | ({'press'} if press_days else set())):
            by_day = {d: len(v) for d, v in counts.get(fam, {}).items()}
            complete = fam == 'press'
            if complete:
                window = (start + timedelta(days=n) for n in range(SERIES_DAYS))
                days = sorted({d for d in window if d.isoformat() in press_days} | set(by_day))
            else:
                days = sorted(by_day)
            last = _week(by_day, today, 0, press_days if complete else None)
            prev = _week(by_day, today, 7, press_days if complete else None)
            out.append({'source': fam, 'unit': FAMILIES.get(fam, fam), 'complete': complete,
                        'daily': [{'date': d.isoformat(), 'count': by_day.get(d, 0)} for d in days],
                        'last_7d': last, 'previous_7d': prev if complete else None,
                        'change_pct': round(100.0 * (last - prev) / prev, 1) if complete and last is not None and prev else None})
        return out


def _week(by_day, today, back, collected):
    """Mentions of the 7 KST days ending `back` days before today; None when a day of them was not collected (collected:
    the collected days of a complete family; None: count what is there)."""
    span = [today - timedelta(days=back + n) for n in range(7)]
    if collected is not None and not all(d.isoformat() in collected or d in by_day for d in span):
        return None
    return sum(by_day.get(d, 0) for d in span)


def _parse(text):
    from datetime import datetime
    return datetime.fromisoformat(str(text).replace('Z', '+00:00'))


# ------------------------------------------------------------------------------------------- OpenAPI parts (app_contract)

def contract_parts():
    """(paths, schemas, tags) added to the published document by app_contract.openapi()."""
    from . import app_contract as c
    score = lambda d: c.scalar('number', d, True, minimum=0, maximum=100)  # noqa: E731
    components = c.obj({
        'trend_score': score('유행 점수(6개 항목 가중합). 한 항목이라도 없으면 null'),
        'popularity': score('인기도'), 'growth': score('성장률(50=변화 없음)'), 'acceleration': score('가속도(50=변화 없음)'),
        'diffusion': score('확산도(독립 출처·매체 수)'), 'recency': score('최근성'), 'persistence': score('지속성'),
        'market_expansion': score('시장 확장(식품안전나라 신고, 소비자 관심 아님)'),
        'discovery_score': score('새 후보의 발견 점수(후보만, 장기: 최근 7일 대 그 앞 23일 증가 필요)'),
        'early_discovery_score': score('새 후보의 조기 발견 점수(후보만, v2): 최근 72시간 독립 기사·7일 확산·새로움·유행 문맥·음식다움. '
                                       '장기 이력 없이 계산되며 유행 점수·승인과 다름'),
        'short_term_momentum': score('새 후보의 단기 모멘텀(후보만, v2): 72시간 대 직전 72시간(없으면 3일 대 3일, 24시간 대 24시간), '
                                     '두 창이 모두 빠짐없이 관측된 출처만. 50=변화 없음'),
        'candidate_score': score('후보 점수(후보만, simple-v1): 0.5×언급 인기도 + 0.5×언급 모멘텀. 모멘텀이 없으면 null. '
                                 'algorithm_version=simple-v1인 new_candidates의 정렬 기준'),
        'mention_popularity': score('언급 인기도(후보만, simple-v1): 최근 7일 독립 언급 수(광고성 제외)의 로그 정규화, 100건이면 100'),
        'mention_momentum': score('언급 모멘텀(후보만, simple-v1): 72시간 대 직전 72시간(없으면 7일 대 7일, 24시간 대 24시간), '
                                  '두 창이 모두 관측된 출처만, 근거 3건 미만이면 null. 50=변화 없음')},
        '점수 구성값(0~100). null=계산하지 않음(0이 아님, 이유는 missing_reasons).')
    missing = {'type': 'object', 'required': [], 'properties': {k: c.text('미계산 이유 코드') for k in COMPONENTS},
               'description': 'null인 구성값만 이유 코드와 함께 나옵니다(v2, 0과 다름). 예: NOT_ENOUGH_OBSERVED_DAYS(장기 7일 대 23일 관측 부족), '
                              'WINDOW_NOT_OBSERVED(단기 창 미관측), TOO_FEW_EVENTS(단기 창 근거 3건 미만), NO_RECENT_EVIDENCE, NO_SHARED_BASIS, MISSING_COMPONENTS:..., '
                              'CANDIDATE_ONLY(음식에는 없는 후보 전용 항목), NOT_COMPUTED. 점수 전이면 빈 객체.'}
    link = c.obj({'outlet': c.text('매체명'), 'published_at': c.moment('기사 게시 시각.', nullable=True),
                  'url': c.text('원문 링크(https)')}, '언론 근거. 제목·본문은 제공하지 않습니다.')
    observation = c.obj({
        'posts_24h': c.scalar('integer', '최근 24시간에 게시된 관측 게시물 수(이 해시태그 검색 결과, 게시 시각 기준)', True, minimum=0),
        'posts_72h': c.scalar('integer', '최근 72시간 관측 게시물 수', True, minimum=0),
        'posts_7d': c.scalar('integer', '최근 7일 관측 게시물 수', True, minimum=0),
        'daily': c.array(c.obj({'date': c.text('KST 날짜(YYYY-MM-DD)'), 'posts': c.count('그날 게시된 관측 게시물 수'),
                                'complete': c.scalar('boolean', '그날 전체가 검색으로 관측되었으면 true(아니면 부분 관측, 0과 다름)')}),
                         '최근 8일 일별 관측(오래된 날부터)'),
        'complete_days': c.count('완전히 관측된 KST 날 수'), 'observed_hours': c.scalar('number', '첫 성공 검색 이후 시간', minimum=0),
        'searches': c.count('성공한 검색 수'), 'failed_searches': c.count('실패한 검색 수'),
        'last_observed_at': c.moment('마지막 성공 검색 시각.', nullable=True),
        'hashtag_found': c.scalar('boolean', 'Instagram에 이 해시태그가 있었는지(검색 전이면 null)', True),
        'lower_bound': c.scalar('boolean', '검색 페이지 상한에 닿은 적이 있어 게시물 수가 하한값이면 true'),
        'growth': c.scalar('number', '자기 게시물 증가율(최근 완전 관측일 대 그 전날, 50=변화 없음). 완전 관측일 2일 미만이면 null', True,
                           minimum=0, maximum=100),
        'sufficiency': c.enum(SUFFICIENCY, 'INSUFFICIENT=24시간 미만 관측, PARTIAL=24시간 이상, SUFFICIENT=연속 완전 관측일 6일 이상'
                                           '(최근 3일 대 그 앞 3일을 같은 검색으로 비교할 수 있음, 2026-12-11부터. 그 전에는 완전 관측일 3일)')},
        '능동 검색으로 모은 이 후보 자신의 게시물 관측. 같은 해시태그의 시간 변화만 비교할 수 있고 언론 언급 수와 더하거나 비교하지 않습니다.')
    tracking = c.obj({
        'status': c.enum(('ACTIVE', 'RELEASED'), 'ACTIVE=검색 중, RELEASED=검색 종료(최근 7일)'),
        'started_at': c.moment('검색 대상이 된 시각.'), 'released_at': c.moment('검색 종료 시각.', nullable=True),
        'release_reason': c.text('종료 이유: LOW_ACTIVITY, HASHTAG_NOT_FOUND, MAX_DURATION, TERM_RESOLVED, NOT_FOOD, DISABLED 등', True),
        'found_path': c.enum(FOUND_PATHS, '처음 발견된 경로: INDEPENDENT 언론·트렌드 RSS·신고, APPROVED_FOOD_INSTAGRAM 승인 음식 검색의 공동태그, '
                             'PROBE_COTAG 다른 후보 검색의 공동태그', nullable=True),
        'source': c.text('관측 출처(instagram_hashtag_recent_media: Instagram 해시태그 최근 게시물, 24시간 범위)'),
        'observation': c.ref('TrendProbeObservation')}, '능동 추적(서비스가 직접 검색 중인 후보).')
    timeline = c.obj({
        'first_observed_at': c.moment('서비스가 모은 출처에서 이 이름이 처음 언급된 시각(기사 게시·게시물 작성 시각). 수집 시작(2026-11) 전 언급은 '
                                      '알 수 없으므로 유행 시작 시점이 아니라 관측 범위 안의 첫 언급입니다.', nullable=True),
        'discovered_at': c.moment('서비스가 이 이름을 처음 추출한 시각(시스템 최초 발견).', nullable=True),
        'first_rising_at': c.moment('자기 언급 증가가 처음 확인되어(rise.status=RISING) 급상승 후보 목록에 오른 시각. 이 기준의 기록은 2026-12-11부터이며 '
                                    '(그 전 기준의 진입은 포함하지 않음) 한 번도 확인되지 않았으면 null.', nullable=True),
        'tracking_started_at': c.moment('서비스가 이 이름을 Instagram 해시태그로 직접 검색하기 시작한 시각(능동 추적). 추적한 적이 없으면 null.',
                                        nullable=True),
        'last_observed_at': c.moment('출처에서 이 이름이 마지막으로 언급된 시각.', nullable=True),
        'age_days': c.scalar('integer', 'first_observed_at부터 계산 시각까지 지난 일수(관측 범위 안의 지속 기간)', True, minimum=0)},
        '후보의 시간 정보. 기록되지 않은 시각은 null이며 추정하지 않습니다. 등록·승인 시각을 유행 시작으로 쓰지 않습니다.')
    rise = c.obj({
        'status': c.enum(RISE_STATES, 'RISING=증가 확인(직전 창보다 약 25% 이상, 양쪽 창 근거 충분), EARLY_SIGNAL=증가가 보이지만 근거 부족(초기 신호), '
                         'STEADY=뚜렷한 변화 없음, FALLING=감소 확인, UNKNOWN=비교할 수 없음'),
        'reason': c.enum(RISE_REASONS, 'NO_BASELINE=직전 창 언급 3건 미만(처음 나타나 증가율 계산 불가), FEW_MENTIONS=최근 창 언급 10건 미만, '
                         'ONE_DAY=최근 창 언급이 하루에 몰림, SMALL_CHANGE·NO_INCREASE=증가 기준 미만, TOO_FEW_EVENTS·WINDOW_NOT_OBSERVED·'
                         'NO_RECENT_EVIDENCE=비교 불가 이유', nullable=True),
        'window': c.enum(('24h', '72h', '7d'), '비교한 창 길이(최근 창 대 그 직전 같은 길이 창). scope=TRACKING이면 72h(완전 관측일 3일 대 3일)',
                         nullable=True),
        'recent': c.scalar('integer', '최근 창의 자기 언급 수(scope=TRACKING이면 직접 검색의 최근 3일 게시물 수)', True, minimum=0),
        'previous': c.scalar('integer', '직전 창의 자기 언급 수(scope=TRACKING이면 직접 검색의 그 앞 3일 게시물 수)', True, minimum=0),
        'active_days': c.scalar('integer', '최근 창에서 언급(scope=TRACKING이면 게시물)이 있던 KST 날 수', True, minimum=0),
        'change_pct': c.scalar('number', '직전 창 대비 변화율(%). 직전 창이 3건 이상일 때만, 아니면 null', True),
        'momentum': c.scalar('number', '모멘텀(50=변화 없음)', True, minimum=0, maximum=100),
        'mentions_7d': c.scalar('integer', '같은 수집 범위의 최근 7일 자기 언급 수', True, minimum=0),
        'since': c.moment('이 상태가 시작된 계산 시각(상태가 이어지는 동안 유지).', nullable=True),
        'scope': c.enum(RISE_SCOPES, 'OWN_MENTIONS=자기 언급(서비스의 후보 직접 검색 게시물 제외), TRACKING=직접 추적 중인 이름의 그 검색 '
                                     '게시물(같은 해시태그 검색이 하루 전체를 읽은 최근 3일 대 그 앞 3일; 2026-12-11 전 스냅숏은 OWN_MENTIONS)'),
        'periods': c.obj({'previous_from': c.day('직전 기간 첫 KST 날'), 'previous_to': c.day('직전 기간 마지막 KST 날'),
                          'recent_from': c.day('최근 기간 첫 KST 날'), 'recent_to': c.day('최근 기간 마지막 KST 날')},
                         'scope=TRACKING일 때 비교한 두 기간(KST 날짜). OWN_MENTIONS면 null', nullable=True)},
        '자기 관심의 증가 판정(2026-12-11). 같은 수집 범위의 두 기간만 비교합니다: 보통은 서비스가 후보를 직접 검색한 게시물을 뺀 자기 언급'
        '(검색을 시작하면 보이는 양만 늘어남), 직접 추적 중인 이름은 그 검색이 두 기간(3일씩)을 모두 다 읽은 뒤부터 그 검색 게시물(검색 첫날은 '
        '부분 관측이라 비교하지 않음). 언급이 적거나 처음 나타난 이름의 증가는 초기 신호이며 상승으로 표시하지 않습니다.')
    entry = c.obj({
        'rank': c.scalar('integer', '순위', minimum=1), 'previous_rank': c.scalar('integer', '직전 스냅숏 순위. 처음이면 null', True, minimum=1),
        'rank_change': c.scalar('integer', '직전 대비 순위 변화(+는 상승)', True),
        'movement': c.enum(MOVEMENTS, 'NEW=처음, RETURNING=90일 안에 있다가 다시 진입'),
        'subject': c.enum(('FOOD', 'CANDIDATE'), 'FOOD=승인 음식, CANDIDATE=승인 전 새 음식명 후보'),
        'food_id': c.text('승인 음식 ID. 후보면 null', True),
        'candidate_id': c.text('후보 ID(GET /trends/candidates/{candidate_id}로 상세 조회). 승인 음식 항목이면 null', True),
        'name': c.text('음식명(후보는 발견된 표기 그대로)'),
        'score': c.scalar('number', '이 목록의 정렬 기준 값', minimum=0, maximum=100), 'components': c.ref('TrendComponents'),
        'missing_reasons': c.ref('TrendMissingReasons'),
        'evidence_confidence': c.enum(CONFIDENCE, '근거 충분성'), 'lifecycle_state': c.enum(LIFECYCLE, '관측 기반 생애주기(예측 아님)'),
        'verified': c.scalar('boolean', '근거 충분성이 HIGH·MEDIUM이면 true'),
        'candidate_type': c.enum(CANDIDATE_TYPES, '후보 이름의 종류(규칙 판정, simple-v1): DISH 요리·디저트, GENERIC_DISH 일상 음식명, '
                                 'FOOD_PRODUCT 식품 제품, INGREDIENT 재료, BRAND 식품 브랜드, STORE 음식점·카페, FOOD_RELATED 음식 관련(유형 미상). '
                                 '후보 항목이면 어느 후보 목록에서나 나옴. 음식 항목, 규칙이 음식 관련으로 판정하지 않은 이름, '
                                 'simple-v1 배포 전에 계산된 스냅숏이면 null', nullable=True),
        'canonical_name': c.text('후보의 대표 이름(규칙 기반 의미 정제, semantic-rules-v2 목록만). 같은 음식의 다른 표기를 묶은 대표 표기. '
                                 '다른 목록·음식 항목이면 null', True),
        'entity_type': c.text('후보의 개체 유형(semantic-rules-v2 목록만): FOOD, FOOD_PRODUCT, INGREDIENT, BRAND 등. 다른 목록이면 null', True),
        'related_brand': c.text('후보와 관계가 확인된 브랜드(출시·판매·제조·메뉴 문맥이 있는 기사에서만, semantic-rules-v2 목록만). '
                                '확인되지 않으면 null', True),
        'aliases': c.array(c.text(), '같은 음식으로 묶인 다른 표기(semantic-rules-v2 목록만, 최대 10). 없으면 빈 목록'),
        'active_tracking': dict(tracking, nullable=True, description='이 후보를 서비스가 Instagram 해시태그로 직접 검색 중이거나 최근 7일 안에 '
                                '검색했다면 그 상태와 관측(능동 추적, probe-v1). 검색하지 않은 후보·음식 항목은 null'),
        'timeline': dict(timeline, nullable=True, description='후보의 시간 정보(2026-12-10부터 계산된 스냅숏). 음식 항목·그 전 스냅숏이면 null'),
        'rise': dict(rise, nullable=True, description='후보의 증가 판정(2026-12-11부터 계산된 스냅숏). 음식 항목·그 전 스냅숏이면 null'),
        'links': c.array(c.ref('TrendPressLink'), '후보의 언론 근거(최대 3). 음식은 빈 목록')}, '유행 목록 항목.')
    series = c.obj({
        'source': c.text('출처 묶음: press(언론), google_trends_rss, instagram_cotag(승인 음식 검색의 공동 해시태그), instagram_probe(서비스가 후보를 '
                         '직접 검색한 결과의 공동 해시태그, 2026-12-11부터 분리), trends_explore_related, foodsafety_reports'),
        'unit': c.text('세는 단위 설명'),
        'complete': c.scalar('boolean', 'true=나열된 날은 모두 수집된 날이라 0은 실제 0(press). false=언급이 있던 날만 나열하며 빠진 날은 미관측일 수 있음'),
        'daily': c.array(c.obj({'date': c.text('KST 날짜(YYYY-MM-DD)'), 'count': c.count('그날 이 이름이 언급된 수')}), '최근 30일 일별(오래된 날부터)')},
        '출처 묶음 하나의 일별 언급 수. 출처끼리 더하거나 비교하지 않습니다.')
    candidate = c.obj({
        'candidate_id': c.text('후보 ID'), 'name': c.text('발견된 표기'),
        'canonical_name': c.text('대표 이름(semantic-rules-v2 목록에서 온 경우). 없으면 null', True),
        'entity_type': c.text('개체 유형(semantic-rules-v2 목록에서 온 경우). 없으면 null', True),
        'candidate_type': c.enum(CANDIDATE_TYPES, '후보 이름의 종류(규칙 판정)', nullable=True),
        'approved': c.scalar('boolean', '항상 false: 승인 전 후보이며 확정된 음식이 아닙니다'),
        'calculated_at': c.moment('이 후보가 실린 가장 최근 스냅숏 계산 시각.'),
        'lifecycle_state': c.enum(LIFECYCLE, '자기 언급의 인기도·모멘텀으로 본 상태(승인 음식과 같은 규칙, 예측 아님). 모멘텀이 아직 없으면 '
                                  '처음 발견 14일 안은 NEW(초기 관심), 그 뒤는 INSUFFICIENT_DATA'),
        'evidence_confidence': c.enum(CONFIDENCE, '근거 충분성'),
        'timeline': c.ref('TrendTimeline'),
        'interest': c.obj({
            'popularity': score('자기 언급 인기도(최근 7일 그 이름이 주제인 독립 언급 수의 로그 척도, 100건=100; 수집한 표본 안의 상대 수준). '
                                '2026-12-11부터 같은 수집 범위(서비스가 그 후보를 직접 검색해 찾은 게시물 제외)'),
            'momentum': score('자기 언급 모멘텀(최근 창 대 직전 창, 50=변화 없음). rise가 있으면 rise.status가 RISING·STEADY·FALLING일 때의 '
                              'rise.momentum, 아니면 null(초기 신호는 증가율을 내지 않음)'),
            'mentions_7d': c.scalar('integer', '그 이름이 주제인 최근 7일 독립 언급 수(의미 정제 기록이 있을 때; 2026-12-11부터 같은 수집 범위)', True, minimum=0),
            'by_source': c.array(c.obj({'source': c.text('출처 묶음'), 'last_7d': c.scalar('integer', '최근 7일 언급 수. 수집되지 않은 날이 있으면 null', True, minimum=0),
                                        'previous_7d': c.scalar('integer', '그 앞 7일 언급 수(complete 출처만, 아니면 null)', True, minimum=0),
                                        'change_pct': c.scalar('number', '직전 7일 대비 변화율(%). 두 주가 모두 수집된 complete 출처이고 직전 값이 0보다 클 때만', True)}),
                                 '출처 묶음별 최근 7일과 직전 7일'),
            'last_observed_at': c.moment('마지막 언급 시각.', nullable=True),
            'sufficiency': c.enum(SUFFICIENCY, 'SUFFICIENT=모멘텀이 있고 첫 언급 후 7일 이상, PARTIAL=인기도만 있음, INSUFFICIENT=그 외'),
            'rise': dict(rise, nullable=True, description='증가 판정(같은 수집 범위의 두 창). 2026-12-11 전 스냅숏이면 null')},
            '현재 관심도와 변화.'),
        'series': c.array(c.ref('TrendCandidateSeries'), '출처 묶음별 최근 30일 일별 언급 수'),
        'active_tracking': dict(tracking, nullable=True, description='능동 추적(Instagram 해시태그 직접 검색) 상태와 자기 게시물 일별 관측. 없으면 null'),
        'lists': c.array(c.obj({'type': c.enum(TYPES, '목록 종류'), 'rank': c.scalar('integer', '순위', minimum=1),
                                'score': c.scalar('number', '그 목록의 정렬 기준 값', True), 'calculated_at': c.moment('스냅숏 계산 시각.')}),
                         '지금(각 목록의 최신 스냅숏) 이 후보가 실린 후보 목록. 목록에서 내려갔으면 빈 목록'),
        'links': c.array(c.ref('TrendPressLink'), '최근 언론 근거(최대 5)'),
        'notes': c.array(c.text(), '해석 주의 문구')}, '후보 하나의 상세: 시간 정보·현재 관심도·일별 언급.')
    trend_list = c.obj({'type': c.enum(TYPES, '목록 종류'), 'calculated_at': c.moment('스냅숏 계산 시각. 아직 없으면 null.', nullable=True),
                        'algorithm_version': c.text('점수 알고리즘 버전', True), 'basis': c.text('정렬 기준 설명'),
                        'notes': c.array(c.text(), '해석 주의 문구'), 'items': c.array(c.ref('TrendListEntry'))})
    food_trend = c.obj({
        'food': c.ref('FoodRef'), 'state': c.enum(('SCORED', 'NOT_SCORED'), 'NOT_SCORED=아직 점수 계산 전'),
        'calculated_at': c.moment('최근 점수 계산 시각.', nullable=True), 'algorithm_version': c.text('점수 알고리즘 버전', True),
        'components': c.ref('TrendComponents'),
        'missing_reasons': c.ref('TrendMissingReasons'),
        'evidence_confidence': c.enum(CONFIDENCE, '근거 충분성', nullable=True),
        'lifecycle': c.obj({'state': c.enum(LIFECYCLE, '현재 생애주기', nullable=True), 'since': c.moment('이 상태가 된 시각.', nullable=True),
                            'previous_state': c.enum(LIFECYCLE, '이전 생애주기', nullable=True)}, '생애주기(관측 기반, 예측 아님).'),
        'basis': c.obj({'growth_basis': c.text('성장률 기준(search_interest·instagram_graph·press)', True),
                        'growth_bound': c.enum(('EXACT', 'LOWER', 'UPPER', 'UNKNOWN'), 'LOWER=하한값(수집 상한 도달)', nullable=True),
                        'diffusion_sources': c.array(c.text(), '최근 7일 언급이 있던 독립 출처'),
                        'press_outlets': c.count('최근 7일 언급 매체 수'),
                        'last_mention_at': c.moment('마지막 언급 시각.', nullable=True),
                        'missing_components': c.array(c.text(), '유행 점수를 막은 누락 항목')}, '점수 근거 요약.'),
        'history': c.array(c.obj({'calculated_at': c.moment('계산 시각.'), 'trend_score': score('유행 점수'), 'popularity': score('인기도'),
                                  'growth': score('성장률'), 'lifecycle_state': c.enum(LIFECYCLE, '생애주기')}), '최근 90일 점수 이력(최대 120)'),
        'search_backfill': c.array(c.obj({'job_kind': c.text('과거 추세 확보 작업 종류'),
                                          'status': c.text('상태(WAITING_PROVIDER=검색 추세 제공자 승인 대기 등)'),
                                          'finished_at': c.moment('완료 시각.', nullable=True)}), '과거 검색 추세 확보 상태'),
        'press_links': c.array(c.ref('TrendPressLink'), '최근 언론 근거(최대 5)'),
        'notes': c.array(c.text(), '해석 주의 문구')})
    v2score = lambda d: c.scalar('number', d, True, minimum=0, maximum=100)  # noqa: E731
    v2components = c.obj({
        'popularity': v2score('P 인기도: 100×ln(1+최근 7일 게시물)/ln(1+1000). 고정 척도(1000건=100, 10배마다 약 +33)'),
        'growth': v2score('G 성장: 최근 3일 대 그 앞 3일(6일 모두 하루 전체를 읽은 날일 때만). 50=변화 없음'),
        'acceleration': v2score('A 가속: 연속한 3일 구간 셋의 로그 증가율 변화(9일 모두 읽은 날일 때만). 50=변화 없음'),
        'diffusion': v2score('B 확산: 최근 7일 언급이 있던 독립 출처(직접 검색·Google 트렌드 RSS·언론)와 언론 매체 수'),
        'recency': v2score('R 최근성: 마지막 실제 근거 뒤 경과 시간(반감 72시간)'),
        'sustain': v2score('S 유지: 최근 14일 중 하루 전체를 읽은 날 가운데 게시물 3건 이상인 날의 비율(읽은 날 7일 이상)'),
        'detection': v2score('D 탐지 점수 = .10P+.40G+.20A+.15B+.10R+.05S. 항목 하나라도 없으면 null'),
        'tracking': v2score('T 추적 점수 = .40P+.15G+.05A+.10B+.10R+.20S. 항목 하나라도 없으면 null')},
        'trend-v2.0 점수(0~100, 고정 척도). null=관측 부족으로 계산하지 않음(0이 아님).')
    spark = c.obj({'date': c.text('KST 날짜(YYYY-MM-DD)'), 'value': c.scalar('integer', '그날 게시물 수. 하루 전체를 읽지 못했으면 null', True, minimum=0),
                   'state': c.enum(V2_DAY_STATES, 'COMPLETE=하루 전체를 읽음, LIMITED=일부만(하한), NOT_OBSERVED=읽지 못함')}, '하루 값.')
    top_entry = c.obj({
        'rank': c.scalar('integer', '순위(1부터)', minimum=1), 'previous_rank': c.scalar('integer', '이전 날짜 스냅숏의 순위. 없으면 null', True, minimum=1),
        'rank_change': c.scalar('integer', '순위 변화(양수=상승). 이전 순위가 없으면 null', True), 'movement': c.enum(MOVEMENTS, 'NEW=이전 스냅숏에 없음'),
        'food_id': c.text('승인된 음식 ID'), 'name': c.text('대표 이름'), 'public_status': c.enum(V2_PUBLIC, '공개 상태'),
        'lifecycle': c.enum(V2_LIFECYCLE, '수집 생애주기', nullable=True), 'components': c.ref('TrendV2Components'),
        'posts_7d': c.scalar('number', '최근 7일 게시물(하루 전체를 읽은 날 기준, 7일 중 5일 이상)', True, minimum=0),
        'posts_7d_estimated': c.scalar('boolean', 'true=읽은 날이 7일보다 적어 하루 평균×7로 환산'),
        'recent_72h': c.scalar('integer', '최근 3일 게시물', True, minimum=0), 'previous_72h': c.scalar('integer', '그 앞 3일 게시물', True, minimum=0),
        'growth_rate': c.scalar('number', '(최근 3일-그 앞 3일)/그 앞 3일. 그 앞 3일이 0이거나 비교 기간이 없으면 null', True),
        'rising_basis': c.enum(('GROWTH', 'NEW_INTEREST'), 'rising 목록의 근거(trend-v2.3): GROWTH=B 관심 급증(24시간·72시간·7일 중 하나가 '
                               '평소 수준보다 크게 늘어남), NEW_INTEREST=A 신규 등장(전에 거의 없던 이름이 충분한 규모로 퍼짐, 성장률 주장 아님). '
                               'rising이 아니면 null', nullable=True),
        'rising_score': c.scalar('number', '상승 점수(증가 비율 점수와 최근 규모 P의 평균, rising 정렬 기준). rising이 아니면 null', True,
                                 minimum=0, maximum=100),
        'surge_windows': dict(c.array(c.enum(('24h', '72h', '7d'), '창'), 'B 급증이 확인된 창. B가 아니면 null'), nullable=True),
        'sustained_basis': c.enum(('SEVEN_DAY', 'EARLY'), 'sustained 목록의 근거: SEVEN_DAY=7일 인기도, EARLY=읽은 날 5일 미만 새 음식의 '
                                  '최근 3일 가운데 날 기준 조기 진입. sustained가 아니면 null', nullable=True),
        'new_interest_score': c.scalar('number', '신규 관심 점수(최근 3일 P·B·R, D 가중치). 계산하지 못하면 null', True, minimum=0, maximum=100),
        'posts_3d': c.scalar('integer', '최근 3일(모두 하루 전체를 읽은 날) 게시물 합. 아니면 null', True, minimum=0),
        'entity_type': c.enum(V2_ENTITY_TYPES, '추적 대상의 개체 유형(메타데이터, 제외 조건 아님): 음식·상품·재료·브랜드·판매점·음식 유형·레시피·먹는 방식'),
        'brand_context': dict(c.obj({
            'basis': c.enum(('BRAND_ITSELF', 'PRODUCT_DRIVEN'), 'PRODUCT_DRIVEN=최근 7일 게시물 중 다른 추적 음식을 함께 언급한 비율이 기준 이상'
                            '(상품 때문에 함께 언급), BRAND_ITSELF=브랜드·판매점 자체 언급. 게시물이 적으면 null', nullable=True),
            'posts_7d': c.scalar('integer', '최근 7일 이 대상을 언급한 Instagram 게시물(게시물 1건은 1번)', minimum=0),
            'with_other_food_share': c.scalar('number', '그중 다른 추적 음식도 언급한 비율. 게시물이 적으면 null', True, minimum=0, maximum=1),
            'top_foods': c.array(c.obj({'food_id': c.text('함께 언급된 추적 음식 ID'), 'name': c.text('이름'),
                                        'posts': c.scalar('integer', '함께 언급된 게시물 수', minimum=0)}), '함께 가장 많이 언급된 추적 음식(최대 3개)')},
            '브랜드·판매점의 언급 문맥(entity_type BRAND·STORE만, 아니면 null)'), nullable=True),
        'sparkline': c.array(c.ref('TrendV2Day'), '최근 7일(오래된 날부터)')}, '공개 목록 항목.')
    top_list = c.obj({'status': c.enum(V2_LIST_STATUS, 'OK=항목 있음, EMPTY=평가했지만 조건을 만족한 음식 없음, INSUFFICIENT_DATA=정렬 기준 점수를 계산한 음식 없음'),
                      'ranked_by': c.enum(('rising_score', 'popularity', 'detection'), '정렬 기준(rising: rising_score, sustained: popularity; detection은 trend-v2.2 이전 스냅숏)'), 'basis': c.text('목록 기준 설명'),
                      'items': c.array(c.ref('TrendTopEntry'), '최대 10개, 채우지 않음')})
    top = c.obj({'policy_version': c.text('알고리즘 버전(trend-v2.3)'), 'snapshot_id': c.text('스냅숏 ID', True),
                 'calculated_at': c.moment('스냅숏 계산 시각. 아직 없으면 null.', nullable=True),
                 'as_of_date': c.text('평가한 KST 날짜(완료된 날). 없으면 null', True),
                 'previous_as_of_date': c.text('순위 변화 비교 기준 날짜', True), 'foods_evaluated': c.count('평가한 승인 음식 수'),
                 'rising': c.ref('TrendTopList'), 'sustained': c.ref('TrendTopList'), 'notes': c.array(c.text(), '해석 주의 문구')},
                '공개 유행 목록 두 개(한 스냅숏).')
    v2food = c.obj({'policy_version': c.text('알고리즘 버전'), 'state': c.enum(('EVALUATED', 'NOT_EVALUATED'), '평가 여부'),
                    'as_of_date': c.text('마지막 평가 날짜', True), 'components': c.ref('TrendV2Components'),
                    'missing': c.array(c.text(), 'null인 항목'),
                    'public_status': c.enum(V2_PUBLIC, '공개 상태', nullable=True), 'lifecycle': c.enum(V2_LIFECYCLE, '수집 생애주기', nullable=True),
                    'lifecycle_since': c.moment('이 생애주기가 된 시각.', nullable=True), 'sustained': c.scalar('boolean', '지속 목록 조건 충족 상태'),
                    'episode_no': c.scalar('integer', '추적 회차(휴면 뒤 재진입하면 +1). 평가 전이면 null', True, minimum=1),
                    'posts_7d': c.scalar('number', '최근 7일 게시물', True, minimum=0), 'recent_72h': c.scalar('integer', '최근 3일 게시물', True, minimum=0),
                    'previous_72h': c.scalar('integer', '그 앞 3일 게시물', True, minimum=0), 'growth_rate': c.scalar('number', '3일 대 3일 변화율', True),
                    'rising_basis': c.enum(('GROWTH', 'NEW_INTEREST'), '지금 뜨는 근거(목록 항목과 같음). 아니면 null', nullable=True),
                    'sustained_basis': c.enum(('SEVEN_DAY', 'EARLY'), '지속 근거(목록 항목과 같음). 아니면 null', nullable=True),
                    'entity_type': c.enum(V2_ENTITY_TYPES, '추적 대상의 개체 유형(메타데이터). 평가 전이면 null', nullable=True),
                    'days': c.array(c.obj({'date': c.text('KST 날짜'), 'state': c.enum(V2_DAY_STATES, '그날 관측 상태'),
                                           'posts': c.scalar('integer', '게시물 수. COMPLETE=그날 전체, LIMITED=일부만 읽은 하한, NOT_OBSERVED=null', True, minimum=0),
                                           'popularity': v2score('그날 기준 P'), 'detection': v2score('그날 기준 D'), 'tracking': v2score('그날 기준 T'),
                                           'public_status': c.enum(V2_PUBLIC, '그날 공개 상태')}), '최근 90일 평가(오래된 날부터, 7/30/90일 차트용)')},
                   'trend-v2.0 평가. 평가 전이면 state=NOT_EVALUATED, 저장소 준비 전이면 null.')
    food_trend['properties']['v2'] = dict(v2food, nullable=True)
    food_trend['required'] = sorted(set(food_trend.get('required', [])) | {'v2'})
    schemas = {'TrendComponents': components, 'TrendMissingReasons': missing, 'TrendPressLink': link, 'TrendListEntry': entry, 'TrendList': trend_list,
               'TrendProbeObservation': observation, 'TrendTimeline': timeline, 'TrendRise': rise,
               'TrendListResponse': c.obj({'data': c.ref('TrendList'), 'meta': c.ref('Meta')}),
               'FoodTrend': food_trend, 'FoodTrendResponse': c.obj({'data': c.ref('FoodTrend'), 'meta': c.ref('Meta')}),
               'TrendV2Components': v2components, 'TrendV2Day': spark, 'TrendTopEntry': top_entry, 'TrendTopList': top_list, 'TrendTop': top,
               'TrendTopResponse': c.obj({'data': c.ref('TrendTop'), 'meta': c.ref('Meta')})}
    parameters = {'TrendListType': c._param('type', 'query', {'type': 'string', 'enum': list(PUBLIC_TYPES)}, '목록 종류(승인 음식 목록만)', True),
                  'TrendLimit': c._param('limit', 'query', {'type': 'integer', 'minimum': 1, 'maximum': 30, 'default': 10}, '항목 수'),
                  'TrendTopLimit': c._param('limit', 'query', {'type': 'integer', 'minimum': 1, 'maximum': 10, 'default': 10}, '목록마다 항목 수')}
    paths = {
        c.BASE_PATH + '/trends/top': c._operation(
            'getTrendTop', 'TrendInsights', '공개 유행 목록(지금 뜨는 음식·유행이 지속되는 음식)',
            '서버가 완료된 KST 날짜마다 계산해 저장한 한 스냅숏의 두 목록입니다(요청 시 계산 없음). 승인된 음식만 나오고 승인 전 후보는 나오지 않습니다. '
            '최대 10개이며 조건을 만족한 음식이 적으면 그만큼만 줍니다(채우지 않음). status로 OK·EMPTY·INSUFFICIENT_DATA를 구분합니다. '
            'Mock 서버이면 503 DATA_UNAVAILABLE입니다(가상 점수 없음).',
            ('TrendTopLimit',), 'TrendTopResponse'),
        c.BASE_PATH + '/trends/lists': _deprecated(c._operation(
            'listTrendLists', 'TrendInsights', '(이전 방식) 승인 음식 유행 분석 목록',
            '이전 알고리즘(trend-score-v2)의 승인 음식 목록 스냅숏입니다. 새 공개 목록은 /trends/top을 쓰세요. 승인 전 후보 목록(new_candidates 등)은 '
            '2026-12-14부터 공개하지 않습니다(관리자 화면 전용). Mock 서버이면 503 DATA_UNAVAILABLE입니다.',
            ('TrendListType', 'TrendLimit'), 'TrendListResponse')),
        c.BASE_PATH + '/foods/{food_id}/trend': _food_trend_operation(c),
    }
    return paths, schemas, parameters, {'name': 'TrendInsights', 'description': '유행 분석(다출처 점수·생애주기·새 후보)'}


def _deprecated(op):
    op['get']['deprecated'] = True
    return op


def _food_trend_operation(c):
    return c._operation(
        'getFoodTrend', 'TrendInsights', '음식별 유행 점수·생애주기',
        '최근 저장된 점수의 구성값, 생애주기, 점수 이력, 과거 검색 추세 확보 상태, 언론 근거 링크. 점수가 아직 없으면 state=NOT_SCORED입니다.',
        ('FoodId',), 'FoodTrendResponse', (('404', 'FoodNotFound'),))
