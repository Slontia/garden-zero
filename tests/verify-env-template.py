#!/usr/bin/env python3
"""Source the template in isolated shells; never initialize an instance."""
import sys
sys.dont_write_bytecode = True
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = (ROOT / 'env.example.sh').read_text()

class Tests(unittest.TestCase):
    def source(self, changes=None):
        values = {'GARDEN_INSTANCE': 'test-1',
                  'GARDEN_STORAGE_DIR': '/fixture/storage with spaces', 'GARDEN_RUNTIME_DIR': '/fixture/runtime',
                  'GARDEN_DATABASE_DIR': '/fixture/database'}
        if changes: values.update(changes)
        text = TEMPLATE
        for key, value in values.items():
            text = text.replace(key + ('="0"' if key == 'GARDEN_PORT_OFFSET' else '=""'), key + '="' + value + '"')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'env.sh'; script.write_text(text)
            result = subprocess.run(['bash', '-c', 'source "$1" || exit; python3 -c \'import os,json; print(json.dumps({k:v for k,v in os.environ.items() if k.startswith("GARDEN_")}))\'', 'test', str(script)], text=True, capture_output=True, env={k:v for k,v in os.environ.items() if not k.startswith('GARDEN_')})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ['env.sh'])
            return result

    def test_blank_template_and_direct_execution_fail(self):
        result = subprocess.run(['bash', '-c', 'source "$1"', 'test', str(ROOT/'env.example.sh')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(subprocess.run(['bash', str(ROOT/'env.example.sh')],capture_output=True).returncode, 0)

    def test_custom_values_exported_without_path_changes(self):
        result = self.source()
        self.assertEqual(result.returncode, 0, result.stderr)
        values = json.loads(result.stdout.splitlines()[-1])
        self.assertNotIn('GARDEN_SOURCE_DIR', values)
        self.assertEqual(values['GARDEN_STORAGE_DIR'], '/fixture/storage with spaces')
        self.assertEqual(values['GARDEN_INSTANCE'], 'test-1')
        self.assertEqual(values['GARDEN_PORT_OFFSET'], '0')

    def test_invalid_inputs_stop_sourcing(self):
        for changes in ({'GARDEN_INSTANCE':'INVALID'}, {'GARDEN_STORAGE_DIR':'relative'},
                        {'GARDEN_RUNTIME_DIR':'/'}, {'GARDEN_DATABASE_DIR':'/tmp/../data'},
                        {'GARDEN_PORT_OFFSET':'-1'}, {'GARDEN_PORT_OFFSET':'43536'}, {'GARDEN_PORT_OFFSET':'abc'}):
            with self.subTest(changes=changes): self.assertNotEqual(self.source(changes).returncode,0)

    def test_personal_env_ignored_and_template_trackable(self):
        for name, expected in [('env.sh',0),('env.private.sh',0),('env.example.sh',1)]:
            result = subprocess.run(['git','check-ignore','-q',name],cwd=ROOT)
            self.assertEqual(result.returncode, expected,name)

if __name__ == '__main__': unittest.main()
