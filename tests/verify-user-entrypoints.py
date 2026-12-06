#!/usr/bin/env python3
"""Reject obsolete/rootful configs at real CLI boundaries; never invoke Docker."""
import json, os, subprocess, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

class Tests(unittest.TestCase):
    def test_commands_reject_missing_or_system_execution_before_dispatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            config=Path(temporary)/'config.json'
            for execution in ({},{'mode':'system'},{'mode':'unknown'}):
                config.write_text(json.dumps({'execution':execution}))
                for command in ('status','deploy','start','disk-backup'):
                    with self.subTest(execution=execution,command=command):
                        result=subprocess.run(['bash',str(ROOT/'bin/garden'),command],env=dict(os.environ,NAS_HOST_CONFIG=str(config)),capture_output=True,text=True,timeout=5)
                        self.assertNotEqual(result.returncode,0)
                        self.assertIn('ordinary-user instance',result.stderr)
    def test_removed_setup_is_not_a_command(self):
        result=subprocess.run(['bash',str(ROOT/'bin/garden'),'setup-system'],capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertIn('Unknown command',result.stderr)

if __name__=='__main__':unittest.main()
