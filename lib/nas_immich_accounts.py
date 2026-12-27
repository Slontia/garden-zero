"""Immich + authentik capability adapter. No generic application-name dispatch."""
import fcntl,http.cookies,json,secrets,subprocess,urllib.error,urllib.parse,urllib.request,uuid
from pathlib import Path

PERMISSIONS=['adminUser.read','adminUser.create','adminUser.delete','adminUser.update']
class Accounts:
 def __init__(self,c,app,spec):
  self.c,self.app,self.spec=c,app,spec;self.host=Path(c['host']);self.owner=json.loads((self.host/'state/sso-accounts.json').read_text())
 def ready(self):
  if not self.c.get('sso',{}).get('enabled'):raise RuntimeError('请先配置统一登录')
  from nas_commands import inventory
  inv={r['service']:r for r in inventory(self.c)}
  required=[self.spec['service'],self.spec['identity_service']]
  if any(inv.get(s,{}).get('state')!='running' or inv.get(s,{}).get('health')!='healthy' for s in required):raise RuntimeError('应用或统一认证尚未就绪；不会自动开启已关闭的服务')
  self.identity_container=inv[self.spec['identity_service']]['name']
 def request(self,path,data=None,method=None,headers=None,raw=False):
  from nas_ports import local
  request=urllib.request.Request(local(self.c,self.spec['endpoint'],'/api'+path),data=json.dumps(data).encode() if data is not None else None,method=method,headers={'Content-Type':'application/json',**(headers or {})})
  try:
   with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=30) as response:
    body=response.read(2*1024*1024);value=json.loads(body) if body else {}
    return (value,response.headers.get_all('Set-Cookie',[])) if raw else value
  except urllib.error.HTTPError as error:raise RuntimeError('相册接口拒绝操作（HTTP '+str(error.code)+'），请查看服务日志') from None
  except (OSError,ValueError):raise RuntimeError('无法连接相册服务，请稍后重试') from None
 def admin(self,path,data=None,method=None):
  secretpath=self.host/'secrets'/('app-accounts-'+self.app+'.json')
  # Only bootstrap is serialized; ordinary read requests remain independent.
  with secretpath.with_suffix('.lock').open('a') as stream:
   fcntl.flock(stream,fcntl.LOCK_EX)
   if not secretpath.exists():
    # Bootstrap once using the retained local administrator, then revoke this temporary session.
    from nas_database import sql
    ownerid=str(uuid.UUID(self.owner[self.spec['owner_binding']]))
    email=json.loads(sql(self.c,'SELECT row_to_json(u) FROM (SELECT email FROM public."user" WHERE id=\''+ownerid+'\' AND "isAdmin"=true AND "deletedAt" IS NULL) u;',self.spec['database'],capture=True))['email']
    login=self.request('/auth/login',{'email':email,'password':(self.host/'secrets/admin-password.txt').read_text().strip()})
    bearer={'Authorization':'Bearer '+login['accessToken']}
    try:credential=self.request('/api-keys',{'name':'Garden Zero account management','permissions':PERMISSIONS},headers=bearer)
    finally:self.request('/auth/logout',{},headers=bearer)
    import os,tempfile
    fd,tmp=tempfile.mkstemp(dir=secretpath.parent,prefix='.app-accounts-')
    try:
     os.fchmod(fd,0o600)
     with os.fdopen(fd,'w') as f:json.dump({'id':credential['apiKey']['id'],'secret':credential['secret']},f);f.flush();os.fsync(f.fileno())
     os.replace(tmp,secretpath)
    finally:Path(tmp).unlink(missing_ok=True)
   credential=json.loads(secretpath.read_text())
  return self.request(path,data,method,{'x-api-key':credential['secret']})
 def identity(self,operation,**values):
  from nas_runtime import docker
  payload={'operation':operation,'provider':self.spec['provider'],'tag':self.app,'owner_sub':self.c['sso']['owner_sub'],**values}
  source=(self.host/'installed/account-identity.py').read_text()
  result=subprocess.run(docker(self.c)+['exec','-i',self.identity_container,'ak','shell'],input='INPUT='+repr(payload)+'\n'+source,text=True,capture_output=True,timeout=45)
  lines=[line.split('GARDEN_ACCOUNT_RESULT=',1)[1] for line in result.stdout.splitlines() if line.startswith('GARDEN_ACCOUNT_RESULT=')]
  if result.returncode or len(lines)!=1:
   import os,tempfile
   fd,log=tempfile.mkstemp(prefix='account-identity-error-',dir=self.host/'runtime')
   with os.fdopen(fd,'w') as stream:stream.write((result.stdout+result.stderr)[-32768:])
   raise RuntimeError('统一认证操作未完成，请重试；账号映射已保留')
  return json.loads(lines[0])
 def prepare(self,force=False):
  import hashlib
  marker=self.host/'state/app-accounts'/('provider-'+self.app+'.json')
  version=hashlib.sha256((self.host/'installed/account-identity.py').read_bytes()).hexdigest()
  if not force and marker.exists() and json.loads(marker.read_text()).get('version')==version:return
  owner=self.admin('/admin/users/'+self.owner[self.spec['owner_binding']])
  self.identity('prepare',owner_email=owner['email'])
  marker.parent.mkdir(mode=0o700,exist_ok=True);marker.write_text(json.dumps({'version':version}));marker.chmod(0o600)
 def create(self,row,persist):
  if not row.get('identity'):
   row['identity']=self.identity('create',username=row['username'],name=row['name'],email=row['email']);persist()
  users=self.admin('/admin/users?withDeleted=true');found=next((u for u in users if u['email']==row['email']),None)
  if found and row.get('user_id') and row['user_id']!=found['id']:raise RuntimeError('应用账号归属发生变化，拒绝覆盖')
  if found and (found['isAdmin'] or found['oauthId'] not in ('',row['identity']['sub'])):raise RuntimeError('已有账号身份不匹配，拒绝关联')
  if not found:found=self.admin('/admin/users',{'name':row['name'],'email':row['email'],'password':secrets.token_urlsafe(48),'isAdmin':False,'shouldChangePassword':False,'notify':False})
  if found.get('deletedAt'):raise RuntimeError('该账号已在回收状态，请先恢复')
  row['user_id']=found['id'];persist()
 def list(self,state):
  users={u['id']:u for u in self.admin('/admin/users?withDeleted=true')};managed={r.get('user_id'):k for k,r in state['accounts'].items()};rows=[]
  for user in users.values():
   key=managed.get(user['id']);record=state['accounts'].get(key,{})
   owner=user['id']==self.owner[self.spec['owner_binding']]
   rows.append({'id':key or user['id'],'name':user['name'],'used_bytes':user.get('quotaUsageInBytes'),'state':record.get('state','ready') if key else ('deleted' if user.get('deletedAt') else 'ready'),'deleted_at':user.get('deletedAt'),'protected':not bool(key) or user['isAdmin'],'can_enter':(bool(key) or owner) and not user.get('deletedAt') and record.get('state','ready')=='ready','error':record.get('error'),'managed':bool(key)})
  for key,record in state['accounts'].items():
   if record.get('user_id') not in users:
    rows.append({'id':key,'name':record['name'],'state':'removed' if record['state']=='deleted' else record['state'],'protected':False,'can_enter':False,'error':record.get('error'),'managed':True})
  return rows
 def mutable(self,row):
  if not row.get('user_id'):return
  user=self.admin('/admin/users/'+row['user_id'])
  if user['isAdmin'] or user['email']!=row['email'] or user['oauthId'] not in ('',row['identity']['sub']):raise RuntimeError('管理员或归属异常的账号受保护')
 def delete(self,row):
  user=self.admin('/admin/users/'+row['user_id']) if row.get('user_id') else None
  if user and user['isAdmin']:raise RuntimeError('管理员账号受保护')
  if row.get('identity'):self.identity('disable',pk=row['identity']['pk'])
  if user and not user.get('deletedAt'):self.admin('/admin/users/'+row['user_id'],{'force':False},'DELETE')
 def restore(self,row):
  user=self.admin('/admin/users/'+row['user_id'])
  if user['isAdmin']:raise RuntimeError('管理员账号受保护')
  if user.get('deletedAt'):self.admin('/admin/users/'+row['user_id']+'/restore',{},'POST')
  self.identity('restore',pk=row['identity']['pk'])
 def entry_target(self,key,row):
  from nas_remote import endpoints
  if (row and row['state']!='ready') or (not row and key!=self.owner[self.spec['owner_binding']]):raise RuntimeError('账号未就绪或不受管理')
  return {'origin':endpoints(self.c)[self.spec['endpoint']],'cookies':['immich_oauth_state','immich_oauth_code_verifier'],'clear_cookies':['immich_access_token','immich_auth_type','immich_is_authenticated']}
 def enter(self,key,row,state):
  from nas_remote import endpoints
  remote=endpoints(self.c);origin=remote[self.spec['endpoint']]
  if row:
   if row['state']!='ready':raise RuntimeError('账号尚未就绪')
   user=self.admin('/admin/users/'+row['user_id'])
   if user.get('deletedAt') or user['isAdmin'] or user['email']!=row['email'] or user['oauthId'] not in ('',row['identity']['sub']):raise RuntimeError('账号归属或状态异常，拒绝切换')
   pk=row['identity']['pk']
  else:
   if key!=self.owner[self.spec['owner_binding']]:raise RuntimeError('此账号没有受管理的统一身份')
   # Resolve owner without changing it; never infer a username from arbitrary browser input.
   pk=self.owner.get('owner_pk')
   if pk is None:
    owner=self.identity('owner');pk=owner['pk']
  self.prepare()
  authorization,cookies=self.request('/oauth/authorize',{'redirectUri':origin+'/auth/login'},raw=True)
  url=authorization['url'];parsed=urllib.parse.urlsplit(url);issuer=urllib.parse.urlsplit(self.c['sso']['origin'])
  if (parsed.scheme,parsed.netloc)!=(issuer.scheme,issuer.netloc) or not parsed.path.startswith('/auth/application/o/authorize/'):raise RuntimeError('认证跳转地址异常')
  ticket=self.identity('ticket',pk=pk,next=url)
  parsedcookies=http.cookies.SimpleCookie()
  for header in cookies:parsedcookies.load(header)
  values={key:parsedcookies[key].value for key in ('immich_oauth_state','immich_oauth_code_verifier') if key in parsedcookies}
  if len(values)!=2:raise RuntimeError('相册未返回完整的 OAuth 安全状态')
  return {'redirect_url':self.c['sso']['origin']+'/auth/if/flow/garden-account-entry/?'+urllib.parse.urlencode({'flow_token':ticket['token']}),'entry_origin':origin,'entry_cookies':values}
