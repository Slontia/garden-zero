"""Optional platform capabilities, separate from business applications."""
from pathlib import Path

from nas_registry import BUILTINS

def power(c, key, enabled):
 from nas_operations import resource_lock
 from nas_lifecycle import start,stop
 if key not in BUILTINS or type(enabled) is not bool:
  raise RuntimeError('Invalid built-in capability operation')
 with resource_lock('builtin-'+key, {'action':'builtin-power','enabled':enabled}, c=c):
  (start if enabled else stop)(c, BUILTINS[key]['module'])

def snapshot(c):
 from nas_commands import inventory
 from nas_state import desired_state
 from nas_operations import application_operations
 from nas_ports import advertised,public_hosts
 from nas_remote import network_status
 rows=inventory(c);desired=desired_state(c);operations=application_operations(c=c)
 hosts=public_hosts(c);host=network_status(c).get('dns','')
 result={}
 for key,item in BUILTINS.items():
  selected=[row for row in rows if row['service'] in item['services']]
  ready=len(selected)==len(item['services']) and all(row['state']=='running' and row['health']=='healthy' for row in selected)
  running=any(row['state'] in ('running','restarting','paused') for row in selected)
  result[key]={'ready':ready,'running':running,'selected':item['module'] in desired['modules'],
               'state':'ready' if ready else 'stopped' if not selected or all(row['state']=='exited' for row in selected) else 'unavailable',
               'host':hosts.get(item['port'],host),'operation':operations.get('builtin-'+key),'share':item['share'],'port':advertised(c)[item['port']]}
 return {'capabilities':result,'host':host,
         'storage_blocked':(Path(c['host'])/'state/deployment-blocked').exists()}
