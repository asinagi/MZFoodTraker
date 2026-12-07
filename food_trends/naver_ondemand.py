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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .naver_datalab import NaverClient, NaverError, request_body

KST = timezone(timedelta(hours=9))
PERIODS = {'7d': 7, '30d': 30, '90d': 90, '180d': 180, '365d': 365}
TIME_UNITS = {'7d': 'date', '30d': 'date', '90d': 'date', '180d': 'week', '365d': 'week'}  # long periods: weekly points
DEVICES = {'pc': 'PC', 'mo': '모바일'}
GENDERS = {'f': '여성', 'm': '남성'}
# NAVER age codes (API HUB search-trend): 2=13~18, 3=19~24, 4=25~29, 5=30~34, ... 10=55~59, 11=60+. 1(0~12) is not offered.
AGES = {'10s': (['2'], '13~18세'), '20s': (['3', '4'], '19~29세'), '30s': (['5', '6'], '30~39세'), '40s': (['7', '8'], '40~49세'),
        '50s': (['9', '10'], '50~59세'), '60s': (['11'], '60세 이상')}
FILTER_NOTE = '기기·성별·연령 조건은 그 조건만으로 따로 조회한 결과입니다. 기준(100)이 조회마다 다시 정해지므로 다른 조건·기간의 결과와 수치를 비교하지 마세요.'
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

    def trend(self, food, aliases, period, device=None, gender=None, age=None):
        """food: FoodRef, aliases: approved alias texts. One request (no retry). Returns the screen's data; keeps nothing.
        device/gender/age narrow the request (NAVER filters); the result is then its own scale, like any other request."""
        if period not in PERIODS or device not in (None, *DEVICES) or gender not in (None, *GENDERS) or age not in (None, *AGES):
            raise NaverError('validation')
        if not self.configured:
            raise NaverError('not_configured')
        keywords = list(dict.fromkeys([food['canonical_name']] + [a for a in aliases if a]))[:5]
        filters = {k: v for k, v in (('device', device), ('gender', gender), ('ages', AGES[age][0] if age else None)) if v}
        unit = TIME_UNITS[period]
        groups = [{'groupName': food['food_id'], 'keywords': keywords}]
        body = request_body(groups, days=PERIODS[period], time_unit=unit, filters=filters)
        if unit == 'week':
            # NAVER buckets weeks from Monday and answers with startDate moved back to that Monday (checked 2026-12-07), so
            # the request starts on a Monday itself; the echo then matches and every point is a whole Monday-Sunday week
            # except, possibly, the last one.
            start, end = date.fromisoformat(body['startDate']), date.fromisoformat(body['endDate'])
            body = request_body(groups, start=(start - timedelta(days=start.weekday())).isoformat(), end=end.isoformat(),
                                time_unit=unit, filters=filters)
        used = self._reserve((food['food_id'], period, device, gender, age))
        queried = datetime.fromtimestamp(self.clock(), timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
        (result,) = self.client.search(body, single_attempt=True)
        start, end = date.fromisoformat(body['startDate']), date.fromisoformat(body['endDate'])
        points = [{'date': p['period'], 'ratio': p['ratio']} for p in result['data']]
        partial_last = unit == 'week' and bool(points) and end.weekday() != 6 and points[-1]['date'] > (end - timedelta(days=7)).isoformat()
        return {'food': food, 'period': {'start_date': body['startDate'], 'end_date': body['endDate'], 'days': (end - start).days + 1,
                                         'timezone': 'Asia/Seoul'},
                'keywords': keywords, 'queried_at': queried, 'scale': 'RELATIVE_0_100_WITHIN_REQUEST',
                'time_unit': unit, 'filters': filters_view(device, gender, age), 'partial_last_point': partial_last,
                'points': points,
                'budget': {'daily_limit': self.daily_limit, 'used_today': used},
                'provider': {'name': 'NAVER 데이터랩 (NAVER API HUB)', 'stored': False, 'origin': 'live_api'},
                'notes': list(NOTES) + ([FILTER_NOTE] if filters else [])}


def filters_view(device=None, gender=None, age=None):
    """The filters as the screen shows them (None = all)."""
    parts = [DEVICES[device] if device else None, GENDERS[gender] if gender else None, AGES[age][1] if age else None]
    return {'device': device, 'gender': gender, 'age': age, 'age_codes': list(AGES[age][0]) if age else [],
            'label': ' · '.join(p for p in parts if p) or None}


def from_env(ledger_path):
    from .config import NaverConfig
    config = NaverConfig.from_env()
    return NaverOnDemand(config, ledger_path, daily_limit=config.daily_limit,
                         debounce_seconds=int(os.getenv('NAVER_ONDEMAND_DEBOUNCE_SECONDS', '10')))
