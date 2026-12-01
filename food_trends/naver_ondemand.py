"""On-demand NAVER DataLab search interest for one food (the detail screen's button), with no response storage.

The NAVER API HUB terms (7.3③) forbid storing, caching or reprocessing results beyond what the API allows, and the
allowed range for search-trend ratios could not be confirmed. So the response is parsed, returned to the caller once and
dropped: it is not written to the database, a file, a log or a cache. Only the call count of the day (date + number) is
kept, to enforce the daily budget across restarts. The same food and period are refused for a few seconds after a call
(double clicks). Ratios are relative to the highest point of THIS request (0-100): not search volumes, and not comparable
between foods queried separately.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .naver_datalab import NaverClient, NaverError, request_body

KST = timezone(timedelta(hours=9))
PERIODS = {'7d': 7, '30d': 30, '90d': 90}
NOTES = ('NAVER 데이터랩 상대 검색 관심도입니다. 이 조회 기간의 가장 높은 날을 100으로 둔 상대값이며 검색량이 아닙니다.',
         '따로 조회한 음식끼리는 기준이 달라 수치를 비교할 수 없습니다.',
         '조회 결과는 저장하지 않습니다. 다시 보려면 다시 조회하세요.')


class NaverOnDemand:
    def __init__(self, config, ledger_path, daily_limit=100, debounce_seconds=10, client=None, clock=time.time):
        self.config, self.ledger = config, Path(ledger_path)
        self.daily_limit, self.debounce_seconds, self.clock = daily_limit, debounce_seconds, clock
        self.client = client or NaverClient(config)
        self.lock, self.recent = threading.Lock(), {}

    @property
    def configured(self):
        return bool(self.config.configured)

    def _today(self):
        return datetime.fromtimestamp(self.clock(), KST).date().isoformat()

    def usage(self):
        try:
            data = json.loads(self.ledger.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        return data.get('count', 0) if data.get('day') == self._today() else 0

    def _reserve(self, key):
        with self.lock:
            now = self.clock()
            if now - self.recent.get(key, -1e9) < self.debounce_seconds:
                raise NaverError('duplicate')
            used = self.usage()
            if used >= self.daily_limit:
                raise NaverError('budget')
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.ledger.with_suffix('.tmp')
            tmp.write_text(json.dumps({'day': self._today(), 'count': used + 1}), encoding='utf-8')
            tmp.replace(self.ledger)
            self.recent[key] = now
            return used + 1

    def trend(self, food, aliases, period):
        """food: FoodRef, aliases: approved alias texts. One request (no retry). Returns the screen's data; keeps nothing."""
        if period not in PERIODS:
            raise NaverError('validation')
        if not self.configured:
            raise NaverError('not_configured')
        keywords = list(dict.fromkeys([food['canonical_name']] + [a for a in aliases if a]))[:5]
        body = request_body([{'groupName': food['food_id'], 'keywords': keywords}], days=PERIODS[period])
        used = self._reserve((food['food_id'], period))
        queried = datetime.fromtimestamp(self.clock(), timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
        (result,) = self.client.search(body, single_attempt=True)
        return {'food': food, 'period': {'start_date': body['startDate'], 'end_date': body['endDate'], 'days': PERIODS[period],
                                         'timezone': 'Asia/Seoul'},
                'keywords': keywords, 'queried_at': queried, 'scale': 'RELATIVE_0_100_WITHIN_REQUEST',
                'points': [{'date': p['period'], 'ratio': p['ratio']} for p in result['data']],
                'budget': {'daily_limit': self.daily_limit, 'used_today': used},
                'provider': {'name': 'NAVER 데이터랩 (NAVER API HUB)', 'stored': False, 'origin': 'live_api'}, 'notes': list(NOTES)}


def from_env(ledger_path):
    from .config import NaverConfig
    config = NaverConfig.from_env()
    return NaverOnDemand(config, ledger_path, daily_limit=config.daily_limit,
                         debounce_seconds=int(os.getenv('NAVER_ONDEMAND_DEBOUNCE_SECONDS', '10')))
