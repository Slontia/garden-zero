#!/usr/bin/env python3
"""Application API semantics without starting production containers."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
from pathlib import Path as _NasPath
_nas_sys.path.insert(0,str(_NasPath(__file__).resolve().parents[1]/'lib'))
from unittest.mock import patch
import nasctl as n
import nas_lifecycle, nas_commands, nas_operations
import nas_apps as a
checks=[]
def check(name,value):
 if not value:raise AssertionError(name)
 checks.append(name)
def rejects(name,fn):
 try:fn()
 except RuntimeError:checks.append(name);return
 raise AssertionError(name)
modules={m:{'state':'ready','containers':[{'service':s,'state':'running','health':'healthy'} for s in services]} for m,services in n.MODULES.items()}
apps=a.snapshot({},modules,{'ml_preference':True})
check('five applications cover NAS services and exclude external ingress',len(apps)==5 and sorted(s for x in apps.values() for s in x['services'])==sorted(s for module,group in n.MODULES.items() for s in group))
check('log tabs expose registered per-application sources',{x['id'] for x in apps['immich']['log_sources']}=={'immich-server','cache','immich-machine-learning'})
check('intelligence is a logical feature not a separate app',apps['immich']['features'][0]['id']=='intelligence' and 'ml' not in apps)
modules['immich']={'state':'stopped','containers':[]};modules['ml']={'state':'stopped','containers':[]}
app=a.snapshot({},modules,{'ml_preference':True})['immich'];check('stopped parent retains preference but disables feature',not app['features'][0]['available'] and app['features'][0]['enabled'] and not app['features'][0]['active'])
with patch.object(nas_commands,'inventory',return_value=[]),patch.object(nas_lifecycle,'start') as start:
 rejects('feature enable rejects stopped parent before any start',lambda:a.feature({},'immich','intelligence',True));check('rejected feature cannot implicitly start album',not start.called)
with patch.object(nas_lifecycle,'inventory',return_value=[]):rejects('legacy ML start cannot bypass parent requirement',lambda:n.start({'host':'/nonexistent'},'ml'))
with patch.object(nas_lifecycle,'stop') as stop:
 a.power({},'immich',False);check('app power delegates grouped album lifecycle',stop.call_args.args==({},'immich'))
rejects('SMB is no longer controlled as an application',lambda:a.power({},'files',True))
check('SMB logs belong to platform',any(row['id']=='smb' for row in apps['platform']['log_sources']))
rejects('protected platform cannot be switched off',lambda:a.power({},'platform',False))
rejects('only boolean enabled values accepted',lambda:a.power({},'joplin','true'))
rejects('arbitrary feature names cannot control containers',lambda:a.feature({},'immich','database',False))
with patch.object(nas_commands,'output') as output:
 rejects('logs reject unrelated Docker service',lambda:a.log_text({},'outside-project',True));check('invalid log service executes no command',not output.called)
check('terminal escape codes stripped without dropping text',a.clean_log('\x1b[31merror\x1b[0m\n\x1b]0;window-title\x07done')=='error\ndone')
check('identity query credentials are redacted from application logs',a.clean_log('/auth/end-session/?id_token_hint=private&client_id=garden')=='/auth/end-session/?id_token_hint=[redacted]&client_id=garden')
check('one-time client codes are redacted from application logs',a.clean_log('GET /api/login_with_code/123456789 (200)')=='GET /api/login_with_code/[redacted] (200)')
check('cloud broker credentials are redacted from logs',a.clean_log('/alicloud/renewapi?refresh_ui=private&client_key=secret')=='/alicloud/renewapi?refresh_ui=[redacted]&client_key=[redacted]')
print('PASS:',len(checks),'application abstraction/dependency checks')
