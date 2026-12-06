#!/usr/bin/env python3
"""Start one standalone network daemon, preserving identity; no application routes."""
import sys
sys.dont_write_bytecode=True
import argparse,fcntl,json,os,re,subprocess,time
from pathlib import Path
D=['/usr/bin/docker','--host','unix:///var/run/docker.sock']

def environment(path):
 result={}
 for line in Path(path).read_text().splitlines():
  if not line.strip() or line.lstrip().startswith('#'):continue
  key,sep,value=line.partition('=')
  if not sep or not re.fullmatch('[A-Z_]+',key) or key in result:raise RuntimeError('Invalid or duplicate environment entry')
  if any(ch in value for ch in '\r\n$\"\''):raise RuntimeError('Unsupported environment value')
  result[key]=value
 if not re.fullmatch(r'[^\s]+@sha256:[0-9a-f]{64}',result.get('TAILSCALE_IMAGE','')):raise RuntimeError('A digest-pinned image is required')
 for key in ('TAILSCALE_STATE','TAILSCALE_SOCKET_DIR'):
  path=Path(result.get(key,''))
  if not path.is_absolute() or len(path.parts)<3 or path.is_symlink() or '..' in path.parts:raise RuntimeError('Dedicated absolute directory required: '+key)
  if key=='TAILSCALE_SOCKET_DIR':path.mkdir(mode=0o700,parents=True,exist_ok=True)
  if not path.is_dir():raise RuntimeError('Existing directory required: '+key)
 if Path(result['TAILSCALE_STATE']).resolve()==Path(result['TAILSCALE_SOCKET_DIR']).resolve():raise RuntimeError('State and socket directories must differ')
 return result

def wait_status(query,timeout=60):
 deadline=time.monotonic()+timeout
 while time.monotonic()<deadline:
  try:row=query()
  except (ValueError,OSError,subprocess.SubprocessError):row={}
  if row.get('BackendState') in ('NeedsLogin','NeedsMachineAuth'):
   raise RuntimeError('Device authorization required; run tailscale login inside this container and rerun startup')
  identity=row.get('Self') or {}
  if row.get('BackendState')=='Running' and identity.get('DNSName') and identity.get('TailscaleIPs'):
   return {'state':'ready','dns':identity['DNSName'].rstrip('.'),'ips':identity['TailscaleIPs']}
  time.sleep(.5)
 raise RuntimeError('Tailscale connection readiness timed out')

def start(envfile,timeout=60):
 values=environment(envfile)
 if not Path('/dev/net/tun').is_char_device():raise RuntimeError('TUN device unavailable')
 subprocess.run(D+['info','--format','{{.ServerVersion}}'],capture_output=True,check=True,timeout=10)
 compose=D+['compose','--project-name','garden-zero-access','--env-file',str(Path(envfile).resolve()),'-f',str(Path(__file__).with_name('compose.yml'))]
 with open(Path(values['TAILSCALE_STATE'])/'.startup.lock','a') as guard:
  fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
  ids=subprocess.check_output(D+['ps','-q'],text=True,timeout=10).split()
  rows=json.loads(subprocess.check_output(D+['inspect',*ids],text=True,timeout=10)) if ids else []
  for row in rows:
   if any(Path(m.get('Source','/')).resolve()==Path(values['TAILSCALE_STATE']).resolve() for m in row.get('Mounts',[])):
    labels=row.get('Config',{}).get('Labels',{})
    if labels.get('com.docker.compose.project')!='garden-zero-access' or labels.get('com.docker.compose.service')!='tailscale':raise RuntimeError('Identity state is already used by another running container')
  subprocess.run(compose+['up','-d','--no-build','--pull','never','tailscale'],check=True)
  ids=subprocess.check_output(compose+['ps','-q','tailscale'],text=True,timeout=10).split()
  if len(ids)!=1:raise RuntimeError('Expected exactly one standalone daemon')
  def query():return json.loads(subprocess.check_output(D+['exec',ids[0],'tailscale','status','--json'],text=True,stderr=subprocess.DEVNULL,timeout=5))
  result=wait_status(query,timeout)
  state=Path(values['TAILSCALE_STATE'])/'tailscaled.state'
  if not state.is_file() or state.stat().st_size==0:raise RuntimeError('Connected identity is not persisted; refusing to report startup success')
  return result

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--env-file',required=True);p.add_argument('--timeout',type=int,default=60);a=p.parse_args()
 try:
  if not 1<=a.timeout<=300:raise RuntimeError('Timeout must be between 1 and 300 seconds')
  print(json.dumps(start(a.env_file,a.timeout)))
 except (RuntimeError,OSError,subprocess.SubprocessError) as error:raise SystemExit('Standalone network startup failed: '+str(error))
