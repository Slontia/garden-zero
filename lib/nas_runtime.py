"""Per-process instance context. No implicit Docker-context or privilege fallback."""
import json
import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from nas_paths import config_path


def user_mode(c):
    mode = c.get('execution', {}).get('mode', 'system')
    if mode not in ('system', 'user'):
        raise RuntimeError('Unknown execution mode')
    return mode == 'user'


def identity(c):
    value = c.get('instance_id')
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', value):
        raise RuntimeError('Invalid instance ID')
    uid = c.get('execution', {}).get('uid')
    if type(uid) is not int or uid <= 0 or uid != os.geteuid():
        raise RuntimeError('Run this instance as its registered non-root user')
    if c.get('project') != 'garden-' + value:
        raise RuntimeError('Compose project does not match instance ID')
    return value, uid


def context():
    path = config_path(__file__)
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        if os.environ.get('NAS_HOST_CONFIG'):
            raise RuntimeError('Explicit instance configuration missing') from None
        return {}
    except PermissionError:
        # Source-only tests can import helpers without reading private production state.
        # Any real production operation still needs cfg() and its credential checks.
        if os.environ.get('NAS_HOST_CONFIG'):
            raise
        return {}


def docker(c):
    if not user_mode(c):
        return ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
    _, uid = identity(c)
    return ['/usr/bin/docker', '--host', f'unix:///run/user/{uid}/docker.sock']


class DockerCommand(Sequence):
    """Resolve on invocation, including imports used before new config is written."""
    def __iter__(self): return iter(docker(context()))
    def __len__(self): return len(docker(context()))
    def __getitem__(self, key): return docker(context())[key]
    def __add__(self, other): return docker(context()) + list(other)


DOCKER = DockerCommand()


def database_parent(c):
    return Path(c['database_storage']['path']) if c.get('database_storage', {}).get('driver') == 'directory' else Path(c['image']).parent


def runtime_dir(c):
    if not user_mode(c):
        return Path('/run/nas')
    ident, uid = identity(c)
    return Path('/run/user') / str(uid) / ('garden-zero-' + ident)


def control_dir(c):
    return runtime_dir(c) / 'control' if user_mode(c) else Path('/run/nas-control')


def unit(c, role):
    if role not in ('agent', 'session', 'soak'):
        raise RuntimeError('Unknown instance unit role')
    return ('garden-zero-' + identity(c)[0] if user_mode(c) else 'nas') + '-' + role + '.service'


def systemctl(c, *args):
    if user_mode(c): identity(c)
    return ['systemctl'] + (['--user'] if user_mode(c) else []) + list(args)


def verify_daemon(c, *, register_namespace=False):
    if not user_mode(c): return
    row = json.loads(subprocess.check_output(docker(c) + ['info', '--format', '{{json .}}'], text=True, timeout=20))
    if 'name=rootless' not in (row.get('SecurityOptions') or []):
        raise RuntimeError('Rootless Docker required; refusing root daemon')
    if str(row.get('CgroupVersion')) != '2' or row.get('CgroupDriver') != 'systemd':
        raise RuntimeError('Rootless Docker requires cgroup v2 systemd resource controls')
    from nas_namespace import inspect, verify
    if register_namespace:
        c['execution']['namespace'] = inspect(c['execution']['uid'])
    else:
        verify(c)


def unit_directory(c):
    if not user_mode(c): return Path('/etc/systemd/system')
    identity(c)
    return Path.home() / '.config/systemd/user'


def unit_names(c):
    return [unit(c, 'agent'), unit(c, 'session'), unit(c, 'soak'), unit(c, 'soak').replace('.service', '.timer')]


def render_user_unit(text, c):
    from nas_paths import render_unit
    identity(c)
    text = render_unit(text, c)
    for role in ('agent', 'session', 'soak'):
        text = text.replace('nas-' + role + '.service', unit(c, role))
    text = text.replace('multi-user.target', 'default.target')
    if '[Service]' in text:
        text = text.replace('UMask=0027', 'UMask=0077')
        if 'UMask=' not in text: text = text.replace('[Service]', '[Service]\nUMask=0077', 1)
    return text
