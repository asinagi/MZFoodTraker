"""TREND-UPGRADE-1: every weight and threshold of discovery, scoring, lifecycle and ranking, with its default.

Defaults are initial hypotheses from the request (§9) and are NOT final: admin overrides are stored in tr_settings with who
and why (TrendSettings.update), and every score row records the values it used.

Auto-approval (request 2 §7, §14): auto_approval.mode is SHADOW by default, so decisions are computed and recorded
(WOULD_APPROVE) but no approval state changes. LIMITED (stricter gates, a daily cap) and ON approve for real, and only when
the environment also says AUTO_APPROVAL_ENABLED=true and LLM_ENABLED=true; OFF stops the decision step altogether.
"""
import json
from copy import deepcopy

# v2 (2026-12-07 discovery-engine round): adds early_discovery_score and short_term_momentum beside the unchanged v1
# long-term scores (discovery_score, growth 7 d vs 23 d, trend_score); every v1 formula is kept as it was.
ALGORITHM_VERSION = 'trend-score-v2'

DEFAULTS = {
    'trend_weights': {'popularity': 0.20, 'growth': 0.25, 'acceleration': 0.15, 'diffusion': 0.15, 'recency': 0.15, 'persistence': 0.10},
    'discovery_weights': {'food': 0.30, 'growth': 0.25, 'evidence': 0.20, 'recency': 0.15, 'novelty': 0.10},
    'alpha': {'documents': 1.0, 'instagram': 1.0, 'search': 2.0},  # smoothing per day (counts) / per point (0-100 index)
    'windows': {'recent_days': 7, 'baseline_days': 23, 'short_days': 3},
    'coverage': {'recent_min_days': 5, 'baseline_min_days': 16, 'discovery_baseline_min_days': 7},
    'growth_scale': 0.7,         # score = 50 + 50*tanh(g/scale); g = ln((recent+a)/(baseline+a)); doubling ~ 88
    'acceleration_scale': 0.5,
    'recency_half_hours': 72.0,  # score = 100*exp(-hours/half)
    'watchlist': {'min_food_confidence': 60, 'min_score': 40, 'min_clusters': 2},
    'pending_approval': {'min_food_confidence': 80, 'min_score': 60, 'min_clusters': 3, 'min_sources': 2, 'alt_min_clusters': 4,
                         'recent_hours': 72},
    'dormant_days': 30,
    'rank_entry': {'min_food_confidence': 80, 'recent_hours': 72, 'min_documents': 3, 'min_sources': 2},
    'lifecycle': {'hot_popularity': 75, 'high_popularity': 60, 'rising_growth': 65, 'hot_growth': 60, 'flat_low': 40, 'flat_high': 60,
                  'declining_growth': 30, 'cooling_growth': 40, 'peaking_acceleration': 35, 'sustained_persistence': 60,
                  'dormant_persistence': 20, 'new_days': 14},
    'auto_track_on_approval': {'instagram_graph': True, 'min_free_hashtags': 6},
    'auto_approval': {'mode': 'SHADOW'},  # OFF | SHADOW | LIMITED | ON (real approval also needs AUTO_APPROVAL_ENABLED=true)
    # Gates of an automatic approval (request 2 §7 initial values). The LLM score is an entry condition, never summed into a score.
    # min_growth (2026-12-07 follow-up): the observed growth must reach the lifecycle "rising" level (lifecycle.rising_growth).
    # A steadily covered everyday food (케이크, 김밥) scores >= 75 on volume alone; growth is what tells it from a new trend.
    'auto_approval_gates': {'min_llm_food_confidence': 80, 'min_score': 75, 'min_growth': 65, 'min_diffusion': 60, 'recent_hours': 72,
                            'min_independent_docs': 3, 'min_sources': 2, 'min_provisional_hours': 24, 'min_trend_context_confidence': 60,
                            'limited_margin': 5, 'limited_daily_cap': 2, 'max_daily_approvals': 10},
    # When a term goes to the LLM, and when it goes again (request 2 §9-10): only new semantic evidence triggers a new call.
    'llm': {'min_clusters': 2, 'min_rule_confidence': 30, 'batch_size': 5, 'max_evidence': 6, 'max_attempts': 3,
            'recheck_new_evidence': 2, 'min_hours_between_calls': 24, 'rejected_recheck_days': 14},
    'review_hours': {'provisional': 6, 'watchlist': 24, 'low_frequency': 168},
    # Early Discovery Score (2026-12-07 discovery-engine round, request §4 A): needs no long-term data. It decides who is
    # looked at first (LLM queue, admin lists, the early_candidates list), never an approval by itself.
    #   burst = independent non-promotional documents in the last 72 h, spread = the 7-day diffusion (sources, outlets),
    #   newness = first seen in the last 24 h (decaying over a week; an everyday dish name or a lexicon word counts less),
    #   context = trend / product / quoted cues in the same titles, food = the rule judge's food confidence (never the LLM's).
    'early_weights': {'food': 0.25, 'burst': 0.25, 'spread': 0.20, 'newness': 0.15, 'context': 0.15},
    'early': {'burst_hours': 72, 'burst_scale': 3.0, 'new_hours': 24, 'newness_decay_hours': 96, 'context_scale': 1.5},
    # Short-term momentum (request §4 B): 24 h vs the 24 h before, 72 h vs 72 h, 3 complete KST days vs the 3 before. A source
    # counts only when both of its windows were read without a gap (max_gap_hours between successful runs; Instagram's
    # recent-media search reaches back 24 h). Never a long-term growth substitute.
    'momentum': {'max_gap_hours': 6, 'instagram_max_gap_hours': 24, 'scale': 0.7, 'min_events': 3},
    # EXPERIMENTAL early-candidate gates (request §4, §10): evaluated and recorded beside the real gates in SHADOW only.
    # They never change a state and never write tr_decisions; the real approval keeps the long-term gates above (growth >= 65).
    # The semantic gates (LLM food confidence, primary model, trend context, ad risk, not approved) are the real ones, reused.
    'early_gates': {'min_early_score': 70, 'min_momentum': 65, 'min_docs_72h': 3, 'min_sources': 2, 'min_evidence_days': 2,
                    'min_provisional_hours': 24},
    # EXPERIMENTAL gate set for candidates without search data (2026-12-08 round, request §3), recorded in SHADOW beside the
    # real gates (trend_tracks.no_search_gates) and never applied: track B (mentions) persistence instead of a long-term
    # baseline, plus the real semantic gates. Track C (product reports) is shown, never a pass.
    'no_search_gates': {'min_docs_7d': 3, 'min_sources': 2, 'min_new_evidence_days': 2, 'max_top_source_share': 0.75, 'min_momentum': 50},
    # EXPERIMENTAL early-v2 (trend_scoring.early_discovery_v2): newness is credited only after this many observed days of
    # the term's source before it was first seen. Recorded beside early-v1, used by nothing.
    'early_v2': {'prior_days': 14},
    # LLM queue (request §5): the high-recall filter keeps ambiguous names, so who is sent first is a priority order inside a
    # daily budget of first judgements (rechecks of judged terms are separate); the rest wait, nothing is dropped for budget.
    'llm_queue': {'high_recall': True, 'daily_new_terms': 300, 'per_cycle': 30, 'min_priority': 25, 'single_doc_priority': 45},
    # simple-v1 (2026-12-08 simplification round, simple_trend.py): food relevance as a gate, then popularity (independent
    # mentions of 7 days, log scale to popularity_reference_docs) and momentum (24 h / 72 h / 7 d window pairs). OBSERVE:
    # >= observe_min_docs mentions in 30 days; RANK (the public candidate list): >= rank_min_docs in 7 days and momentum
    # above rank_min_momentum (50: rising; 0: any known momentum). strict_relevance: only the name's own evidence makes it
    # food-related (the production replay of 2026-12-08 rejected context words, a low-confidence rule class and the rule's
    # catch-all BRAND class: 90 % of that list was not food). public_lists: new_candidates is built from RANK (False: the
    # legacy discovery_score list). public_stores: food stores (type STORE, place + 카페 / 떡집 names) on the public list too
    # (off since the post-deploy review of 2026-12-08: a place is not a food name; they stay OBSERVE / RANK for the admin).
    # semantic (2026-12-09): compute the rule-only semantic record of every name (parts['semantic'], admin and shadow);
    # semantic_public: new_candidates from it (simple_trend.semantic_entry) and candidate_rising / candidate_popular public.
    # On since the final service spec of 2026-12-10: on production data the rule-only RANK list put country names, brands and
    # everyday words at the top while the semantic list held specific new foods (reports/FINAL_SERVICE_ACCEPTANCE.md, F02/F04).
    # A service decision on current data, not a passed evaluation: the pre-registered R4 rule was not evaluated (HOLDOUT of
    # the semantic round failed, reports/trend-upgrade/SEMANTIC_REFINEMENT.md). False restores the RANK list.
    # context_filter: on since round 4 (R2' of SEMANTIC_V2_PREREG.md §9 passed on the T3 export of 2026-12-09: 0 of 68
    # removed documents were food evidence); documents about another domain are no mention on the public path. A switch of
    # its own, apart from semantic_public.
    'simple': {'public_lists': True, 'strict_relevance': True, 'observe_min_docs': 2, 'rank_min_docs': 3, 'rank_min_momentum': 50,
               'popularity_reference_docs': 100, 'public_stores': False, 'semantic': True,
               'semantic_public': True, 'entity_merge': True, 'context_filter': True, 'momentum_alpha': None,
               'momentum_min_events': None,
               # rise evidence (2026-12-11, final spec F04 re-check): a candidate's increase counts as RISING only with enough
               # of its own mentions on both sides of the comparison (simple_trend.rise_view); fewer is an early signal
               'rise_min_recent': 10, 'rise_min_previous': 3, 'rise_min_days': 2},
    'simple_weights': {'popularity': 0.5, 'momentum': 0.5},
    # limited active tracking of new candidates (candidate_probe, round 4: owner decision 2026-12-09, real Instagram searches of
    # rule-chosen names; 3 -> 5 slots with rotation on 2026-12-10, final service spec F03; enabled=false releases every probe and
    # the core plans no probe search)
    'candidate_probe': {'enabled': True, 'max_probes': 5, 'min_free_hashtags': 6, 'min_hours': 72, 'max_days': 14, 'min_posts_72h': 3,
                        'cooldown_days': 7, 'not_found_runs': 2, 'rotate': True},
    # trend-v2.0 (2026-12-14 integrated round, request F03-F05; trend_v2.py). Detection (D) and tracking (T) weights, the
    # fixed scales, the public gates, the collection lifecycle with its hysteresis and the cadence per lifecycle. One source of
    # truth: every value is validated (_check_v2), each change is a revision in tr_settings with a SETTING_CHANGED event
    # (before/after), and a change can be rolled back from that history (trend_admin.rollback_setting).
    'v2_detection_weights': {'popularity': 0.10, 'growth': 0.40, 'acceleration': 0.20, 'diffusion': 0.15, 'recency': 0.10, 'sustain': 0.05},
    'v2_tracking_weights': {'popularity': 0.40, 'growth': 0.15, 'acceleration': 0.05, 'diffusion': 0.10, 'recency': 0.10, 'sustain': 0.20},
    'v2': {'x_ref_posts_7d': 1000, 'p_min_days': 5, 'growth_scale': 0.7, 'acceleration_scale': 0.7, 'recency_half_hours': 72.0,
           'diffusion_scale': 2.5, 'sustain_days': 14, 'sustain_min_days': 7, 'sustain_min_posts': 3,
           'grace_hours': 6, 'backfill_days': 45,
           # trend-v2.3 (2026-12-15) A emergence: the recent scale (the last new_min_days days read whole, >= new_min_posts_3d
           # posts on >= new_min_active_days of them), absent before (background posts -- posts of the OTHER Instagram searches
           # naming it -- <= emerge_max_prior_per_day per read day over the read days among the emerge_prior_days ending
           # emerge_gap_days before the day, cut at the 30-day Instagram retention; >= emerge_min_prior_observed_days read days)
           # and spreading (>= emerge_min_spread background posts in 7 days, or a press / Google Trends RSS mention)
           'new_min_days': 3, 'new_min_posts_3d': 30, 'new_min_active_days': 2,
           'emerge_prior_days': 21, 'emerge_gap_days': 7, 'emerge_min_prior_observed_days': 5, 'emerge_max_prior_per_day': 0.25,
           'emerge_min_spread': 3,
           # trend-v2.3 B surge: a window of 24 h / 72 h / 7 days (all read whole) against the usual level, the mean of the read
           # days in the surge_baseline_days before it (>= surge_min_baseline_days of them): at least min_recent posts, an
           # absolute increase of min_increase and a ratio (c+1)/(e+1) of min_ratio
           'surge_baseline_days': 14, 'surge_min_baseline_days': 3,
           'surge_min_recent_24h': 10, 'surge_min_increase_24h': 8, 'surge_min_ratio_24h': 2.0,
           'surge_min_recent_72h': 15, 'surge_min_increase_72h': 10, 'surge_min_ratio_72h': 1.5,
           'surge_min_recent_7d': 25, 'surge_min_increase_7d': 15, 'surge_min_ratio_7d': 1.3,
           # brands and stores (entity type metadata) use both detectors; they need >= brand_min_food_context background posts
           # (food posts of the other searches naming them) in 7 days, and at most rising_max_brand_store of them are in the
           # rising list (the rest stay evaluated, the list is never padded). brand_context says whether their posts are mostly
           # about other tracked foods (PRODUCT_DRIVEN: share >= brand_product_share of >= brand_min_posts posts in 7 days).
           'brand_min_food_context': 3, 'rising_max_brand_store': 3, 'brand_product_share': 0.5, 'brand_min_posts': 5},
    # mode ON: the worker applies the transitions and the core scheduler searches a COOLING food every cooling_hours and a
    # DORMANT one every dormant_hours (slots stay on fixed multiples); SHADOW: states are evaluated and recorded, the search
    # interval is unchanged; OFF: no evaluation.
    'v2_lifecycle': {'mode': 'ON', 'cooling_p': 30, 'cooling_days': 3, 'cooling_fast_p': 20, 'decline_max_growth': 40,
                     'reactivate_p': 30, 'reactivate_days': 3, 'dormant_p': 20, 'dormant_days': 14, 'dormant_max_posts_7d': 10,
                     # trend-v2.3 (2026-12-15): P = 100*ln(1+x7)/ln(1+1000), so P 60 = 62 posts in 7 days (~9 a day) enters
                     # (3 days in a row) and the list keeps a food while P >= 50 (31 posts, ~4.4 a day) and >= 30 posts; the
                     # old keep level P 40 was 15 posts a week (~2 a day), too low to call it popular
                     'reversal_growth': 60, 'wake_posts_24h': 3, 'sustained_enter_p': 60, 'sustained_enter_posts_7d': 60,
                     'sustained_enter_days': 3, 'sustained_keep_p': 50, 'sustained_keep_posts_7d': 30,
                     'cooling_hours': 6, 'dormant_hours': 168,
                     # trend-v2.1: a new food with fewer than p_min_days read days counts a day toward the sustained entry
                     # from its last v2.new_min_days days (all read whole); still sustained_enter_days days in a row, so one
                     # viral day never enters
                     'sustained_early': True},
    # trend-v2.3 rule-based automatic approval (rule_approval.py, owner request 2026-12-15 §5): a candidate whose own probe
    # search showed the A volume (v2.new_min_* on its last consecutive complete days) and that the rule-only semantic
    # refinement keeps as a specific food subject is approved without any LLM output, at most max_per_day a day; its hashtag
    # is the probe's, already inside the 7-day window, so the approval costs no new unique tag.
    'rule_auto_approval': {'enabled': True, 'max_per_day': 3, 'max_age_days': 2},
    'backfill': {'enabled_kinds':['TS_90D', 'TS_12M', 'TS_5Y', 'RELATED', 'REGION'], 'refresh_days': {'TS_90D': 1, 'TS_12M': 7, 'TS_5Y': 30,
                 'RELATED': 7, 'REGION': 7}, 'max_concurrency': 1, 'stop_hours_after_block': 24},
}
EDITABLE = ('trend_weights', 'discovery_weights', 'alpha', 'growth_scale', 'acceleration_scale', 'recency_half_hours', 'watchlist',
            'pending_approval', 'dormant_days', 'rank_entry', 'lifecycle', 'auto_track_on_approval', 'auto_approval', 'auto_approval_gates',
            'llm', 'review_hours', 'early_weights', 'early', 'momentum', 'early_gates', 'llm_queue', 'no_search_gates',
            'early_v2', 'simple', 'simple_weights', 'candidate_probe', 'v2_detection_weights', 'v2_tracking_weights', 'v2', 'v2_lifecycle',
            'rule_auto_approval')
MODES = ('OFF', 'SHADOW', 'LIMITED', 'ON')
V2_MODES = ('OFF', 'SHADOW', 'ON')
_SCORE_KEYS = {'v2': (),
               'v2_lifecycle': ('cooling_p', 'cooling_fast_p', 'decline_max_growth', 'reactivate_p', 'dormant_p', 'reversal_growth',
                                'sustained_enter_p', 'sustained_keep_p')}
_INT_KEYS = {'v2': ('p_min_days', 'sustain_days', 'sustain_min_days', 'backfill_days', 'new_min_days', 'new_min_active_days',
                    'rising_max_brand_store', 'brand_min_posts', 'emerge_prior_days', 'emerge_gap_days', 'emerge_min_prior_observed_days',
                    'surge_baseline_days', 'surge_min_baseline_days'),
             'v2_lifecycle': ('cooling_days', 'reactivate_days', 'dormant_days', 'sustained_enter_days')}


class SettingsError(ValueError):
    pass


def _check(key, value):
    if key not in EDITABLE:
        raise SettingsError('이 설정은 바꿀 수 없습니다: %s' % key)
    default = DEFAULTS[key]
    if isinstance(default, dict):
        if not isinstance(value, dict) or set(value) - set(default):
            raise SettingsError('%s: 알 수 없는 항목' % key)
        for k, v in value.items():
            if key == 'auto_approval' and k == 'mode':
                if v not in MODES:
                    raise SettingsError('auto_approval.mode: ' + '/'.join(MODES))
                continue
            if key == 'v2_lifecycle' and k == 'mode':
                if v not in V2_MODES:
                    raise SettingsError('v2_lifecycle.mode: ' + '/'.join(V2_MODES))
                continue
            if default[k] is None and v is None:   # an optional override left unset (simple.momentum_alpha)
                continue
            if isinstance(default[k], bool):
                if not isinstance(v, bool):
                    raise SettingsError('%s.%s: true/false' % (key, k))
            elif not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                raise SettingsError('%s.%s: 0 이상의 숫자' % (key, k))
        if key == 'candidate_probe':
            merged = dict(default, **value)
            if merged['max_probes'] > 5 or merged['min_free_hashtags'] < 6 or merged['max_days'] < 1 or merged['not_found_runs'] < 1:
                raise SettingsError('candidate_probe: max_probes <= 5 (the core cap query_planner.PROBE_MAX), min_free_hashtags >= 6 (the core reserve), '
                                    'max_days >= 1, not_found_runs >= 1')
        if key == 'rule_auto_approval':
            merged = dict(default, **value)
            if merged['max_per_day'] > 10 or merged['max_age_days'] > 7:
                raise SettingsError('rule_auto_approval: max_per_day <= 10, max_age_days <= 7')
        if key in ('v2', 'v2_lifecycle'):
            _check_v2(key, dict(default, **value))
        if key.endswith('_weights'):
            merged = dict(default, **value)
            if abs(sum(merged.values()) - 1.0) > 1e-6:
                raise SettingsError('%s: 가중치 합은 1이어야 합니다' % key)
    elif not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise SettingsError('%s: 0보다 큰 숫자' % key)


def _check_v2(key, m):
    """Ranges and orderings of the trend-v2.0 values (request F05: hysteresis must stay a hysteresis)."""
    for k in _SCORE_KEYS[key]:
        if not 0 <= m[k] <= 100:
            raise SettingsError('%s.%s: 0~100' % (key, k))
    for k in _INT_KEYS[key]:
        if not isinstance(m[k], int) or m[k] < 1:
            raise SettingsError('%s.%s: 1 이상의 정수' % (key, k))
    if key == 'v2':
        if m['x_ref_posts_7d'] <= 1 or m['growth_scale'] <= 0 or m['acceleration_scale'] <= 0 or m['recency_half_hours'] <= 0 \
                or m['diffusion_scale'] <= 0:
            raise SettingsError('v2: x_ref_posts_7d > 1, 척도(scale·half) > 0')
        if m['p_min_days'] > 7 or m['sustain_min_days'] > m['sustain_days'] or m['sustain_days'] > 30:
            raise SettingsError('v2: p_min_days <= 7, sustain_min_days <= sustain_days <= 30')
        if any(m['surge_min_ratio_' + w] < 1 for w in ('24h', '72h', '7d')) or m['surge_min_baseline_days'] > m['surge_baseline_days'] \
                or m['surge_baseline_days'] > 28:
            raise SettingsError('v2: surge_min_ratio_* >= 1, surge_min_baseline_days <= surge_baseline_days <= 28')
        if m['emerge_prior_days'] + m['emerge_gap_days'] > 29 or m['emerge_min_prior_observed_days'] > m['emerge_prior_days']:
            raise SettingsError('v2: emerge_prior_days + emerge_gap_days <= 29 (Instagram 보관 30일), '
                                'emerge_min_prior_observed_days <= emerge_prior_days')
        if m['grace_hours'] > 48 or m['backfill_days'] > 90:
            raise SettingsError('v2: grace_hours <= 48, backfill_days <= 90')
        if m['new_min_days'] > 7 or m['new_min_active_days'] > m['new_min_days']:
            raise SettingsError('v2: new_min_days <= 7, new_min_active_days <= new_min_days')
        if not 0 < m['brand_product_share'] <= 1 or m['rising_max_brand_store'] > 10:
            raise SettingsError('v2: 0 < brand_product_share <= 1, rising_max_brand_store <= 10')
    else:
        if not m['dormant_p'] <= m['cooling_p'] or not m['cooling_fast_p'] <= m['cooling_p'] or m['reactivate_p'] < m['cooling_p']:
            raise SettingsError('v2_lifecycle: dormant_p <= cooling_p, cooling_fast_p <= cooling_p, reactivate_p >= cooling_p')
        if m['sustained_keep_p'] > m['sustained_enter_p'] or m['sustained_keep_posts_7d'] > m['sustained_enter_posts_7d']:
            raise SettingsError('v2_lifecycle: 유지 기준은 진입 기준보다 높을 수 없습니다(히스테리시스)')
        if m['dormant_days'] < m['cooling_days']:
            raise SettingsError('v2_lifecycle: dormant_days >= cooling_days')
        if not 1 <= m['cooling_hours'] <= m['dormant_hours'] <= 24 * 28:
            raise SettingsError('v2_lifecycle: 1 <= cooling_hours <= dormant_hours <= 672')


class TrendSettings:
    def __init__(self, store):
        self.store = store

    def load(self):
        values = deepcopy(DEFAULTS)
        try:
            with self.store.tx() as t:
                rows = t.rows('SELECT setting_key, value_json FROM tr_settings', table='tr_settings')
        except Exception:
            rows = []
        for r in rows:
            if r['setting_key'] in EDITABLE:
                v = r['value_json']
                values[r['setting_key']] = dict(values[r['setting_key']], **v) if isinstance(values[r['setting_key']], dict) else v
        return values

    def update(self, key, value, actor, reason):
        _check(key, value)
        if not isinstance(actor, str) or not actor.strip() or not isinstance(reason, str) or not reason.strip():
            raise SettingsError('변경자와 사유가 필요합니다')
        now = self.store.now()
        with self.store.tx() as t:
            old = t.one('SELECT * FROM tr_settings WHERE setting_key=:b_k', {'b_k': key}, 'tr_settings')
            if old:
                t.update('tr_settings', {'setting_key': key}, {'value_json': value, 'updated_at': now, 'updated_by': actor[:200],
                                                               'reason': reason[:1000], 'revision': old['revision'] + 1})
            else:
                t.insert('tr_settings', dict(setting_key=key, value_json=value, updated_at=now, updated_by=actor[:200], reason=reason[:1000],
                                             revision=1))
            self.store.event(t, 'SETTING', key, 'SETTING_CHANGED', actor, reason, details={'before': old['value_json'] if old else None,
                                                                                           'after': value})
        return self.load()


    def history(self, key=None, limit=50):
        """SETTING_CHANGED events, newest first: who, why, before and after (the rollback source)."""
        with self.store.tx() as t:
            where, binds = (" AND subject_id=:b_k", {'b_k': key}) if key else ('', {})
            return t.rows("SELECT * FROM tr_events WHERE subject_kind='SETTING' AND action IN ('SETTING_CHANGED','SETTING_ROLLED_BACK')" + where +
                          " ORDER BY occurred_at DESC" + t.limit(limit), binds, 'tr_events')

    def rollback(self, event_id, actor, reason):
        """Restores the value a SETTING_CHANGED event replaced (its 'before'; no override = back to the default) as a new
        revision with its own event. The restored value is validated like any change."""
        if not isinstance(actor, str) or not actor.strip() or not isinstance(reason, str) or not reason.strip():
            raise SettingsError('변경자와 사유가 필요합니다')
        now = self.store.now()
        with self.store.tx() as t:
            ev = t.one("SELECT * FROM tr_events WHERE event_id=:b_e AND subject_kind='SETTING' AND action='SETTING_CHANGED'", {'b_e': event_id},
                       'tr_events')
            if not ev:
                raise SettingsError('되돌릴 설정 변경 기록이 없습니다')
            key, before = ev['subject_id'], (ev['details_json'] or {}).get('before')
            if key not in EDITABLE:
                raise SettingsError('이 설정은 바꿀 수 없습니다: %s' % key)
            old = t.one('SELECT * FROM tr_settings WHERE setting_key=:b_k', {'b_k': key}, 'tr_settings')
            if before is None:
                t.execute('DELETE FROM tr_settings WHERE setting_key=:b_k', {'b_k': key})
            else:
                _check(key, before)
                if old:
                    t.update('tr_settings', {'setting_key': key}, {'value_json': before, 'updated_at': now, 'updated_by': actor[:200],
                                                                   'reason': reason[:1000], 'revision': old['revision'] + 1})
                else:
                    t.insert('tr_settings', dict(setting_key=key, value_json=before, updated_at=now, updated_by=actor[:200],
                                                 reason=reason[:1000], revision=1))
            self.store.event(t, 'SETTING', key, 'SETTING_ROLLED_BACK', actor, reason,
                             details={'before': old['value_json'] if old else None, 'after': before, 'rolled_back_event': event_id})
        return self.load()


def fingerprint(values):
    return json.dumps({k: values[k] for k in sorted(values)}, ensure_ascii=False, sort_keys=True)
