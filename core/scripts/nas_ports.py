"""Host endpoint defaults, shared by setup, Compose generation and local adapters."""
ENDPOINTS={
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
 result={key:supplied.get(key,value) for key,value in DEFAULTS.items()}
 if any(type(v) is not int or not 1<=v<=65535 for v in result.values()) or len(set(result.values()))!=len(result):raise RuntimeError('Host ports must be distinct integers in 1..65535')
 return result

def local(c,key,path=''):
 return 'http://127.0.0.1:'+str(configured(c)[key])+path
