#!/usr/bin/env python3
"""A newly registered application uses the real planner, persistence and lifecycle."""
import contextlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_registry as registry
import nas_lifecycle as lifecycle
import nas_lifecycle_plan as plan
import nas_apps as apps
import nas_state as state


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('state', 'config', 'logs'): (self.root / name).mkdir()
        self.c = {'host': str(self.root), 'root': str(self.root), 'project': 'fixture', 'autostart': [], 'fixture_enabled': True}
        self.stack = contextlib.ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(registry.MODULES, {'fixture': ['fixture-service'], 'fixture-feature': ['feature-service']}))
        self.stack.enter_context(patch.dict(registry.MODULE_POLICY, {
            'fixture': {'shutdown_order': 10},
            'fixture-feature': {'parent': 'fixture', 'preference': 'fixture_preference', 'enabled_path': ('fixture_enabled',), 'shutdown_order': 5},
        }))
        self.stack.enter_context(patch.dict(registry.APPS, {'fixture-app': {
            'name': 'Fixture app', 'modules': ['fixture', 'fixture-feature'], 'primary': ['fixture'],
            'data_paths': ['fixture-data'], 'backup_writer_services': ['fixture-service'],
            'features': [{'id': 'extra', 'module': 'fixture-feature', 'preference': 'fixture_preference', 'requires_parent': True}],
        }}))
        self.rows = {}; self.commands = []
        def compose(c, action, *args, **kwargs):
            self.commands.append((action, args))
            for service in ('fixture-service', 'feature-service'):
                if service in args:
                    self.rows[service] = {'service': service, 'state': 'running' if action == 'up' else 'exited', 'health': 'healthy', 'exit_code': 0}
        self.stack.enter_context(patch.object(lifecycle, 'compose', side_effect=compose))
        self.stack.enter_context(patch.object(lifecycle, 'inventory', side_effect=lambda c: list(self.rows.values())))
        self.stack.enter_context(patch('nas_commands.inventory', side_effect=lambda c: list(self.rows.values())))
        self.stack.enter_context(patch.object(lifecycle, 'output', return_value=json.dumps({'services': {}})))
        self.stack.enter_context(patch.object(lifecycle, 'volume'))
        self.stack.enter_context(patch('nas_access.validate_compose'))

    def test_registered_parent_and_feature_start_stop_without_app_branch(self):
        apps.power(self.c, 'fixture-app', True)
        self.assertEqual(set(self.rows), {'fixture-service', 'feature-service'})
        self.assertTrue({'fixture', 'fixture-feature'} <= set(state.desired_state(self.c)['modules']))
        self.assertIn('fixture-service', apps.backup_services(registry.MODULES))
        apps.power(self.c, 'fixture-app', False)
        self.assertEqual([args[-1] for action, args in self.commands if action == 'stop'], ['feature-service', 'fixture-service'])
        self.assertNotIn('fixture', state.desired_state(self.c)['modules'])
        self.assertTrue(state.desired_state(self.c)['fixture_preference'])

    def test_disabled_feature_preference_survives_parent_restart(self):
        apps.power(self.c, 'fixture-app', True)
        apps.feature(self.c, 'fixture-app', 'extra', False)
        apps.power(self.c, 'fixture-app', False)
        self.commands.clear()
        apps.power(self.c, 'fixture-app', True)
        self.assertNotIn('feature-service', [service for action, args in self.commands for service in args])
        self.assertFalse(state.desired_state(self.c)['fixture_preference'])

    def test_feature_requires_its_registered_parent(self):
        with self.assertRaises(RuntimeError): apps.feature(self.c, 'fixture-app', 'extra', True)
        with self.assertRaises(RuntimeError): lifecycle.start(self.c, 'fixture-feature')
        self.assertFalse(self.commands)

    def test_disabled_capability_and_cycle_fail_closed(self):
        with self.assertRaises(RuntimeError): plan.starting({**self.c, 'fixture_enabled': False}, 'fixture-feature', {'modules': []})
        with patch.dict(registry.MODULE_POLICY, {'fixture': {'parent': 'fixture-feature'}}):
            with self.assertRaisesRegex(RuntimeError, 'Cyclic'): plan.stopping('fixture', [])

    def test_only_declared_writers_participate(self):
        spec = registry.APPS['fixture-app']
        with patch.dict(spec, {'data_read_only': True}):
            self.assertNotIn('fixture-service', apps.backup_services(registry.MODULES))
        with patch.dict(spec, {'data_paths': [], 'database': 'fixture-db'}):
            self.assertIn('fixture-service', apps.backup_services(registry.MODULES))


if __name__ == '__main__': unittest.main()
