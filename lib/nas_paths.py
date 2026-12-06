"""Deployment paths shared by source tools and installed host services."""
import os
from pathlib import Path

def is_junction(path):
    probe = getattr(path, "is_junction", None)
    if probe is not None:
        return probe()
    if os.name == "posix":
        return False
    raise RuntimeError("This Python cannot safely inspect Windows junctions")

def config_path(source):
    explicit=os.environ.get('NAS_HOST_CONFIG')
    if explicit:return absolute(explicit,'NAS_HOST_CONFIG')
    source=Path(source).resolve()
    if source.parent.name=='installed':return source.parent.parent/'config/config.json'
    pointer=default_pointer()
    if pointer.is_file():return absolute(pointer.read_text().strip(),'default instance')
    return pointer.parent/'unconfigured.json'

def default_pointer():
    return Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))/'garden-zero/default-instance'

def absolute(value,label):
    if not isinstance(value,str) or not value or any(ord(ch)<32 or ch in '$\\\"\'' for ch in value):
        raise RuntimeError('Invalid deployment path: '+label)
    path=Path(value)
    if not path.is_absolute() or '..' in path.parts or str(path)=='/':raise RuntimeError('Expected an absolute dedicated path: '+label)
    return path

def validate(c):
    keys=('root','host','data','mount') if c.get('database_storage',{}).get('driver')=='directory' else ('root','host','data','mount','image')
    paths={key:absolute(c[key],key) for key in keys}
    for key in (key for key in keys if key!='data'):
        if paths[key]==paths['data'] or paths[key].is_relative_to(paths['data']):
            raise RuntimeError('Deployment state cannot be inside user data: '+key)
    if paths['mount']==paths['root'] or paths['root'].is_relative_to(paths['mount']) or paths['host'].is_relative_to(paths['mount']):
        raise RuntimeError('Database mount would hide deployment files')
    return paths

def systemd_quote(value):
    return '"'+str(value).replace('\\','\\\\').replace('"','\\"').replace('%','%%')+'"'

def render_unit(text,c):
    host=absolute(c['host'],'host')
    text=text.replace('/mnt/c/nas/system/installed/nasctl.py',systemd_quote(host/'installed/nasctl.py'))
    text=text.replace('/mnt/c/nas/system/installed/soak-check.py',systemd_quote(host/'installed/soak-check.py'))
    if '[Service]' in text:
        text=text.replace('[Service]','[Service]\nEnvironment='+systemd_quote('NAS_HOST_CONFIG='+str(host/'config/config.json')),1)
    return text

if __name__=='__main__':
    import sys
    path=config_path(__file__)
    if not path.is_file():raise SystemExit('No instance selected. Set NAS_HOST_CONFIG or run: bash bin/garden use /path/to/config.json')
    print(path)
