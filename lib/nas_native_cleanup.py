"""Identity-scoped cleanup after native worker death; never stops business services."""
import hashlib,json,re,subprocess,datetime,fcntl
from pathlib import Path
from nas_backup_control import alive,read,save
from nas_runtime import docker
PURPOSE='native-cloud-backup'
PURPOSES=(PURPOSE,'cold-capture')

def instance(c):return hashlib.sha256((str(Path(c['host']).resolve())+'\0'+c['project']).encode()).hexdigest()[:32]
def task_id(value):
 if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value):raise RuntimeError('Invalid native cleanup task identifier')
 return value

def finalize(c,ident):
 task_id(ident);root=Path(c['host'])/'state';now=datetime.datetime.now(datetime.timezone.utc).isoformat()
 with (root/'backup-control.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX);row=read(root/'backup-operation.json',{})
  if row.get('id')==ident and alive(row):return
  if row.get('id')==ident and row.get('state') in ('running','cancelling') and not alive(row):save(root/'backup-operation.json',{**row,'state':'interrupted','finished':now,'error':'备份进程已退出，既有恢复点保留'})
 from nas_cloud_state import metadata,update_account
 for account in metadata(c)['accounts']:
  job=account.get('backup_job') or {};record=account.get('backup') or {}
  if job.get('task')==ident and record.get('state')=='running' and not alive(job):update_account(c,account['id'],backup={**record,'state':'interrupted','finished':now,'error':'备份进程已退出，既有恢复点保留'})
 record=read(root/'cloud-backup.json',{})
 if record.get('task')==ident and record.get('state') in ('running','cancelling'):save(root/'cloud-backup.json',{**record,'state':'interrupted','finished':now})
 spec=root/'native-jobs'/(ident+'.json')
 if spec.is_symlink():raise RuntimeError('Linked native cleanup specification refused')
 spec.unlink(missing_ok=True);(root/('backup-cancel-'+ident+'.json')).unlink(missing_ok=True)

def cleanup(c,ident=None):
 if ident is not None:task_id(ident)
 ids=[]
 for purpose in PURPOSES:
  args=docker(c)+['ps','-aq','--filter','label=nas.purpose='+purpose,'--filter','label=nas.instance='+instance(c)]
  if ident:args+=['--filter','label=nas.backup.task='+ident]
  ids+=subprocess.check_output(args,text=True,timeout=20).split()
 ids=list(dict.fromkeys(ids))
 if len(ids)>64:raise RuntimeError('Too many native workers; explicit investigation required')
 removed=[];tasks=set()
 if ids:
  rows=json.loads(subprocess.check_output(docker(c)+['inspect',*ids],text=True,timeout=20))
  for row in rows:
   labels=row['Config']['Labels'];name=row['Name'].lstrip('/')
   if labels.get('nas.purpose') not in PURPOSES or labels.get('nas.instance')!=instance(c) or not re.fullmatch('nas-native-[a-f0-9]{32}',name) or labels.get('com.docker.compose.project') or not re.fullmatch('[a-f0-9]{64}',row['Id']):raise RuntimeError('Temporary worker ownership mismatch')
   task=labels.get('nas.backup.task')
   if ident and task!=ident:raise RuntimeError('Temporary worker task changed')
   owner={'pid':labels.get('nas.owner.pid'),'process_start':labels.get('nas.owner.start')}
   if not re.fullmatch('[1-9][0-9]*',str(owner['pid'])) or not re.fullmatch('[0-9]+',str(owner['process_start'])):continue  # Never guess unregistered ownership.
   if alive(owner):continue
   subprocess.run(docker(c)+['rm','-f',row['Id']],check=True,capture_output=True,timeout=30);removed.append(name)
   if task and re.fullmatch('[a-f0-9]{32}',task):tasks.add(task)
 if ident:tasks.add(ident)
 else:
  row=read(Path(c['host'])/'state/backup-operation.json',{});candidate=row.get('id')
  if isinstance(candidate,str) and re.fullmatch('[a-f0-9]{32}',candidate) and (Path(c['host'])/'state/native-jobs'/(candidate+'.json')).is_file() and not alive(row):tasks.add(candidate)
 for task in tasks:finalize(c,task)
 return {'removed':removed}
