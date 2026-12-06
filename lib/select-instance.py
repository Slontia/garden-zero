#!/usr/bin/env python3
"""Select an existing instance for this OS user; no service changes."""
import sys
sys.dont_write_bytecode=True
import argparse,json,os,tempfile
from pathlib import Path
from nas_paths import absolute,default_pointer
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('config')
args=parser.parse_args()
p=absolute(args.config,'config').resolve(strict=True)
c=json.loads(p.read_text())
if Path(c['root']).resolve()!=Path(__file__).resolve().parents[1]:
    raise SystemExit('Configuration belongs to another source checkout')
if p!=Path(c['host']).resolve()/'config/config.json':
    raise SystemExit('Configuration must belong to its runtime directory')
pointer=default_pointer()
pointer.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
fd,tmp=tempfile.mkstemp(dir=pointer.parent)
try:
    with os.fdopen(fd,'w') as f:f.write(str(p)+'\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,pointer)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('Default instance selected: '+str(p))
