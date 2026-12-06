#!/usr/bin/env python3
"""Host bootstrap contracts with isolated files and mocked commands; no sudo/install."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import contextlib
import io
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_host', ROOT / 'tools/host/prepare-user-host.py')
host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)

class Tests(unittest.TestCase):
    def mapping(self, first, second):
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / n for n in ('subuid', 'subgid')]
            for path, content in zip(files, (first, second)): path.write_text(content)
            with patch.object(host.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=1000)):
                return host.mappings('alice', files)

    def test_mapping_preserved_or_allocated_without_overlap(self):
        self.assertIsNone(self.mapping('alice:100000:65536\n', 'alice:200000:65536\n'))
        self.assertEqual(self.mapping('bob:100000:65536\n', 'carol:165536:65536\n'), (231072, 296607))
        for rows in [('alice:100000:1\n',''),('alice:100000:65536\n','')]:
            with self.assertRaises(RuntimeError): self.mapping(*rows)

    def test_root_and_invalid_storage_fail_before_mutation(self):
        with patch.object(host.os, 'geteuid', return_value=0), patch.object(host, 'run') as run:
            with self.assertRaises(RuntimeError): host.prepare('/fixture')
            run.assert_not_called()
        with patch.object(host.os, 'geteuid', return_value=1000), patch.object(host, 'host_platform', return_value=host.profile({'ID':'ubuntu','VERSION_ID':'24.04'})), patch.object(host, 'storage', side_effect=RuntimeError('disk absent')), patch.object(host, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'disk absent'): host.prepare('/fixture')
            run.assert_not_called()

    def exercise(self, check=False, confirmation='y', active=True, fresh=False, platform=None):
        with patch.object(host.os, 'geteuid', return_value=1000), patch.object(host, 'host_platform', return_value=platform or host.profile({'ID':'ubuntu','VERSION_ID':'24.04'})), patch.object(host, 'storage', return_value={'uuid':'fixture','filesystem':'ext4'}), patch.object(host, 'installed', return_value=not fresh), patch.object(host.shutil, 'which', side_effect=lambda x: None if fresh else '/usr/bin/'+x), patch.object(host.pwd, 'getpwuid', return_value=SimpleNamespace(pw_name='alice')), patch.object(host.subprocess, 'run', return_value=SimpleNamespace(returncode=0 if active else 1)), patch.object(host, 'run') as run, patch.object(host, 'require') as require, patch('builtins.input', return_value=confirmation), patch.object(Path, 'exists', return_value=False), contextlib.redirect_stdout(io.StringIO()):
            host.prepare('/fixture', check)
            return [list(map(str, c.args[0])) for c in run.call_args_list], require.call_count

    def test_preview_and_decline_do_not_change_host(self):
        for options in ({'check':True}, {'confirmation':'n'}):
            commands, checked = self.exercise(**options)
            self.assertEqual(commands, []); self.assertEqual(checked, 0)

    def test_running_docker_is_never_restarted_or_reinstalled(self):
        commands, checked = self.exercise()
        self.assertEqual(checked, 1)
        self.assertFalse(any('restart' in cmd or 'apt-get' in cmd or 'dockerd-rootless-setuptool.sh' in cmd for cmd in commands))
        self.assertTrue(any('--register-user' in cmd for cmd in commands))

    def test_fresh_host_installs_packages_then_user_daemon(self):
        commands, checked = self.exercise(active=False, fresh=True)
        self.assertEqual(checked, 1)
        self.assertTrue(any('--rootless' in cmd for cmd in commands))
        install = next(cmd for cmd in commands if 'apt-get' in cmd and 'install' in cmd)
        self.assertIn('--no-remove', install); self.assertIn('--no-upgrade', install)
        self.assertIn(['dockerd-rootless-setuptool.sh','install','--force'], commands)
        self.assertFalse(any('restart' in cmd or 'mount' in cmd or 'mkfs' in cmd for cmd in commands))

    def test_centos_uses_dnf_and_does_not_request_btrfs_for_ext4(self):
        platform = host.profile({'ID':'centos','NAME':'CentOS Stream','VERSION_ID':'9'})
        commands, checked = self.exercise(active=False, fresh=True, platform=platform)
        self.assertEqual(checked, 1)
        install = next(c for c in commands if 'dnf' in c)
        self.assertNotIn('btrfs-progs', install)
        self.assertIn('python3-pyyaml', install)
        self.assertTrue(any(any('install-docker-centos.sh' in word for word in c) for c in commands))
        self.assertFalse(any('apt-get' in c or 'setenforce' in c for c in commands))

    def test_root_registration_refuses_other_user(self):
        with patch.object(host.os, 'geteuid', return_value=0), patch.object(host.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=2000)), patch.dict(host.os.environ, {'SUDO_UID':'1000'}), patch.object(host,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'invoking sudo user'): host.register_user('other')
            run.assert_not_called()

if __name__ == '__main__': unittest.main()
