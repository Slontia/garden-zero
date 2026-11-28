#!/usr/bin/env python3
"""Real independent process survives launcher exit and responds to task-ID cancellation."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tempfile,subprocess,json,time,os,unittest,signal
import nas_cloud as cloud
from nas_backup_control import status,cancel,alive
SCRIPTS=str(Path(__file__).resolve().parents[1]/'scripts')
WORKER=str(Path(SCRIPTS)/'native-backup-worker.py')
class Tests(unittest.TestCase):
 def test_independent_owner_survives_parent_exit_and_cancels(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   for name in ('state','logs'):(root/name).mkdir()
   c={'host':directory};cloud.save(root/'state/cloud-accounts.json',{'accounts':[{'id':'target','state':'ready','backup':{'state':'running','last_success':'prior'}}]})
   child=root/'child.py';child.write_text('''import sys,json,time,contextlib,fcntl,importlib.util
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1])
from nas_native_jobs import handoff
from nas_backup_control import check
s=importlib.util.spec_from_file_location('worker',sys.argv[2]);w=importlib.util.module_from_spec(s);s.loader.exec_module(w)
c={'host':sys.argv[3]};ident=sys.argv[4];root=Path(c['host'])
@contextlib.contextmanager
def lifecycle(shared=False):
 with (root/'lifecycle.lock').open('a') as f:
  fcntl.flock(f,fcntl.LOCK_SH if shared else fcntl.LOCK_EX);yield
w.lock=lifecycle
class Manager:
 def __init__(self,c):pass
 def backup(self,account):
  (root/'started').touch()
  while True:check();time.sleep(.05)
row=handoff(c,ident)
try:w.run_job(c,{'id':ident,'accounts':['target']},row,specfile=root/'state/spec.json',manager_factory=Manager)
except Exception:pass
''')
   launcher=root/'launcher.py';launcher.write_text('''import sys,subprocess,json
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1])
from nas_backup_control import begin
c={'host':sys.argv[3]};row=begin(c,'cloud')
p=subprocess.Popen([sys.executable,'-B',sys.argv[4],sys.argv[1],sys.argv[2],sys.argv[3],row['id']],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
print(json.dumps({'id':row['id'],'pid':p.pid}))
''')
   result=json.loads(subprocess.check_output([sys.executable,'-B',str(launcher),SCRIPTS,WORKER,directory,str(child)],text=True));pid=result['pid']
   try:
    deadline=time.monotonic()+5
    while not (root/'started').exists() and time.monotonic()<deadline:time.sleep(.05)
    self.assertTrue((root/'started').exists());row=status(c)['operation'];self.assertEqual(row['pid'],pid);self.assertEqual(row['state'],'running');self.assertTrue(alive(row))
    cancel(c,result['id']);deadline=time.monotonic()+5
    while status(c)['operation']['state'] not in ('interrupted','failed','success') and time.monotonic()<deadline:time.sleep(.05)
    self.assertEqual(status(c)['operation']['state'],'interrupted');account=cloud.metadata(c)['accounts'][0];self.assertEqual(account['backup']['last_success'],'prior');self.assertEqual(account['backup']['state'],'interrupted')
   finally:
    # Only this test's uniquely spawned process group can be interrupted.
    try:
     command=Path('/proc/'+str(pid)+'/cmdline').read_bytes()
     if command and str(child).encode() in command:os.killpg(pid,signal.SIGTERM)
    except (ProcessLookupError,FileNotFoundError):pass
if __name__=='__main__':unittest.main()
