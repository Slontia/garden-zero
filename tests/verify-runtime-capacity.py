#!/usr/bin/env python3
"""Separate runtime disks must retain space even when database storage is healthy."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import nasctl


class Tests(unittest.TestCase):
    def check(self, free, extra=None):
        c = {'root': '/fixture/source', 'host': '/fixture/system', 'data': '/fixture/data',
             'execution': {'mode': 'user'}, 'critical_outer_free': 16,
             'database_storage': {'driver': 'directory', 'path': '/fixture/database'},
             **(extra or {})}
        with patch.object(Path, 'is_dir', return_value=True), \
             patch('nas_storage.configured', return_value=True), \
             patch('nas_storage.verify'), \
             patch('nasctl.shutil.disk_usage', side_effect=lambda path: SimpleNamespace(free=free[str(path)])):
            nasctl.volume(c)

    def test_full_runtime_disk_refused_despite_healthy_data_and_database(self):
        with self.assertRaisesRegex(RuntimeError, 'System runtime disk'):
            self.check({'/fixture/data': 100, '/fixture/database': 100, '/fixture/system': 15})

    def test_explicit_runtime_reserve_is_used(self):
        self.check({'/fixture/data': 100, '/fixture/database': 100, '/fixture/system': 10},
                   {'critical_system_free': 10})

    def test_runtime_reserve_does_not_relax_database_protection(self):
        with self.assertRaisesRegex(RuntimeError, 'Database backing disk'):
            self.check({'/fixture/data': 100, '/fixture/database': 15, '/fixture/system': 100},
                       {'critical_system_free': 1})


if __name__ == '__main__': unittest.main()
