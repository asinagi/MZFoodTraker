"""trend-v2.0 (2026-12-14 integrated round, request F02-F06): the observation protocol, the scores, the lifecycle, the public
lists, the worker step (idempotent, restart-safe), the settings and the public API surface."""
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from food_trends import trend_v2 as v2
from food_trends.trend_settings import DEFAULTS, SettingsError, TrendSettings, _check
from food_trends.trend_store import TrendStore

KST = timezone(timedelta(hours=9))
S = deepcopy(DEFAULTS)
D0 = date(2026, 12, 1)


def at(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def hourly_runs(first, last, every=1, query='Q1', coverage='COMPLETE', oldest=None):
    """Successful searches from `first` 00:00 KST to the end of `last` (+1 h so the last day is read whole)."""
    out, t = [], at(first, 0)
    end = at(last, 0) + timedelta(days=1, hours=1)
    while t <= end:
        out.append({'run_id': 'R%s%s' % (query, t.isoformat()), 'query_id': query, 'observed_at': t, 'coverage': coverage, 'observed': True,
                    'oldest': oldest(t) if oldest else None})
        t += timedelta(hours=every)
    return out


def posts_by_day(counts, query='Q1', start=D0):
    """counts[i] posts on start+i, one every 20 minutes from 01:00."""
    out = []
    for i, n in enumerate(counts):
        d = start + timedelta(days=i)
        for k in range(n):
            out.append(('P%s_%d_%s' % (d.isoformat(), k, query), at(d, 1) + timedelta(minutes=20 * (k % 60)), query))
    return out


def days_map(counts, every=1, start=D0):
    last = start + timedelta(days=len(counts) - 1)
    runs = hourly_runs(start - timedelta(days=1), last, every)
    return v2.protocol_days(runs, posts_by_day(counts, start=start), [start + timedelta(days=i) for i in range(len(counts))])


class ProtocolTest(unittest.TestCase):
    def test_duplicates_count_once_and_zero_is_not_null(self):
        runs = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=1))
        posts = posts_by_day([3, 0])
        posts += [(k, t, 'Q1') for k, t, _ in posts]   # every post returned by a second run
        days = v2.protocol_days(runs, posts, [D0, D0 + timedelta(days=1), D0 + timedelta(days=5)])
        self.assertEqual((days[D0]['state'], days[D0]['posts']), ('COMPLETE', 3))
        self.assertEqual((days[D0 + timedelta(days=1)]['state'], days[D0 + timedelta(days=1)]['posts']), ('COMPLETE', 0))   # a real zero
        self.assertEqual((days[D0 + timedelta(days=5)]['state'], days[D0 + timedelta(days=5)]['posts']), ('NOT_OBSERVED', None))

    def test_page_capped_runs_read_only_back_to_their_oldest_post(self):
        # every search capped and returning only the last 2 hours: the day is never read whole
        runs = hourly_runs(D0, D0, coverage='LIMITED', oldest=lambda t: t - timedelta(hours=2))
        runs = [r for r in runs if r['observed_at'].hour % 4 == 0]
        days = v2.protocol_days(runs, posts_by_day([30]), [D0])
        self.assertEqual(days[D0]['state'], 'LIMITED')
        self.assertIsNone(days[D0]['posts'])
        self.assertGreater(days[D0]['lower_bound'], 0)
        # hourly capped searches that each reach back 2 hours chain into whole days: complete
        chained = hourly_runs(D0 - timedelta(days=1), D0, coverage='LIMITED', oldest=lambda t: t - timedelta(hours=2))
        self.assertEqual(v2.protocol_days(chained, posts_by_day([30]), [D0])[D0]['state'], 'COMPLETE')

    def test_collection_frequency_does_not_change_counts(self):
        counts = [5, 8, 13, 21, 34, 55, 89]
        hourly, six = days_map(counts, every=1), days_map(counts, every=6)
        self.assertEqual({d: r['posts'] for d, r in hourly.items()}, {d: r['posts'] for d, r in six.items()})
        end = D0 + timedelta(days=6)
        self.assertEqual(v2.growth(hourly, end, S['v2']), v2.growth(six, end, S['v2']))

    def test_failed_run_breaks_the_day(self):
        runs = hourly_runs(D0 - timedelta(days=1), D0, every=12)    # 00:00 and 12:00 searches, each reading 24 h back
        closing = at(D0, 0) + timedelta(days=1)
        self.assertEqual(v2.protocol_days(runs, posts_by_day([4]), [D0])[D0]['state'], 'COMPLETE')
        for r in runs:
            if r['observed_at'] == closing:
                r['observed'] = False   # the search that would read the day's end failed: NOT_OBSERVED value, no read
        days = v2.protocol_days(runs, posts_by_day([4]), [D0])
        self.assertEqual((days[D0]['state'], days[D0]['posts']), ('LIMITED', None))   # the 12:00 search read half of it
        for r in runs:
            if r['observed_at'] == at(D0, 12):
                r['observed'] = False
        self.assertEqual(v2.protocol_days(runs, posts_by_day([4]), [D0])[D0]['state'], 'NOT_OBSERVED')

    def test_query_set_change_blocks_growth(self):
        runs = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=5))
        runs += hourly_runs(D0 + timedelta(days=2), D0 + timedelta(days=5), query='Q2')   # an alias search added on day 3
        posts = posts_by_day([5, 5, 5, 5, 5, 5]) + posts_by_day([0, 0, 0, 40, 40, 40], query='Q2')
        days = v2.protocol_days(runs, posts, [D0 + timedelta(days=i) for i in range(6)])
        self.assertEqual((days[D0]['queries'], days[D0 + timedelta(days=1)]['queries']), (['Q1'], ['Q1', 'Q2']))
        g, info = v2.growth(days, D0 + timedelta(days=5), S['v2'])
        self.assertEqual((g, info['reason']), (None, 'QUERY_SET_CHANGED'))   # the alias's posts are no growth
        # an alias search that starts mid-day reads only part of its first day: that day is LIMITED
        late = [r for r in runs if r['query_id'] == 'Q1' or r['observed_at'] >= at(D0 + timedelta(days=2), 6)]
        days = v2.protocol_days(late, posts, [D0 + timedelta(days=i) for i in range(6)])
        self.assertEqual(days[D0 + timedelta(days=1)]['state'], 'LIMITED')


class ScoreTest(unittest.TestCase):
    def test_popularity_is_a_fixed_scale(self):
        dm = days_map([100] * 7)
        p, info = v2.popularity(dm, D0 + timedelta(days=6), S['v2'])
        self.assertEqual(info['posts_7d'], 700)
        self.assertEqual(p, 94.8)   # 100*ln(701)/ln(1001), whatever the other foods are
        p10, _ = v2.popularity(days_map([10] * 7), D0 + timedelta(days=6), S['v2'])
        self.assertEqual(p10, round(100 * __import__('math').log(71) / __import__('math').log(1001), 1))

    def test_growth_from_low_and_zero_bases(self):
        dm = days_map([0, 1, 0, 2, 2, 1])   # 1 -> 5
        g, info = v2.growth(dm, D0 + timedelta(days=5), S['v2'])
        self.assertEqual((info['previous_72h'], info['recent_72h']), (1, 5))
        self.assertGreater(g, 80)
        self.assertEqual(info['rate'], 4.0)
        dm = days_map([0, 0, 0, 3, 4, 5])   # previous 0: score, but no rate
        g, info = v2.growth(dm, D0 + timedelta(days=5), S['v2'])
        self.assertIsNone(info['rate'])
        self.assertGreater(g, 95)

    def test_a_missing_component_nulls_d_and_t(self):
        dm = days_map([5] * 8)   # 8 days: no acceleration (needs 9)
        ev = v2.evaluate_day(dm, D0 + timedelta(days=7), {}, [], S)
        self.assertIsNone(ev['components']['acceleration'])
        self.assertIsNone(ev['components']['detection'])
        self.assertIsNone(ev['components']['tracking'])
        self.assertIsNotNone(ev['components']['detection_short'])   # admin-only variant
        self.assertIn('acceleration', ev['info']['missing'])
        self.assertFalse(ev['rising'])

    def rising(self, counts, ctx=None):
        dm = days_map(counts)
        d = D0 + timedelta(days=len(counts) - 1)
        times = sorted(p[1] for p in posts_by_day(counts))
        ctx = ctx or {'press': {d - timedelta(days=1): 2}, 'press_observed': {d - timedelta(days=i) for i in range(7)},
                      'outlets': {d - timedelta(days=1): {'a', 'b', 'c'}}, 'rss': {}, 'rss_observed': set(), 'evidence_times': []}
        return v2.evaluate_day(dm, d, ctx, times, S)

    def test_surge_is_a_rise_over_the_usual_level(self):
        # trend-v2.3 B: 24 h / 72 h / 7 days against the mean of the read days before the window
        ev = self.rising([4, 4, 4, 4, 4, 4, 10, 20, 40])
        self.assertTrue(ev['rising'], ev['gate'])
        self.assertIn('72h', ev['info']['surge']['fired'])
        self.assertIsNotNone(ev['components']['rising_score'])
        low = self.rising([0, 0, 0, 0, 0, 0, 1, 1, 3])           # a handful of posts is never a surge (absolute floors)
        self.assertFalse(low['rising'])
        small = self.rising([0, 0, 0, 0, 0, 0, 2, 3, 4])
        self.assertFalse(small['rising'])
        zero = self.rising([0, 0, 0, 0, 0, 0, 5, 12, 20])        # a usual level of 0 still compares
        self.assertTrue(zero['rising'], zero['gate'])
        spike = self.rising([5, 5, 5, 5, 5, 5, 0, 0, 60])        # a sharp day counts in the 24-hour window
        self.assertIn('24h', spike['info']['surge']['fired'])
        drop = self.rising([4, 4, 4, 4, 10, 60, 20, 10, 5])      # spike, then decline: below the usual level now
        self.assertFalse(drop['rising'])

    def test_surge_needs_no_acceleration_or_long_history(self):
        ev = self.rising([4, 4, 4, 4, 10, 20, 40])                # 7 days: no acceleration, no D
        self.assertIsNone(ev['components']['detection'])
        self.assertTrue(ev['rising'], ev['gate'])

    def test_unread_days_are_left_out_of_the_usual_level(self):
        dm = days_map([4, 4, 4, 4, 4, 4, 30, 30, 30])
        for i in (3, 4, 5):   # three unread days: the baseline is the three read ones, never 0
            dm[D0 + timedelta(days=i)] = {'state': 'NOT_OBSERVED', 'posts': None, 'lower_bound': None, 'queries': []}
        ok, info = v2.surge(dm, D0 + timedelta(days=8), S['v2'])
        self.assertEqual(info['windows']['72h']['baseline_days'], 3)
        self.assertEqual(info['windows']['72h']['expected'], 12.0)
        self.assertTrue(ok)

    def test_growth_carries_detection_and_level_carries_tracking(self):
        # AC-F03: growth and acceleration are 60 % of D; with everything else equal, more growth is a higher D
        w = S['v2_detection_weights']
        self.assertAlmostEqual(w['growth'] + w['acceleration'], 0.60)
        base = {'popularity': 60.0, 'growth': 50.0, 'acceleration': 50.0, 'diffusion': 40.0, 'recency': 90.0, 'sustain': 50.0}
        more = dict(base, growth=80.0)
        self.assertAlmostEqual(v2.combine(more, w) - v2.combine(base, w), 0.40 * 30, places=1)
        # a popular food that stopped growing against a new food that is taking off, on the same day and evidence
        steady = self.rising([100] * 14)
        spike = self.rising([3] * 8 + [5, 8, 12, 20, 35, 60])
        self.assertGreater(spike['components']['detection'], steady['components']['detection'])
        self.assertGreater(steady['components']['tracking'], spike['components']['tracking'])
        self.assertGreater(steady['components']['popularity'], spike['components']['popularity'])
        self.assertFalse(steady['rising'])

    def emerging(self, prior=0, recent=6, observed=True, entity_type='FOOD', ctx=None):
        d = D0 + timedelta(days=29)
        start = d - timedelta(days=2)
        dm = days_map([12, 15, 20], start=start)                  # newly searched: its last 3 days only
        bg = {'days': {}}
        if prior:
            bg['days'][d - timedelta(days=10)] = prior
        if recent:
            bg['days'][d - timedelta(days=1)] = recent
        seen = {d - timedelta(days=i) for i in range(30)} if observed else set()
        times = sorted(p[1] for p in posts_by_day([12, 15, 20], start=start))
        return v2.evaluate_day(dm, d, ctx or {}, times, S, bg=bg, observed=seen, horizon=d - timedelta(days=29), entity_type=entity_type)

    def test_emergence_needs_absence_before_and_spread(self):
        # trend-v2.3 A: a name the other searches hardly showed before, now at scale and spreading
        ev = self.emerging()
        self.assertTrue(ev['new_interest'], ev['gate'])
        self.assertFalse(ev['rising'])                            # no growth claim
        self.assertIsNotNone(ev['components']['rising_score'])
        self.assertFalse(self.emerging(prior=12)['new_interest'])  # an old name the service saw before (> 0.25 a read day)
        self.assertTrue(self.emerging(prior=3)['new_interest'])    # 3 posts over 21 read days: rare before
        self.assertFalse(self.emerging(recent=0)['new_interest'])  # not spreading beyond its own hashtag
        self.assertTrue(self.emerging(recent=0, ctx={'press': {D0 + timedelta(days=28): 1}})['new_interest'])   # press counts
        self.assertFalse(self.emerging(observed=False)['new_interest'])   # the days before were not read: unknown, not new
        # starting to search a name never makes it new: without any other search's post, it is not an emergence
        self.assertFalse(self.emerging(recent=0)['gate']['emergence'])

    def test_brands_use_both_detectors_with_food_context(self):
        self.assertTrue(self.emerging(recent=5, entity_type='BRAND')['new_interest'])
        weak = self.emerging(prior=0, recent=0, entity_type='BRAND', ctx={'press': {D0 + timedelta(days=28): 1}})
        self.assertFalse(weak['new_interest'])                    # press alone: no food posts name it
        self.assertFalse(weak['gate']['brand_food_context'])

    def test_unverified_never_rises(self):
        dm = days_map([4, 4, 4, 4, 4, 4, 10, 20, 40])
        d = D0 + timedelta(days=8)
        ev = v2.evaluate_day(dm, d, {}, [at(d, 12)], S, verified=False)
        self.assertFalse(ev['rising'])
        self.assertFalse(ev['gate']['verified'])


def row(p, posts7=None, g=50.0, d=60.0, rising=False, wake=None):
    return {'components': {'popularity': p, 'growth': g, 'detection': d}, 'posts_7d': posts7 if posts7 is not None else (0 if p is None else 50),
            'rising': rising, 'max_read_posts': wake}


def run_days(rows, state=None):
    state = state or v2.new_state()
    log = []
    for r in rows:
        state, events = v2.advance(state, r, S)
        log.append((state['lifecycle'], state['public_status'], events))
    return state, log


class LifecycleTest(unittest.TestCase):
    def test_cooling_after_three_low_days_and_back_after_three_high(self):
        state, log = run_days([row(25)] * 2)
        self.assertEqual(state['lifecycle'], 'ACTIVE')
        state, log = run_days([row(25)], state)
        self.assertEqual(state['lifecycle'], 'COOLING')
        state, _ = run_days([row(35), row(35)], state)
        self.assertEqual(state['lifecycle'], 'COOLING')
        state, _ = run_days([row(35)], state)
        self.assertEqual(state['lifecycle'], 'ACTIVE')

    def test_fast_cooling_on_confirmed_decline(self):
        state, _ = run_days([row(15, g=30)])
        self.assertEqual(state['lifecycle'], 'COOLING')
        state, _ = run_days([row(15, g=None)])   # growth unknown: no fast path, one low day only
        self.assertEqual(state['lifecycle'], 'ACTIVE')

    def test_unknown_day_breaks_streaks(self):
        state, _ = run_days([row(25), row(25), row(None), row(25), row(25)])
        self.assertEqual(state['lifecycle'], 'ACTIVE')
        self.assertEqual(state['public_status'], 'NONE')
        state, _ = run_days([row(None)], state)
        self.assertEqual(state['public_status'], 'UNKNOWN')

    def test_dormant_needs_14_low_days_not_13(self):
        low = row(10, posts7=4, g=45)
        state, log = run_days([low] * 13)
        self.assertEqual(state['lifecycle'], 'COOLING')
        state, log = run_days([low], state)
        self.assertEqual(state['lifecycle'], 'DORMANT')
        self.assertEqual(state['episode_no'], 1)
        # a reversal (growth >= 60) inside the window restarts the count
        state, _ = run_days([low] * 7 + [row(10, posts7=4, g=70)] + [low] * 13)
        self.assertEqual(state['lifecycle'], 'COOLING')
        # above the absolute floor (7-day posts >= 10): no dormancy
        state, _ = run_days([row(19, posts7=12, g=45)] * 20)
        self.assertEqual(state['lifecycle'], 'COOLING')

    def test_reentry_is_a_new_episode_of_the_same_food(self):
        state, _ = run_days([row(10, posts7=4, g=45)] * 14)
        self.assertEqual(state['lifecycle'], 'DORMANT')
        state, log = run_days([row(None, wake=1), row(None, wake=None)], state)   # weekly read with 1 post: stays
        self.assertEqual((state['lifecycle'], state['public_status']), ('DORMANT', 'UNKNOWN'))
        state, log = run_days([row(None, wake=5)], state)
        self.assertEqual((state['lifecycle'], state['episode_no']), ('ACTIVE', 2))
        self.assertIn('EPISODE', [e['axis'] for e in log[-1][2]])

    def test_sustained_enters_after_three_days_and_keeps_with_hysteresis(self):
        state, _ = run_days([row(65, posts7=70)] * 2)
        self.assertFalse(state['sustained'])
        state, _ = run_days([row(65, posts7=70)], state)
        self.assertEqual((state['sustained'], state['public_status']), (True, 'SUSTAINED'))
        state, _ = run_days([row(55, posts7=40)] * 5, state)       # below entry, above keep (P 50, 30 posts)
        self.assertTrue(state['sustained'])
        state, _ = run_days([row(None)], state)                     # unknown: status UNKNOWN, flag kept
        self.assertEqual((state['sustained'], state['public_status']), (True, 'UNKNOWN'))
        state, _ = run_days([row(45, posts7=20)], state)            # trend-v2.3: P 40-50 (15-31 posts a week) no longer keeps it
        self.assertFalse(state['sustained'])
        state, _ = run_days([row(65, posts7=70, rising=True)] * 3, state)
        self.assertEqual(state['public_status'], 'RISING')         # rising wins; the lists never repeat a food

    def test_sustained_food_keeps_its_place_while_growth_slows(self):
        # AC-F05: a slowdown or a fall in growth alone never removes a sustained food while P and the 7-day floor hold
        state, _ = run_days([row(70, posts7=80, g=60)] * 3)
        self.assertEqual(state['public_status'], 'SUSTAINED')
        state, _ = run_days([row(66, posts7=70, g=g) for g in (45, 35, 25, 20)], state)
        self.assertEqual((state['lifecycle'], state['public_status']), ('ACTIVE', 'SUSTAINED'))

    def test_dormant_food_leaves_the_lists_and_slows_its_search(self):
        state, _ = run_days([row(10, posts7=4, g=45)] * 14)
        self.assertEqual((state['lifecycle'], state['public_status']), ('DORMANT', 'NONE'))
        out = v2.build_lists([dict(item('F1', state['public_status'], d=10, p=10)), item('F2', 'SUSTAINED', d=50, p=70)])
        self.assertEqual([i['food_id'] for i in out['rising']['items'] + out['sustained']['items']], ['F2'])
        self.assertGreaterEqual(v2.cadence_seconds('DORMANT', S), 7 * 86400)      # high-frequency search slot released
        self.assertGreater(v2.cadence_seconds('COOLING', S), v2.cadence_seconds('ACTIVE', S) or 0)

    def test_restart_replays_to_the_same_state(self):
        rows = [row(25)] * 4 + [row(None)] + [row(35)] * 3 + [row(10, posts7=3, g=40)] * 16
        full, _ = run_days(rows)
        half, _ = run_days(rows[:9])
        resumed, _ = run_days(rows[9:], json.loads(json.dumps(half)))
        self.assertEqual(full, resumed)


def item(fid, status, d=None, p=None, t=None):
    return {'food_id': fid, 'name': fid, 'public_status': status, 'components': {'detection': d, 'popularity': p, 'tracking': t}}


class ListTest(unittest.TestCase):
    def test_at_most_ten_never_padded_and_disjoint(self):
        items = [item('F%02d' % i, 'RISING', d=80 + i % 5, p=50) for i in range(12)] + [item('S1', 'SUSTAINED', d=50, p=70)]
        out = v2.build_lists(items)
        self.assertEqual((out['rising']['status'], len(out['rising']['items'])), ('OK', 10))
        self.assertEqual([i['food_id'] for i in out['sustained']['items']], ['S1'])
        self.assertFalse({i['food_id'] for i in out['rising']['items']} & {i['food_id'] for i in out['sustained']['items']})

    def test_ties_and_statuses(self):
        out = v2.build_lists([item('B', 'RISING', d=80, p=50), item('A', 'RISING', d=80, p=50), item('C', 'RISING', d=80, p=60)])
        self.assertEqual([i['food_id'] for i in out['rising']['items']], ['C', 'A', 'B'])
        self.assertEqual(out['sustained']['status'], 'EMPTY')   # P known for the foods, none sustained
        out = v2.build_lists([item('A', 'UNKNOWN')])
        self.assertEqual((out['rising']['status'], out['sustained']['status']), ('INSUFFICIENT_DATA', 'INSUFFICIENT_DATA'))
        self.assertEqual(v2.build_lists([item('A', 'NONE', d=40, p=30)])['rising']['status'], 'EMPTY')

    def test_rising_is_ordered_by_rising_score(self):
        a = dict(item('A', 'RISING', p=40), components={'rising_score': 70.0, 'popularity': 40})
        b = dict(item('B', 'RISING', p=90), components={'rising_score': 85.0, 'popularity': 90})
        c = dict(item('C', 'RISING', p=95), components={'rising_score': 70.0, 'popularity': 95})
        out = v2.build_lists([a, b, c])
        self.assertEqual([i['food_id'] for i in out['rising']['items']], ['B', 'C', 'A'])
        self.assertEqual(out['rising']['ranked_by'], 'rising_score')

    def test_rank_change_against_the_previous_snapshot(self):
        out = v2.build_lists([item('A', 'RISING', d=90), item('B', 'RISING', d=80)], previous={'rising': {'B': 1}})
        a, b = out['rising']['items']
        self.assertEqual((a['movement'], b['movement'], b['rank_change']), ('NEW', 'DOWN', -1))


class SettingsTest(unittest.TestCase):
    def test_defaults_are_valid_and_hysteresis_is_enforced(self):
        for k in ('v2', 'v2_lifecycle', 'v2_detection_weights', 'v2_tracking_weights', 'rule_auto_approval'):
            _check(k, DEFAULTS[k])
        self.assertAlmostEqual(sum(DEFAULTS['v2_detection_weights'].values()), 1.0)
        bad = ({'v2_lifecycle': {'sustained_keep_p': 70}}, {'v2_lifecycle': {'dormant_p': 40}}, {'v2_lifecycle': {'reactivate_p': 20}},
               {'v2_lifecycle': {'mode': 'MAYBE'}}, {'v2_lifecycle': {'dormant_days': 2}}, {'v2_lifecycle': {'cooling_days': 1.5}},
               {'v2': {'surge_min_ratio_72h': 0.5}}, {'v2': {'emerge_prior_days': 25}}, {'v2': {'x_ref_posts_7d': 1}},
               {'v2': {'p_min_days': 8}}, {'rule_auto_approval': {'max_per_day': 50}},
               {'v2_detection_weights': {'growth': 0.5}})
        for b in bad:
            (key, value), = b.items()
            with self.assertRaises(SettingsError, msg=b):
                _check(key, value)

    def test_rollback_restores_the_previous_value(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        from tests.trend_support import target
        store = TrendStore(target(d.name), lambda: datetime(2026, 12, 14, tzinfo=timezone.utc))
        store.migrate()
        ts = TrendSettings(store)
        ts.update('v2_lifecycle', {'cooling_days': 4}, 'admin', '실험')
        ts.update('v2_lifecycle', {'cooling_days': 5}, 'admin', '실험 2')
        self.assertEqual(ts.load()['v2_lifecycle']['cooling_days'], 5)
        second = ts.history('v2_lifecycle')[0]
        ts.rollback(second['event_id'], 'admin', '되돌림')
        self.assertEqual(ts.load()['v2_lifecycle']['cooling_days'], 4)
        first = [h for h in ts.history('v2_lifecycle') if h['action'] == 'SETTING_CHANGED'][-1]
        ts.rollback(first['event_id'], 'admin', '기본값으로')
        self.assertEqual(ts.load()['v2_lifecycle']['cooling_days'], 3)
        self.assertEqual(ts.history('v2_lifecycle')[0]['action'], 'SETTING_ROLLED_BACK')


class WorkerTest(unittest.TestCase):
    """TrendV2.run on a SQLite store with the observations injected (the B5 tables are exercised by the Oracle replay)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        from tests.trend_support import target
        self.now = datetime(2026, 12, 12, 0, tzinfo=timezone.utc)   # 09:00 KST 12-12: 12-11 is final (grace 6 h)
        self.store = TrendStore(target(d.name), lambda: self.now)
        self.store.migrate()
        counts = [4, 4, 4, 4, 4, 4, 4, 4, 10, 20, 40]           # 12-01 .. 12-11
        runs = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=11))
        self.obs = {'FOOD_A': {'runs': runs, 'posts': posts_by_day(counts)},
                    'FOOD_B': {'runs': runs, 'posts': posts_by_day([30] * 12, query='Q1', start=D0 - timedelta(days=1))}}   # steady since its first search
        self.foods = {'FOOD_A': '가', 'FOOD_B': '나', 'FOOD_C': '다'}

    def run_once(self):
        w = v2.TrendV2(self.store, None, TrendSettings(self.store))
        with mock.patch.object(v2, 'load_observations', lambda store, since: self.obs), \
                mock.patch.object(v2.TrendV2, 'foods', lambda self_: self.foods):
            return w.run(self.now)

    def count(self, table):
        with self.store.tx() as t:
            return t.scalar('SELECT count(*) n FROM %s' % table)

    def test_idempotent_snapshot_and_public_read(self):
        out = self.run_once()
        self.assertEqual(out['last_final_day'], '2026-12-11')
        self.assertEqual(out['not_observed_yet'], 1)     # FOOD_C never searched: no row, never a guessed status
        n = self.count('tr_food_days')
        self.assertEqual(n, 2 * 12)   # 11-30 (first search) .. 12-11 for each searched food
        again = self.run_once()
        self.assertEqual((self.count('tr_food_days'), again['up_to_date']), (n, 2))
        self.assertTrue(again['snapshot']['unchanged'])
        with self.store.tx() as t:
            a = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_A'", table='tr_food_state')
            snap = t.one('SELECT * FROM tr_top_snapshots', table='tr_top_snapshots')
        self.assertEqual((a['lifecycle'], a['public_status'], a['last_day_key']), ('ACTIVE', 'RISING', '2026-12-11'))
        payload = snap['payload_json']
        self.assertEqual([i['food_id'] for i in payload['rising']['items']], ['FOOD_A'])
        self.assertEqual([i['food_id'] for i in payload['sustained']['items']], ['FOOD_B'])
        with self.store.tx() as t:
            day = t.one("SELECT * FROM tr_food_days WHERE food_id='FOOD_A' AND day_key='2026-12-11'", table='tr_food_days')
        trace = day['components_json']['settings']                  # F03: the settings each day was evaluated with
        self.assertEqual(trace['revisions'], {'v2': 0, 'v2_lifecycle': 0, 'v2_detection_weights': 0, 'v2_tracking_weights': 0})
        self.assertEqual(len(trace['hash']), 16)
        spark = payload['rising']['items'][0]['sparkline']
        self.assertEqual([p['value'] for p in spark][-3:], [10, 20, 40])
        from food_trends.trend_public import TrendPublic
        top = TrendPublic(self.store.db).top()
        self.assertEqual((top['as_of_date'], top['rising']['status'], top['rising']['items'][0]['name']), ('2026-12-11', 'OK', '가'))
        self.assertNotIn('FOOD_C', json.dumps(top))

    def test_restart_after_partial_run_continues(self):
        real = v2.TrendV2._write_day
        calls = {'n': 0}

        def flaky(self_, *a, **k):
            calls['n'] += 1
            if calls['n'] == 5:
                raise RuntimeError('crash')
            return real(self_, *a, **k)
        with mock.patch.object(v2.TrendV2, '_write_day', flaky):
            with self.assertRaises(RuntimeError):
                self.run_once()
        self.assertEqual(self.count('tr_food_days'), 4)
        self.run_once()
        self.assertEqual(self.count('tr_food_days'), 24)
        with self.store.tx() as t:
            st = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_A'", table='tr_food_state')
        self.assertEqual(st['public_status'], 'RISING')

    def test_manual_dormant_food_reenters_as_a_new_episode_without_its_old_streak(self):
        """F04/F05: the admin's DORMANT is audited and revision-checked; P >= 30 the next day wakes the same FOOD_ID as
        episode 2, which must earn its sustained place again (three days), as after an automatic dormancy."""
        from food_trends.food_service import FoodError
        from food_trends.trend_admin import TrendAdmin
        self.run_once()
        admin = TrendAdmin(self.store, clock=lambda: self.now)
        with self.store.tx() as t:
            rev = t.scalar("SELECT revision FROM tr_food_state WHERE food_id='FOOD_B'")
        with self.assertRaises(FoodError) as stale:
            admin.act('v2_lifecycle', {'food_id': 'FOOD_B', 'lifecycle': 'DORMANT', 'expected_revision': rev - 1, 'actor_ref': 't', 'reason': 'r'})
        self.assertEqual(stale.exception.status, 409)
        admin.act('v2_lifecycle', {'food_id': 'FOOD_B', 'lifecycle': 'DORMANT', 'expected_revision': rev, 'actor_ref': 't', 'reason': 'r'})
        self.now += timedelta(days=1)
        for o in self.obs.values():
            o['runs'] = hourly_runs(D0 - timedelta(days=1), D0 + timedelta(days=12))
        self.run_once()
        with self.store.tx() as t:
            st = t.one("SELECT * FROM tr_food_state WHERE food_id='FOOD_B'", table='tr_food_state')
            snap = t.one('SELECT * FROM tr_top_snapshots ORDER BY calculated_at DESC', table='tr_top_snapshots')
        self.assertEqual((st['lifecycle'], st['public_status'], st['episode_no']), ('ACTIVE', 'NONE', 2))
        self.assertNotIn('FOOD_B', [i['food_id'] for k in ('rising', 'sustained') for i in snap['payload_json'][k]['items']])

    def test_today_is_never_evaluated(self):
        self.now = datetime(2026, 12, 11, 20, tzinfo=timezone.utc)   # 05:00 KST 12-12: 12-11 not final yet (grace)
        out = self.run_once()
        self.assertEqual(out['last_final_day'], '2026-12-10')
        with self.store.tx() as t:
            self.assertEqual(t.scalar("SELECT max(day_key) m FROM tr_food_days"), '2026-12-10')


class LoadObservationsTest(unittest.TestCase):
    """load_observations over the core B5 tables (only the columns it reads): a food's own searches, unique posts, an
    EXPIRED mention still counts (retention policy, F02) and an INVALIDATED one does not; a missing core schema reads as
    nothing, any other failure raises (the step then writes nothing and retries)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        from food_trends.target_db import SQLiteTarget
        from pathlib import Path
        self.store = TrendStore(SQLiteTarget(Path(d.name) / 'core.sqlite3'))
        self.store.migrate()

    def core(self):
        with self.store.tx() as t:
            for ddl in ('CREATE TABLE ingest_runs (ingest_run_id TEXT, source_code TEXT, query_id TEXT, observed_at TEXT, coverage TEXT)',
                        'CREATE TABLE metric_observations (food_id TEXT, ingest_run_id TEXT, observed_at TEXT, coverage TEXT, value_state TEXT, '
                        'source_code TEXT, metric_code TEXT, subject_kind TEXT, status TEXT)',
                        'CREATE TABLE run_items (ingest_run_id TEXT, item_key TEXT)',
                        'CREATE TABLE source_items (item_key TEXT, published_at TEXT)',
                        'CREATE TABLE food_mentions (food_id TEXT, item_key TEXT, source_code TEXT, status TEXT)'):
                t.execute(ddl)
            at = at_utc = datetime(2026, 12, 10, 3, tzinfo=timezone.utc)
            # trend-v2.1: the same query before the food's first own run (a candidate probe of the same hashtag) is read too
            t.execute("INSERT INTO ingest_runs VALUES ('R0', 'instagram_graph', 'Q1', :b_t, 'LIMITED')", {'b_t': at - timedelta(hours=3)})
            t.execute("INSERT INTO run_items VALUES ('R0', 'I0')")
            t.execute('INSERT INTO source_items VALUES (:b_i, :b_t)', {'b_i': 'I0', 'b_t': at_utc - timedelta(hours=4)})
            t.execute("INSERT INTO food_mentions VALUES ('FOOD_A', 'I0', 'instagram_graph', 'ACTIVE')")
            for run, query in (('R1', 'Q1'), ('R2', 'Q1')):
                t.execute("INSERT INTO ingest_runs VALUES (:b_r, 'instagram_graph', :b_q, :b_t, 'COMPLETE')", {'b_r': run, 'b_q': query, 'b_t': at})
                t.execute("INSERT INTO metric_observations VALUES ('FOOD_A', :b_r, :b_t, 'COMPLETE', 'OBSERVED', 'instagram_graph', "
                          "'instagram.observed_posts', 'FOOD', 'ACTIVE')", {'b_r': run, 'b_t': at})
                at += timedelta(hours=1)
            for item, hours, status in (('I1', 1, 'ACTIVE'), ('I2', 2, 'EXPIRED'), ('I3', 2, 'INVALIDATED')):
                t.execute('INSERT INTO source_items VALUES (:b_i, :b_t)', {'b_i': item, 'b_t': at_utc - timedelta(hours=hours)})
                t.execute("INSERT INTO food_mentions VALUES ('FOOD_A', :b_i, 'instagram_graph', :b_s)", {'b_i': item, 'b_s': status})
                for run in ('R1', 'R2'):   # read by both searches: still one post each
                    t.execute('INSERT INTO run_items VALUES (:b_r, :b_i)', {'b_r': run, 'b_i': item})

    def test_reads_unique_posts_and_keeps_expired_mentions(self):
        self.core()
        obs = v2.load_observations(self.store, datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(sorted(r['run_id'] for r in obs['FOOD_A']['runs']), ['R0', 'R1', 'R2'])
        self.assertEqual(sorted(p[0] for p in obs['FOOD_A']['posts']), ['I0', 'I1', 'I2'])
        self.assertEqual(obs['FOOD_A']['runs'][0]['oldest'], datetime(2026, 12, 10, 1, tzinfo=timezone.utc))
        self.assertTrue(next(r for r in obs['FOOD_A']['runs'] if r['run_id'] == 'R0')['pre_approval'])

    def test_missing_core_reads_nothing_and_a_broken_read_raises(self):
        self.assertEqual(v2.load_observations(self.store, datetime(2026, 12, 1, tzinfo=timezone.utc)), {})
        self.core()
        with self.store.tx() as t:
            t.execute('DROP TABLE source_items')
        with self.assertRaises(Exception):
            v2.load_observations(self.store, datetime(2026, 12, 1, tzinfo=timezone.utc))


class CadenceTest(unittest.TestCase):
    def test_cadence_only_lengthens_and_fails_safe(self):
        self.assertEqual(v2.cadence_seconds('COOLING', S), 21600)
        self.assertIsNone(v2.cadence_seconds('ACTIVE', S))
        shadow = deepcopy(S)
        shadow['v2_lifecycle']['mode'] = 'SHADOW'
        self.assertIsNone(v2.cadence_seconds('DORMANT', shadow))
        self.assertEqual(v2.food_cadence(lambda f: {'cadence_seconds': 604800}, 'F', 3600), 604800)
        self.assertEqual(v2.food_cadence(lambda f: {'cadence_seconds': 60}, 'F', 3600), 3600)
        self.assertEqual(v2.food_cadence(lambda f: None, 'F', 3600), 3600)

        def broken(f):
            raise RuntimeError('no table')
        self.assertEqual(v2.food_cadence(broken, 'F', 3600), 3600)


if __name__ == '__main__':
    unittest.main()
