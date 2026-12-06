#!/usr/bin/env python3
"""Opt-in physical-base/WAL restore using isolated temporary PostgreSQL containers."""
import sys
sys.dont_write_bytecode=True
from instance_paths import host_path, source_path
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import argparse,json,secrets,subprocess,time,os,hashlib
import psycopg2
from psycopg2.extras import PhysicalReplicationConnection
from nas_stream import Repository,Journal,Missing
from nas_pg_stream import TappedBase,WalStream,WalWriter,position,lsn
from nas_btrfs_stream import ProcessStream

p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--cloud',action='store_true');p.add_argument('--workspace',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
base=a.workspace.resolve();report=a.report.resolve();assert a.run and os.geteuid()==0 and base.parent==Path('/run/nas') and base.name.startswith('pg-stream-eval-') and base.is_dir() and not report.exists()
assert os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt')
D=['/usr/bin/docker','--host','unix:///var/run/docker.sock'];label='native-pg-recovery-fixture';suffix=secrets.token_hex(5);network='nas-pg-stream-test-'+suffix;source='nas-pg-stream-source-'+suffix;target='nas-pg-stream-target-'+suffix
image=json.loads((host_path() / 'config/versions.json').read_text())['POSTGRES_IMAGE']['image'];created=[];net=False;mounted=False;journal=None;transport=None;lifecycle=None;control=None;cloud_info={};outcome={'state':'running'}
def run(args,**kw):return subprocess.run(args,check=True,**kw)
def docker(args,**kw):return run(D+args,**kw)
def output(args):return subprocess.check_output(args,text=True).strip()
def ready(name):
 for _ in range(120):
  state=output(D+['inspect','--format','{{.State.Status}}',name])
  if state in ('exited','dead'):raise RuntimeError('Fixture PostgreSQL exited: '+name)
  main=subprocess.run(D+['exec',name,'cat','/proc/1/comm'],capture_output=True)
  if main.stdout.strip()==b'postgres' and subprocess.run(D+['exec',name,'pg_isready','-U','postgres'],capture_output=True).returncode==0:return
  time.sleep(.5)
 raise RuntimeError('Fixture PostgreSQL startup timeout: '+name)
def sql(name,query,database='postgres'):
 return output(D+['exec',name,'psql','-U','postgres','-d',database,'-Atc',query])
def start(name,restore=None):
 args=['run','-d','--name',name,'--label','nas.purpose='+label,'--network',network if restore is None else 'none','--read-only','--user','999:999','--cap-drop=ALL','--security-opt=no-new-privileges:true','--memory','256m','--memory-swap','256m','--cpus','0.25','--shm-size','32m','--tmpfs','/tmp:rw,size=16m','--tmpfs','/var/run/postgresql:rw,size=8m,uid=999,gid=999']
 if restore is None:args+=['--tmpfs','/var/lib/postgresql/data:rw,size=192m,uid=999,gid=999,mode=0700','-e','POSTGRES_HOST_AUTH_METHOD=trust','-e','POSTGRES_PASSWORD=fixture-only-password']
 else:args+=['--mount',f'type=bind,source={restore},target=/var/lib/postgresql/data']
 args+=['--entrypoint','/usr/local/bin/docker-entrypoint.sh',image,'postgres','-c','shared_buffers=16MB','-c','max_wal_size=64MB','-c','min_wal_size=32MB','-c','wal_level=replica','-c','max_replication_slots=0','-c','wal_keep_size=32MB']
 docker(args,stdout=subprocess.DEVNULL);created.append(name);ready(name)
class Store:
 def __init__(self):self.objects={}
 def empty(self):return not self.objects
 def get(self,name,limit):
  if name not in self.objects:raise Missing(name)
  value=self.objects[name];assert len(value)<=limit;return value
 def put(self,name,value):self.objects[name]=value
try:
 if a.cloud:
  from nasctl import cfg,lock
  from nas_cloud import metadata as accounts
  from nas_objects import RcloneStore
  from nas_backup_control import operation
  c=cfg();lifecycle=lock(shared=True,blocking=True);lifecycle.__enter__();control=operation(c,'cloud');control.__enter__()
  account=next(x for x in accounts(c)['accounts'] if x.get('repository_owned'))
  namespace='native-test-'+secrets.token_hex(16);transport=RcloneStore(c,account,namespace=namespace);transport.__enter__();cloud_info={'namespace':namespace}
 assert output(['findmnt','-n','-o','FSTYPE','--mountpoint',str(base)])=='tmpfs','Requires the caller-owned bounded tmpfs visible to Docker'
 docker(['network','create','--label','nas.purpose='+label,network],stdout=subprocess.DEVNULL);net=True;start(source)
 sql(source,"CREATE ROLE fixture_writer LOGIN NOSUPERUSER NOCREATEDB; CREATE ROLE fixture_backup LOGIN REPLICATION NOSUPERUSER PASSWORD 'fixture-replication-password'; CREATE TABLE baseline_only(id int);")
 for name in ['fixture_a','fixture_b']:
  sql(source,'CREATE DATABASE '+name+' OWNER fixture_writer');sql(source,"CREATE TABLE items(id integer PRIMARY KEY, body text); INSERT INTO items VALUES(1,'before');",name)
 ip=json.loads(output(D+['inspect',source]))[0]['NetworkSettings']['Networks'][network]['IPAddress']
 gateway=json.loads(output(D+['inspect',source]))[0]['NetworkSettings']['Networks'][network]['Gateway']
 hba=output(D+['exec',source,'cat','/var/lib/postgresql/data/pg_hba.conf'])
 rules='host replication fixture_backup '+gateway+'/32 scram-sha-256\nhost replication fixture_backup 127.0.0.1/32 scram-sha-256\n'
 docker(['exec','-i','--user','999:999',source,'tee','/var/lib/postgresql/data/pg_hba.conf'],input=(rules+hba+'\n').encode(),stdout=subprocess.DEVNULL);sql(source,'SELECT pg_reload_conf()')
 def connection():return psycopg2.connect(host=ip,user='fixture_backup',password='fixture-replication-password',dbname='replication',connect_timeout=5,connection_factory=PhysicalReplicationConnection)
 conn=connection()
 try:cur=conn.cursor();cur.execute('IDENTIFY_SYSTEM');system,timeline,*_=cur.fetchone()
 finally:conn.close()
 identity={'system':str(system),'timeline':int(timeline),'image':output(D+['image','inspect','--format','{{.Id}}',image]),'segment_size':16*1024**2}
 store=transport if transport else Store();repo=Repository(store,b'fixture-native-pg-encryption-key-material',initialize=True);journal=Journal(base/'journal.sqlite');base_id=secrets.token_hex(16)
 with ProcessStream(D+['exec','--user','999:999','-e','PGPASSWORD=fixture-replication-password',source,'pg_basebackup','-h','127.0.0.1','-U','fixture_backup','-D','-','-Ft','-X','fetch','--checkpoint=fast','--max-rate=8192','--manifest-checksums=SHA256']) as producer:
  tapped=TappedBase(producer);baseline=repo.upload('database',base_id,tapped,journal,producer={'kind':'postgres-base',**identity},finish=tapped.finish,chunk_size=16*1024**2 if a.cloud else 1024**2)
 metadata=baseline['result'];assert metadata['timeline']==int(timeline);start_lsn=metadata['end_lsn'];print('Physical baseline committed',baseline['bytes'],'bytes',flush=True)
 sql(source,"INSERT INTO items VALUES(2,'after'); UPDATE items SET body='updated' WHERE id=1;",'fixture_a');sql(source,'DELETE FROM items WHERE id=1;','fixture_b');end=lsn(sql(source,'SELECT pg_current_wal_flush_lsn()'))
 wal_id=secrets.token_hex(16)
 with WalStream(connection,start_lsn,end,timeline=int(timeline),system_identifier=system) as wal:
  increment=repo.upload('database',wal_id,wal,journal,producer={'kind':'postgres-wal',**identity,'start_lsn':start_lsn,'end_lsn':end},parent=base_id,finish=wal.finish,chunk_size=16*1024**2 if a.cloud else 1024**2)
 print('WAL increment committed',increment['bytes'],'bytes',flush=True)
 from nas_pg_restore import prepare_database
 destination=base/'restored';destination.mkdir(mode=0o700)
 def verify_base(directory,producer):
  assert producer['image']==identity['image']
  docker(['run','--rm','--network','none','--read-only','--user','999:999','--memory','128m','--cpus','0.25','--mount',f'type=bind,source={directory},target=/restore,readonly','--entrypoint','pg_verifybackup',image,'/restore'],stdout=subprocess.DEVNULL)
 result=prepare_database(repo,wal_id,destination,forbidden_paths=['/run/nas/database','/run/nas/storage','/mnt/c/nas/system'],verify_base=verify_base)
 assert result['state']=='prepared' and result['requires_isolated_replay_and_sql_validation']
 restored=Path(result['directory']);start(target,restored)
 assert lsn(sql(target,'SELECT pg_last_wal_replay_lsn()'))>=end
 assert sql(target,'SELECT id||\':\'||body FROM items ORDER BY id','fixture_a').splitlines()==['1:updated','2:after']
 assert sql(target,'SELECT COUNT(*) FROM items','fixture_b')=='0';assert sql(target,"SELECT rolname FROM pg_roles WHERE rolname='fixture_writer'")=='fixture_writer'
 assert sql(source,'SELECT COUNT(*) FROM pg_replication_slots')=='0'
 outcome={'state':'PASS','cloud':cloud_info,'baseline_bytes':baseline['bytes'],'wal_bytes':increment['bytes'],'start_lsn':position(start_lsn),'end_lsn':position(end),'checks':['base archive and official pg_verifybackup validation','physical WAL replay restores inserts, updates and deletion across two databases','roles preserved','no replication slots or unbounded source retention'],'scope':'Isolated generated PostgreSQL fixtures only; optional cloud uses a new test namespace, never the production repository'}
except BaseException as e:
 outcome={'state':'FAIL','error':str(e),'producer_diagnostic':bytes(producer.error).decode(errors='replace') if 'producer' in locals() else '','container_diagnostics':{name:subprocess.run(D+['logs','--tail','35',name],capture_output=True,text=True).stderr[-12000:] for name in created}};raise
finally:
 error_info=sys.exc_info()
 if journal:journal.close()
 cleanup=[]
 if transport:
  try:transport.__exit__(None,None,None)
  except Exception as e:cleanup.append(str(e))
 if control:control.__exit__(*error_info)
 if lifecycle:lifecycle.__exit__(None,None,None)
 for name in reversed(created):
  try:
   assert output(D+['inspect','--format','{{index .Config.Labels "nas.purpose"}}',name])==label;docker(['rm','-f',name],stdout=subprocess.DEVNULL)
  except Exception as e:cleanup.append(str(e))
 if net:
  try:docker(['network','rm',network],stdout=subprocess.DEVNULL)
  except Exception as e:cleanup.append(str(e))
 if mounted:
  try:run(['umount',str(base)])
  except Exception as e:cleanup.append(str(e))
 if cleanup:outcome.update(state='CLEANUP_FAILED',cleanup_errors=cleanup)
 report.write_text(json.dumps(outcome,indent=2));print('PostgreSQL fixture report:',report,flush=True)
