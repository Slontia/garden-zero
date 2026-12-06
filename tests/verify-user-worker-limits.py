#!/usr/bin/env python3
"""Reject ineffective user-worker limits before any data producer is started."""
import sys
sys.dont_write_bytecode = True
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_native_jobs as jobs


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ident = 'a' * 32
        self.group = '/user.slice/test/garden-demo-native-' + self.ident + '.service'
        self.cg = self.root / 'cgroup'; self.cg.write_text('0::' + self.group + '\n')
        self.unit = self.root / 'fs' / self.group.lstrip('/'); self.unit.mkdir(parents=True)
        for name, value in {'cpu.max': '20000 100000', 'memory.max': str(512 * 1024**2), 'io.max': '8:48 rbps=4194304 wbps=1048576 riops=max wiops=max'}.items():
            (self.unit / name).write_text(value)
        def path(value):
            if value == '/proc/self/cgroup': return self.cg
            if value == '/sys/fs/cgroup': return self.root / 'fs'
            return Path(value)
        for mock in (patch.object(jobs, 'identity', return_value=('demo', 1234)),
                     patch.object(jobs, 'Path', side_effect=path),
                     patch.object(jobs.os, 'stat', return_value=SimpleNamespace(st_rdev=os.makedev(8, 48))),
                     patch('nas_btrfs_capability.Snapshots.request', return_value={'io_devices': ['/dev/test']}),
                     patch('nas_btrfs_capability.Snapshots.__init__', return_value=None)):
            mock.start(); self.addCleanup(mock.stop)
        self.c = {'execution': {'mode': 'user'}}

    def test_effective_limits_accepted(self): jobs.verify_user_limits(self.c, self.ident)

    def test_missing_or_unlimited_limits_refused(self):
        for name, value in (('cpu.max', 'max 100000'), ('memory.max', 'max'), ('io.max', ''),
                            ('io.max', '8:48 rbps=max wbps=1048576'), ('io.max', '8:48 rbps=4194304 wbps=2097152')):
            with self.subTest(name=name, value=value):
                path = self.unit / name; original = path.read_text(); path.write_text(value)
                try:
                    with self.assertRaises(RuntimeError): jobs.verify_user_limits(self.c, self.ident)
                finally: path.write_text(original)

    def test_other_task_group_refused(self):
        self.cg.write_text('0::/another.service\n')
        with self.assertRaises(RuntimeError): jobs.verify_user_limits(self.c, self.ident)


if __name__ == '__main__': unittest.main()
