#!/usr/bin/env python3
"""NAS host controller: explicit local Docker endpoint and allowlisted operations."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import argparse,contextlib,datetime,fcntl,hashlib,hmac,http.client,http.server,json,os,shutil,socket,socketserver,subprocess,sys,tarfile,tempfile,threading,time,urllib.request
from pathlib import Path
from nas_runtime import database_parent
from nas_policy import backup_due,backup_summary,mirror_due
from nas_paths import config_path
CONFIG=None  # Optional compatibility override; otherwise resolve at invocation.
from nas_runtime import docker, DOCKER  # DOCKER retained only for legacy manual tools.
from nas_registry import MODULES, BUSINESS, MODULE_POLICY, service_policy
from nas_runtime import context, runtime_dir, control_dir, systemctl, unit, user_mode
LOCK_ROOT=None  # Optional test/legacy override; normal locks use explicit instance context.
def cfg():
 from nas_configuration import cfg as load
 return load(CONFIG)

from nas_commands import run
from nas_commands import output
from nas_commands import compose
from nas_state import audit
def lock(shared=False,blocking=False,timeout=0,*,c=None):
 from nas_operations import lock as acquire
 return acquire(shared=shared,blocking=blocking,timeout=timeout,root=LOCK_ROOT,c=c)

def application_lock(app,operation,shared=False,*,c=None):
 from nas_operations import application_lock as acquire
 return acquire(app,operation,shared=shared,root=LOCK_ROOT,c=c)

def resource_lock(app,operation,shared=False,busy_message='此功能正在执行其他操作，请稍后重试',*,c=None):
 from nas_operations import resource_lock as acquire
 return acquire(app,operation,shared=shared,busy_message=busy_message,root=LOCK_ROOT,c=c)

def application_operations(*,c=None):
 from nas_operations import application_operations as snapshot
 return snapshot(root=LOCK_ROOT,c=c)

def database_lock(*,c=None):
 from nas_operations import database_lock as acquire
 return acquire(root=LOCK_ROOT,c=c)

from nas_volume import volume

from nas_volume import mounted

from nas_volume import verify_mount

from nas_lifecycle import mount

from nas_commands import inventory

from nas_commands import wait_services

from nas_state import desired_state

from nas_state import remember

from nas_state import _remember

from nas_state import autostart


from nas_lifecycle import start

from nas_lifecycle import stop

from nas_lifecycle import unmount

def status(c):
 result={'project':c['project'],'modules':{},'disk':{},'desired_modules':autostart(c),'autostart':autostart(c)}
 try:
  rows=inventory(c);result['docker']='ready'
  for m,services in MODULES.items():
   selected=[x for x in rows if x['service'] in services]
   state='stopped' if not selected or all(x['state']=='exited' for x in selected) else 'ready' if len(selected)==len(services) and all(x['state']=='running' and x['health']=='healthy' for x in selected) else 'starting' if all(x['state']=='running' for x in selected) else 'fault'
   if m=='ml' and not c['ml_enabled']:state='pending_memory'
   result['modules'][m]={'state':state,'service_ready':state=='ready','containers':selected,'services':services}
 except Exception:result['docker']='unavailable'
 try:
  ids=output(docker(c)+['ps','-aq','--filter','label=com.docker.compose.project='+c['project']]).split()
  inspected=json.loads(output(docker(c)+['inspect']+ids)) if ids else []
  from nas_access import snapshot
  result['data_access']=snapshot(c,inspected)
 except Exception as error:result['data_access']={'state':'unavailable','rules':[],'mounts':[],'errors':[str(error)]}

 for name,key in [('ssd','data'),('backup','host'),('database','mount')]:
  try:
   if name=='database':verify_mount(c)
   if name=='ssd' and c.get('data_storage',{}).get('driver') in ('btrfs','btrfs-path','directory'):
    from nas_storage import verify
    verify(c)
   d=shutil.disk_usage(c[key]);result['disk'][name]={'total':d.total,'free':d.free,'used':d.used}
   if name=='backup':
    from nas_capacity import runtime_disk
    result['disk'][name]=runtime_disk(c) or result['disk'][name]
   if name=='database':result['disk'][name]['storage_kind']='directory' if user_mode(c) else 'image'
  except Exception:result['disk'][name]={'state':'unavailable'}
 try:
  if user_mode(c):raise OSError('Directory-backed database has no image allocation')
  p=Path(c['image'])
  st=p.stat();result['disk']['image']={'logical':st.st_size,'allocated':st.st_blocks*512,'location':c.get('database_location','unknown'),'backing_free':shutil.disk_usage(p.parent).free}
 except OSError:pass
 from nas_storage_metrics import groups,database_usage
 result['storage_groups']=groups(c,result['disk'])
 result['database_usage']=database_usage(c,inspected if 'inspected' in locals() else [])
 from nas_resources import snapshot as resource_snapshot
 result['resources']=resource_snapshot(c['project'],inspected if 'inspected' in locals() else None,c=c)
 result['recovery']=read_state(c,'container-recovery.json',{'services':{}})
 from nas_ports import advertised as host_ports
 result['ports']=host_ports(c)
 result['sso']={'enabled':bool(c.get('sso',{}).get('enabled'))}
 result['joplin']=read_state(c,'joplin-account.json',{'state':'not_configured'})
 result['operations']=application_operations(c=c)
 result['storage_blocked']=(Path(c['host'])/'state/deployment-blocked').exists()
 result['backup']=backup_summary(c,read_state(c,'backup.json',{'state':'not_run'}),datetime.datetime.now(),read_state(c,'schedules.json',{'backup':True}).get('backup',True))
 try:result['backup']['same_disk_as_database']=os.stat(database_parent(c)).st_dev==os.stat(c['backup_root']).st_dev
 except OSError:result['backup']['same_disk_as_database']=None
 result['backup']['external_mirror_configured']=bool(c.get('hdd_root'))
 result['observation']=read_state(c,'soak.json',{'state':'not_run'})
 result['schedules']=read_state(c,'schedules.json',{'backup':True,'cloud':True})
 from nas_cloud import summary
 accounts=summary(c)
 from nas_backup_control import status as backup_control_status
 result['backup_control']=backup_control_status(c)
 result['cloud']={'state':('configured' if all(a['state']=='ready' for a in accounts) else 'login_required') if accounts else 'configured' if c.get('cloud_repository') else 'not_configured','accounts':accounts,'prepared':bool(c.get('cloud_bridge_prepared')),'last':read_state(c,'cloud-backup.json',{}),'continuous':read_state(c,'cloud-snapshot.json',{}),'online':read_state(c,'cloud-online.json',{})}
 from nas_native_config import availability
 result['cloud']['capability']=availability(c)
 hdd_last=read_state(c,'hdd-backup.json',{})
 from nas_backup_history import history,disk,unified
 result['backup_history']=unified(c,hdd_last)
 result['hdd']={'disk':disk(c),'history':history(c,hdd_last),'state':hdd_last.get('state','configured') if c.get('hdd_root') else 'not_connected','mode':c.get('hdd_mode'),'path':c.get('hdd_root'),'last':hdd_last}
 try:
  from nas_git import summary as git_summary
  result['git']={**git_summary(c),'repositories':[p.name for p in (Path(c['data'])/'git').glob('*.git') if p.is_dir() and not p.is_symlink()]}
 except OSError:result['git']={'state':'storage_unavailable','repositories':[]}
 result['syncthing']={'state':'unavailable'}
 try:
  import xml.etree.ElementTree as ET
  syn=ET.parse(Path(c['host'])/'state/syncthing/config.xml').getroot()
  folders=syn.findall('folder');devices=syn.findall('device')
  result['syncthing']={'state':'awaiting_folder' if not folders else 'awaiting_pairing' if len(devices)<2 else 'configured','folder_count':len(folders),'device_count':len(devices)}
  if result['modules'].get('syncthing',{}).get('state')=='ready' and result['syncthing']['state']!='configured':result['modules']['syncthing']['state']='pairing_required'
 except (OSError,ET.ParseError):pass
 if c.get('file_access',{}).get('mode')=='full_sync':
  try:
   from nas_sync import summary
   result['syncthing']=summary(c)
  except Exception as e:result['syncthing']={'state':'unavailable','error':str(e)}
 result['file_access']={'mode':c.get('file_access',{}).get('mode','unconfigured')}
 from nas_remote import network_status
 result['remote']=network_status(c)
 from nas_apps import snapshot as application_snapshot
 result['apps']=application_snapshot(c,result['modules'],desired_state(c))
 return result


from nas_state import read_state

from nas_cold_backup import db_signature

from nas_cold_backup import data_tree

from nas_cold_backup import backup

from nas_cold_backup import _capture_backup

from nas_cold_backup import backup_with_mirror

from nas_cold_backup import _backup_with_mirror

def logs(c,module):
 if module not in MODULES:raise RuntimeError('Unknown module')
 return subprocess.check_output(docker(c)+['compose','--project-name',c['project'],'--env-file',str(Path(c['host'])/'config/compose.env'),'-f',str(Path(c['host'])/'config/nas.yml'),'logs','--no-color','--tail','80']+MODULES[module],text=True,stderr=subprocess.STDOUT)[-24000:]

def action(c,data):
 operation=data.get('action');module=data.get('module')
 if operation=='app-intelligence':
  from nas_intelligence import action as intelligence_action
  return intelligence_action(c,data)
 elif operation=='app-upgrade':
  from nas_updates import action as upgrade_action
  return upgrade_action(c,data)
 elif operation=='app-account':
  from nas_accounts import action as account_action
  return account_action(c,data)
 elif operation in ('git-key-add','git-key-remove'):
  from nas_git import change
  return change(c,operation,data.get('key') if operation=='git-key-add' else data.get('fingerprint'))
 elif operation in ('sync-pair','sync-pause','sync-unpair','sync-restore-copy'):
  if c.get('file_access',{}).get('mode')!='full_sync':raise RuntimeError('同步空间未配置')
  with lock(c=c):
   from nas_sync import pair,pause,unpair,restore_copy
   if operation=='sync-pair':identity=pair(c,data.get('device'),data.get('name','Mac'));audit(c,'sync-pair',{'device':identity})
   elif operation=='sync-unpair':identity=unpair(c,data.get('device'));audit(c,'sync-unpair',{'device':identity})
   elif operation=='sync-restore-copy':
    from nas_access import authorize_restore
    authorize_restore(c)
    result=restore_copy(c,data.get('path'),data.get('version'));audit(c,'sync-restore-copy',result);return result
   else:pause(c,data.get('paused'));audit(c,'sync-pause',{'paused':data.get('paused')})
 elif operation=='builtin-power':
  from nas_builtin import power
  return power(c,data.get('capability'),data.get('enabled'))
 elif operation in ('app-power','app-feature'):
  from nas_apps import power,feature,APPS
  app=data.get('app');enabled=data.get('enabled');name=data.get('feature')
  if app not in APPS or not isinstance(enabled,bool):raise RuntimeError('Invalid application operation')
  if operation=='app-feature' and not any(item['id']==name for item in APPS[app].get('features',[])):raise RuntimeError('Unknown application feature')
  with application_lock(app,{'action':operation,'enabled':enabled,'feature':name if operation=='app-feature' else None}, c=c):
   if operation=='app-power':power(c,app,enabled)
   else:feature(c,app,name,enabled)
 elif operation=='backup-settings':
  raise RuntimeError('在线备份不再配置停写时间')
 elif operation=='backup-cancel':
  from nas_backup_control import cancel,status as backup_status
  if backup_status(c)['operation'].get('kind')!='cloud':raise RuntimeError('网页仅可中断网盘备份任务')
  return cancel(c,data.get('job'))
 elif operation in ('cloud-auto','cloud-delete'):
  from nas_cloud import action as cloud_action
  return cloud_action(c,data)
 elif operation in ('cloud-authorize','cloud-authorize-poll','cloud-authorize-cancel','cloud-verify','cloud-delete','cloud-backup'):
  from nas_cloud import action as cloud_action
  with lock(shared=operation in ('cloud-authorize','cloud-authorize-poll','cloud-authorize-cancel'), c=c):return cloud_action(c,data)
 elif operation=='enable-all':
  with lock(c=c):start(c,'all',enable_all=True)
 elif operation in ('start','stop','restart'):
  if module not in MODULES and module not in ('all','business'):raise RuntimeError('Invalid module')
  if operation in ('stop','restart') and module in ('cloud','meta','postgres','identity','all'):raise RuntimeError('管理与远程连接由主机维护，不能在网页中关闭')
  if operation=='restart' and module in ('cloud','meta','postgres','identity','all','business'):raise RuntimeError('Restart this infrastructure module through the host CLI')
  with lock(c=c):
   if operation in ('stop','restart'):stop(c,module)
   if operation in ('start','restart'):start(c,module)
 elif operation in ('backup','hdd-backup'):
  raise RuntimeError('磁盘备份仅可通过宿主脚本执行')
 elif operation=='schedule':
  task=data.get('task');enabled=data.get('enabled')
  if task not in ('backup','cloud') or not isinstance(enabled,bool):raise RuntimeError('Invalid schedule')
  with lock(c=c):
   schedules=read_state(c,'schedules.json',{'backup':True,'cloud':True});schedules[task]=enabled
   (Path(c['host'])/'state/schedules.json').write_text(json.dumps(schedules))
 else:raise RuntimeError('Operation not allowed')

class Agent(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,code,data):
  b=json.dumps(data,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def authorized(self):
  c=cfg();token=(Path(c['host'])/'secrets/agent-token').read_text().strip()
  return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+token)
 def do_GET(self):
  if not self.authorized():return self.reply(401,{'error':'unauthorized'})
  try:
   if self.path=='/status':return self.reply(200,status(cfg()))
   if self.path=='/file-access':
    from nas_builtin import snapshot
    return self.reply(200,snapshot(cfg()))
   if self.path=='/system':
    from nas_apps import system_snapshot
    return self.reply(200,system_snapshot(cfg()))
   for prefix,container in [('/app-logs/',False),('/container-logs/',True)]:
    if self.path.startswith(prefix):
     from nas_apps import log_text
     return self.reply(200,{'logs':log_text(cfg(),self.path[len(prefix):],container)})
   if self.path=='/sync/history':
    from nas_sync import history
    return self.reply(200,history(cfg()))
   if self.path.startswith('/logs/') and self.path[6:] in MODULES:return self.reply(200,{'logs':logs(cfg(),self.path[6:])})
   self.reply(404,{'error':'not found'})
  except Exception as e:self.reply(503,{'error':str(e)})
 def do_POST(self):
  if not self.authorized():return self.reply(401,{'error':'unauthorized'})
  if self.path!='/action':return self.reply(404,{'error':'not found'})
  try:
   size=int(self.headers.get('Content-Length','0'))
   if size<1 or size>4096:raise RuntimeError('Invalid request size')
   data=json.loads(self.rfile.read(size));result=action(cfg(),data);self.reply(200,{'ok':True,**(result or {})})
  except Exception as e:self.reply(400,{'error':str(e)})
class UnixServer(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):daemon_threads=True

def monitor_storage(c):
 if user_mode(c):
  from nas_recovery import enabled
  # A failed verification must not suppress monitoring of an active instance.
  if enabled(c):return True
 return mounted(c)

def runtime_storage_check(c):
 volume(c)
 verify_mount(c)
 options=output(['findmnt','-n','-o','OPTIONS','--target',c['mount']]).split(',')
 if 'ro' in options or 'emergency_ro' in options:raise RuntimeError('Database filesystem became read-only')
 if not user_mode(c):return
 from nas_recovery import enabled
 try:
  if not enabled(c):return
 except subprocess.TimeoutExpired as error:
  audit(c,'storage-check-deferred',str(error));return
 from nas_namespace import DaemonUnavailable
 from nas_user_guard import check
 try:
  try:rows=inventory(c)
  except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as error:
   raise DaemonUnavailable('Docker inventory is unavailable') from error
  if not any(row['service']=='database' for row in rows):return
  fault=check(c)
 except DaemonUnavailable as error:
  # Keep the log cursor unchanged. The Docker event reconciler retries on reconnect.
  audit(c,'storage-check-deferred',str(error))
  return
 if fault:raise RuntimeError(fault)

def scheduler():
 last_backup_attempt=0
 last_mirror_attempt=0
 last_cloud_attempt=0
 while True:
  try:
   c=cfg()
   now=datetime.datetime.now();last=read_state(c,'backup.json',{})
   # Do not silently keep writing after the SSD disappears or ext4 aborts its journal.
   if monitor_storage(c):
    try:
     runtime_storage_check(c)
    except Exception as error:
     (Path(c['host'])/'state/deployment-blocked').write_text('Runtime storage failure: '+str(error)+'\n')
     audit(c,'storage-guard',str(error))
     with lock(c=c):
      if user_mode(c):
       from nas_recovery import quarantine
       quarantine(c,str(error))
      else:stop(c,'business',remember_selection=False)
   if mounted(c) and (shutil.disk_usage(c['data']).free<c['critical_outer_free'] or shutil.disk_usage(database_parent(c)).free<c.get('critical_image_outer_free',c['critical_outer_free']) or shutil.disk_usage(c['mount']).free<1024**3):
    with lock(c=c):stop(c,'business',remember_selection=False);audit(c,'capacity-guard','business stopped; image remains mounted')
  except Exception as error:
   try:audit(c,'scheduler-error',str(error))
   except Exception:pass
  time.sleep(30)

def main():
 from nas_registry import validate
 validate()
 parser=argparse.ArgumentParser();parser.add_argument('command',choices=['start','stop','status','mount','unmount','backup','disk-backup','agent','logs','shutdown','wait-ready']);parser.add_argument('module',nargs='?',default='all');parser.add_argument('--purge-history',action='store_true');a=parser.parse_args();c=cfg()
 if a.purge_history and a.command not in ('backup','disk-backup'):raise RuntimeError('--purge-history only applies to backup')
 if a.command=='agent':
  directory=control_dir(c);directory.mkdir(mode=0o700,parents=True,exist_ok=True);path=str(directory/'control.sock')
  if Path(path).exists():Path(path).unlink()
  with UnixServer(path,Agent) as server:
   os.chmod(path,0o660);threading.Thread(target=scheduler,daemon=True).start()
   from nas_recovery import serve as recovery_serve
   threading.Thread(target=recovery_serve,daemon=True).start()
   from nas_cloud_scheduler import serve as continuous_serve
   threading.Thread(target=continuous_serve,daemon=True).start();server.serve_forever()
 elif a.command=='wait-ready':
  from nas_ready import wait_meta_ready
  modules=autostart(c) if a.module=='all' else [a.module]
  if a.module=='all' and not c['ml_enabled']:modules=[m for m in modules if m!='ml']
  wait_meta_ready(c,modules)
 elif a.command=='status':print(json.dumps(status(c),ensure_ascii=False,indent=2))
 elif a.command=='logs':print(logs(c,a.module))
 else:
  full_stop=a.command=='shutdown' or (a.command=='stop' and a.module=='all')
  if full_stop:
   from nas_recovery_state import pause
   pause(c)
   from nas_backup_control import status as backup_status,cancel
   current=backup_status(c)['operation']
   if current.get('kind')=='cloud' and current.get('state') in ('running','cancelling'):
    try:cancel(c,current['id'])
    except RuntimeError:pass
  with lock(blocking=full_stop, c=c):
   if a.command=='shutdown':stop(c,'all',remember_selection=False)
   elif a.command in ('backup','disk-backup'):
    if a.command=='disk-backup' and not c.get('hdd_root'):raise RuntimeError('Disk backup target is not configured')
    backup_with_mirror(c,purge_history=a.purge_history)
   elif a.command in ('start','stop'):globals()[a.command](c,a.module)
   else:globals()[a.command](c)
if __name__=='__main__':
 try:main()
 except Exception as e:print('NAS ERROR: '+str(e),file=sys.stderr);sys.exit(1)
