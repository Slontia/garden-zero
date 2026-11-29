#!/usr/bin/env python3
"""Small fresh-instance wizard. Existing data, instances and physical disks are never initialized."""
import sys
sys.dont_write_bytecode=True
import argparse,importlib,getpass,json,os,re,secrets,shlex,shutil,stat,subprocess
from pathlib import Path
from nas_paths import absolute,validate
from nas_storage import device,UUID,specification
from nas_ports import DEFAULTS,configured,local

ROOT=Path(__file__).resolve().parents[2]
DOCKER=['/usr/bin/docker','--host','unix:///var/run/docker.sock']

def command(args):
 return subprocess.check_output([str(x) for x in args],text=True,stderr=subprocess.PIPE,timeout=30).strip()

def safe_path(value,label):
 path=absolute(str(value),label)
 for item in (path,*path.parents):
  if item.is_symlink():raise RuntimeError('Linked setup path refused: '+label)
 return path

def prerequisites():
 missing=[x for x in ('btrfs','blkid','blockdev','mkfs.ext4','e2fsck','losetup','systemctl','systemd-run','nsenter','mount','findmnt') if not shutil.which(x)]
 if missing:raise RuntimeError('Install missing prerequisites first: '+', '.join(missing))
 if not Path('/run/systemd/system').is_dir():raise RuntimeError('systemd must be running; WSL requires systemd enabled')
 for package in ('cryptography.hazmat.primitives.ciphers.aead','psycopg2.extras'):
  try:importlib.import_module(package)
  except ImportError:raise RuntimeError('Install Python cryptography and psycopg2 before setup') from None
 if not {'cpu','memory','io'}<=set(Path('/sys/fs/cgroup/cgroup.controllers').read_text().split()):raise RuntimeError('Native backup requires cgroup v2 CPU, memory and I/O controllers')
 if os.uname().machine!='x86_64':raise RuntimeError('Pinned images are currently validated for x86_64 only')
 command(DOCKER+['info','--format','{{.ServerVersion}}']);command(DOCKER+['compose','version'])
 # Socket/unit/port names are still single-instance. Never take over another checkout.
 if any(p.exists() or p.is_symlink() for p in (Path('/etc/systemd/system/nas-agent.service'),Path('/run/nas-control/control.sock'))):raise RuntimeError('A NAS is already installed on this host; fresh setup refused')
 if command(DOCKER+['ps','-aq','--filter','label=com.docker.compose.project=nas']):raise RuntimeError('Existing NAS containers found; use its configuration, not initialization')

def candidates():
 try:rows=json.loads(command(['findmnt','-J','-t','btrfs','-o','TARGET,FSROOT']))['filesystems']
 except subprocess.CalledProcessError:return []
 return [row['target'] for row in rows if row.get('fsroot')=='/' and len(Path(row['target']).parts)>=3]

def probe_volume(mount):
 rows=json.loads(command(['findmnt','-J','--mountpoint',mount,'-o','SOURCE,FSTYPE,UUID,FSROOT,OPTIONS']))['filesystems']
 if len(rows)!=1:raise RuntimeError('Choose one dedicated Btrfs top-level mount')
 r=rows[0]
 if r.get('fstype')!='btrfs' or r.get('fsroot')!='/' or 'rw' not in (r.get('options') or '').split(','):raise RuntimeError('Data disk must already be a writable native Btrfs top-level mount')
 uuid=r.get('uuid')
 if not isinstance(uuid,str) or not UUID.fullmatch(uuid.lower()):raise RuntimeError('Missing data-volume identity')
 source=Path(r['source'].split('[')[0]).resolve()
 if not stat.S_ISBLK(source.stat().st_mode) or source.name.startswith('loop'):raise RuntimeError('Native physical Btrfs partition required; loop devices refused')
 part=command(['blkid','-s','PARTUUID','-o','value',source]).lower()
 s={'driver':'btrfs','mount':str(mount),'uuid':uuid.lower(),'partuuid':part,'partition_bytes':int(command(['blockdev','--getsize64',source]))}
 if not UUID.fullmatch(part):raise RuntimeError('A partition with PARTUUID is required')
 if device(s)!=source:raise RuntimeError('Data partition identity mismatch')
 show=command(['btrfs','filesystem','show','--raw',mount])
 if not re.search(r'Total devices\s+1\b',show):raise RuntimeError('Only single-device data volumes are currently supported')
 # WSL USB identity is optional capability metadata, never a network/provider dependency.
 if 'microsoft' in os.uname().release.lower():
  for parent in (Path('/sys/class/block')/source.name).resolve().parents:
   if all((parent/k).is_file() for k in ('idVendor','idProduct','serial')):
    vendor=(parent/'idVendor').read_text().strip().upper();product=(parent/'idProduct').read_text().strip().upper();serial=(parent/'serial').read_text().strip()
    if re.fullmatch(r'[A-Za-z0-9_-]+',serial):s['usb_instance']='USB\\VID_'+vendor+'&PID_'+product+'\\'+serial
    break
 return s

def nearest(path):
 while not path.exists():path=path.parent
 return path

def plan(*,root=ROOT,host=None,data_mount,subvolume='data',image=None,image_gib=64,database_mount='/run/nas/database',backup_root=None,ports=None):
 if ports is not None and not isinstance(ports,dict):raise RuntimeError('--ports must be a JSON object')
 root=safe_path(root,'root');host=safe_path(host or root/'system','host');mount=safe_path(data_mount,'data mount')
 if not (root/'core/scripts').is_dir():raise RuntimeError('Source checkout is incomplete')
 if not re.fullmatch(r'[a-z][a-z0-9_-]*',subvolume):raise RuntimeError('Invalid data subvolume name')
 data=mount/subvolume;image=safe_path(image or host/'databases/postgres/postgres.img','database image');dbmount=safe_path(database_mount,'database mount');backup=safe_path(backup_root or host/'backups','backup root')
 if type(image_gib) is not int or not 8<=image_gib<=1024:raise RuntimeError('Database image must be 8..1024 GiB (sparse)')
 if (host/'config/config.json').exists():raise RuntimeError('Instance already configured; refusing reinitialization')
 if host.exists() and any(host.iterdir()):raise RuntimeError('Runtime directory is nonempty; restore/import existing instances separately')
 if data.exists() or data.is_symlink():raise RuntimeError('Data path already exists; do not initialize existing user data')
 if image.exists():raise RuntimeError('Database image exists; refusing overwrite')
 if dbmount.exists() and any(dbmount.iterdir()):raise RuntimeError('Database mount directory must be empty')
 c={'schema':1,'project':'nas','root':str(root),'core':str(root/'core'),'system':str(host),'host':str(host),'data':str(data),'mount':str(dbmount),'image':str(image),'backup_root':str(backup),'database_location':'configured','critical_outer_free':16*1024**3,'critical_image_outer_free':16*1024**3,'remote_access':{'provider':'local'},'network_listeners':{'tcp_ipv4':'127.0.0.1','tcp_ipv6':'::1'},'autostart':['meta','postgres'],'ml_enabled':False,'ports':{**DEFAULTS,**(ports or {})},'cloud_backup_engine':'btrfs-v1','backup_hour':3,'backup_keep':14,'cloud_repository':None,'hdd_root':None,'sync_folders_pending':True,'file_access':{'mode':'full_sync','write_roots':['shared'],'writer_selection':'disabled','implemented':True}}
 if ports and set(ports)-set(DEFAULTS):raise RuntimeError('Unknown port names')
 configured(c);validate(c)
 # Prevent mounts/state from hiding one another, including not-yet-existing paths.
 for label,path in [('source',root),('runtime',host),('database image',image),('database mount',dbmount),('backup',backup)]:
  if path.is_relative_to(data) or (label!='source' and (path==mount or data.is_relative_to(path))):raise RuntimeError('Unsafe overlap with data: '+label)
 if dbmount==mount or mount.is_relative_to(dbmount) or root.is_relative_to(dbmount) or host.is_relative_to(dbmount):raise RuntimeError('Database mount overlaps deployment storage')
 if not image.is_relative_to(host) and image.is_relative_to(dbmount):raise RuntimeError('Database image cannot be inside its own mount')
 prerequisites()
 from deploy import check_ports
 check_ports(c)
 s=probe_volume(mount);s['subvolume']=subvolume;c['data_storage']=s;specification(c)
 if shutil.disk_usage(nearest(image.parent)).free<24*1024**3:raise RuntimeError('Database backing disk needs at least 24 GiB free')
 if shutil.disk_usage(mount).free<20*1024**3:raise RuntimeError('Data disk needs at least 20 GiB free')
 return {'config':c,'image_gib':image_gib,'physical_disk_format':False,'actions':['create a NEW data subvolume','create and format only a NEW sparse database image','generate private credentials and local-only configuration']}

def write_new(path,data,mode=0o600):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
 with os.fdopen(fd,'w') as f:f.write(data);f.flush();os.fsync(f.fileno())

def protect_windows(path):
 if command(['findmnt','-n','-o','FSTYPE','--target',path]) not in ('9p','drvfs'):return
 windows=command(['wslpath','-w',path])
 # Only NEW dedicated runtime paths/files are passed here, never a whole drive.
 code="$ErrorActionPreference='Stop'; $p='"+windows.replace("'","''")+"'; $a=Get-Acl -LiteralPath $p; $a.SetAccessRuleProtection($true,$false); foreach($r in @($a.Access)){$a.RemoveAccessRuleSpecific($r)}; $i=if((Get-Item -LiteralPath $p).PSIsContainer){'ContainerInherit,ObjectInherit'}else{'None'}; foreach($s in @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18','S-1-5-32-544')){$r=New-Object Security.AccessControl.FileSystemAccessRule((New-Object Security.Principal.SecurityIdentifier($s)),'FullControl',$i,'None','Allow');$a.AddAccessRule($r)}; Set-Acl -LiteralPath $p -AclObject $a"
 command(['/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-NonInteractive','-Command',code])

def allocate_image(path,size):
 fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  filesystem=command(['findmnt','-n','-o','FSTYPE','--target',path.parent])
  if filesystem in ('9p','drvfs'):
   protect_windows(path);windows=command(['wslpath','-w',path]);command(['/mnt/c/WINDOWS/System32/fsutil.exe','sparse','setflag',windows])
  os.ftruncate(fd,size);os.fsync(fd);before=os.fstat(fd)
  if before.st_size!=size or before.st_nlink!=1 or before.st_blocks!=0 or path.stat().st_ino!=before.st_ino:raise RuntimeError('New image identity/allocation check failed')
  if filesystem in ('9p','drvfs'):
   ranges=command(['/mnt/c/WINDOWS/System32/fsutil.exe','sparse','queryrange',windows])
   if re.search(r'0x[0-9a-fA-F]+',ranges):raise RuntimeError('NTFS image unexpectedly contains allocated data')
  if command(['losetup','-j',path]):raise RuntimeError('New image was unexpectedly attached')
  # Hold the exclusive regular-file descriptor through mkfs; a path replacement
  # cannot redirect formatting into a physical device or somebody else's file.
  reference='/proc/self/fd/'+str(fd)
  subprocess.run(['mkfs.ext4','-q','-L','NAS_POSTGRES','-i','65536','-m','1','-E','lazy_itable_init=0,lazy_journal_init=0',reference],pass_fds=(fd,),check=True)
  result=subprocess.check_output(['blkid','-s','UUID','-o','value',reference],pass_fds=(fd,),text=True).strip()
  after=path.stat()
  if (after.st_dev,after.st_ino)!=(before.st_dev,before.st_ino):raise RuntimeError('Image path changed; initialization stopped')
  if not UUID.fullmatch(result):raise RuntimeError('New ext4 image UUID could not be read')
  return result
 finally:os.close(fd)

def initialize(p,password):
 if not isinstance(password,str) or len(password)<12 or len(password.encode())>72 or any(ord(x)<32 for x in password):raise RuntimeError('Use 12+ characters, at most 72 UTF-8 bytes, without control characters')
 c=p['config'];host=Path(c['host'])
 # Exclusive ownership: failures keep the marker and partial files for inspection.
 safe_path(host,'host');host.mkdir(mode=0o750,parents=True,exist_ok=True);safe_path(host,'host')
 fd=os.open(host,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 import fcntl
 try:
  fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  if any(host.iterdir()):raise RuntimeError('Runtime directory changed since preview; refusing overwrite')
  os.chown(host,0,0);host.chmod(0o750);protect_windows(host)
  for directory in ('state','config','secrets','runtime','logs','backups','installed','cache','cache/ml','exports','archive','databases'):(host/directory).mkdir(parents=True,mode=0o750,exist_ok=True)
  marker=host/'state/initialization-started.json';write_new(marker,json.dumps(p,ensure_ascii=False))
  # Recheck identity and names after acquiring ownership, before creating resources.
  if probe_volume(Path(c['data_storage']['mount']))!= {k:v for k,v in c['data_storage'].items() if k!='subvolume'}:raise RuntimeError('Data volume changed since preview')
  data=Path(c['data']);image=Path(c['image']);safe_path(image,'database image')
  if data.exists() or image.exists():raise RuntimeError('Initialization target appeared after preview')
  subprocess.run(['btrfs','subvolume','create',str(data)],check=True,stdout=subprocess.DEVNULL);data.chmod(0o755)
  image.parent.mkdir(mode=0o750,parents=True,exist_ok=True);c['image_uuid']=allocate_image(image,p['image_gib']*1024**3)
  salt=secrets.token_bytes(16);admin={'username':'admin','salt':salt.hex(),'hash':__import__('hashlib').scrypt(password.encode(),salt=salt,n=16384,r=8,p=1).hex()}
  values={'admin.json':json.dumps(admin),'admin-password.txt':password+'\n','agent-token':secrets.token_hex(32),'postgres-password':secrets.token_hex(32),'backup-password':secrets.token_hex(32),'smb-password':secrets.token_hex(24)}
  for name,value in values.items():write_new(host/'secrets'/name,value,0o640 if name in ('admin.json','agent-token') else 0o600)
  from nas_apps import APPS
  for app in APPS.values():
   if app.get('data_read_only'):continue
   for relative in app.get('data_paths',[]):
    if not re.fullmatch(r'[a-z][a-z0-9_-]*',relative):raise RuntimeError('Invalid registered initial data path')
    path=data/relative;path.mkdir(mode=0o755);identity=app.get('data_owner',{'uid':0,'gid':0});os.chown(path,identity['uid'],identity['gid'])
  write_new(host/'config/config.json',json.dumps(c,indent=2)+'\n');marker.rename(host/'state/initialization-completed.json')
 finally:os.close(fd)
 return host/'config/config.json'

def main():
 parser=argparse.ArgumentParser(description='Fresh Btrfs NAS setup; no physical formatting or existing-instance takeover')
 mode=parser.add_mutually_exclusive_group();mode.add_argument('--check',action='store_true',help='read-only plan, no password required');mode.add_argument('--apply',action='store_true',help='create fresh instance using the reviewed defaults/options')
 parser.add_argument('--host');parser.add_argument('--data-mount');parser.add_argument('--subvolume',default='data');parser.add_argument('--database-image');parser.add_argument('--image-gib',type=int,default=64);parser.add_argument('--database-mount',default='/run/nas/database');parser.add_argument('--backup-root');parser.add_argument('--ports',type=json.loads,default={},help='JSON object of host port overrides');parser.add_argument('--password-stdin',action='store_true');parser.add_argument('--deploy',action='store_true',help='then build/fetch/install/start using the existing deploy entry')
 args=parser.parse_args()
 if os.geteuid()!=0:raise RuntimeError('Use bash core/setup.sh (sudo required)')
 if args.password_stdin and not args.apply:raise RuntimeError('--password-stdin requires --apply')
 if args.check and (args.deploy or args.password_stdin):raise RuntimeError('--check cannot deploy or read passwords')
 explicit=os.environ.get('NAS_HOST_CONFIG');host=args.host
 if explicit:
  config=safe_path(explicit,'NAS_HOST_CONFIG')
  if config.name!='config.json' or config.parent.name!='config':raise RuntimeError('Expected <host>/config/config.json')
  if host and safe_path(host,'host')!=config.parent.parent:raise RuntimeError('--host conflicts with NAS_HOST_CONFIG')
  host=str(config.parent.parent)
 # Refuse the current instance before prompting, probing disks or changing anything.
 if (Path(host or ROOT/'system')/'config/config.json').exists():raise RuntimeError('Instance already configured; use core/deploy.sh --check, not setup')
 interactive=not (args.check or args.apply)
 mount=args.data_mount
 if not mount:
  choices=candidates()
  if not choices:raise RuntimeError('Attach and mount a native Btrfs top-level data partition first')
  if interactive:
   for n,path in enumerate(choices,1):print(f'{n}. {path}')
   answer=input('选择数据盘（序号或 Btrfs 顶层挂载路径）： ').strip()
   mount=choices[int(answer)-1] if answer.isdigit() and 1<=int(answer)<=len(choices) else answer
  elif len(choices)==1:mount=choices[0]
  else:raise RuntimeError('Specify --data-mount; exactly one mounted Btrfs disk could not be selected')
 if interactive and not host:host=input(f'系统文件目录 [{ROOT / "system"}]： ').strip() or None
 p=plan(host=host,data_mount=mount,subvolume=args.subvolume,image=args.database_image,image_gib=args.image_gib,database_mount=args.database_mount,backup_root=args.backup_root,ports=args.ports)
 if interactive:
  c=p['config']
  print('\n初始化预览（不格式化物理盘）：')
  for name,value in [('源码',c['root']),('系统文件',c['host']),('新用户数据子卷',c['data']),('数据库文件',c['image']),('数据库逻辑容量',str(p['image_gib'])+' GiB（稀疏分配）'),('磁盘 UUID',c['data_storage']['uuid']),('管理地址',local(c,'meta'))]:print('  '+name+'：'+value)
 else:print(json.dumps(p,ensure_ascii=False,indent=2))
 if args.check:return
 password=sys.stdin.readline().rstrip('\r\n') if args.password_stdin else getpass.getpass('设置管理密码（至少 12 位）： ')
 if not args.password_stdin and password!=getpass.getpass('再次输入密码： '):raise RuntimeError('Passwords do not match')
 if interactive and input('确认创建这个全新实例？[y/N]： ').strip().lower()!='y':raise RuntimeError('Cancelled; no files changed')
 config=initialize(p,password);print('Initialized. Save the recovery key securely from '+str(config.parent.parent/'secrets/backup-password'))
 env={**os.environ,'NAS_HOST_CONFIG':str(config)}
 if args.deploy:
  command_args=['bash',str(ROOT/'core/deploy.sh'),'--apply','--build','--fetch','--start']
  if 'microsoft' in os.uname().release.lower():command_args+=['--register-login']
  subprocess.run(command_args,env=env,check=True)
  print('Ready: '+local(p['config'],'meta')+' (local only). Enable applications and configure optional ingress/cloud accounts separately.')
 else:print('Next: NAS_HOST_CONFIG='+shlex.quote(str(config))+' bash core/deploy.sh --apply --build --fetch --start')

if __name__=='__main__':
 try:main()
 except (Exception,KeyboardInterrupt) as error:raise SystemExit('Setup refused: '+str(error))
