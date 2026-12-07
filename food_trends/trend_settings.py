"""TREND-UPGRADE-1: every weight and threshold of discovery, scoring, lifecycle and ranking, with its default.

Defaults are initial hypotheses from the request (§9) and are NOT final: admin overrides are stored in tr_settings with who
and why (TrendSettings.update), and every score row records the values it used.

Auto-approval (request 2 §7, §14): auto_approval.mode is SHADOW by default, so decisions are computed and recorded
(WOULD_APPROVE) but no approval state changes. LIMITED (stricter gates, a daily cap) and ON approve for real, and only when
the environment also says AUTO_APPROVAL_ENABLED=true and LLM_ENABLED=true; OFF stops the decision step altogether.
"""
import json
from copy import deepcopy

ALGORITHM_VERSION = 'trend-score-v1'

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
    'backfill': {'enabled_kinds': ['TS_90D', 'TS_12M', 'TS_5Y', 'RELATED', 'REGION'], 'refresh_days': {'TS_90D': 1, 'TS_12M': 7, 'TS_5Y': 30,
                 'RELATED': 7, 'REGION': 7}, 'max_concurrency': 1, 'stop_hours_after_block': 24},
}
EDITABLE = ('trend_weights', 'discovery_weights', 'alpha', 'growth_scale', 'acceleration_scale', 'recency_half_hours', 'watchlist',
            'pending_approval', 'dormant_days', 'rank_entry', 'lifecycle', 'auto_track_on_approval', 'auto_approval', 'auto_approval_gates',
            'llm', 'review_hours')
MODES = ('OFF', 'SHADOW', 'LIMITED', 'ON')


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
            if isinstance(default[k], bool):
                if not isinstance(v, bool):
                    raise SettingsError('%s.%s: true/false' % (key, k))
            elif not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                raise SettingsError('%s.%s: 0 이상의 숫자' % (key, k))
        if key.endswith('_weights'):
            merged = dict(default, **value)
            if abs(sum(merged.values()) - 1.0) > 1e-6:
                raise SettingsError('%s: 가중치 합은 1이어야 합니다' % key)
    elif not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise SettingsError('%s: 0보다 큰 숫자' % key)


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


def fingerprint(values):
    return json.dumps({k: values[k] for k in sorted(values)}, ensure_ascii=False, sort_keys=True)
