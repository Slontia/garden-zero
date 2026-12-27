"""Shared PostgreSQL roles, private per-app credentials and explicit existing-instance migration."""
import sys
sys.dont_write_bytecode=True
import json,os,re,secrets,subprocess
from pathlib import Path
from nas_ports import local as local_endpoint
from nas_pg_sql import sql

def application_databases(c):
 from nas_registry import APPS
 return tuple(dict.fromkeys(app['database'] for app in APPS.values() if app.get('database') and
  (not app.get('database_activation_config') or (Path(c['host'])/'config'/app['database_activation_config']).exists() or c.get('sso',{}).get('prepared'))))

def primary_database():
 from nas_registry import APPS
 return next(app['database'] for app in APPS.values() if app.get('backup_primary_database'))

def credentials(c,migrate=False):
 host=Path(c['host']);secret=host/'secrets'
 for name in (key+'-db-password' for key in application_databases(c)):
  path=secret/name
  if path.is_symlink():raise RuntimeError('Linked database credential refused')
  if not path.exists():
   fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   with os.fdopen(fd,'w') as stream:stream.write(secrets.token_hex(32)+'\n')
 passwords={name:(secret/(name+'-db-password')).read_text().strip() for name in application_databases(c)}
 if any(not re.fullmatch('[a-f0-9]{64}',v) for v in passwords.values()):raise RuntimeError('Unexpected application database credential format')
 from nas_registry import APPS
 from nas_remote import endpoints
 remote=endpoints(c);settings={}
 for app in APPS.values():
  environment=app.get('database_environment')
  if not environment or app.get('database') not in passwords:continue
  value=environment['password_key']+'='+passwords[app['database']]+'\n'
  if environment.get('origin_key'):
   key=environment['origin_key'];value+=environment['origin_environment']+'='+remote.get(key,local_endpoint(c,key))+'\n'
  settings[environment['file']]=value
 for name,value in settings.items():
  path=host/'config'/name
  if path.is_symlink():raise RuntimeError('Linked application environment refused')
  if path.exists() and path.read_text()!=value:
   existing=dict(line.split('=',1) for line in path.read_text().splitlines() if '=' in line and not line.startswith('#'))
   expected=dict(line.split('=',1) for line in value.splitlines() if '=' in line)
   if all(existing.get(k)==v for k,v in expected.items()):continue
   if not migrate:raise RuntimeError('Existing app environment differs; explicit database migration required: '+name)
   saved=host/'state'/(name+'.before-shared-postgres')
   if not saved.exists():saved.write_bytes(path.read_bytes());saved.chmod(0o600)
  path.write_text(value);path.chmod(0o600)
 return passwords


def finish_initialization(c):
 """Complete a newly created cluster's first boot before admitting writers.

 The pinned image's initdb session can leave preloaded workers unregistered
 on first boot. Only an explicit fresh-initialization receipt permits this
 clean stop/start; existing clusters never get restarted by this hook.
 """
 path=Path(c['host'])/'state/database-initialization.json'
 if not path.exists():return
 row=json.loads(path.read_text())
 if row.get('state')=='ready':return
 if row.get('state')!='pending' or row.get('database')!=c['mount']:raise RuntimeError('Unknown database initialization receipt')
 from nas_commands import compose,wait_services,inventory
 from nas_runtime import docker
 name=c['project']+'-database-1'
 requested=subprocess.run(docker(c)+['exec','--user','postgres',name,'pg_ctl','stop','-m','fast','-t','60'],stdout=subprocess.DEVNULL,timeout=70)
 if requested.returncode:
  stopped=next(r for r in inventory(c) if r['service']=='database')
  if stopped['state']!='exited' or stopped['exit_code']!=0:raise RuntimeError('New database graceful stop failed; left for inspection')
 subprocess.run(docker(c)+['wait',name],check=True,stdout=subprocess.DEVNULL,timeout=15)
 actual=next(r for r in inventory(c) if r['service']=='database')
 if actual['state']!='exited' or actual['exit_code']!=0:raise RuntimeError('New database did not stop cleanly')
 compose(c,'up','-d','--no-build','--wait','--wait-timeout','120','database')
 wait_services(c,['database'])
 sql(c,'BEGIN; CREATE TEMP TABLE garden_zero_initialization_probe(id int); DROP TABLE garden_zero_initialization_probe; ROLLBACK;')
 from nas_backup_control import save
 save(path,{**row,'state':'ready'})

def provision(c):
 """Only call while holding database_lock and after verified mount/readiness."""
 from nas_registry import APPS
 from nas_database_adapters import validate
 for app in APPS.values():
  if app.get('database_prepare'):validate(app['database_prepare'])
 host=Path(c['host']);passwords={name:(host/'secrets'/(name+'-db-password')).read_text().strip() for name in application_databases(c)}
 if any(not re.fullmatch('[a-f0-9]{64}',v) for v in passwords.values()):raise RuntimeError('Invalid application database credentials')
 for name,password in passwords.items():
  sql(c,f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{name}') THEN CREATE ROLE {name} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION; END IF; END $$; ALTER ROLE {name} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD '{password}';")
  exists=sql(c,f"SELECT 1 FROM pg_database WHERE datname='{name}';",capture=True)
  if not exists:sql(c,f'CREATE DATABASE {name} OWNER {name};')
  sql(c,f'ALTER DATABASE {name} OWNER TO {name}; REVOKE ALL ON DATABASE {name} FROM PUBLIC; GRANT CONNECT,TEMPORARY ON DATABASE {name} TO {name};')
  sql(c,f'REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT ALL ON SCHEMA public TO {name};',name)
 # Remove default cross-database connectivity, including the maintenance database.
 sql(c,'REVOKE ALL ON DATABASE postgres FROM PUBLIC; REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;')
 from nas_registry import APPS
 from nas_database_adapters import prepare
 for app in APPS.values():
  if app.get('database') in passwords and app.get('database_prepare'):prepare(app['database_prepare'],c)
 (host/'state/shared-postgres.json').write_text(json.dumps({'schema':1,'databases':list(application_databases(c)),'roles':list(application_databases(c)),'isolated':True})+'\n')
