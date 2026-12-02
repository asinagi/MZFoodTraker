"""OPS-METRICS-1: presentation evidence (Markdown) from metrics files written by deploy/vm/metrics.sh.

    python deploy/vm/metrics_report.py <metrics_YYYY-MM-DD.json> [--since 2026-12-02] [--output EVIDENCE.md]

Every number is labelled: [실측·원천] what a provider returned or what was sent to it, [실측·DB] rows the pipeline stored,
[계산] arithmetic over measured numbers. Nothing here is an estimate; where a number is not recorded, the report says so.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

SOURCES = [  # facts from the code and docs (README, docs/app-api, food_trends/*), not from the metrics
    ('Google Trends RSS', 'google_trends_rss', '공개 RSS 2.0 XML (한국 급상승 검색어)', '30분마다 1회 요청, 항목 원본·회차 관측 보존, 규칙 기반 FOOD/REVIEW/NON_FOOD 분류',
     '공개 피드, 인증 없음'),
    ('Instagram Graph API', 'instagram_graph', 'JSON (해시태그 검색 → 최근 게시물)', '승인 음식의 해시태그를 1시간마다, 음식당 최대 3페이지',
     '7일간 신규 해시태그 28개 이하(제공자 한도 30), 캡션 30일 보관'),
    ('YouTube Data API v3', 'youtube', 'JSON (search + videos)', '승인 음식 검색어를 6시간마다, 하루 검색 40회 이하',
     '영상 메타데이터만 보관, 음식 관측 지표로 쓰지 않음(정책상 비활성)'),
    ('NAVER DataLab 검색어 트렌드', 'naver_datalab', 'JSON (상대 검색 지수)', '상세 화면에서 사용자가 누를 때만 조회(하루 100회 이하)',
     '응답·지수를 저장하지 않음(스키마 제약으로 차단)'),
    ('식품안전나라 OpenAPI (I1250·C002)', 'foodsafety', 'JSON (품목제조보고·원재료)', '승인 음식마다 하루 1회 갱신(하루 50회 이하)',
     '음식별 신고 제품 기록 파일로 보관'),
]


def total(days, *path):
    s = 0
    for node in days.values():
        cur = node
        for key in path:
            cur = cur.get(key, {}) if isinstance(cur, dict) else {}
        s += cur if isinstance(cur, (int, float)) else 0
    return s


def sum_status(days, section, src):
    out = defaultdict(int)
    for node in days.values():
        for k, v in node.get(section, {}).get(src, {}).items():
            if isinstance(v, int):
                out[k] += v
    return dict(out)


def pct(a, b):
    return '%.1f%%' % (100.0 * a / b) if b else '—'


def report(data, since=None):
    days = {d: v for d, v in data['days'].items() if not since or d >= since}
    first, last = (min(days), max(days)) if days else ('—', '—')
    snap, files, host = data['db_snapshot'], data.get('files_snapshot', {}), data.get('host', {})
    lines = ['# MZFoodTraker 운영 실증 데이터', '',
             '- 생성: %s (기준 시간대 %s)' % (data['generated_at'], data['timezone']),
             '- 집계 기간: %s ~ %s (%d일, 기록이 있는 날만)' % (first, last, len(days)),
             '- 표기: **[실측·원천]** 제공자가 돌려준 레코드·보낸 요청, **[실측·DB]** 파이프라인이 저장한 내부 행, **[계산]** 실측값의 산술. 추정치는 쓰지 않습니다.', '',
             '## 1. 데이터 출처, 형식, 수집 방법', '', '| 출처 | 형식 | 수집 방법 | 정책 |', '| --- | --- | --- | --- |']
    lines += ['| %s | %s | %s | %s |' % (n, f, m, p) for n, _, f, m, p in SOURCES]
    lines += ['', '## 2. 수집 규모 (기간 합계)', '',
              '| 출처 | 요청 [실측·원천] | 성공 요청 | 원천 레코드 [실측·원천] | 저장 후보 [실측·DB] | 신규 고유 항목 [실측·DB] | 중복 제거 [계산] |',
              '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for name, src, *_ in SOURCES:
        if src == 'foodsafety':
            continue
        req = sum_status(days, 'provider_requests', src)
        sent, ok = sum(req.values()), req.get('SUCCEEDED', 0)
        raw = total(days, 'raw', src, 'provider_returned')
        staged = total(days, 'cleaning', src, 'db_staged')
        new = total(days, 'dedup', src, 'db_new_unique_items')
        occ = total(days, 'dedup', src, 'provider_occurrences')
        dup = '%d (%s)' % (occ - new, pct(occ - new, occ)) if occ else '—'
        lines.append('| %s | %d | %d (%s) | %d | %d | %d | %s |' % (name, sent, ok, pct(ok, sent), raw, staged, new, dup))
    lines += ['', '- NAVER 응답은 저장하지 않으므로 저장 행이 0입니다(정책). 식품안전나라는 DB가 아니라 음식별 기록 파일입니다: 현재 %s개 음식 기록.' % files.get('foodsafety_records', '—'),
              '- 원천 레코드는 반복 수집 때마다 같은 게시물·영상이 다시 돌아오므로, 신규 고유 항목과의 차이가 중복 제거량입니다.', '',
              '## 3. 정제 전후 변화', '', '| 출처 | 원천 레코드 [실측·원천] | 검증 통과·저장 [실측·DB] | 검증 탈락 [실측·DB] |', '| --- | ---: | ---: | ---: |']
    for name, src, *_ in SOURCES:
        if src in ('foodsafety',):
            continue
        lines.append('| %s | %d | %d | %d |' % (name, total(days, 'cleaning', src, 'provider_returned'), total(days, 'cleaning', src, 'db_staged'),
                                             total(days, 'cleaning', src, 'db_rejected')))
    q = defaultdict(int)
    for node in days.values():
        for k, v in node.get('quality_outcomes', {}).items():
            q[k] += v
    lines += ['', '품질 규칙 검사 결과 [실측·DB]: ' + ', '.join('%s %d' % (k, v) for k, v in sorted(q.items())), '',
              '## 4. 음식 식별 (후보·검수·연결)', '']
    cand, rev, ment = defaultdict(int), defaultdict(int), defaultdict(int)
    for node in days.values():
        for src, st in node.get('candidates', {}).items():
            for k, v in st.items():
                cand['%s/%s' % (src, k)] += v
        for subj, st in node.get('reviews', {}).items():
            for k, v in st.items():
                rev['%s/%s' % (subj, k)] += v
        for src, v in node.get('linking', {}).get('food_mentions', {}).items():
            ment[src] += v
    lines += ['- 신규 후보 [실측·DB]: ' + (', '.join('%s %d' % kv for kv in sorted(cand.items())) or '없음'),
              '- 검수 이벤트 [실측·DB]: ' + (', '.join('%s %d' % kv for kv in sorted(rev.items())) or '없음'),
              '- 정확 별칭으로 연결된 언급 [실측·DB]: ' + (', '.join('%s %d' % kv for kv in sorted(ment.items())) or '없음'),
              '- 새 별칭 [실측·DB]: %d개, 그중 정규화 적용 %d개' % (total(days, 'linking', 'aliases_created', 'ACTIVE') + total(days, 'linking', 'aliases_created', 'PROPOSED'),
                                                     total(days, 'linking', 'aliases_normalized')), '',
              '## 5. 음식별 관측 증가 [실측·DB]', '', '| 날짜 | 음식 | 출처 | 관측 행 | 확인 게시물·항목 합 |', '| --- | --- | --- | ---: | ---: |']
    for d, node in days.items():
        for food, by_src in sorted(node.get('observations', {}).items()):
            for src, v in sorted(by_src.items()):
                lines.append('| %s | %s | %s | %d | %d |' % (d, food, src, v.get('rows', 0), v.get('count_total', 0)))
    lines += ['', '## 6. 일별 요청·성공률', '', '| 날짜 | 출처 | 요청 | 작업 성공률 [계산] |', '| --- | --- | ---: | ---: |']
    for d, node in days.items():
        for src, st in sorted(node.get('provider_requests', {}).items()):
            rate = node.get('jobs', {}).get(src, {}).get('derived_success_rate')
            if src == 'google_trends_rss':
                rate = st.get('SUCCEEDED', 0) / max(sum(st.values()), 1)
            lines.append('| %s | %s | %d | %s |' % (d, src, sum(st.values()), '—' if rate is None else '%.1f%%' % (100 * rate)))
    lines += ['', '## 7. 저장 규모와 서버 자원 (생성 시점)', '',
              '- DB 전체 행 [실측·DB]: %d행, 스키마 저장공간 %.1f MB' % (snap['rows_total'], snap['schema_bytes'] / 1048576),
              '- 행이 많은 테이블: ' + ', '.join('%s %d' % kv for kv in sorted(snap['tables_rows'].items(), key=lambda kv: -kv[1])[:6]),
              '- 일일 원장(당일 요청 수만 보관): ' + ', '.join('%s %s' % (k, v) for k, v in files.get('ledgers', {}).items())]
    if host:
        disk = host['disk_bytes']
        lines += ['- 디스크: %.1f / %.1f GB 사용' % (disk['used'] / 1e9, disk['size'] / 1e9),
                  '- 컨테이너: ' + ', '.join('%s CPU %.1f%% · %s' % (n, c['cpu_percent'], c['memory']) for n, c in host.get('containers', {}).items()),
                  '- 부하 평균(1·5·15분): ' + ' '.join(host.get('load_average', []))]
    lines += ['', '## 8. 추출 방법', '',
              '서버: `deploy/vm/metrics.sh` (매일 23:55 KST 자동, 언제든 수동 실행 가능) → `/srv/mzfoodtraker/metrics/metrics_<날짜>.json`.',
              '이 보고서: `python deploy/vm/metrics_report.py metrics_<날짜>.json --since <운영 시작일> --output EVIDENCE.md`.',
              '정의: 지표 파일의 `definitions` 항목.', '']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('metrics')
    parser.add_argument('--since')
    parser.add_argument('--output')
    args = parser.parse_args(argv)
    text = report(json.loads(Path(args.metrics).read_text(encoding='utf-8')), args.since)
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8', newline='\n')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
