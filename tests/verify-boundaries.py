#!/usr/bin/env python3
"""Enforce the newly extracted boundaries, without grandfathering new cycles."""
import ast
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1] / 'lib'

def imports(name):
    result = set()
    for node in ast.walk(ast.parse((ROOT / name).read_text())):
        if isinstance(node, ast.ImportFrom) and node.module: result.add(node.module)
        elif isinstance(node, ast.Import): result.update(x.name for x in node.names)
    return {x for x in result if x.startswith('nas')}

class Tests(unittest.TestCase):
    def test_foundations_do_not_depend_on_application_or_controller(self):
        for name, allowed in {
            'nas_registry.py': set(), 'nas_log_redaction.py': set(),
            'nas_commands.py': {'nas_runtime'},
            'nas_state.py': {'nas_registry'},
            'nas_operations.py': {'nas_locks','nas_runtime','nas_registry'},
            'nas_pg_sql.py': {'nas_runtime'},
            'nas_database_storage.py': {'nas_runtime', 'nas_user_storage'},
            'nas_locks.py': set(), 'nas_config_content.py': set(),
            'nas_maintenance.py': {'nas_locks', 'nas_backup_control'},
        }.items():
            self.assertLessEqual(imports(name), allowed, name)

    def test_no_library_imports_the_controller(self):
        for path in ROOT.glob('*.py'):
            if path.name != 'nasctl.py':
                self.assertNotIn('nasctl', imports(path.name), path.name)

    def test_no_library_import_cycles(self):
        graph = {p.stem: imports(p.name) for p in ROOT.glob('nas*.py')}
        visited = set()
        def visit(name, path):
            if name in path: self.fail('Import cycle: ' + ' -> '.join((*path, name)))
            if name in visited or name not in graph: return
            for dependency in graph[name]: visit(dependency, (*path, name))
            visited.add(name)
        for name in graph: visit(name, ())

    def test_runtime_users_do_not_import_implicit_docker_command(self):
        for path in ROOT.glob('*.py'):
            if path.name == 'nasctl.py': continue  # compatibility export for manual tools
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse(node.module == 'nas_runtime' and any(n.name == 'DOCKER' for n in node.names), path.name)

    def test_physical_backup_does_not_import_controller(self):
        self.assertNotIn('nasctl', imports('nas_pg_backup.py'))
        self.assertNotIn('nas_database', imports('nas_pg_backup.py'))

    def test_cloud_does_not_read_upgrade_private_state(self):
        self.assertNotIn('nas_updates', imports('nas_cloud.py'))
        self.assertNotIn('nas_cloud', imports('nas_updates.py'))

if __name__ == '__main__': unittest.main()
