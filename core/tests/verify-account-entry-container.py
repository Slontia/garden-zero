#!/usr/bin/env python3
"""Explicit isolated management-container smoke test: fake credentials/control socket,
no published ports/network and no production mounts or identity calls. Image must exist.
"""
import argparse,hashlib,http.server,json,os,secrets,socketserver,subprocess,tempfile,threading,time,uuid
from pathlib import Path
D=['/usr/bin/docker','--host','unix:///var/run/docker.sock']
def main():
 p=argparse.ArgumentParser();p.add_argument('--image',default='nas/web-subdomains:1');args=p.parse_args()
 with tempfile.TemporaryDirectory(prefix='garden-entry-test-') as directory:
  root=Path(directory);root.chmod(0o755);credentials=root/'credentials';control=root/'control';credentials.mkdir();control.mkdir();credentials.chmod(0o755);control.chmod(0o755)
  password=secrets.token_urlsafe(24);salt=secrets.token_hex(16);token=secrets.token_urlsafe(32)
  (credentials/'admin.json').write_text(json.dumps({'username':'owner','salt':salt,'hash':hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()}));(credentials/'agent-token').write_text(token)
  for file in credentials.iterdir():file.chmod(0o600);os.chown(file,1000,1000)
  class Agent(http.server.BaseHTTPRequestHandler):
   def log_message(self,*a):pass
   def do_POST(self):
    assert self.headers['Authorization']=='Bearer '+token
    data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
    if data['operation']=='entry-target':result={'origin':'https://photos.example.test','cookies':['fixture_state','fixture_verifier'],'clear_cookies':['fixture_access']}
    elif data['operation']=='enter':result={'entry_origin':'https://photos.example.test','entry_cookies':{'fixture_state':'state','fixture_verifier':'verifier'},'redirect_url':'https://nas.example.test/auth/if/flow/garden-account-entry/?flow_token=fixture'}
    else:raise RuntimeError('Unexpected fake-agent operation')
    body=json.dumps(result).encode();self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
  server=socketserver.ThreadingUnixStreamServer(str(control/'control.sock'),Agent);os.chmod(control/'control.sock',0o666);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  name='garden-entry-test-'+uuid.uuid4().hex[:10]
  try:
   subprocess.run(D+['run','-d','--name',name,'--network','none','--read-only','--tmpfs','/tmp:size=8m','--memory','192m','--cpus','1','-e','NAS_MODE=meta','-e','NAS_PUBLIC_ORIGIN=https://nas.example.test','--mount','type=bind,source='+str(credentials)+',target=/credentials,readonly','--mount','type=bind,source='+str(control)+',target=/control,readonly',args.image],check=True,capture_output=True)
   probe="import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=2)"
   for _ in range(40):
    if subprocess.run(D+['exec',name,'python','-c',probe],capture_output=True).returncode==0:break
    time.sleep(.2)
   else:raise RuntimeError('Isolated container not ready')
   code='PASSWORD='+repr(password)+'\n'+r'''
import http.client,http.cookies,json,urllib.parse
from account_entry import PREFIX

def request(method,path,origin='nas.example.test',body=None,cookies='',csrf=True):
 c=http.client.HTTPConnection('127.0.0.1',8080,timeout=15)
 headers={'X-Forwarded-Host':origin,'X-Forwarded-Proto':'https','Cookie':cookies,'Content-Type':'application/json'}
 if csrf:headers['X-NAS-Request']='1'
 c.request(method,path,json.dumps(body) if body is not None else None,headers)
 r=c.getresponse();data=r.read();result=(r.status,data,r.getheaders());c.close();return result

def cookie_values(headers):
 jar=http.cookies.SimpleCookie()
 for k,v in headers:
  if k.lower()=='set-cookie':jar.load(v)
 return '; '.join(k+'='+v.value for k,v in jar.items())

def location(headers):return next(v for k,v in headers if k.lower()=='location')

assert request('GET',PREFIX+'/unknown',origin='photos.example.test')[0]==404
assert request('POST',PREFIX+'/unknown',origin='photos.example.test',body={})[0]==405
payload={'action':'app-account','operation':'enter','app':'fixture','id':'fixture'}
assert request('POST','/api/action',body=payload)[0]==401
assert request('POST',PREFIX+'/approve',body={},csrf=False)[0]==403
status,body,headers=request('POST','/api/login',body={'password':PASSWORD});assert status==200
session=cookie_values(headers)
status,body,headers=request('POST','/api/action',body=payload,cookies=session);assert status==200
start=json.loads(body)['redirect_url'];assert not any(k.lower()=='set-cookie' for k,v in headers)
p=urllib.parse.urlsplit(start)
status,body,headers=request('GET',p.path+'?'+p.query,origin=p.netloc);assert status==303
browser=cookie_values(headers);approve=urllib.parse.urlsplit(location(headers));proof={k:v[0] for k,v in urllib.parse.parse_qs(approve.query).items()}
assert request('GET',approve.path+'?'+approve.query)[0]==403
assert request('POST',PREFIX+'/approve',body=proof,cookies=session)[0]==200
status,body,headers=request('GET',PREFIX+'/finish?'+p.query,origin=p.netloc,cookies=browser);assert status==303
cookies=[v for k,v in headers if k.lower()=='set-cookie'];assert cookies and all('Domain=' not in v for v in cookies)
assert request('GET',PREFIX+'/finish?'+p.query,origin=p.netloc,cookies=browser)[0]==403
print('PASS: actual management image routes, authenticated intent, CSRF rejection, cross-origin nonce and single-use completion')
'''
   result=subprocess.run(D+['exec','-i',name,'python','-'],input=code,text=True,capture_output=True,timeout=45)
   if result.returncode:raise RuntimeError('Isolated HTTP handoff failed: '+result.stderr[-1000:])
   print(result.stdout.strip())
  finally:
   subprocess.run(D+['rm','-f',name],capture_output=True);server.shutdown();server.server_close()
if __name__=='__main__':main()
