"""Deployment paths shared by source tools and installed host services."""
import os
from pathlib import Path

def config_path(source):
    explicit=os.environ.get('NAS_HOST_CONFIG')
    if explicit:return absolute(explicit,'NAS_HOST_CONFIG')
    source=Path(source).resolve()
    if source.parent.name=='installed':return source.parent.parent/'config/config.json'
    return source.parents[2]/'system/config/config.json'

def absolute(value,label):
    if not isinstance(value,str) or not value or any(ord(ch)<32 or ch in '$\\\"\'' for ch in value):
        raise RuntimeError('Invalid deployment path: '+label)
    path=Path(value)
    if not path.is_absolute() or '..' in path.parts or str(path)=='/':raise RuntimeError('Expected an absolute dedicated path: '+label)
    return path

def validate(c):
    paths={key:absolute(c[key],key) for key in ('root','host','data','mount','image')}
    if c.get('core',str(paths['root']/'core'))!=str(paths['root']/'core'):
        raise RuntimeError('core must remain inside its source checkout')
    for key in ('root','host','mount','image'):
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
