#!/usr/bin/env python3
"""Instance routing and storage guards; no Docker or host storage mutations."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import nas_runtime as runtime
import nas_pg_sql as sql
import nas_pg_backup as backup
import nas_database_storage as storage


class Tests(unittest.TestCase):
    def setUp(self):
        self.c = {'execution': {'mode': 'user', 'uid': 1234},
                  'instance_id': 'fixture', 'project': 'garden-fixture'}
        self.owner = patch.object(runtime.os, 'geteuid', return_value=1234)
        self.owner.start()
        self.addCleanup(self.owner.stop)

    def test_sql_uses_argument_not_default_instance(self):
        with patch.object(runtime, 'context', side_effect=AssertionError('Default instance read')), \
             patch.object(sql.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'ok\n', '')) as run:
            self.assertEqual(sql.sql(self.c, 'SELECT 1', capture=True), 'ok')
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ['/usr/bin/docker', '--host', 'unix:///run/user/1234/docker.sock'])
            self.assertIn('garden-fixture-database-1', args)
            sql.sql({'project': 'system-fixture'}, 'SELECT 1')
            self.assertEqual(run.call_args.args[0][2], 'unix:///var/run/docker.sock')

    def test_wrong_user_fails_before_command(self):
        with patch.object(sql.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                sql.sql({**self.c, 'execution': {'mode': 'user', 'uid': 2345}}, 'SELECT 1')
            run.assert_not_called()

    def test_capture_and_hba_use_explicit_instance(self):
        from types import SimpleNamespace
        c = {**self.c, 'mount': '/fixture/db', 'host': '/fixture/runtime'}
        with patch.object(runtime, 'context', side_effect=AssertionError('Default instance read')), \
             patch.object(backup.subprocess, 'check_output', return_value='fixture') as read, \
             patch.object(backup, 'ProcessStream') as stream:
            backup.read_hba(c, Path('/fixture/db/postgres/18/pg_hba.conf'))
            self.assertEqual(read.call_args.args[0][2], 'unix:///run/user/1234/docker.sock')
            backup.Base(SimpleNamespace(c=c, info={'container': 'garden-fixture-database-1'}), 'a' * 32)
            self.assertEqual(stream.call_args.args[0][2], 'unix:///run/user/1234/docker.sock')

    def test_missing_mount_never_reads_loop_metadata(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(storage.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), \
             patch.object(storage, 'output') as output:
            with self.assertRaisesRegex(RuntimeError, 'mount missing'):
                storage.verify({'mount': directory})
            output.assert_not_called()

    def test_loop_identity_checks_both_uuid_and_backing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            c = {'mount': directory, 'image_uuid': 'expected', 'image': directory + '/expected.img'}
            row = {'source': '/dev/loop999', 'fstype': 'ext4', 'uuid': 'expected'}
            with patch.object(storage.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)), \
                 patch.object(storage, 'output', side_effect=[json.dumps({'filesystems': [row]}), c['image']]):
                self.assertEqual(storage.verify(c), '/dev/loop999')
            for values in ([json.dumps({'filesystems': [{**row, 'uuid': 'wrong'}]})],
                           [json.dumps({'filesystems': [row]}), directory + '/other.img']):
                with patch.object(storage.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)), \
                     patch.object(storage, 'output', side_effect=values), self.assertRaises(RuntimeError):
                    storage.verify(c)

    def test_user_storage_delegates_identity_validation(self):
        with patch('nas_user_storage.verify_database', side_effect=RuntimeError('Database directory identity changed')) as verify:
            with self.assertRaisesRegex(RuntimeError, 'identity changed'):
                storage.verify(self.c)
            verify.assert_called_once_with(self.c)


if __name__ == '__main__': unittest.main()
