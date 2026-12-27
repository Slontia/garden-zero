"""Capability-based application account orchestration, with durable retryable intent."""
import contextlib,fcntl,json,os,re,tempfile,uuid
from pathlib import Path

def spec(app):
 from nas_registry import APPS
 value=APPS.get(app,{}).get('accounts')
 if not value:raise RuntimeError('此应用不支持账号管理')
 return value

def adapter(c,app):
 from nas_immich_accounts import Accounts
 adapters={'immich_oidc':Accounts}
 return adapters[spec(app)['adapter']](c,app,spec(app))

def path(c,app):
 spec(app)
 return Path(c['host'])/'state/app-accounts'/ (app+'.json')

def read(c,app):
 p=path(c,app)
 if not p.exists():return {'accounts':{}}
 if p.is_symlink():raise RuntimeError('账号状态路径异常')
 return json.loads(p.read_text())

def save(c,app,state):
 p=path(c,app);p.parent.mkdir(mode=0o700,exist_ok=True)
 fd,tmp=tempfile.mkstemp(prefix='.accounts-',dir=p.parent)
 try:
  os.fchmod(fd,0o600)
  with os.fdopen(fd,'w') as f:json.dump(state,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
  os.replace(tmp,p)
  d=os.open(p.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)
 finally:Path(tmp).unlink(missing_ok=True)

def identifier(value):
 try:return str(uuid.UUID(str(value)))
 except (ValueError,TypeError):raise RuntimeError('无效账号标识') from None

@contextlib.contextmanager
def account_lock(c,app):
 # The account state is one atomic document, so serialize its read/modify/write.
 from nas_operations import application_lock
 with application_lock(app,{'action':'app-account'},shared=True, c=c):
  p=path(c,app).with_suffix('.lock');p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
  with p.open('a') as stream:
   try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:raise RuntimeError('账号操作正在进行，请完成后重试')
   yield

def action(c,data):
 from nas_state import audit
 app=data.get('app');operation=data.get('operation');spec(app)
 if operation not in ('list','create','retry','delete','restore','enter','entry-target'):raise RuntimeError('无效账号操作')
 if operation=='list':
  client=adapter(c,app);client.ready()
  return {'accounts':client.list(read(c,app))}
 with account_lock(c,app):
  client=adapter(c,app);client.ready();state=read(c,app)
  if operation!='list':
   from nas_volume import volume,verify_mount
   volume(c);verify_mount(c)
  key=identifier(data.get('request_id') if operation=='create' else data.get('id'))
  if operation=='create':
   name=data.get('name','').strip()
   if not name or len(name)>64 or any(ord(x)<32 for x in name):raise RuntimeError('账号名称需为 1–64 个可显示字符')
   if key not in state['accounts']:
    if len(state['accounts'])>=128:raise RuntimeError('账号数量已达管理上限')
    state['accounts'][key]={'name':name,'state':'creating','email':key+'@accounts.garden.invalid','username':'garden-'+app+'-'+key}
    save(c,app,state)
  row=state['accounts'].get(key)
  if operation=='entry-target':return client.entry_target(key,row)
  if operation=='enter':return client.enter(key,row,state)
  if not row:raise RuntimeError('只允许管理从此页面创建的账号，原有账号受保护')
  try:
   if operation in ('create','retry'):
    if row['state']=='ready':return {'state':'ready'}
    if row['state']!='creating':raise RuntimeError('当前账号不能继续创建')
    client.prepare();client.create(row,lambda:save(c,app,state));row['state']='ready'
   elif operation=='delete':
    if not data.get('confirmed'):raise RuntimeError('请确认删除账号及其照片库')
    client.mutable(row)
    row['state']='deleting';save(c,app,state)
    client.delete(row);row['state']='deleted'
   elif operation=='restore':
    if row['state'] not in ('deleted','deleting'):raise RuntimeError('账号不在回收状态')
    client.restore(row);row['state']='ready'
   row.pop('error',None);save(c,app,state);audit(c,'app-account',{'app':app,'id':key,'operation':operation,'result':'success'})
   return {'state':row['state']}
  except Exception:
   row['error']='操作未完成，可重试；原有账号不受影响';save(c,app,state)
   audit(c,'app-account',{'app':app,'id':key,'operation':operation,'result':'failed'})
   raise
