"""Persisted instance selection and operation audit, independent of orchestration."""
import datetime,fcntl,json,os,tempfile
from pathlib import Path
from nas_registry import MODULES, MODULE_POLICY, required_modules

def audit(c,action,detail):
 p=Path(c['host'])/'logs/operations.jsonl'
 with p.open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  f.write(json.dumps({'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'action':action,'detail':detail},ensure_ascii=False)+'\n')

def desired_state(c):
 path=Path(c['host'])/'state/desired-modules.json'
 try:state=json.loads(path.read_text()) if path.exists() else None
 except (OSError,ValueError) as error:raise RuntimeError('Cannot read persisted service selection') from error
 if state is None:
  legacy=read_state(c,'autostart.json',c['autostart']);disabled=read_state(c,'disabled.json',[])
  modules=[m for m in legacy if m not in disabled]
  state={'schema':1,'modules':modules,'ml_preference':'ml' in modules}
 if isinstance(state,dict) and isinstance(state.get('modules'),list):state={**state,'modules':[m for m in state['modules'] if m!='files']}
 if state.get('schema')!=1 or not isinstance(state.get('modules'),list) or any(m not in MODULES for m in state['modules']):raise RuntimeError('Invalid persisted service selection')
 state={**state,'modules':list(dict.fromkeys(state['modules']+required_modules(c)))}
 state['modules']=[m for m in state['modules'] if not MODULE_POLICY.get(m,{}).get('parent') or MODULE_POLICY[m]['parent'] in state['modules']]
 return state

def remember(c,modules,enabled):
 with open(Path(c['host'])/'state/.desired-modules.lock','a') as stream:
  fcntl.flock(stream,fcntl.LOCK_EX)
  _remember(c,modules,enabled)

def _remember(c,modules,enabled):
 state=desired_state(c);selection=set(state['modules'])
 selection.update(modules) if enabled else selection.difference_update(modules)
 for module in modules:
  spec=MODULE_POLICY.get(module,{})
  if spec.get('preference') and (spec.get('parent') not in modules or enabled):state[spec['preference']]=enabled
 state['modules']=[m for m in MODULES if m in selection or MODULE_POLICY.get(m,{}).get('required')]
 path=Path(c['host'])/'state/desired-modules.json'
 fd,tmp=tempfile.mkstemp(prefix='.desired-',dir=path.parent)
 try:
  with os.fdopen(fd,'w') as stream:
   json.dump(state,stream);stream.flush();os.fsync(stream.fileno())
  os.replace(tmp,path)
 finally:
  if Path(tmp).exists():Path(tmp).unlink()

def autostart(c):
 # Compatibility for host scripts; browser authentication never calls this.
 return desired_state(c)['modules']

def read_state(c,name,default):
 p=Path(c['host'])/'state'/name
 try:return json.loads(p.read_text())
 except (OSError,ValueError):return default
