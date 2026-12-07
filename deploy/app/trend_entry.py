"""TREND-UPGRADE: entry of the "trend" container (deploy/vm/compose.yaml). Same image and env file as the app container, its
own process: the trend worker (food_trends.trend_worker), which writes only tr_* tables and never a core table.

It reuses the app supervisor's preparation (production approval record from the env file, data volume link, database
wait) and runs the worker as the unprivileged "app" account. If the worker stops, this exits non-zero and the restart
policy restarts only this container: the app (admin, app API, gateway) is never affected by a trend failure.
Collection (press RSS) happens only with TREND_COLLECT_ENABLED=true, which only this compose service sets.
"""
import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deploy.app.supervisor import (PYTHON, ConfigError, hand_over, link_data_dir, log, prepare_environment,  # noqa: E402
                                   service_account, wait_for_database)


def main():
    environ = dict(os.environ)
    data_dir = Path(environ.get('MZ_DATA_DIR', '/data')).resolve()
    account = service_account(environ.get('MZ_RUN_AS', 'app'))
    as_account = {'user': account[0], 'group': account[1], 'extra_groups': []} if account else {}
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        link_data_dir(data_dir)
        env = prepare_environment(environ, data_dir)
        (data_dir / 'foodsafety' / 'trend_reports').mkdir(parents=True, exist_ok=True)
        hand_over(data_dir / 'run', account)
        hand_over(data_dir / 'foodsafety' / 'trend_reports', account)
    except (ConfigError, OSError) as exc:
        log('trend_configuration_refused', error=str(exc))
        return 2
    if not wait_for_database(env, as_account):
        log('trend_database_not_ready')
        return 1
    child = subprocess.Popen([PYTHON, '-B', '-m', 'food_trends.trend_worker', '--store', 'oracle-production'], cwd=ROOT, env=env, **as_account)
    log('started', process='trend-worker', pid=child.pid)

    def stop(*_):
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = child.wait()
    log('process_exited', process='trend-worker', code=code)
    return code or 0


if __name__ == '__main__':
    sys.exit(main())
