#!/usr/bin/env python3
"""Run relocated public wrappers against isolated stubs; no Docker or sudo calls."""
import sys
sys.dont_write_bytecode = True
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
CORE = Path(__file__).resolve().parents[1]

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='garden cli ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.core = self.root / 'checkout'
        (self.core / 'bin').mkdir(parents=True)
        (self.core / 'lib').mkdir()
        (self.core / 'tools/host').mkdir(parents=True)
        shutil.copy(CORE / 'bin/garden', self.core / 'bin/garden')
        for name in ('start.sh', 'stop.sh', 'deploy.sh', 'host-command.sh', 'disk-backup.sh', 'setup-user.sh', 'nas_paths.py'):
            shutil.copy(CORE / 'lib' / name, self.core / 'lib' / name)
        stub = "import json,os,sys; print(json.dumps({'args':sys.argv[1:],'config':os.environ.get('NAS_HOST_CONFIG')}))\n"
        (self.core / 'tools/host/prepare-user-host.py').write_text(stub)
        for name in ('nasctl.py','deploy.py','initialize-user.py'):
            (self.core / 'lib' / name).write_text(stub)
        self.config = self.root / 'instance config.json'
        self.config.write_text(json.dumps({'execution': {'mode': 'user'}}))
        self.env = dict(os.environ, NAS_HOST_CONFIG=str(self.config))
    def run_cli(self, *args):
        return subprocess.run(['bash', str(self.core / 'bin/garden'), *args], cwd='/', env=self.env, text=True, capture_output=True)
    def test_routing_preserves_config_and_arguments_from_unrelated_cwd(self):
        for args, expected in [(('start',),['start','all']), (('stop',),['stop','business']),
                               (('stop','all'),['shutdown']), (('status',),['status']),
                               (('logs','immich'),['logs','immich']),
                               (('deploy','--check'),['--check']),
                               (('disk-backup','--purge-history'),['disk-backup','--purge-history'])]:
            with self.subTest(args=args):
                result=self.run_cli(*args)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads(result.stdout),{'args':expected,'config':str(self.config)})
    def test_setup_passes_paths_with_spaces_without_requiring_existing_config(self):
        self.config.unlink()
        result=self.run_cli('setup','--instance','rehearsal','--storage','/a path/storage','--check')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['args'],['--instance','rehearsal','--storage','/a path/storage','--check'])
    def test_host_preparation_routes_without_an_instance(self):
        self.config.unlink()
        result = self.run_cli('prepare-host', '--storage', '/fixture storage', '--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['args'], ['--storage', '/fixture storage', '--check'])

    def test_help_and_invalid_command_do_not_read_config(self):
        self.config.unlink()
        for arg in ('--help','help'):
            result=self.run_cli(arg);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.run_cli('unknown').returncode,2)
    def test_invalid_mode_and_disk_options_fail_closed(self):
        self.config.write_text('{"execution":{"mode":"unknown"}}')
        self.assertNotEqual(self.run_cli('status').returncode,0)
        self.assertEqual(self.run_cli('disk-backup','--unknown').returncode,2)

if __name__ == '__main__': unittest.main()
