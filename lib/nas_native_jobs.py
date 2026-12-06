"""Resource-limited, independently cancellable native backup jobs."""
import json,os,subprocess,time
from pathlib import Path
from nas_stream import identifier
from nas_backup_control import save,operation
from nas_runtime import user_mode,identity,systemctl

def job_unit(c,ident):
 return ('garden-'+identity(c)[0]+'-native-' if user_mode(c) else 'nas-native-')+identifier(ident)

def verify_unit(c,ident,text=None):
 entries=(Path('/proc/self/cgroup').read_text() if text is None else text).splitlines()
 groups=[line[3:] for line in entries if line.startswith('0::')]
 if len(groups)!=1 or Path(groups[0]).name!=job_unit(c,ident)+'.service':
  raise RuntimeError('Task must run inside its registered systemd unit')
 return Path('/sys/fs/cgroup')/groups[0].lstrip('/')

def verify_user_limits(c,ident):
 if not user_mode(c):return
 root=verify_unit(c,ident)
 quota,period=(root/'cpu.max').read_text().split()
 if quota=='max' or int(quota)*5>int(period):raise RuntimeError('Backup CPU limit is not effective')
 memory=(root/'memory.max').read_text().strip()
 if memory=='max' or int(memory)>512*1024**2:raise RuntimeError('Backup memory limit is not effective')
 from nas_btrfs_capability import Snapshots
 rules={}
 for line in (root/'io.max').read_text().splitlines():
  device,*values=line.split();rules[device]=dict(value.split('=',1) for value in values)
 for disk in Snapshots(c).request('resources')['io_devices']:
  dev=os.stat(disk).st_rdev;rule=rules.get(str(os.major(dev))+':'+str(os.minor(dev)),{})
  for key,maximum in (('rbps',4194304),('wbps',1048576)):
   value=rule.get(key,'max')
   if value=='max' or int(value)>maximum:raise RuntimeError('Backup I/O limit is not effective; refresh the user manager after host delegation')

def user_job(c,row,unit,disks):
 from nas_paths import systemd_quote
 identity(c)
 args=['systemd-run','--user','--quiet','--collect','--unit='+unit,
       '--property=CPUQuota=20%','--property=MemoryMax=512M','--property=MemorySwapMax=0',
       '--property=IOWeight=10','--property=UMask=0077','--property=TimeoutStopSec=45',
       '--property=ExecStopPost=/usr/bin/python3 -B '+systemd_quote(Path(c['host'])/'installed/native-backup-cleanup.py')+' --task '+identifier(row['id'])]
 # sudo is confined to the separately installed capability. NoNewPrivileges
 # would prevent that handoff; root's old namespace sandbox is not reusable.
 for disk in disks:
  if not disk.startswith('/dev/') or any(ch.isspace() for ch in disk):raise RuntimeError('Invalid I/O device')
  args+=['--property=IOReadBandwidthMax='+disk+' 4194304','--property=IOWriteBandwidthMax='+disk+' 1048576']
 args+=['--setenv=PYTHONDONTWRITEBYTECODE=1','--setenv=NAS_HOST_CONFIG='+str(Path(c['host'])/'config/config.json'),
        '/usr/bin/python3','-B',str(Path(c['host'])/'installed/native-backup-worker.py'),'--job',identifier(row['id'])]
 return args


def launch(c,accounts,row):
 from nas_storage import specification,device
 from nas_paths import systemd_quote
 if user_mode(c):
  from nas_btrfs_capability import Snapshots
  disks=Snapshots(c).request('resources')['io_devices'];spec={'mount':c['data_storage']['mount']};disk=disks[0]
 else:
  spec,_=specification(c);partition=device(spec)
  # Throttle the physical parent, which is the accounting device for partitions.
  parent=Path('/sys/class/block')/partition.name
  disk=Path('/dev')/parent.resolve().parent.name
 unit=job_unit(c,row['id']);root=Path(c['host'])/'state/native-jobs';root.mkdir(mode=0o700,exist_ok=True)
 specfile=root/(row['id']+'.json')
 if specfile.exists():raise RuntimeError('Backup task identifier already exists')
 save(specfile,{'format':1,'id':row['id'],'accounts':[a['id'] for a in accounts],'created':time.time()})
 args=['systemd-run','--quiet','--collect','--unit='+unit,'--property=CPUQuota=20%','--property=MemoryMax=512M','--property=MemorySwapMax=0','--property=Nice=19','--property=IOWeight=10','--property=IOReadBandwidthMax='+str(disk)+' 4194304','--property=IOWriteBandwidthMax='+str(disk)+' 1048576','--property=UMask=0077','--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ReadWritePaths='+' '.join(systemd_quote(path) for path in (c['host']+'/state',c['host']+'/logs',spec['mount'],'/run/nas/lifecycle.lock')),'--property=ReadOnlyPaths='+systemd_quote(c['data']),'--property=TemporaryFileSystem=/tmp:rw,nosuid,nodev,noexec,size=128m','--property=TimeoutStopSec=30','--property=ExecStopPost=/usr/bin/python3 -B '+systemd_quote(Path(c['host'])/'installed/native-backup-cleanup.py')+' --task '+row['id'],'--setenv=PYTHONDONTWRITEBYTECODE=1','--setenv=NAS_HOST_CONFIG='+str(Path(c['host'])/'config/config.json'),'python3','-B',str(Path(c['host'])/'installed/native-backup-worker.py'),'--job',row['id']]
 if user_mode(c):
  args=user_job(c,row,unit,disks)
 try:
  subprocess.run(args,check=True,capture_output=True,text=True)
  from nas_backup_control import read,alive
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   current=read(Path(c['host'])/'state/backup-operation.json',{})
   if current.get('id')==row['id'] and current.get('pid')!=row['pid'] and (alive(current) or current.get('state') in ('success','failed','interrupted')):return {'state':current['state'],'task':row['id']}
   status=subprocess.run(systemctl(c,'show',unit+'.service','--property=ActiveState','--value'),capture_output=True,text=True,check=True).stdout.strip()
   if status not in ('active','activating'):raise RuntimeError('Native worker exited before ownership handoff')
   time.sleep(.1)
  raise RuntimeError('Native worker ownership handoff timed out')
 except BaseException:
  # This name was generated for this exact launch, never an application unit.
  subprocess.run(systemctl(c,'stop',unit+'.service'),capture_output=True,timeout=40)
  specfile.unlink(missing_ok=True)
  with operation(c,'cloud',row):raise RuntimeError('Native backup worker could not start') from None


def handoff(c,ident):
 """Keep the original cancellation ID while moving ownership out of the agent."""
 from nas_backup_control import read
 import fcntl
 root=Path(c['host'])/'state';path=root/'backup-operation.json'
 with (root/'backup-control.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX);row=read(path,{})
  if row.get('id')!=ident or row.get('state') not in ('running','cancelling'):raise RuntimeError('Backup task is no longer owned by this launch')
  row.update(pid=os.getpid(),process_start=Path('/proc/self/stat').read_text().split()[21]);save(path,row)
 return row
