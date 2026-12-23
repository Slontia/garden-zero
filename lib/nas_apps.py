"""Application capabilities above container lifecycle; authenticated host-only metrics."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import datetime,json,re,subprocess,time,threading
APPS={
 'immich':{'caches':{'machine_learning':{'default':'cache/ml','service':'immich-machine-learning','target':'/cache','environment':'NAS_ML_CACHE'}},'intelligence':{'adapter':'immich','cache':'machine_learning','feature':'intelligence','service':'immich-server','ml_service':'immich-machine-learning','endpoint':'immich','database':'immich','owner_binding':'immich_user_id'},'upgrade':{'images': {'IMMICH_SERVER_IMAGE': {'repository': 'ghcr.io/immich-app/immich-server', 'service': 'immich-server', 'prefix': 'v'}, 'IMMICH_ML_IMAGE': {'repository': 'ghcr.io/immich-app/immich-machine-learning', 'service': 'immich-machine-learning', 'prefix': 'v'}}, 'discovery': {'adapter': 'github-release', 'url': 'https://api.github.com/repos/immich-app/immich/releases/latest'}, 'release_url': 'https://github.com/immich-app/immich/releases'},'accounts':{'adapter':'immich_oidc','service':'immich-server','identity_service':'authentik-server','endpoint':'immich','database':'immich','provider':'immich','owner_binding':'immich_user_id'},'backup_state_paths':['state/app-intelligence/immich-generations.json','state/app-intelligence/immich.json','state/app-accounts/immich.json','state/app-accounts/provider-immich.json'],'public_origin_key':'immich','backup_primary_database':True,'backup_ignore_changes':['immich/'+folder+'/.immich' for folder in ('backups','encoded-video','library','profile','thumbs','upload')],'log_order':['immich-server','immich-machine-learning','database','cache'],'backup_writer_services':['immich-server'],'data_paths':['immich'],'database':'immich','database_user':'immich','name':'Immich 相册','icon':'photo','modules':['immich','ml'],'primary':['immich'],'description':'备份照片与视频，管理原件、缩略图与转码；可选智能检索和人脸识别。','purpose':'管理照片原件、上传、缩略图和转码；智能检索与人脸识别是相册的可选功能。','lifecycle':'关闭相册会同时停止它的所有功能。重新开启时恢复保存的功能设置。','features':[{'id':'intelligence','name':'智能检索与人脸识别','description':'按内容搜索照片，识别人脸；仅在相册运行时生效。','module':'ml','requires_parent':True}]},
 'files':{'details_adapter':'smb','data_paths':['.'],'data_read_only':True,'name':'网络共享','icon':'folder','modules':['smb'],'primary':['smb'],'description':'通过 SMB 只读挂载 NAS 文件；网页浏览请使用左侧文件页面。','purpose':'供 Finder 和资源管理器直接访问 NAS 文件。','lifecycle':'仅控制 SMB 网络共享，网页文件页面始终由管理平台提供。'},
 'shared':{'upgrade':{'images': {'SYNCTHING_IMAGE': {'repository': 'syncthing/syncthing', 'service': 'syncthing'}}, 'discovery': {'adapter': 'docker-tags', 'url': 'https://hub.docker.com/v2/repositories/syncthing/syncthing/tags?page_size=100'}, 'release_url': 'https://github.com/syncthing/syncthing/releases'},'details_adapter':'full_sync','data_owner':{'uid':1000,'gid':1000},'backup_state_paths':['state/syncthing/'+name for name in ('config.xml','cert.pem','key.pem','https-cert.pem','https-key.pem')],'data_paths':['shared'],'name':'共享同步盘','icon':'sync','modules':['syncthing'],'primary':['syncthing'],'description':'同步设备与 NAS 的共享文件；离线可读写，保留冲突副本和历史版本。','purpose':'在设备与 NAS 的共享空间之间同步文件。冲突保留双方副本，NAS 保留历史版本。','lifecycle':'应用开关控制整个同步服务；暂停共享只暂停文件同步，绑定关系和本地文件保留。'},
 'joplin':{'upgrade':{'images': {'JOPLIN_IMAGE': {'repository': 'joplin/server', 'service': 'joplin'}}, 'discovery': {'adapter': 'docker-tags', 'url': 'https://hub.docker.com/v2/repositories/joplin/server/tags?page_size=100'}, 'release_url': 'https://joplinapp.org/help/about/changelog/server/'},'sso_login_path':'login/sso-saml','client_instructions':'在 Joplin 客户端选择 Joplin Server，同步笔记与附件；网页入口用于账户管理。','details_adapter':'client_sync','data_owner':{'uid':1001,'gid':1001},'public_origin_key':'knowledge','backup_state_paths':['state/joplin-account.json'],'data_paths':['joplin'],'database':'joplin','database_user':'joplin','name':'Joplin 笔记','icon':'book','modules':['knowledge'],'primary':['knowledge'],'description':'用手机和电脑离线写笔记、日记与长文，联网后同步标签、图片和附件。','purpose':'Joplin 客户端负责写作；此服务提供私人同步与账户管理。','lifecycle':'关闭后客户端仍可离线编辑；恢复服务后打开客户端同步。手机后台或锁屏时同步可能中断。'},
 'git':{'user_data_owner':{'uid':1000,'gid':1000},'details_adapter':'git_ssh','git_ssh':{'service':'git'},'data_owner':{'uid':1000,'gid':1000},'backup_state_paths':['state/git'],'data_paths':['git'],'name':'Git 仓库','icon':'git','modules':['git'],'primary':['git'],'description':'通过授权 SSH 公钥推送、拉取 Git 仓库，保存项目版本。','purpose':'使用授权 SSH 公钥推送、拉取 Git 裸仓库；不提供交互式 shell。','lifecycle':'关闭后暂停推送和拉取，保留仓库。'},
 'platform':{'user_state_owners':[{'path':'state/authentik','uid':1000,'gid':1000}],'public_origin_key':'meta','backup_state_paths':['state/authentik','state/cloud-gateway/config.json']+[('state/'+name) for name in ('desired-modules.json','autostart.json','disabled.json','schedules.json','remote.json','shared-postgres.json','sso-accounts.json','identity-certificate.json','cloud-accounts.json','cloud-removed-accounts.json','backup-settings.json')],'backup_sqlite_paths':['state/cloud-gateway/data.db'],'database_activation_config':'authentik.env','backup_writer_modules':['identity'],'database':'platform_auth','database_user':'platform_auth','name':'零号庭院基础服务','icon':'server','modules':['meta','postgres','identity','cloud'],'primary':['meta','postgres','identity'],'description':'提供管理、私人远程访问与共享 PostgreSQL；各应用使用独立账户和数据库。','purpose':'提供管理、认证和安全的私人访问入口；管理容器只读挂载 data。','lifecycle':'由主机维护，避免关闭管理或远程连接导致失联。','protected':True}
}
def module_running(v):return any(x['state'] in ('running','restarting','paused') for x in v.get('containers',[]))
def snapshot(c,modules,desired):
 from nasctl import MODULES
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
   entry['features'].append({k:value for k,value in feature.items() if k not in ('module','requires_parent')}|{'enabled':desired.get('ml_preference',True) if m=='ml' else module_running(v),'active':module_running(v),'effective':v['state']=='ready' and module_running(v) and (not needs_parent or state=='ready'),'available':not needs_parent or state=='ready','state':v['state'],'hint':'先开启相册；保留上次设置' if needs_parent and state!='ready' else '功能已就绪' if v['state']=='ready' else '已关闭' if v['state']=='stopped' else '就绪待确认'})
  result[key]=entry
 return result

def power(c,key,enabled):
 from nasctl import start,stop
 if key not in APPS or not isinstance(enabled,bool):raise RuntimeError('Invalid application control')
 app=APPS[key]
 if app.get('protected'):raise RuntimeError('基础服务由主机维护')
 for module in app['primary']:(start if enabled else stop)(c,module)

def feature(c,key,name,enabled):
 from nasctl import start,stop,inventory
 if key not in APPS or not isinstance(enabled,bool):raise RuntimeError('Invalid application feature')
 item=next((f for f in APPS[key].get('features',[]) if f['id']==name),None)
 if item is None:raise RuntimeError('Unknown application feature')
 if enabled and item.get('requires_parent'):
  active={r['service']:r for r in inventory(c)}
  if not all(active.get(s,{}).get('state')=='running' and active[s]['health']=='healthy' for s in ('immich-server','database','cache')):raise RuntimeError('请先开启相册，再启用智能检索')
 (start if enabled else stop)(c,item['module'])

_CACHE={};_LOCK=threading.Lock()
def system_snapshot(c):
 from nasctl import DOCKER,output,MODULES
 with _LOCK:
  if time.monotonic()-_CACHE.get('time',-100)<5:return _CACHE['value']
  ids=output(DOCKER+['ps','-aq','--filter','label=com.docker.compose.project='+c['project']]).split()
  inspected=json.loads(output(DOCKER+['inspect']+ids)) if ids else []
  running=[r['Id'] for r in inspected if r['State']['Running']];samples={};stats_error=False
  if running:
   try:
    raw=subprocess.check_output(DOCKER+['stats','--no-stream','--format','{{json .}}']+running,text=True,timeout=20)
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
  _CACHE.update(time=time.monotonic(),value=result);return result

def clean_log(text):
 text=re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)','',text)
 text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
 text=re.sub(r'([?&](?:access_token|refresh_token|refresh_ui|id_token(?:_hint)?|client_secret|client_key|code|SAMLResponse|SAMLRequest)=)[^&\s\"<>]+',r'\1[redacted]',text,flags=re.I)
 text=re.sub(r'(/api/login_with_code/)[0-9]+',r'\1[redacted]',text)
 return ''.join(ch for ch in text if ch in '\n\t' or ord(ch)>=32)

def log_text(c,key,container=False):
 from nasctl import DOCKER,output,MODULES
 if container:
  if key not in sum(MODULES.values(),[]):raise RuntimeError('Unknown NAS container service')
  services=[key]
 else:
  if key not in APPS:raise RuntimeError('Unknown application')
  services=sum((MODULES[m] for m in APPS[key]['modules']),[])
 # No environment, inspect credentials or arbitrary commands in this endpoint.
 return clean_log(output(DOCKER+['compose','--project-name',c['project'],'--env-file',c['host']+'/config/compose.env','-f',c['host']+'/config/nas.yml','logs','--no-color','--tail','100']+services))[-64000:]


def backup_services(modules):
 """Derive write participants from registration, never from application IDs."""
 result=[]
 for app in APPS.values():
  writes=(bool(app.get('data_paths')) and not app.get('data_read_only',False)) or bool(app.get('database'))
  if not writes:continue
  services=app.get('backup_writer_services')
  if services is None:services=[service for module in app.get('backup_writer_modules',app['modules']) for service in modules[module]]
  for service in services:
   if service not in result:result.append(service)
 return result
