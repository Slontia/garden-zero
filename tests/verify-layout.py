#!/usr/bin/env python3
"""Read-only flat source layout check; no dependency on an active NAS instance."""
import sys
sys.dont_write_bytecode=True
import ast
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lib'))
from nas_backup_config import SOURCE_DIRS
for name in SOURCE_DIRS:assert (ROOT/name).is_dir(),name
for name in ('core','system','data'):assert not (ROOT/name).exists() and not (ROOT/name).is_symlink(),name
assert (ROOT/'bin/garden').is_file()
assert not list(ROOT.rglob('__pycache__'))
module=ast.parse((ROOT/'lib/install-host.py').read_text());names=[]
for n in module.body:
 if isinstance(n,(ast.Assign,ast.AugAssign)):
  targets=n.targets if isinstance(n,ast.Assign) else [n.target]
  if any(isinstance(t,ast.Name) and t.id=='TOOLS' for t in targets):names.extend(ast.literal_eval(n.value))
for name in names:assert (ROOT/'lib'/name).is_file(),name
print('PASS: flat source, external runtime/data, complete installed manifest')
