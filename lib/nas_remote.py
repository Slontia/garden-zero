"""Optional ingress configuration, independent of application identity/lifecycle."""
import urllib.parse
PROVIDERS={'local','external'}
def settings(c):
 value=c.get('remote_access',{'provider':'local'})
 if not isinstance(value,dict) or value.get('provider') not in PROVIDERS or set(value)-{'provider','origins','proxy_address'}:raise RuntimeError('Expected local/external access addresses and proxy settings')
 return value

def validate_origin(value):
 if not isinstance(value,str) or any(ch in value for ch in '\r\n$\\'):raise RuntimeError('Invalid external HTTPS origin')
 parsed=urllib.parse.urlsplit(value)
 if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/') or parsed.port==0:raise RuntimeError('An explicit HTTPS origin without credentials/path is required')
 return value.rstrip('/')

def endpoints(c):
 value=settings(c)
 if value['provider']=='external':
  origins=value.get('origins',{})
  from nas_registry import APPS
  required={app['public_origin_key'] for app in APPS.values() if app.get('public_origin_key')}
  if set(origins)!=required:raise RuntimeError('External ingress origins must match registered public services: '+', '.join(sorted(required)))
  result={key:validate_origin(url) for key,url in origins.items()};result.update(name=urllib.parse.urlsplit(result['meta']).hostname,files=result['meta']+'/files',state='configured_not_client_verified',provider='external')
  return result
 return {}

def network_status(c):
 value=settings(c)
 addresses=endpoints(c)
 return {'dns':addresses.get('name',''),'state':'configured_not_client_verified' if value['provider']=='external' else 'local','provider':value['provider']}
