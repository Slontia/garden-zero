"""Host endpoint defaults, shared by setup, Compose generation and local adapters."""
ENDPOINTS={
 'cloud':{'service':'cloud-gateway','port':5244,'tcp_listener':False},
 'identity':{'service':'authentik-server','port':9000,'tcp_listener':False},
 'database':{'service':'database','port':15432,'tcp_listener':False,'user_only':True},
 'meta':{'service':'meta','port':8080,'tcp_listener':False},
 'knowledge':{'service':'joplin','port':8082,'tcp_listener':False},
 'immich':{'service':'immich-server','port':2283,'tcp_listener':False},
 'git':{'service':'git','port':2222,'tcp_listener':True},
 'syncthing':{'service':'syncthing','port':8384,'tcp_listener':False},
 'sync_data':{'service':'syncthing','port':22000,'tcp_listener':True},
 'smb':{'service':'smb','port':1445,'tcp_listener':True}
}
DEFAULTS={key:value['port'] for key,value in ENDPOINTS.items()}
SERVICES={key:value['service'] for key,value in ENDPOINTS.items()}
TCP={key for key,value in ENDPOINTS.items() if value['tcp_listener']}
def configured(c):
 supplied=c.get('ports',{})
 if not isinstance(supplied,dict):raise RuntimeError('Expected a ports object')
 from nas_runtime import user_mode
 result={key:supplied.get(key,value) for key,value in DEFAULTS.items() if not ENDPOINTS[key].get('user_only') or user_mode(c)}
 if any(type(v) is not int or not 1<=v<=65535 for v in result.values()) or len(set(result.values()))!=len(result):raise RuntimeError('Host ports must be distinct integers in 1..65535')
 return result

def local(c,key,path=''):
 return 'http://127.0.0.1:'+str(configured(c)[key])+path

def advertised(c):
 """Client-facing TCP ports may be forwarded by independently managed ingress."""
 result=configured(c)
 public=c.get('network_listeners',{}).get('public_ports',{})
 if not isinstance(public,dict) or set(public)-TCP or any(type(value) is not int or not 1<=value<=65535 for value in public.values()):
  raise RuntimeError('Expected declared TCP endpoints and valid public ports')
 result.update(public)
 if len({result[key] for key in TCP})!=len(TCP):raise RuntimeError('Public TCP endpoints must use distinct ports')
 return result


def public_hosts(c):
 """Declared client DNS/IP names; no DNS edits or listener changes here."""
 import ipaddress,re
 value=c.get('network_listeners',{}).get('public_hosts',{})
 if not isinstance(value,dict) or set(value)-TCP:
  raise RuntimeError('Expected registered TCP endpoint host names')
 result={}
 for key,host in value.items():
  if not isinstance(host,str) or not host or len(host)>253 or '%' in host:
   raise RuntimeError('Invalid public TCP host')
  try:result[key]=str(ipaddress.ip_address(host));continue
  except ValueError:pass
  host=host.rstrip('.')
  if not host or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',label) for label in host.split('.')):
   raise RuntimeError('Expected a DNS name or IP without scheme, path or port')
  result[key]=host.lower()
 return result
