"""Guarded access to a disposable Oracle test schema (ORACLE_TEST_*). Never used against production.

reset_target_schema() re-verifies the connected account before dropping anything: it must be the
configured test user, not a built-in or DBA account, and may own only target-schema objects.
Anything else stops the run instead of deleting.
"""
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from food_trends.target_db import OracleSettings, OracleTarget
from food_trends.public_data_schema import owned_tables as owned_public_data_tables
from food_trends.target_schema import TABLES

ORACLE_READY = bool(os.environ.get('ORACLE_TEST_DSN')) and os.environ.get('ORACLE_TEST_ALLOW_RESET') == 'true'
SKIP_REASON = 'Real Oracle test schema not configured (ORACLE_TEST_*): Oracle compatibility NOT_VERIFIED'
PROTECTED = {'SYS', 'SYSTEM', 'SYSBACKUP', 'SYSDG', 'SYSKM', 'SYSRAC', 'AUDSYS', 'OUTLN', 'DBSNMP', 'XDB', 'PDBADMIN'}
OWNED = {t.name.upper() for t in TABLES} | {'TARGET_SCHEMA_MIGRATIONS'}
# The trend worker's tables (TREND-UPGRADE, trend_schema) live beside the target schema; a reset drops them too.
from food_trends.trend_schema import MIGRATIONS_TABLE as _TREND_MIGRATIONS, TABLES as _TREND_TABLES  # noqa: E402
TREND_OWNED = {t.name.upper() for t in _TREND_TABLES} | {_TREND_MIGRATIONS.upper()}
OWNED |= TREND_OWNED
# The 식품안전나라 tables (FS-ORACLE-1, public_data_schema) likewise.
OWNED |= owned_public_data_tables()
# The Google Trends Explore pipeline tables (GT-PIPELINE-1, gt_schema) likewise; drop_trend_tables drops them with the trend tables.
from food_trends.gt_schema import MIGRATIONS_TABLE as _GT_MIGRATIONS, TABLES as _GT_TABLES  # noqa: E402
GT_OWNED = {t.name.upper() for t in _GT_TABLES} | {_GT_MIGRATIONS.upper()}
OWNED |= GT_OWNED


class UnsafeSchema(RuntimeError):
    pass


class TestSchemaBusy(RuntimeError):
    """Another process on this machine holds the disposable test schema; nothing was reset."""


# One machine-wide lock for the disposable test schema. Every session, worktree and runner of this machine resets the
# same schema (ORACLE_TEST_USER), so a second run resetting it in the middle of a first one broke both (2026-12-01:
# 18 errors). The lock is an OS file lock: it is released by the OS when the holding process ends, even on a crash.
_LOCK = {'handle': None}


def lock_path():
    base = os.environ.get('ORACLE_TEST_LOCK_FILE')
    if base:
        return Path(base)
    root = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), '.cache')
    return Path(root) / 'MZFoodTraker' / ('oracle-test-%s.lock' % (os.environ.get('ORACLE_TEST_USER', 'schema').upper()))


def _try_lock(handle):
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def holder():
    """Who holds the lock (pid, host, cwd, argv, since) as the holder wrote it, or None."""
    try:
        text = lock_path().with_suffix('.owner.json').read_text(encoding='utf-8')
        return json.loads(text)
    except (OSError, ValueError):
        return None


def acquire_test_schema(wait_seconds=None, poll=5):
    """Hold the machine-wide test-schema lock for the rest of this process. Waits for another holder up to
    ORACLE_TEST_LOCK_WAIT seconds (default 3600), then refuses with who holds it. Idempotent within a process."""
    if _LOCK['handle'] is not None:
        return lock_path()
    wait_seconds = int(os.environ.get('ORACLE_TEST_LOCK_WAIT', '3600')) if wait_seconds is None else wait_seconds
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, 'a+')
    deadline = time.monotonic() + wait_seconds
    while not _try_lock(handle):
        if time.monotonic() >= deadline:
            handle.close()
            raise TestSchemaBusy('Oracle test schema is in use by another process: %s' % json.dumps(holder(), ensure_ascii=False))
        time.sleep(poll)
    _LOCK['handle'] = handle  # kept open: the OS lock lasts until this process ends
    owner = {'pid': os.getpid(), 'host': socket.gethostname(), 'cwd': os.getcwd(), 'argv': sys.argv[:3],
             'since': datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
    path.with_suffix('.owner.json').write_text(json.dumps(owner, ensure_ascii=False), encoding='utf-8')
    return path


def oracle_target():
    settings = OracleSettings.from_env(prefix='ORACLE_TEST_')
    if settings.environment != 'test':
        raise UnsafeSchema('ORACLE_TEST_ENVIRONMENT must be test')
    return OracleTarget(settings)


def settle_after_ddl(db, seconds=4):
    """Wait until the schema's newest DDL is `seconds` old before the app API reads it.

    The app API reads in a READ ONLY transaction, and Oracle refuses such a transaction's reads of a table defined a
    moment earlier (ORA-01466, mapped to 503 storage_unavailable: retry later). A long-lived schema never waits; the
    disposable test schema is recreated seconds before the first request. Returns the seconds waited.
    """
    if getattr(db, 'dialect', None) != 'oracle':
        return 0.0
    with db.transaction() as tx:
        age = tx.scalar('SELECT (SYSDATE - max(last_ddl_time)) * 86400 AS age FROM user_objects')
    wait = max(0.0, seconds - float(age if age is not None else seconds))
    time.sleep(wait)
    return wait


def drop_trend_tables(db):
    """Drop only the trend tables from the test schema (same account checks as a reset). A test that creates them calls this
    at its end, so the shared test schema again owns only target tables, which a reset from any branch accepts."""
    acquire_test_schema()
    expected = os.environ.get('ORACLE_TEST_USER', '').upper()
    with db.transaction() as tx:
        user = tx.scalar('SELECT user FROM dual')
        roles = {r['granted_role'] for r in tx.rows('SELECT granted_role FROM user_role_privs')}
        production = os.environ.get('ORACLE_PRODUCTION_SCHEMA', '').strip().upper()
        if user != expected or user in PROTECTED or 'DBA' in roles or not user.endswith('_TEST') or user == production:
            raise UnsafeSchema('connected account is not the disposable test schema')
        tables = {r['table_name'] for r in tx.rows('SELECT table_name FROM user_tables')} & (TREND_OWNED | GT_OWNED)
        for name in sorted(tables):
            tx.execute('DROP TABLE %s CASCADE CONSTRAINTS PURGE' % name)
    return sorted(tables)


def _disposable_schema(tx):
    """(user, tables) of the connected account after checking it is the configured disposable test schema."""
    expected = os.environ.get('ORACLE_TEST_USER', '').upper()
    user = tx.scalar('SELECT user FROM dual')
    roles = {r['granted_role'] for r in tx.rows('SELECT granted_role FROM user_role_privs')}
    tables = {r['table_name'] for r in tx.rows('SELECT table_name FROM user_tables')}
    production = os.environ.get('ORACLE_PRODUCTION_SCHEMA', '').strip().upper()
    if user != expected or user in PROTECTED or 'DBA' in roles or not user.endswith('_TEST') or user == production:
        raise UnsafeSchema('connected account is not the disposable test schema')  # never a production schema
    return user, tables


def drop_public_data_tables(db):
    """Drop the fs_* tables (FS-ORACLE-1) at the end of a test class, so the disposable schema again holds only the target
    tables that every branch's reset accepts. Same account checks as reset_target_schema; nothing else is dropped."""
    with db.transaction() as tx:
        _, tables = _disposable_schema(tx)
        for name in sorted(tables & owned_public_data_tables()):
            tx.execute('DROP TABLE %s CASCADE CONSTRAINTS PURGE' % name)


def reset_target_schema(db):
    acquire_test_schema()  # never reset the schema another process is testing on
    with db.transaction() as tx:
        user, tables = _disposable_schema(tx)
        if tables - OWNED:
            raise UnsafeSchema('test schema owns objects outside the target specification')
        for name in sorted(tables, key=lambda n: n != 'TARGET_SCHEMA_MIGRATIONS'):
            tx.execute('DROP TABLE %s CASCADE CONSTRAINTS PURGE' % name)
    return user
