#!/usr/bin/env python3
"""Build the exact host manifest in a clean directory; no deployment or Docker."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

def manifest():
    names = []
    for node in ast.parse((ROOT / 'lib/install-host.py').read_text()).body:
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == 'TOOLS' for t in targets):
                names.extend(ast.literal_eval(node.value))
    return names

class Tests(unittest.TestCase):
    def test_manifest_contains_all_local_imports(self):
        names = manifest()
        self.assertEqual(len(names), len(set(names)))
        shipped = {Path(n).stem for n in names}
        local = {p.stem for p in (ROOT / 'lib').glob('*.py')}
        for name in names:
            for node in ast.walk(ast.parse((ROOT / 'lib' / name).read_text())):
                imports = ([node.module] if isinstance(node, ast.ImportFrom) else
                           [n.name for n in node.names] if isinstance(node, ast.Import) else [])
                for module in imports:
                    if module in local:
                        self.assertIn(module, shipped, f'{name}:{node.lineno} imports missing {module}')

    def test_installed_entrypoints_import_without_source_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in manifest():
                (root / name).write_bytes((ROOT / 'lib' / name).read_bytes())
            env = {**os.environ, 'XDG_CONFIG_HOME': str(root / 'empty-config'),
                   'PYTHONPATH': '', 'PYTHONDONTWRITEBYTECODE': '1'}
            env.pop('NAS_HOST_CONFIG', None)
            result = subprocess.run([sys.executable, '-B', '-c',
                'import nasctl, nas_updates, nas_cloud, nas_native, nas_pg_backup'],
                cwd=root, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)

if __name__ == '__main__': unittest.main()
