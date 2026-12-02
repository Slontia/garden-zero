#!/usr/bin/env python3
"""Local HTTPS-only cross-subdomain fixture. Synthetic accounts, no NAS/IdP access.
A dedicated Chrome trusts only this fixture certificate's SPKI. No OS trust changes.
"""
import argparse,base64,hashlib,http.cookies,http.server,json,os,signal,ssl,subprocess,sys,threading,urllib.parse
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'web'))
from account_entry import Entry,PREFIX,cookie

def main():
 p=argparse.ArgumentParser();p.add_argument('--directory',required=True);args=p.parse_args();directory=Path(args.directory);directory.mkdir(mode=0o700,parents=True,exist_ok=False)
 key=directory/'key.pem';cert=directory/'cert.pem'
 subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-keyout',str(key),'-out',str(cert),'-subj','/CN=nas.entry.test','-addext','subjectAltName=DNS:nas.entry.test,DNS:photos.entry.test'],check=True,capture_output=True)
 pub=subprocess.check_output(['openssl','x509','-in',str(cert),'-pubkey','-noout']);der=subprocess.run(['openssl','pkey','-pubin','-outform','DER'],input=pub,check=True,capture_output=True).stdout
 class H(http.server.BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def send(self,status,body,content='text/html; charset=utf-8',headers=None):
   body=body.encode() if isinstance(body,str) else body;self.send_response(status);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'")
   for k,v in (headers or {}).items():
    for value in v if isinstance(v,list) else [v]:self.send_header(k,value)
   self.end_headers();self.wfile.write(body)
  def json(self,status,data):self.send(status,json.dumps(data),'application/json')
  def authenticated(self):return self.jar().get('nas_meta_session') is not None and self.jar()['nas_meta_session'].value=='owner'
  def jar(self):return http.cookies.SimpleCookie(self.headers.get('Cookie',''))
  def do_GET(self):
   self.headers['X-Forwarded-Proto']='https';self.headers['X-Forwarded-Host']=self.headers['Host'];url=urllib.parse.urlsplit(self.path)
   if entry.get(self,url):return
   host=self.headers['Host'].split(':')[0]
   if url.path=='/fixture/cookie-names':return self.json(200,{'names':list(self.jar())})
   if host=='nas.entry.test':
    if url.path=='/fixture/login':return self.send(200,'fixture owner',headers={'Set-Cookie':cookie('nas_meta_session','owner')})
    if url.path=='/auth/if/flow/garden-account-entry/':return self.send(303,b'',headers={'Location':app+'/fixture/callback'})
    return self.send(200,'fixture management')
   if host=='photos.entry.test':
    if url.path=='/fixture/old':return self.send(200,'old account',headers={'Set-Cookie':cookie('fixture_access','old')})
    if url.path=='/fixture/callback':
     jar=self.jar()
     if jar.get('fixture_state') is None or jar.get('fixture_verifier') is None:return self.json(403,{'error':'OAuth cookies missing at app origin'})
     return self.send(303,b'',headers={'Location':app+'/photos','Set-Cookie':[cookie('fixture_access','chosen'),cookie('fixture_state','',0),cookie('fixture_verifier','',0)]})
    if url.path=='/photos':return self.json(200,{'identity':self.jar().get('fixture_access').value if self.jar().get('fixture_access') else None})
   self.send(404,b'')
  def do_POST(self):
   self.headers['X-Forwarded-Proto']='https';self.headers['X-Forwarded-Host']=self.headers['Host']
   if self.headers.get('X-NAS-Request')!='1' or self.headers.get('Content-Type')!='application/json':return self.json(403,{'error':'CSRF headers required'})
   data=json.loads(self.rfile.read(min(int(self.headers.get('Content-Length',0)),8192)))
   if entry.post(self,data):return
   if not self.authenticated():return self.json(401,{'error':'fixture login required'})
   try:entry.start(self,data)
   except Exception as error:self.json(403,{'error':str(error)})
 server=http.server.ThreadingHTTPServer(('127.0.0.1',0),H);port=server.server_port;meta='https://nas.entry.test:'+str(port);app='https://photos.entry.test:'+str(port)
 def agent(path,data):
  if data['operation']=='entry-target':return {'origin':app,'cookies':['fixture_state','fixture_verifier'],'clear_cookies':['fixture_access']}
  return {'entry_origin':app,'entry_cookies':{'fixture_state':'state','fixture_verifier':'verifier'},'redirect_url':meta+'/auth/if/flow/garden-account-entry/?flow_token=fixture'}
 entry=Entry(meta,agent,'nas_meta_session');ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);server.socket=ctx.wrap_socket(server.socket,server_side=True)
 (directory/'fixture.json').write_text(json.dumps({'meta':meta,'app':app,'spki':base64.b64encode(hashlib.sha256(der).digest()).decode()}))
 signal.signal(signal.SIGTERM,lambda *_:threading.Thread(target=server.shutdown,daemon=True).start())
 print('READY: isolated HTTPS fixture, no production data or credentials',flush=True)
 try:server.serve_forever()
 finally:server.server_close();key.unlink(missing_ok=True);cert.unlink(missing_ok=True)
if __name__=='__main__':main()
