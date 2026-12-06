#!/usr/bin/env python3
"""Configuration capture must not expose adjacent instances or writable sources."""
import sys
sys.dont_write_bytecode = True
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from nas_user_capture import command


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ('source/lib', 'source/system', 'runtime/config', 'runtime/secrets', 'runtime/state'):
            (self.root / name).mkdir(parents=True)
        (self.root / 'source/README.md').write_text('fixture')
        (self.root / 'runtime/config/versions.json').write_text(json.dumps({'NAS_WEB_IMAGE': {'image': 'fixture:1'}}))
        self.c = {'instance_id': 'fixture', 'project': 'garden-fixture',
                  'execution': {'mode': 'user', 'uid': 1000},
                  'root': str(self.root / 'source'), 'host': str(self.root / 'runtime')}

    def args(self):
        with patch('os.geteuid', return_value=1000), patch('nas_user_storage.verify_data'):
            return command(self.c, 'configuration')

    def test_mounts_are_readonly_and_do_not_include_adjacent_runtime(self):
        args = self.args()
        mounts = [args[i + 1] for i, value in enumerate(args) if value == '--mount']
        self.assertEqual(len(mounts), 6)
        self.assertTrue(all(value.endswith(',readonly') for value in mounts))
        self.assertTrue(any('target=/source/lib,' in value for value in mounts))
        self.assertFalse(any('target=/source,' in value or 'target=/runtime,' in value for value in mounts))
        self.assertNotIn('docker.sock', ' '.join(mounts))
        self.assertIn('/tmp:size=128m', args)

    def test_linked_code_root_refused(self):
        (self.root / 'source/lib').rmdir()
        (self.root / 'source/lib').symlink_to(self.root / 'source/system')
        with self.assertRaisesRegex(RuntimeError, 'Linked configuration'):
            self.args()


if __name__ == '__main__': unittest.main()
