"""Prepare private identity settings and provider-independent TLS certificates; never print secrets."""
import sys
sys.dont_write_bytecode=True
import json,os,secrets
from pathlib import Path

def secret(path,length=32):
 path=Path(path)
 if path.is_symlink():raise RuntimeError('Linked identity secret refused')
 if not path.exists():
  fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as stream:stream.write(secrets.token_hex(length)+'\n')
 return path.read_text().strip()

def prepare(c):
 host=Path(c['host']);from nas_remote import endpoints
 remote=endpoints(c);origin=remote.get('meta','')
 if not origin.startswith('https://') or not remote.get('name'):raise RuntimeError('Private HTTPS authorization must be completed first')
 secret(host/'secrets/platform_auth-db-password');key=secret(host/'secrets/authentik-secret',48);password=secret(host/'secrets/authentik-admin-password');token=secret(host/'secrets/authentik-bootstrap-token')
 directory=host/'state/authentik';directory.mkdir(exist_ok=True)
 from nas_runtime import user_mode
 if not user_mode(c):os.chown(directory,1000,1000)
 if directory.is_symlink():raise RuntimeError('Linked identity state refused')
 values={'AUTHENTIK_POSTGRESQL__HOST':'database','AUTHENTIK_POSTGRESQL__NAME':'platform_auth','AUTHENTIK_POSTGRESQL__USER':'platform_auth','AUTHENTIK_POSTGRESQL__PASSWORD':secret(host/'secrets/platform_auth-db-password'),'AUTHENTIK_POSTGRESQL__SSLMODE':'disable','AUTHENTIK_SECRET_KEY':key,'AUTHENTIK_BOOTSTRAP_PASSWORD':password,'AUTHENTIK_BOOTSTRAP_TOKEN':token,'AUTHENTIK_BOOTSTRAP_EMAIL':'recovery@nas.local','AUTHENTIK_WEB__PATH':'/auth/','AUTHENTIK_WEB__BASE_URL':origin,'AUTHENTIK_WEB__WORKERS':'2','AUTHENTIK_WEB__THREADS':'2','AUTHENTIK_WORKER__PROCESSES':'1','AUTHENTIK_WORKER__THREADS':'2','AUTHENTIK_ERROR_REPORTING__ENABLED':'false','AUTHENTIK_DISABLE_UPDATE_CHECK':'true','AUTHENTIK_REPUTATION__EXPIRY':'300'}
 path=host/'config/authentik.env'
 if path.is_symlink():raise RuntimeError('Linked identity settings refused')
 path.write_text(''.join(k+'='+v+'\n' for k,v in values.items()));path.chmod(0o600)
 # Only infrastructure preparation is enabled here; app login switches after end-to-end checks.
 c['sso']={**c.get('sso',{}),'prepared':True,'origin':origin,'path':'/auth/'}
 (host/'config/config.json').write_text(json.dumps(c,indent=2)+'\n')
 return validate_ingress(c)

def validate_ingress(c):
 # HTTPS certificate management is wholly owned by the independent proxy.
 from nas_remote import endpoints
 remote=endpoints(c)
 if not remote.get('meta','').startswith('https://'):raise RuntimeError('An external HTTPS origin is required for unified login')
 return {'state':'external','domain':remote['name']}

if __name__=='__main__':
 from nas_configuration import cfg
 from nas_operations import lock
 c=cfg()
 with lock(c=c):print(json.dumps(prepare(c)))
