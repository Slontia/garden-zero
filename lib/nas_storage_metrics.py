"""Group capacity by verified filesystem identity; never sum overlapping usages."""
import hashlib,json,subprocess,threading,time
from pathlib import Path

_DB_CACHE={}
_DB_LOCK=threading.Lock()

def filesystem(path):
    rows=json.loads(subprocess.check_output(['findmnt','-J','-T',str(path),'-o','UUID,MAJ:MIN,FSTYPE'],text=True,timeout=3))['filesystems']
    if len(rows)!=1:raise ValueError('Ambiguous filesystem')
    row=rows[0]
    identity=(row.get('uuid') or row['maj:min'],row['fstype'])
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:20]

def groups(c,disks):
    result={}
    for role,key,path in [('data','ssd',c['data']),('runtime','backup',c['host']),('database','database',c['mount'])]:
        sample=disks.get(key,{})
        try:
            if sample.get('state')=='unavailable' or not sample.get('total'):raise ValueError('Unavailable')
            identity=filesystem(path)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):identity='unknown-'+role
        entry=result.setdefault(identity,{'id':identity,'roles':[],'capacity':sample.copy()})
        entry['roles'].append(role)
        # An explicit host backing limit takes precedence over virtual capacity.
        if role=='runtime':entry['capacity']=sample.copy()
    return list(result.values())

def database_usage(c,containers):
    available=any(r.get('Config',{}).get('Labels',{}).get('com.docker.compose.service')=='database' and r.get('State',{}).get('Status')=='running' and r.get('State',{}).get('Health',{}).get('Status')=='healthy' for r in containers)
    if not available:return {'state':'unavailable'}
    key=(c['host'],c['project'])
    with _DB_LOCK:
        previous=_DB_CACHE.get(key)
        if previous and time.monotonic()-previous[0]<300:return previous[1]
        try:
            from nas_runtime import docker
            query='SELECT COALESCE(SUM(pg_database_size(oid)),0)::bigint FROM pg_database WHERE NOT datistemplate;'
            raw=subprocess.check_output(docker(c)+['exec','-e','PGOPTIONS=-c statement_timeout=2000',c['project']+'-database-1','psql','-X','-U','postgres','-d','postgres','-At','-v','ON_ERROR_STOP=1','-c',query],text=True,stderr=subprocess.DEVNULL,timeout=4)
            size=int(raw.strip())
            if size<0:raise ValueError('Negative size')
            value={'state':'ready','bytes':size,'sampled_at':time.time()}
        except (OSError,ValueError,subprocess.SubprocessError):value={'state':'unavailable'}
        _DB_CACHE[key]=(time.monotonic(),value)
        return value
