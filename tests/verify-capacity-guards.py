#!/usr/bin/env python3
"""Backing-volume safeguards without touching production storage or services."""
import json
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_capacity as capacity


class Guards(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.row = {'path': self.directory.name, 'mount_source': 'host-volume',
                    'filesystem': 'ext4', 'minimum_free': 16, 'runtime_capacity': True}
        self.config = {'capacity_guards': [self.row]}
        self.mount = json.dumps({'filesystems': [{'source': 'host-volume', 'fstype': 'ext4',
                                                'target': self.directory.name}]})
        self.usage = namedtuple('Usage', 'total used free')(100, 60, 40)

    def test_native_default_needs_no_external_probe(self):
        with patch.object(capacity.subprocess, 'check_output') as probe:
            capacity.check({})
            self.assertIsNone(capacity.runtime_disk({}))
            probe.assert_not_called()

    def test_backing_volume_bounds_runtime_display(self):
        with patch.object(capacity.subprocess, 'check_output', return_value=self.mount), patch.object(capacity.shutil, 'disk_usage', return_value=self.usage):
            capacity.check(self.config)
            self.assertEqual(capacity.runtime_disk(self.config)['free'], 40)
            self.assertEqual(capacity.runtime_disk(self.config)['total'], 100)

    def test_low_backing_space_blocks_even_with_a_large_guest_filesystem(self):
        with patch.object(capacity.subprocess, 'check_output', return_value=self.mount), patch.object(capacity.shutil, 'disk_usage', return_value=self.usage._replace(free=15)):
            with self.assertRaisesRegex(RuntimeError, 'safety reserve'):
                capacity.check(self.config)

    def test_replaced_mount_cannot_masquerade_as_the_guard(self):
        with patch.object(capacity.subprocess, 'check_output', return_value=self.mount.replace('host-volume', 'another-volume')):
            with self.assertRaisesRegex(RuntimeError, 'identity changed'):
                capacity.check(self.config)

    def test_missing_mount_is_not_reported_as_zero_or_healthy(self):
        with patch.object(capacity.subprocess, 'check_output', return_value='{"filesystems": []}'):
            with self.assertRaises(RuntimeError):
                capacity.runtime_disk(self.config)

    def test_ambiguous_display_and_nonpositive_reserves_are_refused(self):
        with self.assertRaises(RuntimeError):
            capacity.check({'capacity_guards': [self.row, self.row]})
        with self.assertRaises(RuntimeError):
            capacity.check({'capacity_guards': [{**self.row, 'minimum_free': 0}]})


if __name__ == '__main__':
    unittest.main()
