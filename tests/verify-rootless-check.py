#!/usr/bin/env python3
"""Read-only deployment probe contracts; no daemon, mounts or privilege changes."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('probe', Path(__file__).resolve().parents[1] / 'lib/nas_prerequisites.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Tests(unittest.TestCase):
    def test_root_cannot_masquerade_as_unprivileged(self):
        with patch.object(probe.os, 'geteuid', return_value=0):
            with self.assertRaisesRegex(RuntimeError, 'without sudo'):
                probe.inspect()

    def test_directory_inside_btrfs_is_accepted_without_partition(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = {'target': '/', 'fstype': 'btrfs', 'uuid': 'fixture-uuid', 'options': 'rw,relatime'}
            with patch.object(probe, 'command', return_value=json.dumps({'filesystems': [row]})):
                self.assertEqual(probe.storage(tmp)['filesystem_uuid'], 'fixture-uuid')
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_wrong_filesystem_readonly_and_missing_identity_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for row in ({'fstype': 'ntfs', 'uuid': 'x', 'options': 'rw'},
                        {'fstype': 'btrfs', 'uuid': '', 'options': 'rw'},
                        {'fstype': 'btrfs', 'uuid': 'x', 'options': 'ro'}):
                with self.subTest(row=row), patch.object(probe, 'command', return_value=json.dumps({'filesystems': [row]})):
                    with self.assertRaises(RuntimeError):
                        probe.storage(tmp)

    def test_link_and_traversal_refused_before_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / 'link'
            link.symlink_to(tmp)
            with patch.object(probe, 'command') as call:
                for path in (str(link), tmp + '/../other', 'relative'):
                    with self.assertRaises(RuntimeError):
                        probe.storage(path)
                call.assert_not_called()

    def test_root_daemon_refused_even_on_user_socket(self):
        details = {'SecurityOptions': ['name=seccomp,profile=builtin'], 'CgroupVersion': '2', 'CgroupDriver': 'systemd'}
        with patch.object(Path, 'is_symlink', return_value=False), patch.object(Path, 'stat', return_value=SimpleNamespace(st_uid=1000, st_mode=probe.stat.S_IFSOCK)), patch.object(probe, 'command', return_value=json.dumps(details)):
            with self.assertRaisesRegex(RuntimeError, 'not rootless'):
                probe.docker(1000)

    def test_rootless_ignores_inherited_root_docker_endpoint(self):
        details = {'SecurityOptions': ['name=rootless'], 'CgroupVersion': '2', 'CgroupDriver': 'systemd'}
        with patch.dict(probe.os.environ, {'DOCKER_HOST': 'unix:///var/run/docker.sock'}), patch.object(Path, 'is_symlink', return_value=False), patch.object(Path, 'stat', return_value=SimpleNamespace(st_uid=1000, st_mode=probe.stat.S_IFSOCK)), patch.object(probe, 'command', side_effect=[json.dumps(details), 'compose fixture']) as call:
            probe.docker(1000)
            for args in call.call_args_list:
                self.assertEqual(args.args[0][1:3], ['--host', 'unix:///run/user/1000/docker.sock'])

    def test_passing_probe_does_not_claim_deployment(self):
        with patch.object(probe.os, 'geteuid', return_value=1000), patch.object(probe.shutil, 'which', return_value='/fixture/tool'), patch.object(probe, 'mapped', return_value=True), patch.object(probe, 'command', return_value='/user.slice/user@1000.service'), patch.object(Path, 'read_text', return_value='cpu memory io pids'), patch.object(probe, 'docker', return_value={'rootless': True}):
            report = probe.inspect()
        self.assertEqual(report['state'], 'prerequisites_checked')
        self.assertFalse(report['deployment_ready'])


if __name__ == '__main__':
    unittest.main()
