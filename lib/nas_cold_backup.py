"""Explicit cold capture and disk-backup orchestration; independent of the controller."""
import datetime,hashlib,json,os,shutil,tarfile,time
from pathlib import Path
from nas_commands import output,compose,inventory
from nas_volume import volume,verify_mount
from nas_state import read_state,audit
from nas_runtime import user_mode,docker
from nas_configuration import cfg
from nas_registry import MODULES

def db_signature(container,database=None,*,c=None):
 if c is None:c=cfg()
 if database is None:
  from nas_database import primary_database
  database=primary_database()
 names=output(docker(c)+['exec',container,'psql','-U','postgres','-d',database,'-Atc',"SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"]).splitlines()
 if not names:return {}
 chunks=[]
 for name in names:
  ident='"'+name.replace('"','""')+'"';literal="'"+name.replace("'","''")+"'"
  chunks.append('SELECT '+literal+" || ':' || count(*)::text FROM public."+ident)
 text=output(docker(c)+['exec',container,'psql','-U','postgres','-d',database,'-Atc',' UNION ALL '.join(chunks)])
 return dict(line.rsplit(':',1) for line in text.splitlines())

def data_tree(root):
 tree={}
 for directory,dirs,files in os.walk(root,followlinks=False):
  for name in sorted(dirs+files):
   p=Path(directory)/name;st=p.lstat()
   tree[str(p.relative_to(root))]=(st.st_mode,st.st_size,st.st_mtime_ns,os.readlink(p) if p.is_symlink() else None)
 return tree

def backup(c,*,incremental=False):
 from nas_backup_control import operation
 with operation(c,'capture'):
  return _capture_backup(c,incremental=incremental)

def _capture_backup(c,*,incremental=False):
 from nas_backup_control import check,ACTIVE,Interrupted,run as backup_run
 control=ACTIVE.get()
 check()
 last=read_state(c,'backup.json',{})
 inv={x['service']:x for x in inventory(c)}
 if inv.get('database',{}).get('state')!='running':
  record={'state':'skipped','reason':'Database module stopped','last_success':last.get('last_success'),'path':last.get('path')}
  (Path(c['host'])/'state/backup.json').write_text(json.dumps(record));audit(c,'backup-skip',record['reason']);return record
 volume(c);verify_mount(c)
 root=Path(c['backup_root'])
 if incremental:
  from nas_continuous import roots,Builder,fingerprint
  root=roots(c)
 if user_mode(c):
  if incremental:raise RuntimeError('User mode uses the native online engine, not legacy incremental capture')
  from nas_user_capture import inspect as inspect_content,archive as archive_content
 else:
  inspect_content=lambda config:data_tree(config['data'])
 estimated=0 if incremental else (inspect_content(c)['bytes'] if user_mode(c) else sum(p.stat().st_size for p in Path(c['data']).rglob('*') if p.is_file() and not p.is_symlink()))
 if not incremental and shutil.disk_usage(root).free < estimated*1.1+5*1024**3:raise RuntimeError('Insufficient internal backup space for this content set')
 if not root.is_dir() or root.is_symlink() or str(root).startswith('/mnt/d/'):raise RuntimeError('Backup root must be the configured real internal disk directory')
 if shutil.disk_usage(root).free<5*1024**3:raise RuntimeError('Less than 5 GiB backup space free')
 reserve=None
 if incremental:
  database_bytes=int(output(docker(c)+['exec',c['project']+'-database-1','psql','-U','postgres','-d','postgres','-Atc','SELECT COALESCE(SUM(pg_database_size(oid)),0) FROM pg_database WHERE NOT datistemplate']))
  reserve=max(1024**3,c.get('critical_image_outer_free',c.get('critical_outer_free',0)))+max(1024**3,database_bytes*2+256*1024**2)
  if shutil.disk_usage(root).free<reserve:raise RuntimeError('Insufficient snapshot space above configured database reserve')
 stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');stage=root/('.incomplete-'+stamp);stage.mkdir()
 statefile='cloud-snapshot.json' if incremental else 'backup.json'
 last=read_state(c,statefile,{})
 builder=Builder(c,stage,reserve=reserve) if incremental else None
 record={**last,'state':'running','started':stamp,'phase':'precopy' if incremental else 'snapshot'};statepath=Path(c['host'])/'state'/statefile
 statepath.write_text(json.dumps(record))
 paused=[]
 try:
  if builder:
   builder.prepare()
   if shutil.disk_usage(root).free<reserve:raise RuntimeError('Snapshot disk reserve unavailable; writers remain running')
  record['phase']='consistent_capture';statepath.write_text(json.dumps(record))
  inv={x['service']:x for x in inventory(c)}
  if inv.get('database',{}).get('state')!='running':raise RuntimeError('Database stopped: backup skipped, no fresh success')
  from nas_registry import backup_services
  active=[service for service in backup_services(MODULES) if inv.get(service,{}).get('state')=='running']
  control.pause()
  if active:
   paused+=active
   compose(c,'stop','--timeout','90',*active)
   stopped={x['service']:x for x in inventory(c)}
   if any(stopped[service]['state']!='exited' or stopped[service]['exit_code']==137 for service in active):raise RuntimeError('Backup writer did not stop cleanly')
  check()
  from nas_database import application_databases,primary_database
  primary=primary_database();databases={}
  for database in application_databases(c):
   check()
   if not database.replace('_','').isalnum():raise RuntimeError('Invalid registered database name')
   filename='database.dump' if database==primary else database+'.dump'
   with (stage/filename).open('wb') as f:
    backup_run(docker(c)+['exec',c['project']+'-database-1','pg_dump','-U','postgres','-d',database,'-Fc'],stdout=f,check=True)
   databases[database]={'dump':filename,'tables':db_signature(c['project']+'-database-1',database,c=c)}
  if len(databases)>1:
   with (stage/'database-roles.sql').open('wb') as f:
    backup_run(docker(c)+['exec',c['project']+'-database-1','pg_dumpall','-U','postgres','--roles-only','--no-role-passwords'],stdout=f,check=True)
  # Stop business writers before snapshotting application-managed media and repositories.
  before=None if builder else inspect_content(c)
  if builder:builder.prepare(final=True)
  elif user_mode(c):archive_content(c,stage/'user-content.tar')
  else:
   with tarfile.open(stage/'user-content.tar','w') as tar:
    def checked_member(member):check();return member
    tar.add(c['data'],arcname='data',recursive=True,filter=checked_member)
  if not builder and before!=inspect_content(c):raise RuntimeError('User content changed during backup; refusing a COMPLETE snapshot')
  from nas_backup_config import archive_config
  archive_config(c,stage/'configuration.tar')
  manifest={'schema':3,'databases':databases,'layout':'data-core-system','project':c['project'],'scope':'database-user-content-configuration-deploy','time':stamp,'database':primary,'image_uuid':c.get('image_uuid'),'tables':db_signature(c['project']+'-database-1',c=c),'files':{}}
  if user_mode(c):manifest.update(database_storage=c['database_storage'],content_ownership='container-uid-gid')
  if builder:manifest.update(schema=4,content=builder.entries,transport_layout='directory-v1',captured_at=time.time(),fingerprint=fingerprint(c,tree=builder.final_rows))
  check()
  for p in stage.iterdir():
   check()
   if builder and p.name=='data':continue
   h=hashlib.sha256()
   with p.open('rb') as f:
    for block in iter(lambda:f.read(1024**2),b''):check();h.update(block)
   manifest['files'][p.name]=h.hexdigest()
  (stage/'manifest.json').write_text(json.dumps(manifest,indent=2))
  if builder:
   from nas_mirror import durable_tree,sync_directory
   for payload in stage.iterdir():
    if payload.is_file():
     with payload.open('rb') as stream:os.fsync(stream.fileno())
   durable_tree(stage)
  check()
  with (stage/'COMPLETE').open('w') as marker:
   marker.write(stamp+'\n');marker.flush();os.fsync(marker.fileno())
  if builder:sync_directory(stage)
  dest=root/stamp;stage.rename(dest)
  if builder:sync_directory(root)
  record={'state':'success','last_success':stamp,'path':str(dest)}
  if builder:record.update(captured_at=manifest['captured_at'],fingerprint=manifest['fingerprint'],copied_bytes=builder.copied,reused_files=builder.reused,phase='ready')
  audit(c,'cloud-snapshot' if incremental else 'backup',str(dest))
 except Exception as e:
  record={**last,'state':'interrupted' if isinstance(e,Interrupted) else 'failed','error':str(e),'last_success':last.get('last_success'),'phase':'failed'};raise
 finally:
  control.resume()
  try:statepath.write_text(json.dumps(record))
  finally:
   if paused:
    try:compose(c,'start','--wait','--wait-timeout','240',*paused)
    except Exception as error:
     record['resume_error']=str(error)
     if record['state']=='success':record['state']='success_with_resume_error'
     statepath.write_text(json.dumps(record));audit(c,'backup-resume-error',str(error));raise
   control.resumed()
 return record

def backup_with_mirror(c,purge_history=False):
 from nas_backup_control import operation
 with operation(c,'disk'):
  return _backup_with_mirror(c,purge_history)

def _backup_with_mirror(c,purge_history=False):
 try:result=backup(c)
 except (Exception,KeyboardInterrupt) as error:
  if c.get('hdd_root'):
   from nas_backup_history import preparation_failure
   preparation_failure(c,error)
  raise
 if result['state']!='success' and c.get('hdd_root'):
  from nas_backup_history import preparation_failure
  preparation_failure(c,RuntimeError('数据准备未完成，磁盘备份未执行'))
 if result['state']=='success' and c.get('hdd_root'):
  from nas_backup_control import run as backup_run
  backup_run(['/usr/bin/python3',str(Path(c['host'])/'installed/external-backup.py'),'hdd','backup']+(['--purge-history'] if purge_history else []),check=True)
 return result
