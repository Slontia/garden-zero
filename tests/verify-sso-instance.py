#!/usr/bin/env python3
"""SSO provisioning must target the selected instance, never production fixtures."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('configure_sso', Path(__file__).resolve().parents[1] / 'lib/configure-sso.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class Tests(unittest.TestCase):
    def test_user_instance_provisioning_uses_its_daemon_project_and_identity_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = Path(tmp)
            for name in ('secrets', 'config', 'state', 'runtime'):
                (host / name).mkdir()
            (host / 'secrets/joplin-user.json').write_text('{"email":"notes@example.invalid"}')
            (host / 'secrets/admin-password.txt').write_text('fixture-only-password')
            c = {'root': str(Path(__file__).resolve().parents[1]), 'host': tmp,
                 'project': 'garden-fixture', 'instance_id': 'fixture',
                 'execution': {'mode': 'user', 'uid': 1234},
                 'ports': {'identity': 19000}}
            remote = {'name': 'fixture.invalid', 'meta': 'https://fixture.invalid:19443',
                      'files': 'https://fixture.invalid:19443', 'immich': 'https://photos.fixture.invalid',
                      'knowledge': 'https://notes.fixture.invalid'}
            report = {'owner_uuid': 'owner-fixture', 'owner_pk': 1}
            response = io.BytesIO(b'<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata"/>')
            opener = SimpleNamespace(open=lambda *args, **kwargs: response)
            requests = []
            def open_request(request, **kwargs):
                requests.append((request.full_url, request.get_header('Host')))
                return response
            opener.open = open_request
            with patch.object(os, 'geteuid', return_value=1234), \
                 patch('nas_remote.endpoints', return_value=remote), \
                 patch('nas_database.sql', return_value='[{"id":"notes-user"}]'), \
                 patch.object(module.subprocess, 'check_output', return_value='[{"id":"photo-user","email":"photos@example.invalid"}]') as query, \
                 patch.object(module.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='GARDEN_SSO_RESULT='+json.dumps(report), stderr='')) as shell, \
                 patch.object(module.urllib.request, 'build_opener', return_value=opener), \
                 contextlib.redirect_stdout(io.StringIO()):
                module.configure(c)
            for call in (query.call_args.args[0], shell.call_args.args[0]):
                self.assertEqual(call[:3], ['/usr/bin/docker', '--host', 'unix:///run/user/1234/docker.sock'])
                self.assertFalse(any(arg.startswith('nas-') for arg in call))
            self.assertIn('garden-fixture-database-1', query.call_args.args[0])
            self.assertIn('garden-fixture-authentik-server-1', shell.call_args.args[0])
            self.assertEqual(requests, [('http://127.0.0.1:19000/auth/application/saml/joplin/metadata/',
                                        'fixture.invalid:19443')])
            accounts = json.loads((host / 'state/sso-accounts.json').read_text())
            self.assertEqual(accounts['immich_user_id'], 'photo-user')
            self.assertEqual(accounts['joplin_user_id'], 'notes-user')


if __name__ == '__main__': unittest.main()
