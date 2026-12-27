"""Read user data through its rootless namespace, including mapped app owners.

Data capture only exposes read-only data. Configuration capture separately reads
registered runtime material and source code. Neither exposes a Docker socket.
Data capture is only for cold backup, never the online incremental scanner.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path
from nas_runtime import docker, identity

SCRIPT = r'''
import hashlib,json,os,stat,sys,tarfile
root='/data'
if sys.argv[1]=='archive':
    with tarfile.open(fileobj=sys.stdout.buffer,mode='w|') as archive:
        archive.add(root,arcname='data',recursive=True)
else:
    digest=hashlib.sha256();size=0;count=0
    def fail(error): raise error
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=fail):
        dirs.sort()
        for name in sorted(dirs+files):
            path=os.path.join(directory,name);s=os.lstat(path)
            row=[os.path.relpath(path,root),s.st_mode,s.st_size,s.st_mtime_ns,
                 s.st_ctime_ns,s.st_uid,s.st_gid,os.readlink(path) if stat.S_ISLNK(s.st_mode) else None]
            digest.update(json.dumps(row,ensure_ascii=True).encode()+b'\n');count+=1
            if stat.S_ISREG(s.st_mode):size+=s.st_size
    print(json.dumps({'bytes':size,'entries':count,'fingerprint':digest.hexdigest()}))
'''

CONFIG_SCRIPT = r'''
import os,sys
sys.dont_write_bytecode=True
sys.path.insert(0,'/capture')
from nas_backup_config import _archive_config
path='/tmp/configuration.tar'
_archive_config({'host':'/runtime','root':'/source'},path)
if os.stat(path).st_size>64*1024**2:raise RuntimeError('Configuration archive exceeds its explicit buffer budget')
with open(path,'rb') as source:
    while block:=source.read(1024*1024):sys.stdout.buffer.write(block)
'''


def command(c, operation):
    identity(c)
    if operation not in ('inspect', 'archive', 'configuration'): raise RuntimeError('Unknown capture operation')
    from nas_user_storage import verify_data
    verify_data(c)
    image = json.loads((Path(c['host']) / 'config/versions.json').read_text())['NAS_WEB_IMAGE']['image']
    args = docker(c) + ['run', '--rm', '--network', 'none', '--read-only',
                       '--cap-drop', 'ALL', '--cap-add', 'DAC_READ_SEARCH', '--user', '0:0',
                       '--security-opt', 'no-new-privileges', '--memory', '256m' if operation=='configuration' else '128m',
                       '--memory-swap', '256m' if operation=='configuration' else '128m',
                       '--cpus', '0.2' if operation=='configuration' else '0.5']
    if operation == 'configuration':
        from nas_config_sources import PROJECT_FILES, SOURCE_DIRS
        mounts=[(Path(c['host'])/name,'/runtime/'+name) for name in ('config','secrets','state')]
        mounts += [(Path(c['root'])/name,'/source/'+name) for name in SOURCE_DIRS if (Path(c['root'])/name).is_dir()]
        # Execute the caller's implementation (installed or source), while
        # archiving the configured checkout as recovery material.
        mounts.append((Path(__file__).resolve().parent,'/capture'))
        mounts += [(Path(c['root'])/name,'/source/'+name) for name in PROJECT_FILES if (Path(c['root'])/name).exists()]
        args += ['--tmpfs','/tmp:size=128m']
        for source,target in mounts:
            if any(p.is_symlink() for p in (source,*source.parents)):raise RuntimeError('Linked configuration capture path')
            args += ['--mount',f'type=bind,source={source},target={target},readonly']
        return args + ['--entrypoint','python',image,'-c',CONFIG_SCRIPT]
    return args + ['--mount', f'type=bind,source={c["data"]},target=/data,readonly',
                   '--entrypoint', 'python', image, '-c', SCRIPT, operation]


def execute(c, operation, **kwargs):
    from nas_backup_control import run, ACTIVE
    from nas_native_cleanup import instance
    name = 'nas-native-' + uuid.uuid4().hex
    labels = {'nas.purpose': 'cold-capture', 'nas.instance': instance(c),
              'nas.owner.pid': str(os.getpid()),
              'nas.owner.start': Path('/proc/self/stat').read_text().split()[21]}
    control = ACTIVE.get()
    if control: labels['nas.backup.task'] = control.row['id']
    args = command(c, operation)
    options = ['--name', name]
    for key, value in labels.items(): options += ['--label', key + '=' + value]
    args[args.index('run') + 1:args.index('run') + 1] = options
    try:
        return run(args, check=True, **kwargs)
    finally:
        # Only this unpredictable task name; never stop the database or apps.
        subprocess.run(docker(c) + ['rm', '-f', name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)


def inspect(c):
    return json.loads(execute(c, 'inspect', stdout=subprocess.PIPE).stdout)


def archive(c, destination):
    with Path(destination).open('xb') as stream:
        execute(c, 'archive', stdout=stream)


def configuration(c, destination):
    with Path(destination).open('xb') as stream:
        execute(c, 'configuration', stdout=stream)
