#!/usr/bin/env python3
"""Resolve pinned remote images and local builds; never silently fall back to tags."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import argparse,json,os,subprocess,ipaddress
from pathlib import Path
from nas_configuration import cfg
from nas_runtime import docker
from nas_updates import effective_locks
LOCAL={'NAS_WEB_IMAGE','NAS_SERVICES_IMAGE','CLOUD_BACKUP_IMAGE'}
EXPECTED=LOCAL|{'OPENLIST_IMAGE','RCLONE_IMAGE','IMMICH_SERVER_IMAGE','IMMICH_ML_IMAGE','POSTGRES_IMAGE','VALKEY_IMAGE','SYNCTHING_IMAGE','RESTIC_IMAGE','JOPLIN_IMAGE','AUTHENTIK_IMAGE'}
def resolve(c):
 locks=effective_locks(c);versions={};missing=[]
 if set(locks)!=EXPECTED:raise RuntimeError('Incomplete or unexpected image lock manifest')
 for name,item in locks.items():
  ref=item['source'] if name in LOCAL else item['image']
  if name not in LOCAL and '@sha256:' not in ref:raise RuntimeError('Remote image is not digest pinned: '+name)
  try:info=json.loads(subprocess.check_output(docker(c)+['image','inspect',ref],stderr=subprocess.DEVNULL,text=True))[0]
  except subprocess.CalledProcessError:missing.append(name);continue
  if info['Architecture']!=item.get('architecture',info['Architecture']):raise RuntimeError('Image architecture not validated: '+name)
  if name not in LOCAL:
   from nas_images import locked_identity
   locked_identity(info,item)
  image=info['Id'] if name in LOCAL else ref
  versions[name]={'source':item['source'],'image':image,'id':info['Id'],'architecture':info['Architecture']}
 return versions,missing

def generate(c,*,write=True):
 host=Path(c['host']);versions,missing=resolve(c)
 if missing:raise RuntimeError('Images not available locally; build/pull first: '+','.join(missing))
 from nas_remote import endpoints
 remote=endpoints(c)
 existing={}
 if (host/'config/compose.env').exists():
  for line in (host/'config/compose.env').read_text().splitlines():
   if '=' in line:
    k,v=line.split('=',1);existing[k]=v
 listeners=c.get('network_listeners',{});tcp4=str(ipaddress.IPv4Address(listeners.get('tcp_ipv4','127.0.0.1')));tcp6=str(ipaddress.IPv6Address(listeners.get('tcp_ipv6','::1')));smb= c.get('ports',{}).get('smb',1445)
 if ipaddress.ip_address(tcp4).is_unspecified or ipaddress.ip_address(tcp6).is_unspecified or type(smb)!=int or not 1<=smb<=65535:raise RuntimeError('Explicit TCP listen addresses and valid SMB port required')
 from nas_ports import configured
 host_ports=configured(c)
 values={'NAS_TCP_IPV4':tcp4,'NAS_TCP_IPV6':tcp6,'NAS_SMB_PORT':str(smb),'NAS_PUBLIC_ORIGIN':remote.get('meta',''),'NAS_PUBLIC_HOST':remote.get('name','nas.invalid'),'NAS_PROXY_ADDRESS':c.get('remote_access',{}).get('proxy_address','host-gateway'),'NAS_HOST':c['host'],'NAS_DATA':c['data'],'NAS_POSTGRES_DATA':str(Path(c['mount'])/'postgres'),'NAS_HTTP_PROXY':existing.get('NAS_HTTP_PROXY',os.environ.get('http_proxy',os.environ.get('HTTP_PROXY',''))),'NAS_HTTPS_PROXY':existing.get('NAS_HTTPS_PROXY',os.environ.get('https_proxy',os.environ.get('HTTPS_PROXY',''))),**{k:v['image'] for k,v in versions.items()}}
 from nas_runtime import control_dir
 values['NAS_CONTROL_DIR']=str(control_dir(c))
 from nas_cache import environment
 values.update(environment(c))
 values.update({'NAS_'+key.upper()+'_PORT':str(port) for key,port in host_ports.items()})
 if any(any(ch in value for ch in '\r\n$') for value in values.values()):raise RuntimeError('Environment value requires explicit escaping; refusing write')
 if c.get('sso',{}).get('enabled'):
  values.update({'NAS_SSO_CONFIG':'/credentials/sso.json','NAS_META_SSO_SOURCE':str(host/'config/sso-meta.json'),'NAS_FILES_SSO_SOURCE':str(host/'config/sso-files.json')})
 if write:
  (host/'config/saml').mkdir(exist_ok=True)
  # Actual per-host resolution is private. Public version locks are never rewritten.
  for path,data in [(host/'config/compose.env',''.join(k+'='+v+'\n' for k,v in values.items())),(Path(c['host'])/'config/versions.json',json.dumps(versions,indent=2)+'\n')]:
   if path.is_symlink():raise RuntimeError('Environment/configuration target is a symlink')
   path.write_text(data)
 return {'images':len(versions),'state':'prepared' if write else 'validated','public_locks_modified':False}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');a=p.parse_args()
 try:print(json.dumps(generate(cfg(),write=not a.check)))
 except Exception as error:raise SystemExit('Environment preparation refused: '+str(error))
