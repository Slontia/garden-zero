#!/usr/bin/env python3
"""Explicit live fixture lifecycle. Creates/removes ONLY an empty, uniquely identified test user.
Run prepare, then verify-app-accounts-browser.ps1, then cleanup. No service restart.
"""
import argparse,json,os,subprocess,sys,time,uuid
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from nasctl import cfg,application_lock,DOCKER
from nas_accounts import action,read,save,adapter
NAME='Garden Zero acceptance fixture'

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('operation',choices=['prepare','cleanup']);args=parser.parse_args()
 c=cfg();host=Path(c['host']);fixture=host/'runtime/account-acceptance.json'
 from nas_apps import APPS
 app=next(key for key,value in APPS.items() if value.get('accounts',{}).get('adapter')=='immich_oidc')
 if args.operation=='prepare':
  if fixture.exists():raise RuntimeError('Existing test fixture must be checked/cleaned first')
  key=str(uuid.uuid4());fd=os.open(fixture,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
  with os.fdopen(fd,'w') as stream:json.dump({'id':key,'app':app,'name':NAME},stream)
  action(c,{'app':app,'operation':'create','request_id':key,'name':NAME})
  rows=action(c,{'app':app,'operation':'list'})['accounts'];assert any(r['id']==key and r['can_enter'] for r in rows)
  print('PASS: empty account created; run browser acceptance and finally cleanup');return
 payload=json.loads(fixture.read_text());assert payload['app']==app and payload['name']==NAME;key=payload['id']
 with application_lock(app,{'action':'clean-account-test-fixture'}):
  state=read(c,app);row=state['accounts'][key];assert row['name']==NAME
  client=adapter(c,app);client.ready();user=next((u for u in client.admin('/admin/users?withDeleted=true') if u['id']==row.get('user_id')),None)
  if user:
   assert user['email']==row['email'] and not user['isAdmin'] and user['quotaUsageInBytes']==0
   stats=client.admin('/admin/users/'+row['user_id']+'/statistics');assert sum(stats.values())==0
  if row.get('identity'):client.identity('disable',pk=row['identity']['pk'])
  if user:
   if user.get('deletedAt'):client.admin('/admin/users/'+row['user_id']+'/restore',{},'POST')
   client.admin('/admin/users/'+row['user_id'],{'force':True},'DELETE')
   for i in range(30):
    if not any(u['id']==row['user_id'] for u in client.admin('/admin/users?withDeleted=true')):break
    time.sleep(1)
   else:raise RuntimeError('Temporary user cleanup still pending; keep fixture for retry')
  if row.get('identity'):
   # Native management shell, fixed test PK and assertions. Never delete an unverified identity.
   code="from authentik.core.models import User\nu=User.objects.filter(pk="+str(int(row['identity']['pk']))+").first()\nif u:\n assert u.attributes.get('garden_account_app')=="+repr(app)+" and not u.is_active and u.email=="+repr(row['email'])+"\n u.delete()\nprint('TEST_IDENTITY_REMOVED')"
   result=subprocess.run(DOCKER+['exec','-i',client.identity_container,'ak','shell'],input=code,text=True,capture_output=True,timeout=45)
   assert result.returncode==0 and 'TEST_IDENTITY_REMOVED' in result.stdout
  del state['accounts'][key];save(c,app,state);fixture.unlink()
  print('PASS: temporary empty account and identity removed; original account retained')
if __name__=='__main__':main()
