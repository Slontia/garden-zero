"""Explicit-instance container transport and bounded readiness; no policy or controller imports."""
import json,subprocess,time
from pathlib import Path
from nas_runtime import docker

def run(args,**kw):
 return subprocess.run([str(x) for x in args],check=True,text=True,**kw)

def output(args):return subprocess.check_output([str(x) for x in args],text=True).strip()

def compose(c,*args,**kw):
 return run(docker(c)+['compose','--project-name',c['project'],'--env-file',str(Path(c['host'])/'config/compose.env'),'-f',str(Path(c['host'])/'config/nas.yml')]+list(args),**kw)

def inventory(c):
 ids=output(docker(c)+['ps','-aq','--filter','label=com.docker.compose.project='+c['project']]).split()
 if not ids:return []
 rows=json.loads(output(docker(c)+['inspect']+ids))
 return [{'name':r['Name'].lstrip('/'),'service':r['Config']['Labels'].get('com.docker.compose.service'),'state':r['State']['Status'],'health':r['State'].get('Health',{}).get('Status','unknown'),'exit_code':r['State'].get('ExitCode'),'oom':r['State'].get('OOMKilled',False)} for r in rows]

def wait_services(c,services,timeout=180):
 deadline=time.monotonic()+timeout
 while time.monotonic()<deadline:
  inv={x['service']:x for x in inventory(c)}
  failed=[s for s in services if s in inv and inv[s]['state'] in ('exited','dead')]
  if failed:raise RuntimeError('Services exited: '+','.join(failed))
  if all(s in inv and inv[s]['state']=='running' and inv[s]['health']=='healthy' for s in services):return
  time.sleep(2)
 raise RuntimeError('Application readiness timeout: '+','.join(services))
