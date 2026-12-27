"""Shared-cluster physical-backup capability; no application-name dispatch."""
import ipaddress,json,os,re,secrets,shutil,subprocess,tempfile,time
from pathlib import Path
from nas_btrfs_stream import ProcessStream
from nas_pg_stream import TappedBase,WalStream
from nas_stream import IntegrityError,identifier
from nas_runtime import user_mode,docker
from nas_database_storage import verify as verify_mount


def admin(c,query):
 from nas_pg_sql import sql
 return sql(c,query,capture=True)

def service(c):return c['project']+'-database-1'

def read_hba(c,path):
 if not user_mode(c):return path.read_text()
 container_path='/var/lib/postgresql/data/'+str(path.relative_to(Path(c['mount'])/'postgres'))
 return subprocess.check_output(docker(c)+['exec','--user','999:999',service(c),'/bin/sh','-c',
  'test ! -L "$1" && cat "$1"','sh',container_path],text=True)

def write_hba(c,path,text):
 if user_mode(c):
  script='''set -eu
target=$1
dir=$(dirname -- "$target")
name=$(basename -- "$target")
cd "$dir"
test ! -L "$name"
tmp=$(mktemp .hba-native-XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp"
chmod --reference="$name" "$tmp"
mv -T -- "$tmp" "$name"
'''
  container_path='/var/lib/postgresql/data/'+str(path.relative_to(Path(c['mount'])/'postgres'))
  subprocess.run(docker(c)+['exec','-i','--user','999:999',service(c),'/bin/sh','-c',script,'sh',container_path],input=text,text=True,check=True)
  return
 owner=path.stat();fd,name=tempfile.mkstemp(prefix='.hba-native-',dir=path.parent)
 try:
  os.fchmod(fd,owner.st_mode&0o777);os.fchown(fd,owner.st_uid,owner.st_gid)
  with os.fdopen(fd,'w') as stream:stream.write(text);stream.flush();os.fsync(stream.fileno())
  os.replace(name,path)
 finally:Path(name).unlink(missing_ok=True)

def details(c):
 verify_mount(c)
 row=json.loads(subprocess.check_output(docker(c)+['inspect',service(c)],text=True))[0]
 if row['State']['Status']!='running' or row['State'].get('Health',{}).get('Status')!='healthy':raise RuntimeError('Shared database is not ready for native backup')
 network=row['NetworkSettings']['Networks'][c['project']+'_default']
 gateway=str(ipaddress.IPv4Address(network['Gateway']));host=str(ipaddress.IPv4Address(network['IPAddress']))
 query="SELECT json_build_object('system',system_identifier::text,'wal_keep_bytes',pg_size_bytes(current_setting('wal_keep_size')),'wal_level',current_setting('wal_level'),'synchronous',current_setting('synchronous_standby_names'),'segment_size',pg_size_bytes(current_setting('wal_segment_size')),'data',current_setting('data_directory'),'hba',current_setting('hba_file'),'version',current_setting('server_version_num'),'tablespaces',(SELECT COUNT(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global'))) FROM pg_control_system();"
 values=json.loads(admin(c,query))
 if values['wal_level'] not in ('replica','logical') or values['synchronous'] or values['tablespaces']:raise RuntimeError('Database backup requires physical WAL, no synchronous standby dependency, and no external tablespaces')
 if values['hba']!=values['data'].rstrip('/')+'/pg_hba.conf':raise RuntimeError('Custom external database authentication configuration requires explicit backup integration')
 mount_root='/var/lib/postgresql/data';data_directory=Path(values['data']);root_directory=Path(mount_root)
 major=int(values['version'])//10000
 expected_relative=Path(str(major)) if major>=18 else Path('.')
 try:relative=data_directory.relative_to(root_directory)
 except ValueError:raise IntegrityError('Database data directory escaped the managed container mount') from None
 if relative!=expected_relative:raise IntegrityError('Database data directory does not match its major-version layout')
 mounts=[m for m in row['Mounts'] if m['Destination']==mount_root]
 if len(mounts)!=1 or Path(mounts[0]['Source']).resolve()!=Path(c['mount'])/'postgres':raise IntegrityError('Database data mount does not match the managed image')
 from nas_ports import configured
 image=row['Image']
 if user_mode(c):
  from nas_images import reference_identity
  reference=json.loads((Path(c['host'])/'config/versions.json').read_text())['POSTGRES_IMAGE']['image']
  actual=json.loads(subprocess.check_output(docker(c)+['image','inspect',reference],text=True))[0]
  if actual['Id']!=row['Image']:raise IntegrityError('Running database differs from the pinned image')
  image=reference_identity(actual,reference)
 return {**values,'host':'127.0.0.1' if user_mode(c) else host,'port':configured(c)['database'] if user_mode(c) else 5432,'gateway':gateway,'image':image,'container':service(c)}


def wal_budget(c):
 value=c.get('native_backup',{}).get('postgres_wal_keep_mb',256)
 if type(value) is not int or not 64<=value<=1024:raise IntegrityError('Native WAL retention budget must be 64–1024 MiB')
 return value*1024**2

def retain_wal(c,info,*,apply=False):
 required=wal_budget(c)
 if info.get('wal_keep_bytes',0)>=required:return True
 if not apply:return False
 from nas_runtime import database_parent
 floor=c.get('critical_image_outer_free',c.get('critical_outer_free',0))
 if shutil.disk_usage(database_parent(c)).free<floor+required+256*1024**2:
  raise IntegrityError('Insufficient internal reserve for the finite WAL retention setting')
 admin(c,"ALTER SYSTEM SET wal_keep_size = '"+str(required//1024**2)+"MB'")
 if admin(c,'SELECT pg_reload_conf()')!='t':raise RuntimeError('WAL retention reload failed')
 for attempt in range(20):
  if int(admin(c,"SELECT pg_size_bytes(current_setting('wal_keep_size'))"))>=required:return True
  time.sleep(.1)
 raise RuntimeError('Finite WAL retention setting did not become effective')

def prepare(c,*,apply=False):
 """One-time least-privilege role and scoped HBA rules; reload, never restart."""
 from nas_backup_control import save
 info=details(c);root=Path(c['host']);role=c['project'].replace('-','_')+'_backup'
 if not re.fullmatch('[a-z][a-z0-9_]{0,62}',role):raise IntegrityError('Invalid database backup role')
 record=root/'state/native-postgres.json';previous=json.loads(record.read_text()) if record.exists() else None
 exists=admin(c,"SELECT 1 FROM pg_roles WHERE rolname='"+role+"'")=='1'
 if exists and (not previous or previous.get('system')!=info['system'] or previous.get('role')!=role):raise IntegrityError('Existing database backup role has unknown ownership')
 if previous and previous.get('system')!=info['system']:raise IntegrityError('Database cluster identity changed; backup credentials must not be reused silently')
 if not apply:return {'state':'configured' if previous and previous.get('state')=='ready' and retain_wal(c,info) else 'preparation_required','role':role,'system':info['system']}
 retain_wal(c,info,apply=True)
 secret=root/'secrets/native-postgres-password'
 if secret.is_symlink():raise IntegrityError('Linked database backup secret refused')
 if not secret.exists():
  fd=os.open(secret,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'w') as f:f.write(secrets.token_hex(32)+'\n')
 password=secret.read_text().strip()
 if not re.fullmatch('[a-f0-9]{64}',password):raise IntegrityError('Invalid private database backup credential')
 save(record,{'state':'preparing','role':role,'system':info['system']})
 admin(c,"BEGIN; SET LOCAL password_encryption='scram-sha-256'; DO $$ BEGIN IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='"+role+"') THEN CREATE ROLE "+role+" LOGIN REPLICATION NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF; END $$; ALTER ROLE "+role+" WITH LOGIN REPLICATION NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '"+password+"'; GRANT CONNECT ON DATABASE postgres TO "+role+'; COMMIT;')
 data_relative=Path(info['data']).relative_to('/var/lib/postgresql/data')
 hba=Path(c['mount'])/'postgres'/data_relative/'pg_hba.conf'
 if hba.is_symlink():raise IntegrityError('Linked database authentication file refused')
 original=read_hba(c,hba);before=original;begin='# GardenZero native backup BEGIN';end='# GardenZero native backup END'
 block=begin+'\n'+''.join('host '+db+' '+role+' '+address+'/32 scram-sha-256\n' for db in ('replication','postgres') for address in (info['gateway'],'127.0.0.1'))+''.join('host '+db+' '+role+' '+address+' reject\n' for db in ('all','replication') for address in ('0.0.0.0/0','::/0'))+end+'\n'
 if begin in original:
  left=original.index(begin);right=original.index(end,left)+len(end)
  if left!=0:raise IntegrityError('Backup authentication block moved; refusing to reorder user authentication rules')
  original=original[right:].lstrip('\n')
 saved=root/'state/pg_hba.before-native-backup'
 if not saved.exists():saved.write_text(before)
 write_hba(c,hba,block+original)
 if admin(c,'SELECT COUNT(*) FROM pg_hba_file_rules WHERE error IS NOT NULL')!='0':raise IntegrityError('Database authentication rules failed parse validation')
 if admin(c,'SELECT pg_reload_conf()')!='t':raise RuntimeError('Database authentication reload failed')
 env=root/'secrets/native-postgres-client.env'
 if env.is_symlink():raise IntegrityError('Linked database backup environment refused')
 env.write_text('PGUSER='+role+'\nPGPASSWORD='+password+'\nPGHOST=127.0.0.1\nPGCONNECT_TIMEOUT=5\n');env.chmod(0o600)
 client=Client(c,allow_preparing=True);identity=client.identity()
 if identity['system']!=info['system']:raise IntegrityError('Database backup client reached another cluster')
 save(record,{'state':'ready','role':role,'system':info['system'],'image':info['image'],'gateway':info['gateway']});return {'state':'ready','role':role,'system':info['system']}

def rebind(c,previous_system,current_system,*,apply=False):
 """Explicit migration handoff, never inferred from an identity mismatch.

 Caller holds the exclusive lifecycle lock. Old recovery chains stay intact.
 """
 from nas_backup_control import save,status
 if not all(isinstance(x,str) and re.fullmatch(r'[0-9]{1,20}',x) for x in (previous_system,current_system)) or previous_system==current_system:
  raise IntegrityError('Explicit distinct previous/current cluster identities required')
 root=Path(c['host']);record=root/'state/native-postgres.json'
 if record.is_symlink():raise IntegrityError('Linked database backup registration refused')
 previous=json.loads(record.read_text());info=details(c);role=c['project'].replace('-','_')+'_backup'
 if previous.get('system')!=previous_system or info['system']!=current_system or previous.get('role')!=role:
  raise IntegrityError('Database rebind identity/role does not match the reviewed migration')
 if status(c)['operation'].get('state') in ('running','cancelling'):raise RuntimeError('Wait for the active backup task to finish before rebinding')
 if not apply:return {'state':'review_only','previous_system':previous_system,'current_system':current_system,'new_baseline_required':True}
 history=root/'state/native-postgres-history';history.mkdir(mode=0o700,exist_ok=True)
 if history.is_symlink():raise IntegrityError('Linked database backup history refused')
 archived=history/(previous_system+'-to-'+current_system+'.json')
 if archived.exists():
  if json.loads(archived.read_text()).get('previous')!=previous:raise IntegrityError('Conflicting database rebind history')
 else:save(archived,{'previous':previous,'current_system':current_system,'state':'preparing'})
 # Durable explicit intent before provisioning; failures stay unready and can
 # be retried with normal prepare, never silently restore an old identity.
 save(record,{'state':'preparing','role':role,'system':current_system})
 outcome=prepare(c,apply=True)
 save(archived,{'previous':previous,'current_system':current_system,'state':'prepared','new_baseline_required':True})
 return {**outcome,'new_baseline_required':True,'cloud_backup_complete':False}

class Base:
 def __init__(self,client,attempt,*,check=lambda:None):
  self.client=client;self.tag='garden-zero-'+identifier(attempt)
  args=docker(client.c)+['exec','--user','999:999','--env-file',str(Path(client.c['host'])/'secrets/native-postgres-client.env'),'-e','PGAPPNAME='+self.tag,client.info['container'],'nice','-n','19','pg_basebackup','-D','-','-Ft','-X','fetch','--checkpoint=spread','--max-rate=1024','--manifest-checksums=SHA256']
  self.producer=ProcessStream(args,check=check);self.tap=TappedBase(self.producer)
 def read(self,n):return self.tap.read(n)
 def finish(self):
  try:return self.tap.finish()
  except RuntimeError:
   if b'already been removed' in bytes(self.producer.error):
    raise IntegrityError('Required WAL was recycled during physical backup; increase the finite retention budget before retrying') from None
   raise
 def close(self):
  if self.producer.process.poll() is None:self.client.cancel(self.tag)
  self.producer.close()
 def __enter__(self):return self
 def __exit__(self,*error):self.close()

class Client:
 def __init__(self,c,*,allow_preparing=False):
  self.c=c;self.info=details(c);root=Path(c['host']);record=json.loads((root/'state/native-postgres.json').read_text())
  if record['system']!=self.info['system'] or record['state'] not in (('ready','preparing') if allow_preparing else ('ready',)):raise IntegrityError('Physical backup resource is not prepared for this cluster')
  if not retain_wal(c,self.info):raise IntegrityError('Database WAL retention is below its backup budget; run explicit backup preparation')
  self.role=record['role'];secret=root/'secrets/native-postgres-password'
  if secret.is_symlink():raise IntegrityError('Linked backup credential refused')
  self.password=secret.read_text().strip()
 def connect(self,replication=False):
  import psycopg2
  from psycopg2.extras import PhysicalReplicationConnection
  options={'host':self.info['host'],'port':self.info.get('port',5432),'user':self.role,'password':self.password,'connect_timeout':5,'application_name':'garden-zero-native-control'}
  if replication:options.update(dbname='replication',connection_factory=PhysicalReplicationConnection)
  else:options.update(dbname='postgres')
  return psycopg2.connect(**options)
 def identity(self):
  conn=self.connect(True)
  try:
   cursor=conn.cursor();cursor.execute('IDENTIFY_SYSTEM');system,timeline,flush,*_=cursor.fetchone()
   return {'system':str(system),'timeline':int(timeline),'flush_lsn':flush,'segment_size':self.info['segment_size'],'image':self.info['image']}
  finally:conn.close()
 def cancel(self,tag):
  try:
   conn=self.connect()
   try:
    conn.autocommit=True
    with conn.cursor() as cur:cur.execute('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename=%s AND application_name=%s AND pid<>pg_backend_pid()',(self.role,tag))
   finally:conn.close()
  except Exception:pass  # Never kill a database process to stop its backup client.
 def base(self,attempt,*,check=lambda:None):return Base(self,attempt,check=check)
 def wal(self,start,end,identity,*,check=lambda:None):
  current=self.identity()
  if current['system']!=identity['system'] or current['timeline']!=identity['timeline']:raise IntegrityError('Database identity/timeline changed; new baseline required')
  return WalStream(lambda:self.connect(True),start,end,timeline=identity['timeline'],system_identifier=identity['system'],check=check)
