#!/usr/bin/env python3
"""Cloud versioned backup and authenticated incremental local mirror."""
import sys
from nas_paths import is_junction
sys.dont_write_bytecode=True
import argparse,datetime,fcntl,json,os,re,secrets,subprocess,signal
from pathlib import Path
from nas_mirror import Mirror,Snapshot,unsafe,atomic
PS='/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe'

def mirror_target(c):
 from nas_runtime import user_mode
 if c.get('hdd_storage',{}).get('driver')=='path':return native_mirror_target(c)
 if c.get('hdd_storage') and c['hdd_storage'].get('driver')!='windows-mounted':raise RuntimeError('Unknown disk backup storage driver')
 if user_mode(c) and c.get('hdd_storage',{}).get('driver')!='windows-mounted':raise RuntimeError('User mode requires an explicit already mounted backup target driver')
 root=Path(c['hdd_root']);parts=root.parts
 if len(parts)!=4 or parts[:2]!=('/','mnt') or len(parts[2])!=1 or root.is_symlink() or is_junction(root):raise RuntimeError('Expected a dedicated real /mnt/<drive>/<folder> mirror directory')
 drive=parts[2].lower();source_parts=Path(c['root']).parts
 source_drive=source_parts[2].lower() if len(source_parts)>2 and source_parts[:2]==('/','mnt') and len(source_parts[2])==1 else None
 if drive in ('c',source_drive) or not c.get('hdd_guid') or root.name.casefold()!='nas-backup':raise RuntimeError('Unsafe mirror target; separate configured nas-backup volume required')
 code="[Console]::OutputEncoding=[Text.Encoding]::UTF8; $v=Get-Volume -DriveLetter '"+drive+"' -ErrorAction Stop; $p=Get-Item -LiteralPath '"+drive+":\\nas-backup' -Force -ErrorAction Stop; @{guid=$v.UniqueId;filesystem=$v.FileSystem;label=$v.FileSystemLabel;attributes=[int]$p.Attributes;container=$p.PSIsContainer}|ConvertTo-Json -Compress"
 result=json.loads(subprocess.check_output([PS,'-NoProfile','-NonInteractive','-Command',code],text=True))
 c['_backup_volume_label']=result.get('label') or c.get('hdd_label')
 if c['hdd_guid'].lower() not in result['guid'].lower() or result['filesystem']!='NTFS' or not result['container'] or result['attributes']&1024:raise RuntimeError('Wrong mirror volume identity/filesystem or linked target')
 atomic(Path(c['host'])/'state/hdd-volume.json',{'uid':c['hdd_guid'],'name':result.get('label') or '未命名磁盘'})
 mount=Path('/mnt')/drive
 # A drive absent during WSL boot may not have been automounted. Never create a fallback target.
 mounted=subprocess.run(['mountpoint','-q',str(mount)]).returncode==0
 if not mounted:
  if user_mode(c) or os.geteuid()!=0:raise RuntimeError('Mirror drive is not mounted; host preparation required')
  mount.mkdir(exist_ok=True)
  if list(mount.iterdir()):raise RuntimeError('Non-empty unmounted drive path')
  subprocess.run(['mount','-t','drvfs',drive.upper()+':',str(mount)],check=True)
 source=subprocess.check_output(['findmnt','-n','-o','SOURCE','--target',str(root)],text=True).strip()
 if not source.casefold().startswith(drive+':') or not root.is_dir():raise RuntimeError('Mirror path is not on its configured Windows drive')
 keypath=Path(c['host'])/'secrets/hdd-mirror-key'
 checkpoint=Path(c['host'])/'state/hdd-mirror.json'
 if not keypath.exists():
  if list(root.iterdir()) or checkpoint.exists():raise RuntimeError('Cannot create a new signing key for an existing target')
  fd=os.open(keypath,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'wb') as stream:stream.write(secrets.token_bytes(32));stream.flush();os.fsync(stream.fileno())
 if unsafe(keypath) or len(keypath.read_bytes())!=32:raise RuntimeError('Invalid mirror signing key')
 source_identity=c.get('volume_guid') or c['data_storage']['uuid']
 identity={'root':str(root),'volume_guid':c['hdd_guid'].lower(),'nas_root':c.get('backup_instance_root',c['host'] if user_mode(c) else c['root']),'nas_volume_guid':source_identity.lower()}
 return Mirror(root,checkpoint,keypath.read_bytes(),identity)

def native_mirror_target(c):
 from nas_user_storage import filesystem
 spec=c['hdd_storage'];root=Path(c['hdd_root']);row=filesystem(root)
 if row['uuid']!=spec.get('uuid'):raise RuntimeError('Backup filesystem identity changed')
 sources={filesystem(c['data'])['uuid'],filesystem(c['mount'])['uuid']}
 if row['uuid'] in sources:raise RuntimeError('Cold backup requires a separate filesystem from data and database')
 if root==Path(row['target']):raise RuntimeError('Use a dedicated backup directory, not the filesystem root')
 if not os.access(root,os.W_OK|os.X_OK):raise RuntimeError('Host must grant backup target access')
 keypath=Path(c['host'])/'secrets/hdd-mirror-key';checkpoint=Path(c['host'])/'state/hdd-mirror.json'
 if not keypath.exists():
  if any(root.iterdir()) or checkpoint.exists():raise RuntimeError('Cannot create signing key for an existing target')
  fd=os.open(keypath,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'wb') as stream:stream.write(secrets.token_bytes(32));stream.flush();os.fsync(stream.fileno())
 if unsafe(keypath) or len(keypath.read_bytes())!=32:raise RuntimeError('Invalid mirror signing key')
 atomic(Path(c['host'])/'state/hdd-volume.json',{'uid':row['uuid'],'name':spec.get('label') or '备份磁盘','relative_path':str(root.relative_to(row['target']))})
 identity={'volume_guid':row['uuid'],'relative_path':str(root.relative_to(row['target'])),'nas_root':c.get('backup_instance_root',c['root']),'nas_volume_guid':c['data_storage']['uuid'].lower(),
           'instance':c['instance_id']}
 return Mirror(root,checkpoint,keypath.read_bytes(),identity)

def hdd(c,operation,purge_history=False):
 mirror=mirror_target(c)
 with open(Path(c['host'])/'state/hdd-mirror.lock','a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise RuntimeError('Another mirror operation is running')
  if operation in ('check','init','snapshots'):
   result=mirror.check()
  else:
   completed=sorted(p for p in Path(c['backup_root']).iterdir() if re.fullmatch(r'\d{8}-\d{6}',p.name) and p.is_dir() and (p/'COMPLETE').is_file())
   if not completed:raise RuntimeError('No COMPLETE consistent backup available')
   status=mirror.check();pending=status['pending_source']
   if pending:
    if not re.fullmatch(r'\d{8}-\d{6}',pending):raise RuntimeError('Invalid pending source snapshot')
    with Snapshot(Path(c['backup_root'])/pending) as source:mirror.sync(source)
   with Snapshot(completed[-1]) as source:result=mirror.sync(source,purge_history=purge_history)
 if c.get('hdd_storage',{}).get('driver')!='path':
  win=subprocess.check_output(['wslpath','-w',str(mirror.meta)],text=True).strip()
  subprocess.run(['/mnt/c/WINDOWS/System32/attrib.exe','+H',win],check=True,stdout=subprocess.DEVNULL)
 return result

def cloud(c,operation,identifiers=None,automatic=False):
 if c.get('cloud_bridge_prepared'):
  from nas_cloud_state import metadata
  from nas_cloud import backup
  if metadata(c)['accounts']:
   if operation!='backup':raise RuntimeError('Managed cloud accounts are verified through the backup page')
   base=Path(c['backup_root']);roots=[base]+([base/'cloud'] if (base/'cloud').is_dir() else [])
   completed=sorted((p for root in roots for p in root.iterdir() if re.fullmatch(r'\d{8}-\d{6}',p.name) and p.is_dir() and (p/'COMPLETE').is_file()),key=lambda p:p.name)
   if not completed:raise RuntimeError('No COMPLETE consistent backup set')
   source=completed[-1]
   if source.parent==base/'cloud':return backup(c,source,identifiers,automatic)
   with Snapshot(source):return backup(c,source,identifiers,automatic)
 host=Path(c['host']);repo=c.get('cloud_repository')
 if not repo or not repo.startswith(('s3:','sftp:','rest:','b2:','azure:','rclone:')):raise RuntimeError('Explicit supported remote cloud repository required')
 credentials=host/'secrets/cloud.env'
 if not credentials.is_file():raise RuntimeError('Cloud credentials not configured')
 image=json.loads((host/'config/versions.json').read_text())['RESTIC_IMAGE']['image']
 from nas_runtime import docker
 command=docker(c)+['run','--rm','--label','nas.purpose=external-backup','--read-only','--tmpfs','/tmp:size=128m','--mount',f'type=bind,source={host}/secrets/backup-password,target=/credentials/password,readonly','-e','RESTIC_PASSWORD_FILE=/credentials/password','--env-file',str(credentials),'-e','RESTIC_REPOSITORY='+repo]
 if operation=='backup':
  completed=sorted(p for p in Path(c['backup_root']).iterdir() if re.fullmatch(r'\d{8}-\d{6}',p.name) and p.is_dir() and (p/'COMPLETE').is_file())
  if not completed:raise RuntimeError('No COMPLETE consistent backup set')
  command+=['--mount',f'type=bind,source={completed[-1]},target=/backup-set,readonly',image,'backup','--tag','nas','/backup-set']
 else:command+=[image,operation]
 subprocess.run(command,check=True)
 return {'mode':'encrypted_versioned_repository'}

def main():
 parser=argparse.ArgumentParser();parser.add_argument('target',choices=['cloud','hdd']);parser.add_argument('operation',choices=['init','backup','check','snapshots']);parser.add_argument('--purge-history',action='store_true');parser.add_argument('--account',action='append');parser.add_argument('--automatic',action='store_true');args=parser.parse_args()
 if args.purge_history and (args.target!='hdd' or args.operation!='backup'):raise RuntimeError('--purge-history is only valid for an HDD backup')
 from nas_configuration import cfg
 c=cfg();state=Path(c['host'])/'state'/(args.target+'-backup.json')
 previous=json.loads(state.read_text()) if state.exists() else {};record={'state':'running','operation':args.operation,'started':datetime.datetime.now(datetime.timezone.utc).isoformat(),'last_success':previous.get('last_success')}
 atomic(state,record)
 from nas_backup_history import begin,finish
 def interrupted(signum,frame):raise InterruptedError('Backup interrupted')
 signal.signal(signal.SIGTERM,interrupted)
 history_path=begin(c,record,previous) if args.target=='hdd' and args.operation=='backup' else None
 try:
  result=hdd(c,args.operation,args.purge_history) if args.target=='hdd' else cloud(c,args.operation,args.account,args.automatic)
  now=datetime.datetime.now(datetime.timezone.utc).isoformat();record.update(state='interrupted' if result.get('pending_source') else 'success',time=now,**result)
  if args.operation=='backup' and record['state']=='success':record['last_success']=now
  atomic(state,record)
  if history_path:finish(c,history_path,record)
  print(json.dumps(record,ensure_ascii=False))
 except (Exception,KeyboardInterrupt) as error:
  record.update(state='interrupted' if isinstance(error,(InterruptedError,KeyboardInterrupt)) else 'failed',time=datetime.datetime.now(datetime.timezone.utc).isoformat(),error=str(error));atomic(state,record)
  if history_path:finish(c,history_path,record)
  raise
if __name__=='__main__':
 try:main()
 except Exception as error:raise SystemExit('External backup refused: '+str(error))
