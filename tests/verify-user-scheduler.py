#!/usr/bin/env python3
"""Storage incidents versus daemon availability; no production operations."""
import sys
sys.dont_write_bytecode = True
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nasctl
from nas_namespace import DaemonUnavailable


class Tests(unittest.TestCase):
    def setUp(self):
        self.c = {'execution': {'mode': 'user'}, 'mount': '/fixture/database'}
        self.mocks = {}
        for name, result in [('nasctl.volume', None), ('nasctl.verify_mount', None),
                             ('nasctl.output', 'rw'), ('nas_recovery.enabled', True),
                             ('nasctl.inventory', [{'service': 'database'}]),
                             ('nas_user_guard.check', None), ('nasctl.audit', None)]:
            p = patch(name, return_value=result)
            self.mocks[name] = p.start(); self.addCleanup(p.stop)

    def test_manual_stop_does_not_require_daemon_but_checks_filesystem(self):
        self.mocks['nas_recovery.enabled'].return_value = False
        nasctl.runtime_storage_check(self.c)
        self.mocks['nasctl.volume'].assert_called_once()
        self.mocks['nasctl.inventory'].assert_not_called()

    def test_unavailable_inventory_is_deferred(self):
        self.mocks['nasctl.inventory'].side_effect = subprocess.CalledProcessError(1, ['docker'])
        nasctl.runtime_storage_check(self.c)
        self.assertEqual(self.mocks['nasctl.audit'].call_args.args[1], 'storage-check-deferred')

    def test_disconnect_during_check_is_deferred(self):
        self.mocks['nas_user_guard.check'].side_effect = DaemonUnavailable('disconnected')
        nasctl.runtime_storage_check(self.c)
        self.mocks['nasctl.audit'].assert_called_once()

    def test_user_manager_timeout_is_deferred(self):
        self.mocks['nas_recovery.enabled'].side_effect = subprocess.TimeoutExpired(['systemctl'], 5)
        nasctl.runtime_storage_check(self.c)
        self.mocks['nasctl.inventory'].assert_not_called()
        self.mocks['nasctl.audit'].assert_called_once()

    def test_real_io_and_namespace_errors_are_not_suppressed(self):
        for error in [RuntimeError('mapping changed'), OSError(5, 'I/O error'),
                      subprocess.CalledProcessError(1, ['findmnt'])]:
            with self.subTest(error=error):
                self.mocks['nas_user_guard.check'].side_effect = error
                with self.assertRaises(type(error)): nasctl.runtime_storage_check(self.c)

    def test_database_fault_enters_protection(self):
        self.mocks['nas_user_guard.check'].return_value = 'could not fsync'
        with self.assertRaisesRegex(RuntimeError, 'fsync'): nasctl.runtime_storage_check(self.c)

    def test_readonly_is_checked_even_when_manually_stopped(self):
        self.mocks['nas_recovery.enabled'].return_value = False
        self.mocks['nasctl.output'].return_value = 'ro,relatime'
        with self.assertRaisesRegex(RuntimeError, 'read-only'): nasctl.runtime_storage_check(self.c)

    def test_failed_mount_validation_does_not_disable_active_monitoring(self):
        with patch('nasctl.mounted', return_value=False):
            self.assertTrue(nasctl.monitor_storage(self.c))
            self.mocks['nas_recovery.enabled'].return_value = False
            self.assertFalse(nasctl.monitor_storage(self.c))
            self.assertFalse(nasctl.monitor_storage({'execution': {'mode': 'system'}}))


if __name__ == '__main__': unittest.main()
