#!/usr/bin/env python3
"""Setup orchestration with isolated files and mocked host/deployment operations."""
import sys
sys.dont_write_bytecode = True
import contextlib
import ast
import argparse
import importlib.util
import io
import json
from types import SimpleNamespace
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lib'))
spec = importlib.util.spec_from_file_location('setup_user', ROOT / 'lib/initialize-user.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

class Tests(unittest.TestCase):
    def test_failed_host_check_prevents_plan_password_and_writes(self):
        with patch.object(sys, 'argv', ['setup', '--instance', 'demo', '--storage', '/fixture']), patch.object(setup, 'check_host', side_effect=RuntimeError('cgroup: missing io')), patch.object(setup, 'plan') as plan, patch.object(setup, 'initialize') as initialize, patch.object(setup.getpass, 'getpass') as password:
            with self.assertRaisesRegex(RuntimeError, 'cgroup: missing io'):
                setup.main()
            plan.assert_not_called(); initialize.assert_not_called(); password.assert_not_called()

    def test_preview_has_no_selection_or_initialization(self):
        with patch.object(sys, 'argv', ['setup', '--instance', 'demo', '--storage', '/fixture', '--check']), patch.object(setup, 'check_host') as check, patch.object(setup, 'plan', return_value={}), patch.object(setup, 'initialize') as initialize, patch.object(setup, 'register_first_default') as select, contextlib.redirect_stdout(io.StringIO()):
            setup.main()
            check.assert_called_once(); initialize.assert_not_called(); select.assert_not_called()

    def test_existing_retry_never_requests_password_or_initializes(self):
        for completed in (False, True):
            with self.subTest(completed=completed), patch.object(sys, 'argv', ['setup', '--instance', 'demo', '--storage', '/fixture', '--deploy']), patch.object(setup, 'check_host'), patch.object(setup, 'existing_instance', return_value={'host': '/fixture', 'ports': {'meta': 18080}}), patch.object(setup, 'deployment_completed', return_value=completed), patch.object(setup, 'initialize') as initialize, patch.object(setup.getpass, 'getpass') as password, patch.object(setup, 'register_first_default', return_value=False), patch.object(setup.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
                setup.main()
                initialize.assert_not_called(); password.assert_not_called()
                commands = [call.args[0] for call in run.call_args_list]
                self.assertEqual(commands[0][-1], '--check')
                self.assertEqual(commands[1][-1], 'status' if completed else '--start')
                for call in run.call_args_list:
                    self.assertEqual(call.kwargs['env']['NAS_HOST_CONFIG'], '/fixture/config/config.json')

    def test_direct_deploy_checks_host_before_storage_or_mutations(self):
        import nas_prerequisites
        from unittest.mock import Mock
        # Execute only main's definition; importing deploy would discover a real instance.
        tree = ast.parse((ROOT / 'lib/deploy.py').read_text())
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        volume = Mock()
        scope = {'argparse': argparse, 'cfg': lambda: {}, 'user_mode': lambda c: True,
                 'identity': Mock(), 'verify_daemon': Mock(), 'volume': volume}
        exec(compile(ast.Module(body=[main], type_ignores=[]), 'deploy-main', 'exec'), scope)
        with patch.object(sys, 'argv', ['deploy', '--apply', '--start']), patch.object(nas_prerequisites, 'require', side_effect=RuntimeError('fixture host blocked')):
            with self.assertRaisesRegex(RuntimeError, 'fixture host blocked'):
                scope['main']()
        volume.assert_not_called()
        scope['identity'].assert_not_called()

    def test_existing_identity_credentials_and_argument_guards(self):
        import nas_user_storage
        with tempfile.TemporaryDirectory() as tmp:
            host = Path(tmp) / 'instance'; host.mkdir(mode=0o700)
            for name in ('config', 'state', 'secrets'):
                (host / name).mkdir(mode=0o700)
            setup.write_new(host / 'state/initialization-completed', 'complete')
            for name in ('admin-password.txt', 'admin.json', 'agent-token', 'postgres-password', 'backup-password', 'smb-password'):
                setup.write_new(host / 'secrets' / name, 'unchanged')
            c = {'instance_id': 'demo', 'project': 'garden-demo', 'root': str(setup.ROOT), 'host': str(host), 'system': str(host), 'execution': {'mode': 'user', 'uid': os.geteuid()}, 'data_storage': {'mount': '/fixture'}, 'data': '/fixture/demo/data', 'mount': '/database', 'ports': dict(setup.DEFAULTS)}
            config = host / 'config/config.json'; setup.write_new(config, json.dumps(c))
            args = SimpleNamespace(instance='demo', host=str(host), storage='/fixture', database_directory=None, port_offset=None)
            with patch.object(setup, 'identity'), patch.object(setup, 'validate'), patch.object(setup, 'verify_daemon'), patch.object(nas_user_storage, 'verify_data') as data, patch.object(nas_user_storage, 'verify_database'):
                self.assertEqual(setup.existing_instance(args), c)
                data.assert_called_once_with(c)
                for key, value in [('storage', '/different'), ('database_directory', '/different'), ('port_offset', 10000), ('instance', 'other')]:
                    original = getattr(args, key); setattr(args, key, value)
                    with self.assertRaises(RuntimeError): setup.existing_instance(args)
                    setattr(args, key, original)
                (host / '.initializing').write_text('partial')
                with self.assertRaisesRegex(RuntimeError, 'Partial'): setup.existing_instance(args)
                (host / '.initializing').unlink()
                (host / 'secrets/agent-token').unlink()
                with self.assertRaisesRegex(RuntimeError, 'credentials'): setup.existing_instance(args)
                self.assertEqual(config.read_text(), json.dumps(c))
                self.assertEqual((host / 'secrets/admin-password.txt').read_text(), 'unchanged')

    def test_default_creation_preserves_existing_and_dangling_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            pointer = Path(tmp) / 'config/default-instance'
            with patch.object(setup, 'default_pointer', return_value=pointer):
                self.assertTrue(setup.register_first_default('/first/config.json'))
                self.assertFalse(setup.register_first_default('/second/config.json'))
                self.assertEqual(pointer.read_text(), '/first/config.json\n')
                self.assertEqual(pointer.stat().st_mode & 0o777, 0o600)
                pointer.unlink(); pointer.symlink_to(Path(tmp) / 'missing')
                self.assertFalse(setup.register_first_default('/third/config.json'))
                self.assertTrue(pointer.is_symlink())

    def test_success_reports_effective_url_and_preserves_default(self):
        with patch.object(sys, 'argv', ['setup', '--instance', 'demo', '--storage', '/fixture', '--deploy']), patch.object(setup, 'check_host'), patch.object(setup, 'plan', return_value={'ports': {'meta': 18080}}), patch.object(setup.getpass, 'getpass', return_value='fixture-password'), patch('builtins.input', return_value='y'), patch.object(setup, 'initialize', return_value=Path('/fixture/config.json')), patch.object(setup, 'register_first_default', return_value=False), patch.object(setup.subprocess, 'run'), contextlib.redirect_stdout(io.StringIO()) as output:
            setup.main()
        self.assertIn('http://127.0.0.1:18080', output.getvalue())
        self.assertIn('Existing default instance preserved', output.getvalue())
        self.assertIn('bash bin/garden use /fixture/config.json', output.getvalue())

    def test_failed_deployment_keeps_config_and_reports_explicit_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'config with spaces.json'
            config.write_text('{}')
            with patch.object(sys, 'argv', ['setup', '--instance', 'demo', '--storage', '/fixture', '--deploy']), patch.object(setup, 'check_host'), patch.object(setup, 'plan', return_value={'ports': {'meta': 18080}}), patch.object(setup.getpass, 'getpass', return_value='fixture-password'), patch('builtins.input', return_value='y'), patch.object(setup, 'initialize', return_value=config), patch.object(setup, 'register_first_default', return_value=False), patch.object(setup.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'deploy')) as deploy, contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'repeat the same setup --deploy') as error:
                    setup.main()
                self.assertIn('NAS_HOST_CONFIG=', str(error.exception))
                self.assertIn('--apply --build --fetch --start', str(error.exception))
                self.assertEqual(config.read_text(), '{}')
                self.assertEqual(deploy.call_args.kwargs['env']['NAS_HOST_CONFIG'], str(config))

if __name__ == '__main__': unittest.main()
