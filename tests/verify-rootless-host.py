#!/usr/bin/env python3
"""Host preparation safety contracts; no system files or services are changed."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('host_setup', Path(__file__).resolve().parents[1] / 'tools/host/prepare-rootless-host.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class Tests(unittest.TestCase):
    def test_root_user_is_refused(self):
        with patch.object(host.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=0)):
            with self.assertRaises(RuntimeError): host.plan('root')

    def test_file_name_uses_resolved_uid_not_user_input(self):
        with patch.object(host.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=1234)):
            uid, path = host.plan('fixture-user')
        self.assertEqual(uid, 1234)
        self.assertEqual(str(path), '/etc/systemd/system/user@1234.service.d/50-garden-zero-delegate.conf')

    def test_unprotected_location_refused_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.conf'
            with self.assertRaises(RuntimeError): host.write(path, host.TEXT)
            self.assertFalse(path.exists())

    def test_linked_parent_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / 'link'; link.symlink_to(tmp)
            with self.assertRaises(RuntimeError): host.write(link / 'test.conf', host.TEXT)
            self.assertFalse((Path(tmp) / 'test.conf').exists())

    def test_missing_manager_not_mistaken_for_host_delegation(self):
        with patch.object(host.subprocess, 'check_output', return_value=''):
            self.assertEqual(host.effective(1234), [])

    def test_reads_actual_controllers_not_unit_configuration(self):
        with patch.object(host.subprocess, 'check_output', return_value='/user.slice/user@1234.service'), patch.object(Path, 'read_text', return_value='cpu memory pids'):
            self.assertNotIn('io', host.effective(1234))


if __name__ == '__main__': unittest.main()
