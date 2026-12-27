#!/usr/bin/env python3
"""Legacy manual root fixture; prefer tests/integration/postgres.py for isolated CI.

This legacy entry reads installed version configuration and is NOT in the safe suite.
"""
import sys
sys.dont_write_bytecode=True
from instance_paths import host_path, source_path
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import argparse,subprocess,json,secrets,os,time
from unittest.mock import patch
import nas_pg_backup as pg
from nas_stream import IntegrityError
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--workspace',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args();base=a.workspace
assert a.run and os.geteuid()==0 and base.parent==Path('/run/nas') and base.name.startswith('pg-provision-eval-') and base.is_dir() and not a.report.exists()
D=['/usr/bin/docker','--host','unix:///var/run/docker.sock'];nonce=secrets.token_hex(5);project='fixture_'+nonce;name=project+'-database-1';network='nas-pg-provision-'+nonce;label='native-pg-provision-fixture';created=False;net=False;outcome={'state':'running'}
def output(args):return subprocess.check_output(args,text=True).strip()
def sql(query):return output(D+['exec',name,'psql','-X','-U','postgres','-d','postgres','-Atc',query])
try:
 assert output(['findmnt','-n','-o','FSTYPE','--mountpoint',str(base)])=='tmpfs'
 host=base/'host';storage=base/'storage';data=storage/'postgres';data.mkdir(parents=True,mode=0o700);os.chown(data,999,999)
 for directory in ('state','secrets','config','logs'):(host/directory).mkdir(mode=0o700,parents=True)
 c={'project':project,'host':str(host),'mount':str(storage),'image':str(base/'fixture.img')}
 image=json.loads((host_path() / 'config/versions.json').read_text())['POSTGRES_IMAGE']['image']
 subprocess.run(D+['network','create','--label','nas.purpose='+label,network],check=True,stdout=subprocess.DEVNULL);net=True
 subprocess.run(D+['run','-d','--name',name,'--label','nas.purpose='+label,'--network',network,'--read-only','--user','999:999','--cap-drop=ALL','--security-opt=no-new-privileges:true','--memory','256m','--memory-swap','256m','--cpus','0.25','--shm-size','32m','--tmpfs','/tmp:rw,size=16m','--tmpfs','/var/run/postgresql:rw,size=8m,uid=999,gid=999','--mount',f'type=bind,source={data},target=/var/lib/postgresql/data','-e','POSTGRES_PASSWORD=public-provision-fixture-only','--entrypoint','/usr/local/bin/docker-entrypoint.sh',image,'postgres','-c','shared_buffers=16MB','-c','max_wal_size=64MB','-c','min_wal_size=32MB'],check=True,stdout=subprocess.DEVNULL);created=True
 for _ in range(120):
  main=subprocess.run(D+['exec',name,'cat','/proc/1/comm'],capture_output=True)
  if main.stdout.strip()==b'postgres' and subprocess.run(D+['exec',name,'pg_isready','-U','postgres'],capture_output=True).returncode==0:break
  time.sleep(.5)
 else:raise RuntimeError('Fixture database startup timed out')
 row=json.loads(output(D+['inspect',name]))[0];started=row['State']['StartedAt'];connection=row['NetworkSettings']['Networks'][network]
 info={'data':sql('SHOW data_directory'),'hba':sql('SHOW hba_file'),'wal_keep_bytes':int(sql("SELECT pg_size_bytes(current_setting('wal_keep_size'))")),'system':sql('SELECT system_identifier FROM pg_control_system()'),'version':sql('SHOW server_version_num'),'segment_size':int(sql("SELECT pg_size_bytes(current_setting('wal_segment_size'))")),'host':connection['IPAddress'],'gateway':connection['Gateway'],'image':row['Image'],'container':name}
 sql("CREATE ROLE fixture_writer LOGIN NOSUPERUSER; CREATE TABLE fixture_data(id int); INSERT INTO fixture_data VALUES(1);")
 with patch.object(pg,'details',return_value=info):
  assert pg.prepare(c)['state']=='preparation_required';info['wal_keep_bytes']=256*1024**2;sql("ALTER SYSTEM SET wal_keep_size='256MB'");sql('SELECT pg_reload_conf()');time.sleep(.2);assert pg.prepare(c,apply=True)['state']=='ready';assert pg.prepare(c,apply=True)['state']=='ready'
  client=pg.Client(c);assert client.identity()['system']==info['system']
  role=project+'_backup';assert sql("SELECT rolsuper::int||':'||rolcreaterole::int||':'||rolcreatedb::int||':'||rolreplication::int FROM pg_roles WHERE rolname='"+role+"'")=='0:0:0:1'
  # Correct credentials from an unregistered sibling IP must not fall through
  # to the source image's generic host rules.
  probe=subprocess.run(D+['run','--rm','--label','nas.purpose='+label,'--network',network,'--read-only','--memory','64m','--cpus','0.25','--env-file',str(host/'secrets/native-postgres-client.env'),'-e','PGHOST='+info['host'],'--entrypoint','psql',image,'-d','postgres','-Atc','SELECT 1'],capture_output=True,timeout=20)
  assert probe.returncode!=0 and b'pg_hba.conf' in probe.stderr
  record=host/'state/native-postgres.json';saved=record.read_bytes();record.unlink()
  try:pg.prepare(c,apply=True)
  except IntegrityError:pass
  else:raise AssertionError('Existing role adopted without ownership')
  finally:record.write_bytes(saved)
 assert json.loads(output(D+['inspect',name]))[0]['State']['StartedAt']==started;assert sql('SELECT COUNT(*) FROM fixture_data')=='1'
 outcome={'state':'PASS','checks':['dedicated non-superuser replication role','SCRAM client identity','unregistered sibling IP rejected','repeat preparation without restart','existing role without ownership refused','unrelated data preserved']}
except BaseException as error:
 outcome.update(state='FAIL',error=str(error))
 if created:outcome['diagnostic']=subprocess.run(D+['logs','--tail','25',name],capture_output=True,text=True).stderr
 raise
finally:
 cleanup=[]
 if created:
  try:assert output(D+['inspect','--format','{{index .Config.Labels "nas.purpose"}}',name])==label;subprocess.run(D+['rm','-f',name],check=True,stdout=subprocess.DEVNULL)
  except Exception as error:cleanup.append(str(error))
 if net:
  try:subprocess.run(D+['network','rm',network],check=True,stdout=subprocess.DEVNULL)
  except Exception as error:cleanup.append(str(error))
 if cleanup:outcome.update(state='CLEANUP_FAILED',cleanup_errors=cleanup)
 a.report.write_text(json.dumps(outcome,indent=2))
