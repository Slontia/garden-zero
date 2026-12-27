"""Read-only upgrade admission used by lifecycle and recovery."""
import json
from pathlib import Path

def read(path,default):
 if path.is_symlink():raise RuntimeError('Linked upgrade metadata refused')
 return json.loads(path.read_text()) if path.exists() else default

def blocked_services(c):
    from nas_registry import APPS
    result=set()
    for app,definition in APPS.items():
        if not definition.get('upgrade'):continue
        row=read(Path(c['host'])/'state/app-updates'/(app+'.json'),{})
        if row.get('committing') and row.get('state')!='succeeded':
            result.update(item['service'] for item in definition['upgrade']['images'].values())
    return result

def ensure_start(c,services):
    from nas_cache import verify_services
    verify_services(c,services)
    if set(services)&blocked_services(c):raise RuntimeError('应用升级未完成，已阻止自动重试；请查看应用升级记录并由维护者恢复')
