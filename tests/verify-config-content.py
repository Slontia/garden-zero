#!/usr/bin/env python3
"""Stable recovery content, using real SQLite backups and real tar archives."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from nas_backup_config import _archive_config
import nas_registry as nas_apps

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.c = {'host': str(self.root / 'host'), 'root': str(self.root / 'source')}
        for path in ('host/config', 'host/secrets', 'host/state', 'source'):
            (self.root / path).mkdir(parents=True)
        self.db = self.root / 'host/state/fixture.db'
        with sqlite3.connect(self.db) as db:
            db.execute('create table items(value text)'); db.execute("insert into items values('original')")
        self.spec = {'fixture': {'backup_sqlite_paths': ['state/fixture.db']}}
        self.number = 0

    def capture(self):
        self.number += 1
        path = self.root / f'{self.number}.tar'
        with patch.object(nas_apps, 'APPS', self.spec): _archive_config(self.c, path)
        return path

    def test_unchanged_sqlite_has_stable_content_despite_tar_timestamps(self):
        from nas_config_content import fingerprint
        a = self.capture(); time.sleep(.01); b = self.capture()
        self.assertNotEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(fingerprint(a), fingerprint(b))
        with sqlite3.connect(self.db) as db: db.execute("insert into items values('new')")
        self.assertNotEqual(fingerprint(a), fingerprint(self.capture()))

    def test_credentials_permissions_and_deletions_are_changes(self):
        from nas_config_content import fingerprint
        secret = self.root / 'host/secrets/example'
        secret.write_text('first'); first = fingerprint(self.capture())
        secret.write_text('second'); second = fingerprint(self.capture())
        self.assertNotEqual(first, second)
        secret.chmod(0o600); third = fingerprint(self.capture())
        self.assertNotEqual(second, third)
        secret.unlink(); self.assertNotEqual(third, fingerprint(self.capture()))

    def test_observations_do_not_invalidate_recovery_configuration(self):
        from nas_backup_config import content_fingerprint as fingerprint
        path = self.root / 'host/state/cloud-accounts.json'
        self.spec['fixture']['backup_state_paths'] = ['state/cloud-accounts.json']
        account = {'id': 'fixture', 'auto_backup': True, 'remote_path': 'owned',
                   'native_repository': {'id': 'repo'}, 'backup': {'state': 'running'}}
        path.write_text(json.dumps({'accounts': [account]}))
        a = self.capture()
        account.update(backup={'state': 'success', 'last_success': 'now'}, backup_job={'pid': 123})
        path.write_text(json.dumps({'accounts': [account]})); b = self.capture()
        self.assertEqual(fingerprint(a), fingerprint(b))
        account['unknown_future_setting'] = 'must remain significant'
        path.write_text(json.dumps({'accounts': [account]}))
        self.assertNotEqual(fingerprint(b), fingerprint(self.capture()))
        account.pop('unknown_future_setting')
        account['remote_path'] = 'different'
        path.write_text(json.dumps({'accounts': [account]}))
        self.assertNotEqual(fingerprint(b), fingerprint(self.capture()))

    def test_unsafe_duplicate_or_oversized_members_are_refused(self):
        from nas_config_content import fingerprint
        for names in (['../escape'], ['same', 'same']):
            path = self.root / 'invalid.tar'
            with tarfile.open(path, 'w') as archive:
                for name in names:
                    member = tarfile.TarInfo(name); member.size = 1
                    archive.addfile(member, io.BytesIO(b'x'))
            with self.assertRaises(ValueError): fingerprint(path)
        with self.assertRaises(ValueError): fingerprint(self.capture(), maximum=1)

if __name__ == '__main__': unittest.main()
