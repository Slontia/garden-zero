#!/usr/bin/env python3
"""Observation respects instance selections, maintenance and configured endpoints."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import contextlib
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('soak', Path(__file__).resolve().parents[1] / 'lib/soak-check.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class Tests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('nas_recovery.enabled', return_value=True))
        self.stack.enter_context(patch.object(module, 'lock', return_value=contextlib.nullcontext()))
        self.stack.enter_context(patch.object(module, 'volume'))
        self.stack.enter_context(patch.object(module, 'verify_mount'))
        self.stack.enter_context(patch.object(module, 'MODULES', {'fixture': ['custom-service']}))
        self.stack.enter_context(patch.object(module, 'autostart', return_value=['fixture']))
        self.inventory = self.stack.enter_context(patch.object(module, 'inventory', return_value=[
            {'service': 'custom-service', 'state': 'running', 'health': 'healthy', 'oom': False}]))
        self.stack.enter_context(patch('nas_database.application_databases', return_value=['custom_database']))
        self.sql = self.stack.enter_context(patch('nas_database.sql'))
        self.open = self.stack.enter_context(patch.object(module.urllib.request, 'build_opener'))
        self.open.return_value.open.return_value.__enter__.return_value = SimpleNamespace(status=200)
        self.c = {'ports': {'meta': 18080}}

    def test_uses_registered_services_databases_and_configured_port(self):
        self.assertFalse(module.probe(self.c))
        self.sql.assert_called_once_with(self.c, 'SELECT 1', 'custom_database', capture=True)
        self.open.return_value.open.assert_called_once_with('http://127.0.0.1:18080/health', timeout=10)

    def test_stopped_instance_is_paused_without_probing(self):
        with patch('nas_recovery.enabled', return_value=False): self.assertTrue(module.probe(self.c))
        self.inventory.assert_not_called()

    def test_exclusive_maintenance_is_paused_without_probing(self):
        with patch.object(module, 'lock', side_effect=RuntimeError('busy')):
            self.assertTrue(module.probe(self.c))
        self.inventory.assert_not_called()

    def test_missing_selected_service_is_a_failure(self):
        self.inventory.return_value = []
        with self.assertRaisesRegex(RuntimeError, 'custom-service'): module.probe(self.c)


if __name__ == '__main__': unittest.main()
