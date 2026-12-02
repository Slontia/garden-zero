"""Isolated browser-bound handoff security tests; never contacts NAS/IdP."""
import http.cookies,json,sys,unittest,urllib.parse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'web'))
from account_entry import Entry,PREFIX,origin
META='https://nas.example.test';APP='https://immich.nas.example.test'
class Handler:
 def __init__(self,url,cookies='',auth=False):
  p=urllib.parse.urlsplit(url);self.path=p.path;self.headers={'X-Forwarded-Proto':p.scheme,'X-Forwarded-Host':p.netloc,'Cookie':cookies};self.auth=auth;self.output=None
 def authenticated(self):return self.auth
 def send(self,status,body,content='',headers=None):self.output=(status,body,headers or {})
 def json(self,status,data):self.send(status,data)
class Tests(unittest.TestCase):
 def setUp(self):
  self.time=100.;self.calls=[];self.entry=Entry(META,self.agent,'nas_meta_session',lambda:self.time)
 def agent(self,path,data):
  self.calls.append(data)
  if data['operation']=='entry-target':return {'origin':APP,'cookies':['app_state','app_verifier'],'clear_cookies':['app_access']}
  return {'entry_origin':APP,'entry_cookies':{'app_state':'state','app_verifier':'verifier'},'redirect_url':META+'/auth/if/flow/garden-account-entry/?flow_token=fixture'}
 def begin(self):
  h=Handler(META+'/api/action','nas_meta_session=owner',True);self.entry.start(h,{'action':'app-account','app':'fixture','id':'id','operation':'enter'})
  url=h.output[1]['redirect_url'];h=Handler(url);self.entry.get(h,urllib.parse.urlsplit(url));cookie=h.output[2]['Set-Cookie'];jar=http.cookies.SimpleCookie(cookie);browser='; '.join(k+'='+v.value for k,v in jar.items());approval=h.output[2]['Location'];query=urllib.parse.parse_qs(urllib.parse.urlsplit(approval).query);return browser,approval,{k:v[0] for k,v in query.items()}
 def approve(self,data,session='owner'):
  h=Handler(META+PREFIX+'/approve','nas_meta_session='+session,True);self.entry.post(h,data);return h
 def test_cross_domain_happy_path_and_one_use(self):
  browser,url,data=self.begin();h=Handler(url,'nas_meta_session=owner',True);self.entry.get(h,urllib.parse.urlsplit(url));self.assertEqual(h.output[0],200)
  h=self.approve(data);self.assertEqual(h.output[0],200);finish=h.output[1]['redirect_url'];h=Handler(finish,browser);self.entry.get(h,urllib.parse.urlsplit(finish));self.assertEqual(h.output[0],303)
  cookies=h.output[2]['Set-Cookie'];self.assertTrue(all('Domain=' not in x for x in cookies));self.assertTrue(all('Secure' in x and 'HttpOnly' in x for x in cookies));self.assertTrue(any(x.startswith('app_access=') and 'Max-Age=0' in x for x in cookies))
  h=Handler(finish,browser);self.entry.get(h,urllib.parse.urlsplit(finish));self.assertEqual(h.output[0],403)
 def test_other_management_session_cannot_approve(self):
  _,_,data=self.begin();h=self.approve(data,'other');self.assertEqual(h.output[0],403);self.assertEqual(len(self.calls),1)
 def test_wrong_destination_browser_and_host_fail_without_consuming(self):
  browser,_,data=self.begin();finish=self.approve(data).output[1]['redirect_url']
  for url,cookies in [(finish,''),(finish.replace(APP,'https://evil.example.test'),browser)]:
   h=Handler(url,cookies);self.entry.get(h,urllib.parse.urlsplit(url));self.assertEqual(h.output[0],403)
  h=Handler(finish,browser);self.entry.get(h,urllib.parse.urlsplit(finish));self.assertEqual(h.output[0],303)
 def test_expiration_and_finish_before_approval(self):
  browser,_,data=self.begin();url=APP+PREFIX+'/finish?intent='+data['intent'];h=Handler(url,browser);self.entry.get(h,urllib.parse.urlsplit(url));self.assertEqual(h.output[0],403)
  self.time+=181;self.assertEqual(self.approve(data).output[0],403)
 def test_repeated_approval_and_missing_proof(self):
  _,_,data=self.begin();bad={**data,'approval':'wrong'};self.assertEqual(self.approve(bad).output[0],403)
  self.assertEqual(self.approve(data).output[0],200);self.assertEqual(self.approve(data).output[0],403);self.assertEqual(len(self.calls),2)
 def test_http_and_wrong_origin_start_rejected(self):
  for url in ('http://nas.example.test/api/action','https://evil.example.test/api/action'):
   with self.assertRaises((PermissionError,ValueError)):self.entry.start(Handler(url,'nas_meta_session=owner',True),{'app':'fixture','id':'id'})
  self.assertEqual(self.calls,[])
 def test_unknown_helper_does_not_launch_management_login(self):
  h=Handler(APP+PREFIX+'/unknown');self.assertTrue(self.entry.get(h,urllib.parse.urlsplit(APP+PREFIX+'/unknown')));self.assertEqual(h.output[0],404)
  self.assertTrue(self.entry.post(h,{}));self.assertEqual(h.output[0],405)
 def test_canonical_origin_and_invalid_inputs(self):
  self.assertEqual(origin('https://NAS.example.test:443/'),META)
  for value in ('https://@nas.example.test','https://nas.example.test:0','https://nas.example.test/a','https://nas.example.test\n'):
   with self.assertRaises(ValueError):origin(value)
 def test_no_cookie_or_oauth_material_in_management_json(self):
  h=Handler(META+'/api/action','nas_meta_session=owner',True);self.entry.start(h,{'app':'fixture','id':'id'});self.assertEqual(set(h.output[1]),{'redirect_url'});self.assertNotIn('flow_token',json.dumps(h.output[1]))
if __name__=='__main__':unittest.main()
