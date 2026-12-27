"""Application capabilities above container lifecycle; authenticated host-only metrics."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import datetime,json,re,subprocess,time,threading
from nas_registry import APPS,MODULE_POLICY,MODULES

def module_running(v):return any(x['state'] in ('running','restarting','paused') for x in v.get('containers',[]))
def snapshot(c,modules,desired):
 from nas_registry import MODULES
 from nas_remote import settings,endpoints
 public=endpoints(c) if settings(c)['provider']=='external' else {}
 result={}
 for key,app in APPS.items():
  primary=[modules.get(m,{'state':'unavailable'}) for m in app['primary']]
  active=any(module_running(v) for v in primary)
  state='ready' if all(v['state']=='ready' for v in primary) else 'stopped' if all(v['state']=='stopped' for v in primary) else 'partial' if any(v['state']=='ready' for v in primary) else 'starting' if active else 'unavailable'
  entry={k:v for k,v in app.items() if k not in ('modules','primary','features')};entry.update(id=key,state=state,running=active,services=sum((MODULES[m] for m in app['modules']),[]),features=[],log_sources=[{'id':service,'name':{'immich-server':'相册服务','immich-machine-learning':'智能检索','database':'共享 PostgreSQL','cache':'缓存','files':'网页浏览','smb':'网络挂载','syncthing':'同步服务','joplin':'Joplin 同步服务','git':'Git 服务','meta':'零号庭院管理','authentik-server':'统一登录','authentik-worker':'身份后台任务','cloud-gateway':'网盘连接'}.get(service,service)} for module in app['modules'] for service in MODULES[module]])
  if app.get('public_origin_key') and public.get(app['public_origin_key']):entry['public_url']=public[app['public_origin_key']]+'/'
  entry['storage']={'data':bool(app.get('data_paths')) and not app.get('data_read_only',False),'database':bool(app.get('database'))}
  if app.get('log_order'):entry['log_sources'].sort(key=lambda s:app['log_order'].index(s['id']) if s['id'] in app['log_order'] else len(app['log_order']))
  for feature in app.get('features',[]):
   m=feature['module'];v=modules.get(m,{'state':'unavailable'});needs_parent=feature.get('requires_parent',False)
   entry['features'].append({k:value for k,value in feature.items() if k not in ('module','requires_parent')}|{'enabled':desired.get(feature['preference'],True) if feature.get('preference') else module_running(v),'active':module_running(v),'effective':v['state']=='ready' and module_running(v) and (not needs_parent or state=='ready'),'available':not needs_parent or state=='ready','state':v['state'],'hint':'先开启所属应用；保留上次设置' if needs_parent and state!='ready' else '功能已就绪' if v['state']=='ready' else '已关闭' if v['state']=='stopped' else '就绪待确认'})
  result[key]=entry
 return result

def power(c,key,enabled):
 from nas_lifecycle import start,stop
 if key not in APPS or not isinstance(enabled,bool):raise RuntimeError('Invalid application control')
 app=APPS[key]
 if app.get('protected'):raise RuntimeError('基础服务由主机维护')
 for module in app['primary']:(start if enabled else stop)(c,module)

def feature(c,key,name,enabled):
 from nas_lifecycle import start,stop
 from nas_commands import inventory
 if key not in APPS or not isinstance(enabled,bool):raise RuntimeError('Invalid application feature')
 item=next((f for f in APPS[key].get('features',[]) if f['id']==name),None)
 if item is None:raise RuntimeError('Unknown application feature')
 if enabled and item.get('requires_parent'):
  active={r['service']:r for r in inventory(c)}
  required=[service for module in APPS[key]['primary'] for service in MODULES[module]]
  if APPS[key].get('database'):required += [service for module,spec in MODULE_POLICY.items() if spec.get('database_provider') for service in MODULES[module]]
  if not all(active.get(s,{}).get('state')=='running' and active[s]['health']=='healthy' for s in required):raise RuntimeError('请先开启所属应用，再启用此功能')
 (start if enabled else stop)(c,item['module'])

_CACHE={};_LOCK=threading.Lock()
def system_snapshot(c):
 from nas_runtime import docker
 from nas_commands import output
 from nas_registry import MODULES
 with _LOCK:
  key=(tuple(docker(c)),c['project'],c.get('host'))
  if _CACHE.get('key')==key and time.monotonic()-_CACHE.get('time',-100)<5:return _CACHE['value']
  ids=output(docker(c)+['ps','-aq','--filter','label=com.docker.compose.project='+c['project']]).split()
  inspected=json.loads(output(docker(c)+['inspect']+ids)) if ids else []
  running=[r['Id'] for r in inspected if r['State']['Running']];samples={};stats_error=False
  if running:
   try:
    raw=subprocess.check_output(docker(c)+['stats','--no-stream','--format','{{json .}}']+running,text=True,timeout=20)
    samples={r['ID']:r for line in raw.splitlines() if (r:=json.loads(line))}
   except (subprocess.SubprocessError,ValueError):stats_error=True
  def bytes_value(value):
   m=re.fullmatch(r'([0-9.]+)\s*([kMGT]?i?B)',value.strip())
   return round(float(m[1])*{'B':1,'kB':1000,'MB':1000**2,'GB':1000**3,'TB':1000**4,'KiB':1024,'MiB':1024**2,'GiB':1024**3,'TiB':1024**4}[m[2]]) if m else None
  owner={service:(key,app['name']) for key,app in APPS.items() for module in app['modules'] for service in MODULES[module]}
  now=datetime.datetime.now(datetime.timezone.utc);rows=[]
  for r in inspected:
   service=r['Config']['Labels'].get('com.docker.compose.service','unknown');app,name=owner.get(service,('unknown','未归属'))
   sample=next((v for k,v in samples.items() if r['Id'].startswith(k)),{}) if r['State']['Running'] else {}
   memory=sample.get('MemUsage','').split('/')
   try:uptime=max(0,int((now-datetime.datetime.fromisoformat(r['State']['StartedAt'].replace('Z','+00:00'))).total_seconds())) if r['State']['Running'] else None
   except ValueError:uptime=None
   rows.append({'name':r['Name'].lstrip('/'),'service':service,'app':app,'application':name,'state':r['State']['Status'],'health':r['State'].get('Health',{}).get('Status','unknown'),'started_at':r['State']['StartedAt'],'uptime_seconds':uptime,'cpu_percent':float(sample['CPUPerc'].rstrip('%')) if sample.get('CPUPerc') else None,'memory_bytes':bytes_value(memory[0]) if len(memory)==2 else None,'memory_limit_bytes':bytes_value(memory[1]) if len(memory)==2 else None,'pids':sample.get('PIDs'),'network_io':sample.get('NetIO'),'block_io':sample.get('BlockIO'),'image':r['Config']['Image'],'restart_count':r.get('RestartCount',0),'mounts':[{'source':m.get('Source',m.get('Name','')),'target':m['Destination'],'read_only':not m.get('RW',False),'type':m['Type']} for m in r.get('Mounts',[])],'ports':[{'container':port,'address':binding['HostIp'],'port':binding['HostPort']} for port,bindings in r['NetworkSettings'].get('Ports',{}).items() for binding in bindings or []]})
  result={'sampled_at':now.isoformat(),'stats_available':not stats_error,'containers':sorted(rows,key=lambda r:(r['application'],r['service'])),'scope':'仅 NAS 项目；CPU 可超过 100%（多核），内存为 Docker 即时工作集统计，停止或采样失败时显示未知。'}
  _CACHE.update(key=key,time=time.monotonic(),value=result);return result

from nas_log_redaction import clean_log

def log_text(c,key,container=False):
 from nas_runtime import docker
 from nas_commands import output
 from nas_registry import MODULES
 if container:
  if key not in sum(MODULES.values(),[]):raise RuntimeError('Unknown NAS container service')
  services=[key]
 else:
  if key not in APPS:raise RuntimeError('Unknown application')
  services=sum((MODULES[m] for m in APPS[key]['modules']),[])
 # No environment, inspect credentials or arbitrary commands in this endpoint.
 return clean_log(output(docker(c)+['compose','--project-name',c['project'],'--env-file',c['host']+'/config/compose.env','-f',c['host']+'/config/nas.yml','logs','--no-color','--tail','100']+services))[-64000:]


from nas_registry import backup_services
