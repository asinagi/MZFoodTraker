"""별칭의 의미 정규화: 추적 검색어와 분리된 매칭용 별칭, 한 음식의 표기들을 한 항목으로 묶는 연관 태그, 자기 연결 없음.

오프라인(SQLite). 게시물·태그·음식은 시험용으로 지어낸 값이다.
"""
import json
import tempfile
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from food_trends.analytics_service import FoodAnalytics
from food_trends.food_service import FoodError, FoodService
from food_trends.query_planner import QueryPlanner
from food_trends.storage import Storage
from food_trends.tracking_access import mock_accounts
from food_trends.tracking_service import TrackingService

NOW = datetime(2026, 12, 7, 3, tzinfo=timezone.utc)


class MatchOnlyAlias(unittest.TestCase):
    """An alias in a scope no tracking target reads ('match:ko') names the food for matching and analysis only."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = Storage.create(Path(self.temp.name) / 'alias.sqlite3')
        self.foods = FoodService(self.storage)
        self.now = datetime(2026, 10, 27, 0, tzinfo=timezone.utc)
        self.tracking = TrackingService(self.storage, mock_accounts(), lambda: self.now)
        self.planner = QueryPlanner(self.storage, self.tracking)
        self.food = self.create('두쫀쿠')

    def create(self, name):
        c = self.foods.command('submit', dict(request_key=uuid.uuid4().hex, name=name, aliases=[], scope='food:ko'))
        return self.foods.command('review', dict(request_key=uuid.uuid4().hex, candidate_id=c['candidate_id'], expected_revision=c['revision'],
                                                 action='create', approved=True, actor_ref='reviewer', reason='음식 확인'))['resolution']

    def cmd(self, action, **data):
        return self.tracking.command(action, dict(request_key=uuid.uuid4().hex, actor_ref='reviewer', reason='추적 관리', **data))

    def approve(self, food_id, surface, scope):
        food = self.foods.food(food_id)
        return self.foods.command('alias', dict(request_key=uuid.uuid4().hex, action='approve', food_id=food_id, surface_form=surface,
                                                scope=scope, expected_revision=food['revision'], approved=True, actor_ref='reviewer',
                                                reason='의미 별칭'))

    def queries(self):
        out = {}
        for p in self.planner.preview()['plans']:
            params = p['canonical_query']['parameters']
            words = [w for g in params['keywordGroups'] for w in g['keywords']] if 'keywordGroups' in params else [params['q']]
            out.setdefault(p['source_id'], set()).update(words)
        return out

    def test_match_alias_adds_no_search_term_and_targets_resume_after_refresh(self):
        targets = {}
        for source in ('instagram_graph', 'youtube', 'naver_datalab'):
            t = self.cmd('register', food_id=self.food['food_id'], source_id=source)
            targets[source] = self.cmd('activate', target_id=t['target_id'], expected_revision=t['revision'], approved=True)
        before = self.queries()
        self.assertEqual(before, {'instagram_graph': {'두쫀쿠'}, 'youtube': {'두쫀쿠'}, 'naver_datalab': {'두쫀쿠'}})
        alias = self.approve(self.food['food_id'], '두바이쫀득쿠키', 'match:ko')
        self.assertEqual((alias['scope'], alias['status']), ('match:ko', 'ACTIVE'))
        self.assertIn('두바이쫀득쿠키', {a['surface_form'] for a in self.foods.food(self.food['food_id'])['approved_aliases']})
        stale = [self.tracking.target(t['target_id']) for t in targets.values()]
        self.assertTrue(all('STALE_FOOD_REVISION' in t['blockers'] for t in stale))  # any alias change asks for a refresh
        for t in stale:
            self.cmd('refresh', target_id=t['target_id'], expected_revision=t['revision'])
        self.assertTrue(all(not self.tracking.target(t['target_id'])['blockers'] for t in stale))
        self.assertEqual(self.queries(), before)  # no new hashtag, video search or DataLab keyword

    def test_the_same_spelling_cannot_name_two_foods_in_one_scope(self):
        other = self.create('버터떡')
        self.approve(self.food['food_id'], '두바이쫀득쿠키', 'match:ko')
        with self.assertRaises(FoodError) as caught:
            self.approve(other['food_id'], '두바이쫀득쿠키', 'match:ko')
        self.assertEqual(caught.exception.status, 409)
        again = self.approve(self.food['food_id'], '두바이쫀득쿠키', 'match:ko')  # approving twice keeps one alias
        self.assertEqual(sum(a['surface_form'] == '두바이쫀득쿠키' for a in self.foods.food(self.food['food_id'])['approved_aliases']), 1)
        self.assertEqual(again['scope'], 'match:ko')


class FakeSession:
    def __init__(self, world):
        self.w = world

    def foods(self):
        return [dict(food_id=f, canonical_name=n, entity_kind='DISH', status=s, merged_into=m, created_at=NOW, updated_at=NOW)
                for f, n, s, m in self.w['foods']]

    def aliases(self):
        return [dict(alias_id='ALIAS_%d' % i, food_id=f, surface_form=a, normalized_form=a, scope=sc)
                for i, (f, a, sc) in enumerate(self.w['aliases'])]

    def relations(self):
        return []

    def instagram_links(self):
        return [dict(food_id=f, item_key=k) for k, foods in self.w['links'].items() for f in foods]

    def instagram_posts(self, food_ids):
        out = []
        for key, tags in self.w['posts'].items():
            for f in self.w['links'][key]:
                if f in food_ids:
                    out.append(dict(food_id=f, item_key=key, published_at=NOW - timedelta(hours=5), field_purged_at=None,
                                    content_json=json.dumps({'media_type': 'IMAGE', 'caption_tags': tags})))
        return out

    def food_scope(self, source, food_ids=None):
        return []


class FakeStore:
    supports_insights = True

    def __init__(self, world):
        self.world = world

    @contextmanager
    def session(self):
        yield FakeSession(self.world)


class InsightsGroupAliases(unittest.TestCase):
    """Co-occurring tags: one row per approved food whatever spelling a post used; the food's own spellings and itself never."""

    WORLD = {
        'foods': [('FOOD_D', '두쫀쿠', 'ACTIVE', None), ('FOOD_T', '탕후루', 'ACTIVE', None), ('FOOD_B', '버터떡', 'ACTIVE', None),
                  ('FOOD_OLD', '두쫀쿠2', 'MERGED', 'FOOD_D')],
        'aliases': [('FOOD_D', '두쫀쿠', 'food:ko'), ('FOOD_D', '두바이쫀득쿠키', 'match:ko'), ('FOOD_T', '탕후루', 'food:ko'),
                    ('FOOD_B', '버터떡', 'food:ko'), ('FOOD_OLD', '두쫀쿠2', 'food:ko')],
        'posts': {'p1': ['탕후루', '두쫀쿠', '두바이쫀득쿠키', '머랭롤'],
                  'p2': ['두바이 쫀득쿠키', '탕후루'],         # spacing variant of the alias
                  'p3': ['두쫀쿠', '버터떡', '탕후루'],
                  'p4': ['머랭롤', '탕후루 ', '맛스타그램'],    # trailing space: still the food's own name
                  'p5': ['두바이쫀득쿠키', '두쫀쿠2']},          # only the food's own spellings (a merged name included)
        'links': {'p1': ['FOOD_T', 'FOOD_D', 'FOOD_OLD'], 'p2': ['FOOD_T', 'FOOD_D'], 'p3': ['FOOD_T', 'FOOD_D', 'FOOD_B'],
                  'p4': ['FOOD_T'], 'p5': ['FOOD_D']},
    }

    def insights(self, food_id):
        return FoodAnalytics(FakeStore(self.WORLD), clock=lambda: NOW, origin='live_api').instagram_insights(food_id)

    def test_alias_spellings_are_one_related_food(self):
        data = self.insights('FOOD_T')
        rows = {r['tag']: r for r in data['co_tags']['items']}
        self.assertEqual(set(rows), {'두쫀쿠', '머랭롤'})       # 버터떡 is in one post only (minimum 2)
        dj = rows['두쫀쿠']
        self.assertEqual((dj['posts'], dj['food']['food_id']), (3, 'FOOD_D'))   # p1 used two spellings: counted once
        self.assertEqual(dj['variants'], ['두쫀쿠', '두바이쫀득쿠키'])            # 2 posts each; the canonical name first
        self.assertEqual((rows['머랭롤']['variants'], rows['머랭롤']['food']), (['머랭롤'], None))
        self.assertEqual({c['food']['food_id']: c['shared_posts'] for c in data['co_foods']}, {'FOOD_D': 3, 'FOOD_B': 1})

    def test_no_self_link_and_merged_ids_read_the_target(self):
        for food_id in ('FOOD_D', 'FOOD_OLD'):
            data = self.insights(food_id)
            self.assertEqual(data['food']['food_id'], 'FOOD_D')
            self.assertEqual(data['window']['posts'], 4)          # p1 is linked twice (FOOD_D and the merged id): one post
            self.assertFalse(any(r['food'] and r['food']['food_id'] == 'FOOD_D' for r in data['co_tags']['items']))
            self.assertFalse({'두쫀쿠', '두바이쫀득쿠키', '두쫀쿠2'} & {v for r in data['co_tags']['items'] for v in r['variants']})
            self.assertEqual({c['food']['food_id']: c['shared_posts'] for c in data['co_foods']}, {'FOOD_T': 3, 'FOOD_B': 1})


if __name__ == '__main__':
    unittest.main()
