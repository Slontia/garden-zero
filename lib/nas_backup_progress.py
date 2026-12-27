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
   if any(type(value) in (int,float) and value>self.row.get(key,0) for key,value in values.items() if key in ('processed_bytes','verified_bytes','uploaded_bytes','downloaded_bytes')):self.row['last_progress_at']=time.time()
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
     if count>previous:self.row['last_progress_at']=time.time()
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
 if type(row.get('updated_at')) not in (int,float) or not math.isfinite(row['updated_at']):return None
 row['stale']=not -5<=time.time()-row['updated_at']<=10
 enrich(c,account,row)
 return row

# Agent-only, bounded per-account caches; no history download or file-tree scan.
_ESTIMATES={};_RATES={};_ACTIVITY={};_CACHE_LOCK=threading.Lock()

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
  activity(c,account,row)
  total=row.get('total_bytes');estimated=False
  if total is None:total=baseline_size(c,account,row);estimated=total is not None
  if type(total) is int and total>0:
   row['estimated_total_bytes']=total;row['total_is_estimate']=estimated
   verified=max(0,row.get('verified_bytes',0))
   if verified<total or not estimated:row['remaining_bytes']=max(0,total-verified)
  key=(row.get('task'),row.get('resource'),row.get('resumed_bytes',0));cached=_RATES.get((c['host'],account['id']))
  if not cached or cached[0]!=key:cached=(key,deque(maxlen=256));_RATES[(c['host'],account['id'])]=cached
  if len(_RATES)>64:_RATES.pop(next(iter(_RATES)))
  samples=cached[1];now=time.monotonic();verified=max(0,row.get('verified_bytes',0)-row.get('resumed_bytes',0))
  if not samples or now-samples[-1][0]>=1:samples.append((now,verified))
  while len(samples)>2 and now-samples[0][0]>600:samples.popleft()
  if len(samples)>1 and now-samples[0][0]>=30 and not row['stale']:
   rate=(verified-samples[0][1])/(now-samples[0][0])
   if rate>0 and row.get('remaining_bytes',0)>0:row['eta_seconds']=math.ceil(row['remaining_bytes']/rate)


def activity(c,account,row):
 """Recent counter deltas, including old workers; heartbeat is not progress."""
 cachekey=(c['host'],account['id']);task=row.get('task');now=time.time()
 cached=_ACTIVITY.get(cachekey)
 if not cached or cached['task']!=task:
  cached={'task':task,'samples':deque(maxlen=64),'last':None,'started':now,'counters':{}};_ACTIVITY[cachekey]=cached
 if len(_ACTIVITY)>64:_ACTIVITY.pop(next(iter(_ACTIVITY)))
 stamp=row.get('updated_at');samples=cached['samples']
 valid=lambda n:type(n) in (int,float) and math.isfinite(n) and n>=0
 persisted=row.get('last_progress_at')
 if valid(persisted) and persisted<=now:cached['last']=max(cached['last'] or 0,persisted)
 if valid(stamp) and not row['stale'] and (not samples or stamp>samples[-1][0]):
  counters={k:row.get(k) for k in ('uploaded_bytes','downloaded_bytes','processed_bytes','verified_bytes') if valid(row.get(k))}
  old=cached['counters']
  if any(k in old and v>old[k] for k,v in counters.items()):cached['last']=stamp
  cached['counters']=counters
  samples.append((stamp,counters))
  while len(samples)>1 and stamp-samples[0][0]>30:samples.popleft()
 row['last_progress_at']=cached['last']
 for direction in ('uploaded','downloaded'):
  field=direction+'_bytes';rate=None
  if not row['stale'] and len(samples)>1:
   first,last=samples[0],samples[-1];duration=last[0]-first[0]
   if duration>=1 and field in first[1] and field in last[1] and last[1][field]>=first[1][field]:rate=(last[1][field]-first[1][field])/duration
  row[direction+'_recent_speed']=rate
 if row['stale']:row['activity']='stale'
 elif cached['last'] is None:row['activity']='observing' if now-cached['started']<30 else 'waiting'
 else:row['activity']='progressing' if now-cached['last']<=30 else 'waiting'
