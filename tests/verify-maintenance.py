#!/usr/bin/env python3
"""Real lock handoff and process exit; isolated files, no production services."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_maintenance as m
from nas_locks import file_lock, BusyError

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); (self.root / 'state').mkdir()
        self.c = {'host': str(self.root)}

    def lifecycle(self, **kwargs):
        return file_lock(self.root / 'lifecycle.lock', **kwargs)

    def test_waiting_maintenance_blocks_new_backup_and_allows_worker_to_finish(self):
        held = threading.Event(); cancelled = threading.Event(); finished = threading.Event()
        def worker():
            with self.lifecycle(shared=True):
                held.set(); cancelled.wait(3)
                with file_lock(self.root / 'state/cloud-account.lock', timeout=1):
                    time.sleep(.05)
                finished.set()
        thread = threading.Thread(target=worker); thread.start()
        try:
            self.assertTrue(held.wait(2))
            def cancel(c, ident):
                self.assertEqual(ident, 'only-this-task')
                with self.assertRaises(BusyError):
                    with m.backup_admission(c): pass
                cancelled.set()
            with patch.object(m, 'status', return_value={'operation': {'kind': 'cloud', 'state': 'running', 'id': 'only-this-task'}}), patch.object(m, 'cancel', side_effect=cancel):
                with m.maintenance(self.c, self.lifecycle, timeout=2):
                    self.assertTrue(finished.is_set())
                    with self.assertRaises(BusyError):
                        with self.lifecycle(shared=True): pass
        finally:
            cancelled.set(); thread.join(3)
        with m.backup_admission(self.c): pass

    def test_account_wait_is_bounded_and_gate_released_on_failure(self):
        with file_lock(self.root / 'state/cloud-account.lock'):
            started = time.monotonic()
            with self.assertRaises(BusyError):
                with m.maintenance(self.c, self.lifecycle, timeout=.1): self.fail('entered')
            self.assertLess(time.monotonic() - started, .5)
        with m.backup_admission(self.c): pass

    def test_disk_task_is_not_cancelled(self):
        with patch.object(m, 'status', return_value={'operation': {'kind': 'disk', 'state': 'running', 'id': 'disk'}}), patch.object(m, 'cancel') as cancel:
            with m.maintenance(self.c, self.lifecycle): pass
            cancel.assert_not_called()

    def test_expired_task_cancellation_race_is_safe(self):
        states = [{'operation': {'kind': 'cloud', 'state': 'running', 'id': 'old'}},
                  {'operation': {'kind': 'cloud', 'state': 'success', 'id': 'old'}}]
        with patch.object(m, 'status', side_effect=states), patch.object(m, 'cancel', side_effect=RuntimeError('finished')):
            with m.maintenance(self.c, self.lifecycle): pass

    def test_process_death_releases_gate_without_deleting_lock_file(self):
        code = "import fcntl,sys; f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX); print('held',flush=True); sys.stdin.read()"
        process = subprocess.Popen([sys.executable, '-c', code, str(m.gate(self.c))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), 'held')
            with self.assertRaises(BusyError):
                with m.backup_admission(self.c): pass
        finally:
            process.terminate(); process.wait(timeout=3); process.stdin.close(); process.stdout.close()
        self.assertTrue(m.gate(self.c).exists())
        with m.backup_admission(self.c): pass

if __name__ == '__main__': unittest.main()
