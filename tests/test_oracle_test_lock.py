"""The machine-wide lock on the disposable Oracle test schema (oracle_support.acquire_test_schema)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import oracle_support

HOLDER = """
import sys, time
sys.path[:0] = [sys.argv[1], sys.argv[3]]
import oracle_support
oracle_support.acquire_test_schema(wait_seconds=0)
print('held', flush=True)
time.sleep(float(sys.argv[2]))
"""


class TestSchemaLock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {'ORACLE_TEST_LOCK_FILE': str(Path(self.tmp.name) / 'mz_test.lock')})
        self.env.start()
        self.addCleanup(self.env.stop)
        saved = oracle_support._LOCK['handle']
        oracle_support._LOCK['handle'] = None
        self.addCleanup(self._restore, saved)

    def _restore(self, saved):
        if oracle_support._LOCK['handle'] is not None:
            oracle_support._LOCK['handle'].close()
        oracle_support._LOCK['handle'] = saved

    def holder_process(self, seconds):
        python = getattr(sys, '_base_executable', sys.executable)  # not the venv launcher: its child would outlive kill()
        proc = subprocess.Popen([python, '-c', HOLDER, str(Path(__file__).parent), str(seconds), str(Path(__file__).parents[1])],
                                stdout=subprocess.PIPE, text=True, env=dict(os.environ))
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close()))
        self.assertEqual(proc.stdout.readline().strip(), 'held')
        return proc

    def test_a_second_process_waits_then_refuses_and_names_the_holder(self):
        proc = self.holder_process(30)
        with self.assertRaises(oracle_support.TestSchemaBusy) as busy:
            oracle_support.acquire_test_schema(wait_seconds=1, poll=0.2)
        self.assertIn(str(proc.pid), str(busy.exception))
        self.assertEqual(oracle_support.holder()['pid'], proc.pid)

    def test_the_lock_is_released_when_the_holder_ends(self):
        proc = self.holder_process(1)
        proc.wait(timeout=20)
        started = time.monotonic()
        self.assertTrue(oracle_support.acquire_test_schema(wait_seconds=10, poll=0.2))
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(oracle_support.holder()['pid'], os.getpid())
        self.assertTrue(oracle_support.acquire_test_schema(wait_seconds=0))       # idempotent within a process

    def test_a_reset_takes_the_lock_before_touching_the_database(self):
        proc = self.holder_process(30)
        class NoDatabase:
            def transaction(self):
                raise AssertionError('the database must not be touched while another process holds the schema')
        with patch.dict(os.environ, {'ORACLE_TEST_LOCK_WAIT': '1'}):
            with self.assertRaises(oracle_support.TestSchemaBusy):
                oracle_support.reset_target_schema(NoDatabase())


if __name__ == '__main__':
    unittest.main()
