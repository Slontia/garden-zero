#!/usr/bin/env python3
"""Opt-in real worker units/containers; stub capture never reads NAS user data/cloud."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import argparse,json,subprocess,time,secrets,os
from nasctl import cfg
from nas_cloud import save,metadata,start_backup,account_lock
from nas_backup_control import status,cancel
from nas_native_cleanup import cleanup
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--report',type=Path,required=True);a=p.parse_args();assert a.run and os.geteuid()==0 and not a.report.exists()
production=cfg();root=Path(production['host'])/'runtime'/('native-worker-eval-'+secrets.token_hex(8));root.mkdir(mode=0o700)
for directory in ('state','logs','config','secrets','installed'):(root/directory).mkdir(mode=0o700)
c={**production,'host':str(root),'cloud_backup_engine':'btrfs-v1'};save(root/'config/config.json',c);save(root/'config/versions.json',json.loads((Path(production['host'])/'config/versions.json').read_text()));(root/'secrets/cloud-rclone.conf').write_text('')
scripts=Path(__file__).resolve().parents[1]/'scripts'
wrapper='''import sys,json,time,importlib.util
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,SCRIPTS)
from nas_backup_control import check
from nas_objects import RcloneStore
from nas_backup_control import save
s=importlib.util.spec_from_file_location('actual_worker',Path(SCRIPTS)/'native-backup-worker.py');w=importlib.util.module_from_spec(s);s.loader.exec_module(w)
class FixtureManager:
 def __init__(self,c):self.c=c
 def backup(self,account):
  with RcloneStore(self.c,account) as transport:
   save(Path(self.c['host'])/'state/fixture-started.json',{'worker':transport.worker})
   while True:check();time.sleep(.05)
w.Manager=FixtureManager;w.main()
'''.replace('SCRIPTS',repr(str(scripts)))
(root/'installed/native-backup-worker.py').write_text(wrapper)
(root/'installed/native-backup-cleanup.py').write_text('import sys\nsys.dont_write_bytecode=True\nsys.path.insert(0,'+repr(str(scripts))+')\nexec(compile(open('+repr(str(scripts/'native-backup-cleanup.py'))+').read(),'+repr(str(scripts/'native-backup-cleanup.py'))+',"exec"))\n')
D=['/usr/bin/docker','--host','unix:///var/run/docker.sock'];tasks=[];outcome={'state':'running'}
def wait(predicate,seconds=40):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if predicate():return
  time.sleep(.1)
 raise RuntimeError('Fixture unit transition timed out')
try:
 results=[]
 for hard in (False,True):
  save(root/'state/cloud-accounts.json',{'accounts':[{'id':'fixture-target','state':'ready','backup':{'last_success':'prior','state':'success'}}]});marker=root/'state/fixture-started.json';marker.unlink(missing_ok=True)
  with account_lock(c):result=start_backup(c)
  ident=result['task'];tasks.append(ident);unit='nas-native-'+ident+'.service';wait(marker.exists)
  worker=json.loads(marker.read_text())['worker'];row=status(c)['operation'];assert row['id']==ident and row['pid']!=os.getpid();assert unit in Path('/proc/'+str(row['pid'])+'/cgroup').read_text()
  if hard:subprocess.run(['systemctl','kill','--kill-whom=main','--signal=SIGKILL',unit],check=True)
  else:cancel(c,ident)
  wait(lambda:metadata(c)['accounts'][0]['backup']['state']=='interrupted')
  wait(lambda:subprocess.run(D+['inspect',worker],capture_output=True).returncode!=0)
  assert metadata(c)['accounts'][0]['backup']['last_success']=='prior';assert not (root/'state/native-jobs'/(ident+'.json')).exists();assert status(c)['operation']['state']=='interrupted'
  results.append({'mode':'main-process SIGKILL' if hard else 'cooperative cancellation','state':'PASS','private_worker_removed':True,'prior_success_retained':True})
 outcome={'state':'PASS','results':results,'scope':'actual resource-limited units and private Docker sleepers, synthetic account config; no user payload reads or cloud requests'}
except BaseException as error:outcome.update(state='FAIL',error=str(error));raise
finally:
 errors=[]
 for ident in tasks:
  try:subprocess.run(['systemctl','stop','nas-native-'+ident+'.service'],capture_output=True,timeout=40);cleanup(c,ident)
  except Exception as error:errors.append(str(error))
 if errors:outcome.update(state='CLEANUP_FAILED',cleanup_errors=errors)
 a.report.write_text(json.dumps(outcome,indent=2))
