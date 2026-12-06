#!/usr/bin/env python3
"""Host-mounted cold backup targets; no mounts or real service changes."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import importlib.util
import json
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('disk_backup', Path(__file__).resolve().parents[1] / 'lib/external-backup.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for path in ('state', 'secrets', 'volume/backup'): (self.root / path).mkdir(parents=True)
        self.c = {'host': str(self.root), 'root': '/source', 'instance_id': 'fixture',
                  'execution': {'mode': 'user'}, 'data': '/data', 'mount': '/db',
                  'data_storage': {'uuid': 'source'},
                  'hdd_root': str(self.root / 'volume/backup'),
                  'hdd_storage': {'driver': 'path', 'uuid': 'target'}}

    def filesystem(self, path):
        return {'uuid': 'source' if str(path) in ('/data', '/db') else 'target',
                'target': str(self.root / 'volume')}

    def test_target_uuid_must_match(self):
        self.c['hdd_storage']['uuid'] = 'wrong'
        with patch('nas_user_storage.filesystem', side_effect=self.filesystem):
            with self.assertRaisesRegex(RuntimeError, 'identity'): module.mirror_target(self.c)

    def test_same_filesystem_is_not_an_independent_target(self):
        self.c['hdd_storage']['uuid'] = 'source'
        with patch('nas_user_storage.filesystem', return_value={'uuid': 'source'}):
            with self.assertRaisesRegex(RuntimeError, 'separate'): module.mirror_target(self.c)

    def test_nonempty_target_cannot_generate_new_signing_key(self):
        (Path(self.c['hdd_root']) / 'existing').write_text('retain')
        with patch('nas_user_storage.filesystem', side_effect=self.filesystem):
            with self.assertRaisesRegex(RuntimeError, 'existing target'): module.mirror_target(self.c)
        self.assertFalse((self.root / 'secrets/hdd-mirror-key').exists())

    def test_user_mode_never_mounts_a_drive(self):
        self.c.pop('hdd_storage')
        with patch.object(module.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'already mounted'): module.mirror_target(self.c)
        run.assert_not_called()

    def test_windows_user_target_does_not_mount_even_when_invoked_as_root(self):
        self.c.update(root='/mnt/c/nas', hdd_root='/mnt/f/nas-backup', hdd_guid='target',
                      hdd_storage={'driver': 'windows-mounted'})
        volume = {'guid': 'target', 'filesystem': 'NTFS', 'container': True, 'attributes': 0}
        with patch.object(module.subprocess, 'check_output', return_value=json.dumps(volume)), \
             patch.object(module.subprocess, 'run', return_value=SimpleNamespace(returncode=1)) as run, \
             patch.object(module.os, 'geteuid', return_value=0):
            with self.assertRaisesRegex(RuntimeError, 'host preparation required'):
                module.mirror_target(self.c)
        run.assert_called_once_with(['mountpoint', '-q', '/mnt/f'])

    def test_unknown_driver_is_rejected_before_host_access(self):
        self.c['hdd_storage']['driver'] = 'unknown'
        with patch.object(module.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Unknown'):
                module.mirror_target(self.c)
        run.assert_not_called()


if __name__ == '__main__': unittest.main()
