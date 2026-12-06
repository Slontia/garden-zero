#!/usr/bin/env python3
"""Instance and privilege boundary tests, with no production service access."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_runtime as runtime
import nas_user_storage as storage
import nas_storage
import nas_user_compose


def config(name='test'):
    return {'instance_id': name, 'project': 'garden-' + name,
            'execution': {'mode': 'user', 'uid': 1234},
            'host': '/fixture/' + name, 'root': '/fixture/source'}


class Tests(unittest.TestCase):
    def setUp(self):
        self.uid = patch('os.geteuid', return_value=1234)
        self.uid.start()
        self.addCleanup(self.uid.stop)

    def test_wrong_user_root_and_project_are_refused(self):
        for uid in (0, 1235):
            with patch('os.geteuid', return_value=uid):
                with self.assertRaises(RuntimeError): runtime.docker(config())
        c = config(); c['project'] = 'nas'
        with self.assertRaises(RuntimeError): runtime.runtime_dir(c)

    def test_identifiers_cannot_inject_paths_or_units(self):
        for value in ('../nas', 'x.service', 'x\nExecStart=bad', '', 'A', 'x' * 33):
            with self.subTest(value=value), self.assertRaises(RuntimeError): runtime.identity(config(value))

    def test_instances_do_not_share_locks_or_socket_paths_or_units(self):
        a, b = config('a'), config('b')
        self.assertNotEqual(runtime.runtime_dir(a), runtime.runtime_dir(b))
        self.assertNotEqual(runtime.control_dir(a), runtime.control_dir(b))
        self.assertTrue(set(runtime.unit_names(a)).isdisjoint(runtime.unit_names(b)))
        self.assertEqual(runtime.docker(a), ['/usr/bin/docker', '--host', 'unix:///run/user/1234/docker.sock'])

    def test_user_unit_never_targets_system_manager(self):
        c = config(); original = (Path(__file__).resolve().parents[1] / 'host/nas-session.service').read_text()
        text = runtime.render_user_unit(original, c)
        self.assertIn('garden-zero-test-agent.service', text)
        self.assertIn('WantedBy=default.target', text)
        self.assertNotIn('/mnt/c/nas', text)
        self.assertIn('--user', runtime.systemctl(c, 'start', runtime.unit(c, 'agent')))

    def test_unknown_execution_mode_is_not_root_fallback(self):
        with self.assertRaises(RuntimeError): runtime.docker({'execution': {'mode': 'typo'}})

    def test_service_declared_runtime_overlay_preserves_environment(self):
        c = config()
        definition = json.dumps({'services': {'fixture': {'environment': {'KEEP': 'yes'},
            'x-garden-user-runtime': {'user': '0:0', 'environment': {'HOME': '/tmp'},
                                     'tmpfs': ['/logs:size=16m']}}}})
        with patch.object(Path, 'read_text', return_value=definition):
            rendered = json.loads(nas_user_compose.render(c))['services']['fixture']
        self.assertEqual(rendered['environment'], {'KEEP': 'yes', 'HOME': '/tmp'})
        self.assertEqual(rendered['tmpfs'], ['/logs:size=16m'])
        self.assertNotIn('x-garden-user-runtime', rendered)

    def test_runtime_overlay_cannot_enable_privileged_containers(self):
        definition = json.dumps({'services': {'fixture': {
            'x-garden-user-runtime': {'privileged': True}}}})
        with patch.object(Path, 'read_text', return_value=definition):
            with self.assertRaises(RuntimeError): nas_user_compose.render(config())

    def test_explicit_missing_config_never_targets_root_docker(self):
        with patch.dict(os.environ, {'NAS_HOST_CONFIG': '/nonexistent/garden-test/config.json'}):
            with self.assertRaises(RuntimeError): runtime.DOCKER + ['ps']

    def test_daemon_must_actually_be_rootless(self):
        with patch.object(runtime.subprocess, 'check_output', return_value=json.dumps({'SecurityOptions': []})):
            with self.assertRaisesRegex(RuntimeError, 'Rootless Docker required'): runtime.verify_daemon(config())

    def test_host_managed_storage_is_never_mounted_or_unmounted(self):
        c = {'data_storage': {'driver': 'btrfs-path'}}
        with patch.object(storage, 'verify_data', return_value={'fstype': 'btrfs'}), patch.object(nas_storage.subprocess, 'run') as run:
            nas_storage.mount_data(c)
            nas_storage.unmount_data(c)
            run.assert_not_called()

    def test_database_directory_identity_checked_without_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            c = {'mount': tmp, 'database_storage': {'driver': 'directory', 'path': tmp, 'uuid': 'fixture', 'inode': path.stat().st_ino}}
            with patch.object(storage, 'filesystem', return_value={'uuid': 'fixture'}), patch('os.geteuid', return_value=path.stat().st_uid):
                self.assertEqual(storage.verify_database(c), tmp)
                c['database_storage']['inode'] += 1
                with self.assertRaisesRegex(RuntimeError, 'identity changed'): storage.verify_database(c)


if __name__ == '__main__': unittest.main()
