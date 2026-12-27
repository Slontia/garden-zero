"""Private cloud account state, locking and bounded diagnostic history."""
import contextlib,datetime,fcntl,json,os,re,tempfile
from pathlib import Path
EVENT_LIMIT=4*1024**2
EVENT_ARCHIVES=2

def save(path, value):
    path = Path(path)
    if path.is_symlink():
        raise RuntimeError('Refusing linked cloud configuration')
    fd, temporary = tempfile.mkstemp(prefix='.cloud-', dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists(): Path(temporary).unlink()

def read(path, default):
    return json.loads(path.read_text()) if path.is_file() else default

def metadata(c):
    return read(Path(c['host']) / 'state/cloud-accounts.json', {'schema': 1, 'accounts': []})

def process_alive(job):
    job=job or {}
    try:
        return Path('/proc',str(job['pid']),'stat').read_text().split()[21]==job['process_start']
    except (OSError,KeyError,IndexError):return False

def verification_alive(account):return process_alive(account.get('verification'))

@contextlib.contextmanager
def account_lock(c,blocking=False):
    with (Path(c['host']) / 'state/cloud-account.lock').open('a') as stream:
        try: fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError: raise RuntimeError('网盘账号操作正在进行，请稍后重试')
        yield

def event(c,operation,ident=None,**detail):
    from nas_log_redaction import clean_log
    path=Path(c['host'])/'logs/cloud-events.jsonl';path.parent.mkdir(exist_ok=True)
    record={'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'operation':operation,'account':ident,**detail}
    line=clean_log(json.dumps(record,ensure_ascii=False))
    line=re.sub(r'Bearer\s+[A-Za-z0-9._~-]+','Bearer [redacted]',line,flags=re.I)
    line=re.sub(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+','[redacted-token]',line)
    payload=(line+'\n').encode()
    if len(payload)>65536:
        payload=(json.dumps({'time':record['time'],'operation':operation,'account':ident,'detail_truncated':True,'diagnostic':line.encode()[:32768].decode(errors='ignore')},ensure_ascii=False)+'\n').encode()
    guard=path.with_name('.cloud-events.lock')
    lockfd=os.open(guard,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(lockfd,'a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if any(candidate.is_symlink() for candidate in [path]+[path.with_name(path.name+'.'+str(i)) for i in range(1,EVENT_ARCHIVES+1)]):raise RuntimeError('Linked cloud diagnostic log refused')
        if path.exists() and path.stat().st_size+len(payload)>EVENT_LIMIT:
            for i in range(EVENT_ARCHIVES-1,0,-1):
                source=path.with_name(path.name+'.'+str(i))
                if source.exists():os.replace(source,path.with_name(path.name+'.'+str(i+1)))
            os.replace(path,path.with_name(path.name+'.1'))
        fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'ab') as stream:stream.write(payload)

def update_account(c,ident,**changes):
    with account_lock(c,blocking=True):
        value=metadata(c);account=next(a for a in value['accounts'] if a['id']==ident);account.update(changes)
        save(Path(c['host'])/'state/cloud-accounts.json',value)
