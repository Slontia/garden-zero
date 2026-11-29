"""Bounded task-scoped telemetry; no file inventory or credentials."""
import json,math,threading,time,subprocess,re
from collections import deque
from pathlib import Path
from nas_backup_control import ACTIVE,save

class Progress:
 def __init__(self,c,ident):
  control=ACTIVE.get();self.path=Path(c['host'])/'state'/('native-progress-'+ident+'.json')
  self.lock=threading.Lock();self.last=0;self.row={'task':control.row['id'] if control else None,'resource':None,'processed_bytes':0,'verified_bytes':0,'resumed_bytes':0,'uploaded_bytes':0,'downloaded_bytes':0,'total_bytes':None}
 def update(self,force=False,**values):
  with self.lock:
   self.row.update(values);self.flush(force)
 def flush(self,force=False):
  now=time.monotonic()
  if force or now-self.last>=1:
   self.row['updated_at']=time.time();save(self.path,self.row);self.last=now
 def transfer(self,direction):
  previous=0
  def sample(raw):
   nonlocal previous
   if not raw:return
   for line in raw.splitlines()[-5:]:
    try:stats=json.loads(line).get('stats',{});count=stats.get('bytes');speed=stats.get('speed')
    except (ValueError,AttributeError):continue
    if type(count) not in (int,float) or not math.isfinite(count) or count<previous:continue
    with self.lock:
     self.row[direction+'_bytes']+=int(count-previous);previous=count
     if type(speed) in (int,float) and math.isfinite(speed) and speed>=0:self.row[direction+'_speed']=speed
     self.flush()
  return sample

def current(c,account):
 path=Path(c['host'])/'state'/('native-progress-'+account['id']+'.json')
 try:
  if path.is_symlink() or path.stat().st_size>4096:return None
  row=json.loads(path.read_bytes())
 except (OSError,ValueError):return None
 if row.get('task')!=account.get('backup_job',{}).get('task'):return None
 if type(row.get('updated_at')) not in (int,float):return None
 row['stale']=time.time()-row['updated_at']>10
 enrich(c,account,row)
 return row

# Agent-only, bounded per-account caches; no history download or file-tree scan.
_ESTIMATES={};_RATES={};_CACHE_LOCK=threading.Lock()

def baseline_size(c,account,row):
 if row.get('resource')!='data':return None
 from nas_storage import verify
 from nas_stream import identifier
 try:
  statefile=Path(c['host'])/'state/native-cloud.json'
  if statefile.is_symlink() or statefile.stat().st_size>2*1024**2:return None
  state=json.loads(statefile.read_bytes());pending=state['accounts'][account['id']].get('data_pending')
  if not pending or pending.get('parent') is not None:return None
  ident=identifier(pending['id']);expected=pending['identity']['snapshot_uuid'];key=(ident,expected)
  cached=_ESTIMATES.get(account['id'])
  if cached and cached[0]==key and time.monotonic()-cached[1]<60:return cached[2]
  _ESTIMATES[account['id']]=(key,time.monotonic(),None)
  if len(_ESTIMATES)>64:_ESTIMATES.pop(next(iter(_ESTIMATES)))
  verify(c);mount=Path(c['data_storage']['mount']);point=mount/'.garden-zero-streams'/('s-'+ident)
  if point.is_symlink() or point.stat().st_ino!=256:return None
  info=subprocess.run(['btrfs','subvolume','show',str(point)],capture_output=True,text=True,timeout=5,check=True).stdout
  fields=dict((line.strip().split(':',1)[0],line.strip().split(':',1)[1].strip()) for line in info.splitlines() if ':' in line)
  if fields.get('UUID')!=expected or 'readonly' not in fields.get('Flags',''):return None
  groups=subprocess.run(['btrfs','qgroup','show','--raw',str(mount)],capture_output=True,text=True,timeout=5,check=True)
  if 'inconsistent' in groups.stderr.lower() or 'rescan' in groups.stderr.lower():return None
  group='0/'+str(int(fields['Subvolume ID']));size=None
  for line in groups.stdout.splitlines():
   parts=line.split()
   if parts and parts[0]==group:size=int(parts[1]);break
  _ESTIMATES[account['id']]=(key,time.monotonic(),size)
  if len(_ESTIMATES)>64:_ESTIMATES.pop(next(iter(_ESTIMATES)))
  return size
 except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError):return None

def enrich(c,account,row):
 with _CACHE_LOCK:
  total=row.get('total_bytes');estimated=False
  if total is None:total=baseline_size(c,account,row);estimated=total is not None
  if type(total) is int and total>0:
   row['estimated_total_bytes']=total;row['total_is_estimate']=estimated
   verified=max(0,row.get('verified_bytes',0))
   if verified<total or not estimated:row['remaining_bytes']=max(0,total-verified)
  key=(row.get('task'),row.get('resource'),row.get('resumed_bytes',0));cached=_RATES.get(account['id'])
  if not cached or cached[0]!=key:cached=(key,deque(maxlen=256));_RATES[account['id']]=cached
  if len(_RATES)>64:_RATES.pop(next(iter(_RATES)))
  samples=cached[1];now=time.monotonic();verified=max(0,row.get('verified_bytes',0)-row.get('resumed_bytes',0))
  if not samples or now-samples[-1][0]>=1:samples.append((now,verified))
  while len(samples)>2 and now-samples[0][0]>600:samples.popleft()
  if len(samples)>1 and now-samples[0][0]>=30 and not row['stale']:
   rate=(verified-samples[0][1])/(now-samples[0][0])
   if rate>0 and row.get('remaining_bytes',0)>0:row['eta_seconds']=math.ceil(row['remaining_bytes']/rate)
