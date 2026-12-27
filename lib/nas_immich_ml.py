"""Immich model/queue capability adapter. No user photos leave the NAS."""
import datetime,json,shutil,subprocess,threading,time,urllib.request,urllib.error
from pathlib import Path
from nas_mirror import atomic
SOURCE='https://docs.immich.app/features/searching/'
MODELS=[
 {'id':'XLM-Roberta-Base-ViT-B-32__laion5b_s13b_b90k','name':'XLM-Roberta Base · ViT-B/32','dimensions':512,'languages':'中文 / 多语言','description':'轻量优先，适合 CPU 日常检索','cache_gib':4,'memory_mib':3030,'chinese_recall':65.70},
 {'id':'ViT-B-16-SigLIP2__webli','name':'SigLIP2 Base · ViT-B/16','dimensions':768,'languages':'中文 / 多语言','description':'较小的 SigLIP2 模型','cache_gib':6,'memory_mib':3038,'chinese_recall':66.84},
 {'id':'ViT-L-16-SigLIP2-256__webli','name':'SigLIP2 Large · 256','dimensions':1024,'languages':'中文 / 多语言','description':'更侧重检索效果，图片索引构建较慢','cache_gib':10,'memory_mib':2830,'chinese_recall':70.51},
]
FACE_MODELS=[
 {'id':'buffalo_l','name':'Buffalo L · 默认','dimensions':512,'detector':'SCRFD 10G','recognizer':'ResNet50','description':'默认人脸模型，效果与资源开销较均衡','cache_group':'facial-recognition','cache_gib':2},
 {'id':'buffalo_m','name':'Buffalo M','dimensions':512,'detector':'SCRFD 2.5G','recognizer':'ResNet50','description':'较轻的检测器，识别网络与 L 相同','cache_group':'facial-recognition','cache_gib':2},
 {'id':'buffalo_s','name':'Buffalo S · 轻量','dimensions':512,'detector':'SCRFD 500M','recognizer':'MobileFaceNet','description':'资源较少，检测与识别效果可能下降','cache_group':'facial-recognition','cache_gib':1},
 {'id':'antelopev2','name':'Antelope v2','dimensions':512,'detector':'SCRFD 10G','recognizer':'ResNet100','description':'更大的识别网络，不保证优于默认模型','cache_group':'facial-recognition','cache_gib':3},
]
KINDS={'search':{'models':MODELS,'config':'clip','queue':'smartSearch','queues':['smartSearch']},'face':{'models':FACE_MODELS,'config':'facialRecognition','queue':'faceDetection','queues':['faceDetection','facialRecognition']}}
_CACHE={};_CACHE_LOCK=threading.Lock();_KEY_LOCK=threading.Lock()
PERMISSIONS=['queue.read','job.create','systemConfig.read']

def progress(total,done,queue):
 stats=queue.get('statistics',{});pending=sum(int(stats.get(k,0)) for k in ('active','waiting','delayed','paused'));failed=int(stats.get('failed',0));missing=max(0,total-done)
 status='paused' if queue.get('isPaused') else 'running' if pending else 'incomplete' if missing or failed else 'complete'
 return {'total':total,'done':done,'remaining':missing,'state':status,'active':int(stats.get('active',0)),'waiting':pending-int(stats.get('active',0)),'failed':failed}

class Intelligence:
 def __init__(self,c,app,spec):self.c,self.app,self.spec=c,app,spec;self.host=Path(c['host'])
 def request(self,path,data=None,method=None,headers=None):
  from nas_ports import local
  req=urllib.request.Request(local(self.c,self.spec['endpoint'],'/api'+path),data=json.dumps(data).encode() if data is not None else None,method=method,headers={'Content-Type':'application/json',**(headers or {})})
  try:
   with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=12) as response:
    content=response.read(2*1024*1024);return json.loads(content) if content else {}
  except urllib.error.HTTPError as error:raise RuntimeError('相册接口返回 HTTP '+str(error.code)+'；请检查相册日志及管理凭据') from None
  except (OSError,ValueError):raise RuntimeError('相册接口暂不可用') from None
 def admin(self,path,data=None,method=None):
  p=self.host/'secrets'/('app-intelligence-'+self.app+'.json')
  with _KEY_LOCK:
   if p.is_symlink():raise RuntimeError('模型管理凭据路径异常')
   if not p.exists():
    users=self.query('SELECT coalesce(json_agg(u),\'[]\'::json) FROM (SELECT id,email FROM public."user" WHERE "isAdmin"=true AND "deletedAt" IS NULL) u;')
    binding=self.host/'state/sso-accounts.json'
    owner=json.loads(binding.read_text()).get(self.spec['owner_binding']) if binding.exists() else None
    selected=[u for u in users if u['id']==owner] if owner else users
    if len(selected)!=1:raise RuntimeError('无法确定相册管理员身份，请先完成应用部署')
    login=self.request('/auth/login',{'email':selected[0]['email'],'password':(self.host/'secrets/admin-password.txt').read_text().strip()})
    bearer={'Authorization':'Bearer '+login['accessToken']}
    try:credential=self.request('/api-keys',{'name':'Garden Zero model management','permissions':PERMISSIONS},headers=bearer)
    finally:self.request('/auth/logout',{},headers=bearer)
    atomic(p,{'id':credential['apiKey']['id'],'secret':credential['secret']});p.chmod(0o600)
   credential=json.loads(p.read_text())
  return self.request(path,data,method,{'x-api-key':credential['secret']})
 def query(self,query):
  from nas_runtime import docker
  command=docker(self.c)+['exec','-i',self.c['project']+'-database-1','psql','-X','-q','-v','ON_ERROR_STOP=1','-U','postgres','-d',self.spec['database'],'-At']
  result=subprocess.run(command,input='SET statement_timeout=3000;\n'+query,text=True,capture_output=True,timeout=6)
  if result.returncode:raise RuntimeError('索引统计暂不可用，请检查数据库状态')
  return json.loads(result.stdout.strip())
 def ready(self):
  from nas_commands import inventory
  rows={r['service']:r for r in inventory(self.c)}
  if any(rows.get(s,{}).get('state')!='running' or rows[s].get('health')!='healthy' for s in (self.spec['service'],self.spec['ml_service'])):raise RuntimeError('请先开启相册及智能检索功能')
 def validate_model(self,name,kind='search'):
  if kind not in KINDS:raise RuntimeError('未知模型类型')
  model=next((m for m in KINDS[kind]['models'] if m['id']==name),None)
  if not model:raise RuntimeError('请选择受支持的搜索模型')
  return model
 def status(self):
  base={'models':MODELS,'face_models':FACE_MODELS,'benchmark_source':SOURCE,'sampled_at':None}
  path=self.host/'config/immich.json'
  config=json.loads(path.read_text());ml=config.get('machineLearning',{})
  base.update(configured_model=ml.get('clip',{}).get('modelName','ViT-B-32__openai'),face_model=ml.get('facialRecognition',{}).get('modelName','buffalo_l'))
  try:
   from nas_commands import inventory
   rows={r['service']:r for r in inventory(self.c)}
   if rows.get(self.spec['service'],{}).get('health')!='healthy' or rows.get(self.spec['service'],{}).get('state')!='running':return {**base,'state':'unavailable','error':'相册未就绪，进度暂不可用'}
   key=(str(self.host),self.app)
   with _CACHE_LOCK:
    cached=_CACHE.get(key)
    if cached and time.monotonic()-cached[0]<10:return {**base,**cached[1]}
    queues={q['name']:q for q in self.admin('/queues')}
    current=self.admin('/system-config')['machineLearning']
    generation=self.generations().get('face',{})
    cutoff=datetime.datetime.fromisoformat(generation['started']).isoformat() if generation.get('model')==current['facialRecognition']['modelName'] else None
    detected='count(j."facesRecognizedAt")' if cutoff is None else 'count(*) FILTER (WHERE j."facesRecognizedAt" >= \''+cutoff+'\'::timestamptz)'
    counts=self.query('''SELECT json_build_object('total',count(*),'indexed',count(s."assetId"),'detected','''+detected+''') FROM asset a LEFT JOIN smart_search s ON s."assetId"=a.id LEFT JOIN asset_job_status j ON j."assetId"=a.id WHERE a."deletedAt" IS NULL AND a.visibility!='hidden';''')
    search=progress(counts['total'],counts['indexed'],queues['smartSearch']);faces=progress(counts['total'],counts['detected'],queues['faceDetection'])
    rec=queues['facialRecognition'];stats=rec['statistics'];pending=sum(stats.get(k,0) for k in ('active','waiting','delayed','paused'))
    result={'state':'ready','current_model':current['clip']['modelName'],'face_model':current['facialRecognition']['modelName'],'sampled_at':time.time(),'search':search,'detection':faces,'recognition':{'pending':pending,'failed':stats.get('failed',0),'state':'paused' if rec['isPaused'] else 'running' if pending else 'incomplete' if stats.get('failed') else 'idle'}}
    _CACHE[key]=(time.monotonic(),result)
    return {**base,**result}
  except Exception as error:return {**base,'state':'unavailable','error':str(error)[:200]}
 def generations(self):
  p=self.host/'state/app-intelligence'/(self.app+'-generations.json')
  if p.is_symlink():raise RuntimeError('索引代次路径异常')
  return json.loads(p.read_text()) if p.exists() else {}
 def capacity(self,model):
  from nas_capacity import specifications,sample
  from nas_cache import verify
  root=verify(self.c,self.spec['cache']);cache=root/model.get('cache_group','clip')/model['id'];existing=0
  if cache.is_symlink():raise RuntimeError('模型缓存路径异常')
  if cache.exists():
   for path in cache.rglob('*'):
    if path.is_symlink():raise RuntimeError('模型缓存不能包含符号链接')
    if path.is_file():existing+=path.stat().st_blocks*512
  needed=max(512*1024**2,model['cache_gib']*1024**3-existing)
  external=self.c.get('cache_storage',{}).get(self.spec['cache'])
  reserve=external['minimum_free'] if external else int(self.c.get('critical_system_free',1024**3))
  if shutil.disk_usage(root).free<reserve+needed:
   raise RuntimeError('模型下载及优化的缓存空间不足；请先释放空间或配置独立缓存存储')
  for row in specifications(self.c):
   if not external and row.get('runtime_capacity') and sample(row)['free']<row['minimum_free']+needed:
    raise RuntimeError('宿主存储余量不足：此模型需预留约 '+str(model['cache_gib'])+' GiB 缓存，另须保留系统安全余量')
 def preflight(self,model):
  from nas_runtime import docker
  # Generated image and text only. The existing ML container downloads into its own cache.
  code='''import sys,json,requests,math
from PIL import Image
from io import BytesIO
spec=json.load(sys.stdin)
for kind in ('visual','textual'):
 fields={'entries':json.dumps({'clip':{kind:{'modelName':spec['id']}}})};files=None
 if kind=='visual':
  b=BytesIO();Image.new('RGB',(256,256),'blue').save(b,format='JPEG');files={'image':('fixture.jpg',b.getvalue(),'image/jpeg')}
 else:fields['text']='蓝色的天空'
 r=requests.post('http://127.0.0.1:3003/predict',data=fields,files=files,timeout=1800);r.raise_for_status();v=r.json()['clip'];v=json.loads(v) if isinstance(v,str) else v
 assert len(v)==spec['dimensions'] and all(math.isfinite(x) for x in v)
print('MODEL_READY')
'''
  result=subprocess.run(docker(self.c)+['exec','-i',self.c['project']+'-'+self.spec['ml_service']+'-1','python','-c',code],input=json.dumps(model),text=True,capture_output=True,timeout=3650)
  if result.returncode or result.stdout.strip()!='MODEL_READY':raise RuntimeError('模型下载或图像/文字推理未通过，原搜索配置保持不变；请查看机器学习日志')
 def preflight_face(self,model):
  from nas_runtime import docker
  # Both networks execute on generated pixels; synthetic landmarks are not a quality benchmark.
  code="""import json,sys,numpy as np
from immich_ml.models.facial_recognition.detection import FaceDetector
from immich_ml.models.facial_recognition.recognition import FaceRecognizer
from immich_ml.schemas import FaceDetectionOptions,FaceRecognitionOptions
spec=json.load(sys.stdin);pixels=np.full((112,112,3),128,dtype=np.uint8)
d=FaceDetector(spec['id']);out=d.predict(pixels,options=FaceDetectionOptions());assert 'boxes' in out;d.unload()
r=FaceRecognizer(spec['id']);faces={'boxes':np.array([[0,0,111,111]],dtype=np.float32),'scores':np.array([1.0],dtype=np.float32),'landmarks':np.array([[[38,52],[74,52],[56,72],[42,92],[70,92]]],dtype=np.float32)}
out=r.predict(pixels,faces,options=FaceRecognitionOptions());assert len(out)==1
v=out[0]['embedding'];v=json.loads(v) if isinstance(v,str) else v
assert len(v)==spec['dimensions'] and np.isfinite(v).all();print('MODEL_READY')
"""
  result=subprocess.run(docker(self.c)+['exec','-i',self.c['project']+'-'+self.spec['ml_service']+'-1','python','-c',code],input=json.dumps(model),text=True,capture_output=True,timeout=3650)
  if result.returncode or 'MODEL_READY' not in result.stdout.splitlines():raise RuntimeError('人脸检测或识别模型验证失败；原配置保持不变，请查看机器学习日志')
 def prepare(self,row):
  from nas_upgrade_guard import ensure_start
  kind=row.get('kind','search');model=self.validate_model(row['model'],kind);self.ready();ensure_start(self.c,[self.spec['service'],self.spec['ml_service']])
  self.idle_queues()
  self.capacity(model)
  (self.preflight_face if kind=='face' else self.preflight)(model)
 def idle_queues(self):
  queues={q['name']:q for q in self.admin('/queues')}
  for name in ('smartSearch','faceDetection','facialRecognition'):
   q=queues[name]
   if any(q['statistics'].get(k,0) for k in ('active','waiting','delayed','paused')) or q['isPaused']:raise RuntimeError('相关索引任务未结束或已暂停，请完成后再切换模型')
 def switch(self,row,update,prepared=False):
  from nas_commands import compose,wait_services
  from nas_volume import volume,verify_mount
  kind=row.get('kind','search');spec=KINDS[kind];model=self.validate_model(row['model'],kind)
  if not prepared:self.prepare(row)
  # Recheck after acquiring exclusive access: preparation may have taken minutes.
  self.ready();self.idle_queues()
  volume(self.c);verify_mount(self.c)
  path=self.host/'config/immich.json'
  if path.is_symlink():raise RuntimeError('相册配置路径异常')
  config=json.loads(path.read_text());old=config.get('machineLearning',{}).get(spec['config'],{}).get('modelName')
  # Persist intent before replacing configuration; retry after interruption is explicit.
  update(state='switching',phase='切换模型，等待相册就绪',previous_model=old,committing=True)
  config.setdefault('machineLearning',{}).setdefault(spec['config'],{})['modelName']=model['id']
  atomic(path,config)
  compose(self.c,'up','-d','--no-deps','--force-recreate','--wait','--wait-timeout','600',self.spec['service'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  wait_services(self.c,[self.spec['service']])
  if self.admin('/system-config')['machineLearning'][spec['config']]['modelName']!=model['id']:raise RuntimeError('相册尚未应用目标模型，请重试继续')
  update(state='queueing',phase='提交索引重建')
  if kind=='face':
   generations=self.generations();generations['face']={'model':model['id'],'started':datetime.datetime.now(datetime.timezone.utc).isoformat()}
   atomic(self.host/'state/app-intelligence'/(self.app+'-generations.json'),generations)
  self.admin('/jobs/'+spec['queue'],{'command':'start','force':True},'PUT')
  with _CACHE_LOCK:_CACHE.pop((str(self.host),self.app),None)
