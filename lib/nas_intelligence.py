"""Application-declared model management; durable intent and bounded background work."""
import datetime,fcntl,json,os,threading,uuid
from pathlib import Path
from nas_mirror import atomic
ACTIVE=('validating','switching','queueing')

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def capability(app):
 from nas_registry import APPS
 if not isinstance(app,str) or app not in APPS or not APPS[app].get('intelligence'):raise RuntimeError('此应用不支持模型管理')
 return APPS[app]['intelligence']
def adapter(c,app):
 from nas_immich_ml import Intelligence
 spec=capability(app)
 return {'immich':Intelligence}[spec['adapter']](c,app,spec)
def directory(c):
 p=Path(c['host'])/'state/app-intelligence'
 if p.is_symlink():raise RuntimeError('模型状态目录不能是符号链接')
 p.mkdir(mode=0o700,exist_ok=True);return p
def state(c,app):
 capability(app);p=directory(c)/(app+'.json')
 if p.is_symlink():raise RuntimeError('模型状态文件不能是符号链接')
 row=json.loads(p.read_text()) if p.exists() else {}
 if row.get('state') in ACTIVE:
  from nas_backup_control import alive
  if not alive(row):row={**row,'state':'interrupted','error':'模型操作已中断；请重新选择目标模型并确认继续，不能将旧索引计作新模型结果。'}
 return row
def save(c,app,row):atomic(directory(c)/(app+'.json'),row)
def public(row):return {k:v for k,v in row.items() if k in ('id','state','phase','kind','model','previous_model','started','finished','error','committing')}
def work(c,app,row):
 from nas_operations import application_lock
 from nas_state import audit
 from nas_volume import volume,verify_mount
 try:
  client=adapter(c,app)
  def update(**values):row.update(values);save(c,app,row)
  # Shared application access allows accounts, while stopping/upgrading remains exclusive.
  with application_lock(app,{'action':'app-intelligence','operation':'prepare-model'},shared=True, c=c):
   volume(c);verify_mount(c)
   if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('存储保护已开启，不能切换模型')
   client.prepare(row)
  with application_lock(app,{'action':'app-intelligence','operation':'apply-model'}, c=c):
   volume(c);verify_mount(c)
   if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('存储保护已开启，不能切换模型')
   client.switch(row,update,prepared=True)
   update(state='submitted',phase='已提交索引重建',finished=now(),committing=False)
   audit(c,'app-intelligence',{'app':app,'kind':row.get('kind','search'),'model':row['model'],'result':'submitted'})
 except Exception as error:
  row.update(state='failed',error=str(error)[:300],finished=now());save(c,app,row)
  audit(c,'app-intelligence',{'app':app,'kind':row.get('kind','search'),'model':row['model'],'result':'failed'})

def action(c,data,background=True):
 app=data.get('app');capability(app);op=data.get('operation')
 if op=='status':return {'intelligence':{**adapter(c,app).status(),'operation':public(state(c,app))}}
 if op!='switch-model':raise RuntimeError('无效模型操作')
 if data.get('confirmed') is not True:raise RuntimeError('请确认切换模型并重建全部搜索索引')
 kind=data.get('kind','search')
 if kind=='face' and data.get('reset_faces_confirmed') is not True:raise RuntimeError('人脸模型切换会清除自动检测的人脸并可能丢失人物分组和命名，请单独确认重建')
 client=adapter(c,app);client.validate_model(data.get('model'),kind);client.ready()
 with (directory(c)/(app+'.lock')).open('a') as stream:
  fcntl.flock(stream,fcntl.LOCK_EX)
  if state(c,app).get('state') in ACTIVE:raise RuntimeError('模型操作正在进行')
  row={'id':uuid.uuid4().hex,'kind':kind,'state':'validating','phase':'下载并验证模型','model':data['model'],'started':now(),'pid':os.getpid(),'process_start':Path('/proc/self/stat').read_text().split()[21]}
  save(c,app,row)
  if background:
   try:threading.Thread(target=work,args=(c,app,row),daemon=True,name='intelligence-'+app).start()
   except Exception:
    row.update(state='failed',error='无法启动模型后台任务');save(c,app,row);raise
 if not background:work(c,app,row)
 return {'intelligence':{'operation':public(state(c,app))}}
