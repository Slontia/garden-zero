"""Browser-bound application-origin login handoff. No shared-domain cookies or CORS.
The authenticated management session approves the same browser's destination cookie.
Only the destination origin may redeem a one-use approved intent and set app cookies.
"""
import hashlib,hmac,http.cookies,json,re,secrets,threading,time,urllib.parse

PREFIX='/__garden/account-entry'

def origin(value):
 p=urllib.parse.urlsplit(value)
 if p.scheme!='https' or not p.hostname or p.username is not None or p.password is not None or p.path not in ('','/') or p.query or p.fragment or p.port==0 or any(ord(ch)<33 for ch in value):raise ValueError('需要明确的 HTTPS origin')
 host=p.hostname.lower();host='['+host+']' if ':' in host else host
 return 'https://'+host+(':'+str(p.port) if p.port and p.port!=443 else '')

def current(handler):
 return origin((handler.headers.get('X-Forwarded-Proto') or 'http')+'://'+(handler.headers.get('X-Forwarded-Host') or handler.headers.get('Host','')))

def digest(value):return hashlib.sha256(value.encode()).hexdigest()

def cookie(name,value,max_age=180):
 jar=http.cookies.SimpleCookie();jar[name]=value;item=jar[name]
 item['path']='/';item['secure']=True;item['httponly']=True;item['samesite']='Lax';item['max-age']=max_age
 return item.OutputString()

class Entry:
 def __init__(self,management,agent,session_cookie,clock=time.monotonic):
  self.management=management;self.agent=agent;self.session_cookie=session_cookie;self.clock=clock;self.pending={};self.lock=threading.Lock()
 def session(self,h):
  if not h.authenticated():raise PermissionError('请先登录管理台')
  jar=http.cookies.SimpleCookie(h.headers.get('Cookie',''))
  return digest(jar[self.session_cookie].value)
 def management_request(self,h):
  if current(h)!=origin(self.management):raise PermissionError('请通过配置的 HTTPS 管理地址切换账号')
 def sweep(self):
  self.pending={key:item for key,item in self.pending.items() if item['expires']>self.clock()}
 def item(self,key):
  value=self.pending.get(key)
  if value is None or value['expires']<=self.clock():
   self.pending.pop(key,None);raise PermissionError('登录交接已过期，请从管理台重试')
  return value
 def start(self,h,data):
  self.management_request(h);session=self.session(h)
  target=self.agent('/action',{**data,'operation':'entry-target'});target_origin=origin(target['origin'])
  names=target['cookies'];clear=target['clear_cookies']
  if not names or len(names)+len(clear)>16 or any(not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',key) or key==self.session_cookie or key.startswith('__Host-garden-') for key in names+clear):raise ValueError('应用 cookie 声明无效')
  with self.lock:
   self.sweep()
   if len(self.pending)>=128:raise RuntimeError('待处理登录过多，请稍后重试')
   key=secrets.token_urlsafe(32)
   self.pending[key]={'expires':self.clock()+180,'session':session,'origin':target_origin,'cookies':names,'clear':clear,'action':{'action':'app-account','operation':'enter','app':data['app'],'id':data['id']},'phase':'new','cookie':'__Host-garden-entry-'+key[:12]}
  return h.json(200,{'redirect_url':target_origin+PREFIX+'/begin?'+urllib.parse.urlencode({'intent':key})})
 def get(self,h,parsed):
  if not parsed.path.startswith(PREFIX+'/'):return False
  if parsed.path not in (PREFIX+'/begin',PREFIX+'/approve',PREFIX+'/finish'):
   h.send(404,b'');return True
  try:
   args=urllib.parse.parse_qs(parsed.query,keep_blank_values=True)
   if len(args.get('intent',[]))!=1:raise PermissionError('无效登录交接')
   key=args['intent'][0]
   if parsed.path==PREFIX+'/approve':
    self.management_request(h);session=self.session(h)
    with self.lock:
     item=self.item(key)
     if not hmac.compare_digest(item['session'],session) or item['phase']!='bound' or not hmac.compare_digest(item['approval'],args.get('approval',[''])[0]):raise PermissionError('登录交接与当前管理会话不匹配')
    payload={'intent':key,'approval':args['approval'][0]}
    script="fetch("+json.dumps(PREFIX+'/approve')+",{method:'POST',headers:{'Content-Type':'application/json','X-NAS-Request':'1'},body:"+json.dumps(json.dumps(payload))+"}).then(async r=>{let d=await r.json();if(!r.ok)throw Error(d.error||'登录未完成');location.replace(d.redirect_url)}).catch(e=>document.querySelector('#status').textContent=e.message)"
    h.send(200,'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>正在进入相册</title><p id="status" role="status">正在验证所选账号…</p><script>'+script+'</script></html>');return True
   with self.lock:
    item=self.item(key)
    if current(h)!=item['origin']:raise PermissionError('登录交接域名不匹配')
    jar=http.cookies.SimpleCookie(h.headers.get('Cookie',''))
    previous=jar.get(item['cookie']);previous=previous.value if previous else ''
    if parsed.path==PREFIX+'/begin':
     if item['phase']=='new':
      nonce=secrets.token_urlsafe(32);item.update(browser=digest(nonce),approval=secrets.token_urlsafe(32),phase='bound')
     elif item['phase']=='bound' and hmac.compare_digest(item['browser'],digest(previous)):nonce=previous
     else:raise PermissionError('该登录交接已被使用，请重试')
     location=origin(self.management)+PREFIX+'/approve?'+urllib.parse.urlencode({'intent':key,'approval':item['approval']})
     headers={'Location':location,'Set-Cookie':cookie(item['cookie'],nonce)}
    else:
     if item['phase']!='approved' or not hmac.compare_digest(item.get('browser',''),digest(previous)):raise PermissionError('登录交接尚未授权或浏览器不匹配')
     if item['result_expires']<=self.clock():raise PermissionError('应用授权已过期，请重试')
     result=item['result'];values=result['entry_cookies']
     if set(values)!=set(item['cookies']):raise PermissionError('应用登录状态不完整')
     cookies=[cookie(name,value,120) for name,value in values.items()]
     cookies.extend(cookie(name,'',0) for name in item['clear']+[item['cookie']])
     headers={'Location':result['redirect_url'],'Set-Cookie':cookies}
     del self.pending[key]
   h.send(303,b'',headers=headers)
  except (ValueError,PermissionError,KeyError):h.send(403,'登录交接无效或已过期，请回到管理台重新选择账号。')
  return True
 def post(self,h,data):
  if not h.path.startswith(PREFIX+'/'):return False
  if h.path!=PREFIX+'/approve':
   h.json(405,{'error':'不支持的登录交接操作'});return True
  key=data.get('intent','')
  try:
   self.management_request(h);session=self.session(h)
   with self.lock:
    item=self.item(key)
    if item['phase']!='bound' or not hmac.compare_digest(item['session'],session) or not hmac.compare_digest(item['approval'],str(data.get('approval',''))):raise PermissionError('登录交接与当前浏览器不匹配')
    item['phase']='approving';action=item['action']
   # Do not hold the handoff lock across identity/HTTP work; other apps may proceed.
   result=self.agent('/action',action)
   with self.lock:
    item=self.item(key)
    if origin(result['entry_origin'])!=item['origin'] or set(result['entry_cookies'])!=set(item['cookies']):raise PermissionError('应用登录状态不匹配')
    redirect=urllib.parse.urlsplit(result['redirect_url'])
    if origin(redirect.scheme+'://'+redirect.netloc)!=origin(self.management) or redirect.path!='/auth/if/flow/garden-account-entry/':raise PermissionError('统一认证跳转地址异常')
    item.update(phase='approved',result=result,result_expires=self.clock()+50)
    target=item['origin']+PREFIX+'/finish?'+urllib.parse.urlencode({'intent':key})
   h.json(200,{'redirect_url':target})
  except Exception as error:
   with self.lock:
    item=self.pending.get(key)
    # A duplicate POST must not cancel another request already approving.
    if item and item.get('phase')=='approving' and locals().get('action') is item.get('action'):self.pending.pop(key,None)
   h.json(403 if isinstance(error,PermissionError) else 400,{'error':str(error) if not isinstance(error,KeyError) else '登录交接无效'})
  return True
