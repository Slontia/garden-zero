#!/usr/bin/env python3
"""Restore a registered disk backup's databases into an isolated disposable container.

Requires --apply and a new work directory. Does not publish ports, mount production
data, extract user content, or change running application selections.
"""
import sys
sys.dont_write_bytecode = True
import argparse
import datetime
import importlib.util
import json
import os
import re
import subprocess
import tarfile
import time
import uuid
from pathlib import Path
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from nasctl import cfg, db_signature, lock
from nas_runtime import docker
from nas_mirror import atomic, unsafe


def checked_recovery(mirror):
    """Verify recovery payloads only, without claiming a new user-file audit."""
    if not (mirror.meta / 'manifest.json').is_file() or not mirror.checkpoint.is_file():
        raise RuntimeError('A committed registered backup is required')
    manifest, pending = mirror.ensure()
    if pending or not manifest.get('source'):
        raise RuntimeError('Disk backup transaction is incomplete')
    recovery = mirror.root / 'recovery'
    if unsafe(recovery) or not recovery.is_dir(): raise RuntimeError('Unsafe recovery directory')
    expected = {key.removeprefix('recovery/'): value for key, value in manifest['entries'].items()
                if key.startswith('recovery/')}
    if not expected: raise RuntimeError('Missing authenticated recovery payloads')
    mirror.links = {}
    if mirror.scan(recovery) != expected:
        raise RuntimeError('Recovery payloads differ from the committed backup')
    return {'generation': manifest['generation'], 'source': manifest['source'],
            'pending_source': None, 'scope': 'recovery_artifacts_only'}


def verify(c, work, *, recovery_only=False):
    work = Path(work)
    if not work.is_absolute() or '..' in work.parts or work.exists():
        raise RuntimeError('Choose a new absolute restore directory')
    if any(p.is_symlink() for p in work.parents): raise RuntimeError('Linked restore parent')
    for key in ('data', 'mount', 'host', 'root', 'hdd_root'):
        source = Path(c[key]).resolve()
        if work.is_relative_to(source) or source.is_relative_to(work):
            raise RuntimeError('Restore directory overlaps an instance or backup path')
    storage_mount = c.get('data_storage', {}).get('mount')
    if storage_mount and work.is_relative_to(Path(storage_mount)):
        from nas_storage import verify as verify_storage
        verify_storage(c)
    spec = importlib.util.spec_from_file_location('disk_target', Path(__file__).resolve().parents[2] / 'lib/external-backup.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    mirror = module.mirror_target(c)
    if not (mirror.meta / 'manifest.json').is_file() or not mirror.checkpoint.is_file():
        raise RuntimeError('A committed registered backup is required')
    checked = checked_recovery(mirror) if recovery_only else mirror.check()
    if checked.get('pending_source'): raise RuntimeError('Disk backup transaction is incomplete')
    recovery = Path(c['hdd_root']) / 'recovery'
    manifest = json.loads((recovery / 'manifest.json').read_text())
    databases = manifest['databases']
    from nas_database import application_databases
    from nas_apps import APPS
    owners = {app['database']: app.get('database_user', app['database'])
              for app in APPS.values() if app.get('database')}
    if set(databases) != set(application_databases(c)):
        raise RuntimeError('Backup must cover all registered databases before migration')
    for name, entry in databases.items():
        if not re.fullmatch('[a-z][a-z0-9_]*', name): raise RuntimeError('Unsafe database identifier')
        if not re.fullmatch('[a-z][a-z0-9_]*', owners[name]): raise RuntimeError('Unsafe database owner')
        file = entry['dump']
        if Path(file).name != file or file not in manifest['files']: raise RuntimeError('Unverified database dump')
    # Either audit mode verifies every recovery artifact against the signed head.
    with tarfile.open(recovery / 'configuration.tar') as archive:
        versions = json.load(archive.extractfile('system/config/versions.json'))
    image = versions['POSTGRES_IMAGE']['image']
    current = json.loads((Path(c['host']) / 'config/versions.json').read_text())['POSTGRES_IMAGE']['image']
    if image != current: raise RuntimeError('Restore image differs; review version compatibility explicitly')
    d = docker(c); name = 'garden-cold-restore-' + uuid.uuid4().hex
    subprocess.run(d + ['image', 'inspect', image], check=True, stdout=subprocess.DEVNULL)
    work.mkdir(mode=0o700)
    data = work / 'postgres'; data.mkdir(mode=0o700)
    result = {'state': 'running', 'source': checked, 'container': name,
              'started': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'production_modified': False}
    created = False
    def run(args, **kwargs):
        return subprocess.run(d + args, check=True, stdout=subprocess.DEVNULL, **kwargs)
    def ready():
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            state = json.loads(subprocess.check_output(d + ['inspect', '--format', '{{json .State}}', name], text=True))
            if state['Status'] in ('exited', 'dead'):
                raise RuntimeError('Isolated database exited during initialization; retained for inspection')
            if subprocess.run(d + ['exec', name, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres', '-d', 'postgres'],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: return
            time.sleep(1)
        raise RuntimeError('Isolated database did not become ready')
    def stop():
        # Bound the client wait, not PostgreSQL's graceful shutdown. A timeout
        # leaves the isolated container for inspection instead of SIGKILL.
        run(['stop', '--time', '-1', name], timeout=120)
        state = json.loads(subprocess.check_output(d + ['inspect', '--format', '{{json .State}}', name], text=True))
        if state['Running'] or state['ExitCode'] != 0:
            raise RuntimeError('Isolated database did not stop cleanly; retained for inspection')
    try:
        run(['create', '--name', name, '--label', 'garden.purpose=cold-restore-check',
             # This pinned image generates /etc/postgresql/postgresql.conf at
             # startup. Keep its disposable image layer writable, as in deployment.
             '--network', 'none', '--security-opt', 'no-new-privileges',
             '--memory', '512m', '--memory-swap', '512m', '--cpus', '0.5',
             '--tmpfs', '/tmp:size=64m', '--tmpfs', '/var/run/postgresql:size=16m',
             '--mount', f'type=bind,source={data},target=/var/lib/postgresql/data',
             '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', '-e', 'POSTGRES_DB=postgres',
             '-e', 'POSTGRES_INITDB_ARGS=--data-checksums', image])
        created = True
        run(['start', name]); ready()
        # Pinned image extension workers require a normal post-init server start.
        stop(); run(['start', name]); ready()
        if 'database-roles.sql' not in manifest['files']:
            raise RuntimeError('Role backup required for migration verification')
        roles = (recovery / 'database-roles.sql').read_text().replace('CREATE ROLE postgres;', '')
        run(['exec', '-i', name, 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', 'postgres'], input=roles, text=True)
        restored = {}
        for database, entry in databases.items():
            run(['exec', name, 'createdb', '-U', 'postgres', '-O', owners[database], database])
            with (recovery / entry['dump']).open('rb') as stream:
                run(['exec', '-i', name, 'pg_restore', '--exit-on-error', '-U', 'postgres', '-d', database], stdin=stream)
            actual = db_signature(name, database)
            if actual != entry['tables']: raise RuntimeError('Restored table counts differ: ' + database)
            restored[database] = {'tables': len(actual), 'counts_match': True}
        result.update(state='PASS', databases=restored,
                      limitations=['No production cutover', 'No cross-host application recovery'])
    except BaseException as error:
        result.update(state='FAIL', error=str(error)); raise
    finally:
        try:
            if created:
                stop()
                if result['state'] == 'PASS':
                    run(['run', '--rm', '--network', 'none', '--read-only', '--user', '999:999',
                         '--cap-drop', 'ALL', '--memory', '128m', '--cpus', '0.25',
                         '--mount', f'type=bind,source={data},target=/verify,readonly',
                         '--entrypoint', 'pg_checksums', image, '--check', '--pgdata=/verify'])
                    result['page_checksums'] = 'PASS'
                run(['rm', name]); result['container_removed'] = True
        except BaseException as error:
            result.update(state='FAIL', cleanup_error=str(error)); raise
        finally:
            result['finished'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            atomic(work / 'result.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--recovery-only', action='store_true',
                        help='Verify only signed recovery payloads; does not re-audit user files or history')
    args = parser.parse_args()
    if not args.apply: raise SystemExit('Review the script, then pass --apply with a new work directory')
    # Do not race another disk backup or let shutdown unmount the restore work.
    with lock(shared=True, timeout=30):
        print(json.dumps(verify(cfg(), args.work, recovery_only=args.recovery_only), ensure_ascii=False, indent=2))
