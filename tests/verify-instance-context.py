#!/usr/bin/env python3
"""Explicit-instance commands, real independent locks, cache keys and lazy imports."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_commands as commands
import nas_operations as operations
import nas_apps as apps
import nas_runtime as runtime
from nas_locks import BusyError


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.a = {'host': str(self.root / 'a'), 'project': 'fixture-a'}
        self.b = {'host': str(self.root / 'b'), 'project': 'fixture-b'}
        self.patch = patch.object(operations, 'runtime_dir', side_effect=lambda c: self.root / c['project'])
        self.patch.start(); self.addCleanup(self.patch.stop)

    def test_maintenance_and_operation_state_are_isolated(self):
        with operations.application_lock('git', {'action': 'start'}, c=self.a):
            self.assertIn('git', operations.application_operations(c=self.a))
            self.assertEqual(operations.application_operations(c=self.b), {})
            with operations.lock(c=self.b): pass
            with self.assertRaises(BusyError):
                with operations.lock(c=self.a): pass
        self.assertEqual(operations.application_operations(c=self.a), {})

    def test_invalid_resource_does_not_escape_lock_directory(self):
        with self.assertRaises(RuntimeError):
            with operations.resource_lock('../foreign', {}, c=self.a): pass
        self.assertFalse((self.root / 'foreign').exists())

    def test_commands_bind_endpoint_and_project(self):
        c = {**self.a, 'instance_id': 'fixture-a', 'project': 'garden-fixture-a', 'execution': {'mode': 'user', 'uid': 1234}}
        with patch.object(runtime.os, 'geteuid', return_value=1234), \
             patch.object(runtime, 'context', side_effect=AssertionError('implicit context')), \
             patch.object(commands, 'run') as run, patch.object(commands, 'output', return_value='') as output:
            commands.compose(c, 'up', '-d')
            self.assertEqual(run.call_args.args[0][2], 'unix:///run/user/1234/docker.sock')
            self.assertIn(c['project'], run.call_args.args[0])
            self.assertEqual(commands.inventory(c), [])
            self.assertIn('label=com.docker.compose.project=' + c['project'], output.call_args.args[0])

    def test_same_time_stats_for_another_instance_are_not_cached(self):
        apps._CACHE.clear()
        with patch('nas_commands.output', return_value='') as output:
            apps.system_snapshot(self.a); apps.system_snapshot(self.a)
            self.assertEqual(output.call_count, 1)
            apps.system_snapshot(self.b)
            self.assertEqual(output.call_count, 2)
        apps._CACHE.clear()

    def test_resource_sample_cache_does_not_cross_instance_roots(self):
        import nas_resources as resources
        resources._CACHE=None;resources._LAST_CPU=None
        a={**self.a,'project':'same-name'};b={**self.b,'project':'same-name'}
        def paths(project,containers,c=None):return [c['host']]
        def counters(paths):return {},100 if paths==[a['host']] else 200
        try:
            with patch.object(resources,'group_paths',side_effect=paths),patch.object(resources,'nas_counters',side_effect=counters),patch.object(resources.time,'sleep'):
                first=resources.snapshot('same-name',[],c=a)
                second=resources.snapshot('same-name',[],c=b)
                self.assertEqual(first['memory']['nas_used_bytes'],100)
                self.assertEqual(second['memory']['nas_used_bytes'],200)
        finally:resources._CACHE=None;resources._LAST_CPU=None

    def test_controller_import_does_not_read_selected_configuration(self):
        missing = self.root / 'explicit-but-not-created.json'
        env = {**os.environ, 'NAS_HOST_CONFIG': str(missing), 'PYTHONDONTWRITEBYTECODE': '1'}
        source = str(Path(__file__).resolve().parents[1] / 'lib')
        code = 'import sys;sys.path.insert(0,' + repr(source) + ');import nasctl;assert nasctl.CONFIG is None;assert nasctl.LOCK_ROOT is None'
        result = subprocess.run([sys.executable, '-B', '-c', code], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_container_never_counts_as_ready(self):
        with patch.object(commands, 'inventory', return_value=[{'service': 'fixture', 'state': 'exited', 'health': 'healthy'}]):
            with self.assertRaisesRegex(RuntimeError, 'exited'): commands.wait_services(self.a, ['fixture'], timeout=1)


if __name__ == '__main__': unittest.main()
