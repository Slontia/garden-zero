"""Git-only public keys. No host authorized_keys, shells or application restarts."""
import base64,hashlib,os,stat,subprocess,tempfile
from pathlib import Path

ALGORITHMS={'ssh-ed25519','ssh-rsa','ecdsa-sha2-nistp256','ecdsa-sha2-nistp384','ecdsa-sha2-nistp521','sk-ssh-ed25519@openssh.com','sk-ecdsa-sha2-nistp256@openssh.com'}
LIMIT=256*1024

def capability():
 from nas_registry import APPS
 return next((key,app['git_ssh']) for key,app in APPS.items() if app.get('git_ssh'))

def parse(value,validate=False):
 if not isinstance(value,str) or len(value.encode())>16384:raise RuntimeError('请输入单个 OpenSSH 公钥，不能提交私钥')
 value=value.strip()
 if not value or any(ord(c)<32 for c in value):raise RuntimeError('公钥必须为一行，不能包含私钥或额外配置')
 parts=value.split()
 if len(parts)<2 or parts[0] not in ALGORITHMS:raise RuntimeError('仅接受标准 SSH 公钥，不接受私钥或 authorized_keys 选项')
 try:
  blob=base64.b64decode(parts[1],validate=True);size=int.from_bytes(blob[:4],'big')
  if not size or blob[4:4+size].decode()!=parts[0]:raise ValueError()
 except (ValueError,UnicodeError):raise RuntimeError('公钥格式无效') from None
 normalized=' '.join(parts)
 if validate:
  result=subprocess.run(['ssh-keygen','-lf','/dev/stdin','-E','sha256'],input=normalized+'\n',text=True,capture_output=True,timeout=5)
  if result.returncode:raise RuntimeError('公钥校验失败，请提交 .pub 文件内容')
  if parts[0]=='ssh-rsa' and int(result.stdout.split()[0])<2048:raise RuntimeError('RSA 公钥至少需要 2048 位')
 fingerprint='SHA256:'+base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
 return {'fingerprint':fingerprint,'algorithm':parts[0],'name':' '.join(parts[2:]) or '未命名设备','value':normalized}

def read(c):
 path=Path(c['host'])/'state/git/authorized_keys'
 if path.is_symlink() or any(p.is_symlink() for p in path.parents):raise RuntimeError('Git 公钥路径不能是符号链接')
 info=path.stat()
 if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>LIMIT:raise RuntimeError('Git 公钥配置异常，拒绝修改')
 return path,path.read_text()

def summary(c):
 try:
  _,text=read(c);rows=[];unmanaged=0
  for line in text.splitlines():
   if not line.strip() or line.lstrip().startswith('#'):continue
   try:row=parse(line)
   except RuntimeError:unmanaged+=1;continue
   rows.append({k:row[k] for k in ('fingerprint','algorithm','name')})
  return {'state':'configured' if rows or unmanaged else 'awaiting_public_key','keys':rows,'unmanaged_keys':unmanaged}
 except FileNotFoundError:return {'state':'awaiting_public_key','keys':[],'unmanaged_keys':0}
 except (OSError,RuntimeError):return {'state':'unavailable','keys':[],'error':'无法读取 Git 公钥配置'}

def save(path,text):
 fd,name=tempfile.mkstemp(prefix='.git-keys-',dir=path.parent)
 try:
  os.fchmod(fd,0o600)
  with os.fdopen(fd,'w') as f:f.write(text);f.flush();os.fsync(f.fileno())
  os.replace(name,path)
 finally:Path(name).unlink(missing_ok=True)

def runtime(c,text):
 from nas_commands import inventory
 from nas_runtime import docker
 _,spec=capability();row=next((r for r in inventory(c) if r['service']==spec['service'] and r['state']=='running'),None)
 if row is None:return False
 # sshd reads this file for each NEW authentication. Existing sessions survive.
 code="""import sys,os,tempfile,hashlib
from pathlib import Path
data=sys.stdin.buffer.read(262145)
assert len(data)<=262144 and hashlib.sha256(data).hexdigest()==sys.argv[1]
fd,p=tempfile.mkstemp(dir='/run',prefix='.git-keys-')
try:
 os.fchmod(fd,0o644)
 with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
 os.replace(p,'/run/authorized_keys')
finally:Path(p).unlink(missing_ok=True)
"""
 result=subprocess.run(docker(c)+['exec','-i','--user','0',row['name'],'/usr/local/bin/python','-c',code,hashlib.sha256(text.encode()).hexdigest()],input=text,text=True,capture_output=True,timeout=15)
 if result.returncode:raise RuntimeError('无法使 Git 公钥配置生效')
 return True

def change(c,operation,value):
 from nas_operations import application_lock
 from nas_state import audit
 app,_=capability()
 with application_lock(app,{'action':operation}, c=c):
  path,original=read(c);lines=original.splitlines();target=None
  if operation=='git-key-add':
   target=parse(value,validate=True)
   for line in lines:
    try:existing=parse(line)
    except RuntimeError:continue
    if existing['fingerprint']==target['fingerprint']:return {'state':'unchanged','fingerprint':target['fingerprint']}
   if len(summary(c)['keys'])>=128:raise RuntimeError('Git 公钥数量已达上限')
   updated=original.rstrip('\n')+('\n' if original else '')+target['value']+'\n'
  elif operation=='git-key-remove':
   kept=[]
   for line in lines:
    try:row=parse(line)
    except RuntimeError:row=None
    if row and row['fingerprint']==value:target=row
    else:kept.append(line)
   if target is None:raise RuntimeError('公钥已不存在，请刷新后重试')
   updated='\n'.join(kept)+('\n' if kept else '')
  else:raise RuntimeError('未知 Git 公钥操作')
  if len(updated.encode())>LIMIT:raise RuntimeError('Git 公钥文件已达容量上限')
  save(path,updated)
  try:active=runtime(c,updated)
  except Exception:
   save(path,original)
   try:runtime(c,original)
   except Exception:audit(c,'git-key-runtime-rollback-failed',{'fingerprint':target['fingerprint']})
   raise
  audit(c,operation,{'fingerprint':target['fingerprint'],'active':active})
  return {'state':'active' if active else 'saved','fingerprint':target['fingerprint']}
