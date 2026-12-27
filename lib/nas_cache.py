"""Declared disposable caches, optional identity-checked host storage."""
import json,shutil,subprocess
from pathlib import Path
from nas_paths import absolute

def declarations():
 from nas_registry import APPS
 result={}
 for app in APPS.values():
  for key,spec in app.get('caches',{}).items():
   if key in result:raise RuntimeError('Duplicate cache declaration')
   result[key]=spec
 return result

def path(c,key):
 declared=declarations();configured=c.get('cache_storage',{})
 if not isinstance(configured,dict) or set(configured)-set(declared):raise RuntimeError('Unknown cache storage declaration')
 spec=declared[key];row=configured.get(key)
 if row is None:return Path(c['host'])/spec['default']
 if not isinstance(row,dict) or set(row)!={'path','uuid','inode','minimum_free'}:raise RuntimeError('Invalid cache storage identity')
 p=absolute(row['path'],'cache_storage.'+key)
 if not isinstance(row['uuid'],str) or not row['uuid'] or type(row['inode']) is not int or row['inode']<=0 or type(row['minimum_free']) is not int or row['minimum_free']<=0:raise RuntimeError('Invalid cache storage identity')
 for name in ('data','root','host','mount'):
  other=Path(c[name])
  if p==other or other.is_relative_to(p) or p.is_relative_to(other):raise RuntimeError('External cache must be separate from data, source and runtime directories')
 return p

def verify(c,key):
 p=path(c,key)
 if not p.is_dir() or any(x.is_symlink() for x in (p,*p.parents)):raise RuntimeError('Cache directory missing or linked: '+key)
 row=c.get('cache_storage',{}).get(key)
 if row:
  info=json.loads(subprocess.check_output(['findmnt','-J','-T',str(p),'-o','UUID,OPTIONS'],text=True,timeout=5))['filesystems']
  if len(info)!=1 or info[0].get('uuid')!=row['uuid'] or p.stat().st_ino!=row['inode'] or 'ro' in info[0]['options'].split(','):raise RuntimeError('Cache filesystem identity changed or read-only: '+key)
  if shutil.disk_usage(p).free<row['minimum_free']:raise RuntimeError('Cache storage below safety reserve: '+key)
 return p

def verify_services(c,services):
 for key,spec in declarations().items():
  if spec['service'] in services:verify(c,key)

def environment(c):return {spec['environment']:str(path(c,key)) for key,spec in declarations().items()}

def validate_bindings(c,definition):
 for key,spec in declarations().items():
  service=definition.get('services',{}).get(spec['service'])
  if service is None:continue
  mounts=[m for m in service.get('volumes',[]) if m.get('target')==spec['target']]
  if len(mounts)!=1 or mounts[0].get('type')!='bind' or Path(mounts[0].get('source',''))!=path(c,key) or mounts[0].get('read_only'):raise RuntimeError('Cache bind does not match registered path: '+key)
