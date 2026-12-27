#!/usr/bin/env python3
"""Resume deployment after safe initialization, keeping remote authorization explicit."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import argparse,importlib.util,json,os,subprocess,sys,time,urllib.request,datetime
from pathlib import Path
from nas_ports import local as local_endpoint
from nas_configuration import cfg
from nas_volume import volume
from nas_commands import inventory
from nas_operations import lock
from nas_runtime import docker
from nas_runtime import user_mode, identity, verify_daemon, systemctl, unit, unit_names

def module(name):
 p=Path(__file__).with_name(name+'.py');spec=importlib.util.spec_from_file_location(name.replace('-','_'),p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def account(c):
 op=urllib.request.build_opener(urllib.request.ProxyHandler({}));base=local_endpoint(c,'immich','/api')
 def req(path,data=None):
  r=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
  with op.open(r,timeout=30) as response:return json.load(response)
 if req('/server/config')['isInitialized']:return 'existing_account_preserved'
 password=(Path(c['host'])/'secrets/admin-password.txt').read_text().strip()
 req('/auth/admin-sign-up',{'email':'admin@nas.local','name':'NAS Admin','password':password})
 return 'admin_initialized_with_local_credential'

def check_ports(c):
 import socket
 from nas_ports import configured,SERVICES,TCP
 ids=subprocess.check_output(docker(c)+['ps','-q'],text=True).split()
 infos=json.loads(subprocess.check_output(docker(c)+['inspect']+ids,text=True)) if ids else []
 listeners=c.get('network_listeners',{})
 for key,port in configured(c).items():
  addresses=[listeners.get('tcp_ipv4','127.0.0.1'),listeners.get('tcp_ipv6','::1')] if key in TCP else ['127.0.0.1']
  owned=False
  for row in infos:
   for binds in (row['NetworkSettings'].get('Ports') or {}).values():
    for bind in binds or []:
     if bind['HostPort']==str(port):
      labels=row['Config'].get('Labels') or {}
      if labels.get('com.docker.compose.project')!=c['project'] or labels.get('com.docker.compose.service')!=SERVICES[key] or bind['HostIp'] not in addresses:raise RuntimeError('Host port belongs to another service/interface: '+str(port))
      owned=True
  if not owned:
   for address in addresses:
    with socket.socket(socket.AF_INET6 if ':' in address else socket.AF_INET) as stream:
     try:stream.bind((address,port))
     except OSError:raise RuntimeError('Host address/port unavailable: '+address+':'+str(port)) from None

def main():
 p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');p.add_argument('--apply',action='store_true');p.add_argument('--build',action='store_true');p.add_argument('--fetch',action='store_true');p.add_argument('--allow-host-update',action='store_true');p.add_argument('--start',action='store_true');p.add_argument('--register-login',action='store_true');a=p.parse_args()
 if a.check and a.apply:raise RuntimeError('--check and --apply are mutually exclusive')
 if not a.apply and any([a.build,a.fetch,a.start,a.register_login,a.allow_host_update]):raise RuntimeError('Mutating options require --apply; default mode is read-only')
 c=cfg()
 if user_mode(c):
  from nas_prerequisites import require
  require();identity(c);verify_daemon(c)
 elif os.geteuid()!=0:raise RuntimeError('Use bash deploy.sh for sudo and Docker mount namespace')
 from nas_updates import effective_locks,blocked_services
 if blocked_services(c):raise RuntimeError("Resolve the interrupted application upgrade before deploying")
 volume(c);check_ports(c)
 env=module('write-environment');services=module('prepare-services');installer=module('install-host')
 versions,missing=env.resolve(c);host_files=installer.review(installer.bundle(c));locks=effective_locks(c)
 if not a.apply:
  from nas_remote import settings
  print(json.dumps({'mode':'read_only','missing_images':missing,'host_files':host_files,'ingress':settings(c)['provider'],'external_authorization':'Existing identity preserved; authorization depends on the selected optional ingress adapter','physical_disk_format':False,'start_requested':False},indent=2));return
 report={'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'state':'running','start_requested':a.start,'steps':[]};state=Path(c['host'])/'state/deployment.json'
 try:
  with lock(c=c):
   if blocked_services(c):raise RuntimeError("Resolve the interrupted application upgrade before deploying")
   if a.build:
    for tag,directory in [('nas/web:1','web'),('nas/services:1','services')]:
     subprocess.run(docker(c)+['build','--pull=false','-t',tag,str(Path(c['root'])/directory)],check=True)
   for key in missing:
    if key in env.LOCAL:continue
    if not a.fetch:raise RuntimeError('Pinned image missing; --fetch required: '+key)
    subprocess.run(docker(c)+['pull',locks[key]['image']],check=True)
   if a.build:
    subprocess.run(docker(c)+['build','--pull=false','--build-arg','RCLONE_IMAGE='+locks['RCLONE_IMAGE']['image'],'--build-arg','RESTIC_IMAGE='+locks['RESTIC_IMAGE']['image'],'-f',str(Path(c['root'])/'services/cloud-backup.Dockerfile'),'-t',locks['CLOUD_BACKUP_IMAGE']['source'],str(Path(c['root'])/'services')],check=True)
   report['steps'].append({'environment':env.generate(c)})
   versions=json.loads((Path(c['host'])/'config/versions.json').read_text())
   if user_mode(c):
    from nas_user_storage import verify_container_paths
    verify_container_paths(c,versions['NAS_WEB_IMAGE']['image'])
   report['steps'].append({'services':services.prepare(c,versions)})
   from nas_native_config import enabled as native_enabled
   if native_enabled(c) and not c.get('cloud_bridge_prepared'):
    module('prepare-cloud').prepare(c);report['steps'].append({'cloud_gateway':'prepared_without_account'})
   if user_mode(c):
    from nas_user_compose import render
    (Path(c['host'])/'config/nas.yml').write_bytes(render(c))
   compose_source = Path(c['host'])/'config/nas.yml' if user_mode(c) else Path(c['root'])/'compose/nas.yml'
   subprocess.run(docker(c)+['compose','--project-name',c['project'],'--env-file',str(Path(c['host'])/'config/compose.env'),'-f',str(compose_source),'--profile','*','config','--quiet'],check=True)
   cmd=[sys.executable,str(Path(__file__).with_name('install-host.py')),'--apply']
   if a.allow_host_update:cmd.append('--allow-update')
   subprocess.run(cmd,check=True);report['steps'].append({'host_files':'installed'})
  if any(row['action']=='update' and row['path'].endswith(tuple(installer.TOOLS)) for row in host_files):
   subprocess.run(systemctl(c,'restart',unit(c,'agent')),check=True);report['steps'].append({'agent':'restarted_for_updated_tools'})
  if a.start:
   session_active=subprocess.run(systemctl(c,'is-active','--quiet',unit(c,'session')),stdout=subprocess.DEVNULL).returncode==0
   subprocess.run(systemctl(c,'enable',unit(c,'agent'),unit(c,'session'),unit(c,'soak').replace('.service','.timer')),check=True,stdout=subprocess.DEVNULL)
   subprocess.run(systemctl(c,'start',unit(c,'agent'),unit(c,'soak').replace('.service','.timer'),unit(c,'session')),check=True)
   if session_active and user_mode(c):
    # An active oneshot session does not rerun ExecStart after an update.
    from nas_lifecycle import start
    with lock(timeout=30, c=c):start(c,'all')
   report['steps'].append({'account':account(c) if any(r['service']=='immich-server' and r['state']=='running' for r in inventory(c)) else 'skipped_disabled_immich'})
  if a.start:
   from nas_native_config import enabled as native_enabled
   if native_enabled(c) and (not user_mode(c) or c.get('backup_capability_registered')):
    from nas_native import Manager
    with lock(timeout=30, c=c):report['steps'].append({'native_backup':Manager(c).prepare()})
    if c.get('cloud_bridge_prepared') and not (Path(c['host'])/'secrets/cloud-bridge-hardened.json').is_file():
     from nas_cloud import harden
     with lock(timeout=30, c=c):harden(c)
     report['steps'].append({'cloud_gateway':'hardened'})
  if a.register_login:
   if user_mode(c):raise RuntimeError('User-mode startup is managed by the user systemd manager')
   script=Path(c['root'])/'tools/host/register-startup.ps1';windows=subprocess.check_output(['wslpath','-w',str(script)],text=True).strip()
   windows_config=subprocess.check_output(['wslpath','-w',str(Path(c['host'])/'config/config.json')],text=True).strip()
   subprocess.run(['/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-NonInteractive','-File',windows,'-ConfigFile',windows_config,'-Distribution',os.environ.get('WSL_DISTRO_NAME','Ubuntu')],check=True)
   report['steps'].append({'windows_login':'registered_or_existing_verified'})
  report['state']='PASS';report['scope']='Current-host installation; fresh-host acceptance remains separate'
 except Exception as error:
  report['state']='FAIL';report['error']=str(error);raise
 finally:state.write_text(json.dumps(report,indent=2)+'\n')
 print('Deployment steps completed. Credentials and existing user content preserved. '+str(state))
if __name__=='__main__':
 try:main()
 except Exception as error:raise SystemExit('Deployment refused: '+str(error))
