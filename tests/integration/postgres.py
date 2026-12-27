#!/usr/bin/env python3
"""Opt-in, disposable PostgreSQL baseline/WAL/replay test. No instance configuration."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
import nas_pg_backup as pg
import nas_pg_sql as pg_sql
from nas_pg_restore import prepare_database
from nas_pg_stream import Gap, lsn
from nas_stream import Repository, Journal, Missing, IntegrityError

IMAGE = 'ghcr.io/immich-app/postgres@sha256:4925961ecf803aac98291f48ce127bbfd9710fbaaedf8520be8edbc14cdefc1d'


class Store:
    """Bounded local object transport; production repository and recovery logic."""
    def __init__(self): self.objects = {}
    def empty(self): return not self.objects
    def put(self, key, value):
        if sum(map(len, self.objects.values())) + len(value) > 192 * 1024**2:
            raise RuntimeError('Fixture object budget exhausted')
        self.objects[key] = value
    def get(self, key, limit):
        if key not in self.objects: raise Missing(key)
        value = self.objects[key]
        if len(value) > limit: raise RuntimeError('Fixture read budget exceeded')
        return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--docker-host', required=True, help='Explicit disposable-test Docker endpoint')
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--require-rootless', action='store_true')
    args = parser.parse_args()
    if not args.docker_host.startswith('unix:///'): parser.error('A local Unix Docker socket is required')
    if args.report.exists() or args.report.is_symlink(): parser.error('Report already exists or is linked')
    if args.report.resolve().is_relative_to(Path(__file__).resolve().parents[2]): parser.error('Report must be outside source')
    def interrupted(signum, frame):
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, interrupted)
    docker = ['/usr/bin/docker', '--host', args.docker_host]
    nonce = secrets.token_hex(8)
    project = 'garden-test-' + nonce
    source = project + '-database-1'
    names = []
    label = 'garden.test.run=' + nonce
    report = {'state': 'running', 'checks': [], 'image': IMAGE}

    def command(tail, **kwargs):
        try:
            return subprocess.run(docker + tail, check=True, capture_output=True, text=True, timeout=90, **kwargs).stdout.strip()
        except subprocess.CalledProcessError as error:
            # This fixture uses public credentials only; retain the actual daemon failure.
            print((error.stderr or '')[-8000:], file=sys.stderr)
            raise

    def sql(query, name=source):
        return command(['exec', name, 'psql', '-X', '-U', 'postgres', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-Atc', query])

    def start(name, options, tail):
        # Register before creation so a client timeout still triggers scoped cleanup.
        names.append(name)
        command(['run', '-d', '--name', name, '--label', label, '--read-only',
                 '--memory', '768m', '--memory-swap', '768m', '--cpus', '1',
                 '--security-opt', 'no-new-privileges:true', '--shm-size', '32m',
                 '--tmpfs', '/tmp:rw,size=16m', '--tmpfs', '/var/run/postgresql:rw,size=8m,uid=999,gid=999',
                 *options, IMAGE, *tail])

    def ready(name):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            row = json.loads(command(['inspect', name]))[0]
            if not row['State']['Running']: raise RuntimeError('Fixture PostgreSQL exited')
            # Entrypoint's temporary initialization server must not pass readiness.
            if command(['exec', name, 'cat', '/proc/1/comm']) == 'postgres':
                probe = subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], capture_output=True, timeout=5)
                if probe.returncode == 0: return
            time.sleep(.25)
        raise RuntimeError('Fixture PostgreSQL readiness timed out')

    try:
        # Refuse implicit pulls during tests. CI pulls this public pinned fixture explicitly.
        command(['image', 'inspect', IMAGE])
        daemon = json.loads(command(['info', '--format', '{{json .}}']))
        rootless = 'name=rootless' in daemon.get('SecurityOptions', [])
        if args.require_rootless and not rootless: raise RuntimeError('Fixture requires an actual rootless daemon')
        if str(daemon.get('CgroupVersion')) != '2': raise RuntimeError('Fixture requires cgroup v2')
        report['daemon_mode'] = 'rootless' if rootless else 'system'
        reader_uid = '0:0' if 'name=rootless' in daemon.get('SecurityOptions', []) else f'{os.geteuid()}:{os.getegid()}'
        with tempfile.TemporaryDirectory(prefix='garden-pg-source-') as directory, \
             tempfile.TemporaryDirectory(prefix='garden-pg-restore-', dir='/dev/shm') as target:
            root = Path(directory)
            if root.stat().st_dev == Path(target).stat().st_dev:
                raise RuntimeError('Fixture recovery needs separate filesystems; choose TMPDIR outside /dev/shm')
            for child in ('state', 'secrets', 'config'): (root / child).mkdir(mode=0o700)
            start(source, ['--publish', '127.0.0.1::5432', '--tmpfs', '/var/lib/postgresql/data:rw,size=512m,uid=999,gid=999',
                          '-e', 'PGDATA=/var/lib/postgresql/data/18', '-e', 'POSTGRES_PASSWORD=public-fixture-only',
                          '--entrypoint', '/usr/local/bin/docker-entrypoint.sh'],
                  ['postgres', '-c', 'shared_preload_libraries=', '-c', 'shared_buffers=16MB',
                   '-c', 'checkpoint_timeout=30s', '-c', 'checkpoint_completion_target=0.1',
                   '-c', 'max_wal_size=128MB', '-c', 'min_wal_size=32MB'])
            ready(source)
            row = json.loads(command(['inspect', source]))[0]
            started = row['State']['StartedAt']
            assert command(['exec', source, 'cat', '/sys/fs/cgroup/memory.max']) == str(768 * 1024**2)
            quota, period = map(int, command(['exec', source, 'cat', '/sys/fs/cgroup/cpu.max']).split())
            assert quota == period and quota > 0
            assert row['HostConfig']['ReadonlyRootfs'] and not row['HostConfig']['Privileged']
            report['checks'].append('actual cgroup v2 memory/CPU limits and unprivileged read-only container')
            port = int(row['NetworkSettings']['Ports']['5432/tcp'][0]['HostPort'])
            info = {'host': '127.0.0.1', 'port': port, 'gateway': row['NetworkSettings']['Networks']['bridge']['Gateway'], 'image': IMAGE, 'container': source,
                    'system': sql('SELECT system_identifier FROM pg_control_system()'),
                    'data': sql('SHOW data_directory'), 'hba': sql('SHOW hba_file'),
                    'wal_keep_bytes': 64 * 1024**2, 'segment_size': int(sql("SELECT pg_size_bytes(current_setting('wal_segment_size'))"))}
            c = {'project': project, 'host': directory, 'mount': directory + '/not-a-host-database',
                 'execution': {'mode': 'user'}, 'database_storage': {'driver': 'directory', 'path': directory}, 'native_backup': {'postgres_wal_keep_mb': 64}}
            # Container storage and endpoint are fixture adapters only. SQL, HBA,
            # registration, replication, base streaming and restore remain real.
            with patch.object(pg, 'details', side_effect=lambda _: {**info, 'wal_keep_bytes': int(sql("SELECT pg_size_bytes(current_setting('wal_keep_size'))"))}), \
                 patch.object(pg, 'docker', return_value=docker), patch.object(pg_sql, 'docker', return_value=docker):
                assert pg.prepare(c, apply=True)['state'] == 'ready'
                assert pg.prepare(c, apply=True)['state'] == 'ready'
                role = project.replace('-', '_') + '_backup'
                assert sql("SELECT rolsuper::int||':'||rolcreatedb::int||':'||rolcreaterole::int||':'||rolreplication::int FROM pg_roles WHERE rolname='" + role + "'") == '0:0:0:1'
                sql('CREATE TABLE fixture_items(id integer PRIMARY KEY, body text); INSERT INTO fixture_items VALUES(1,\'baseline\'),(2,\'delete-me\');')
                client = pg.Client(c)
                with closing(client.connect()) as connection:
                    with connection.cursor() as cursor:
                        try: cursor.execute('SELECT * FROM fixture_items')
                        except Exception as error:
                            assert getattr(error, 'pgcode', None) == '42501'
                        else: raise AssertionError('Backup role can read application table through SQL')
                report['checks'].append('repeat provisioning, SCRAM identity, non-superuser replication and SQL table denial')
                identity = client.identity()
                repository = Repository(Store(), b'public-isolated-postgres-fixture-password', initialize=True)
                with closing(Journal(root / 'journal.sqlite')) as journal:
                    with client.base('a' * 32) as stream:
                        baseline = repository.upload('database', 'a' * 32, stream, journal,
                            producer={'kind': 'postgres-base', **identity}, finish=stream.finish)
                    sql("UPDATE fixture_items SET body='after-base' WHERE id=1; DELETE FROM fixture_items WHERE id=2; INSERT INTO fixture_items VALUES(3,'wal-only');")
                    end = lsn(client.identity()['flush_lsn'])
                    begin = baseline['result']['end_lsn']
                    with client.wal(begin, end, identity) as stream:
                        incremental = repository.upload('database', 'b' * 32, stream, journal,
                            producer={'kind': 'postgres-wal', **identity, 'start_lsn': begin, 'end_lsn': end},
                            parent=baseline['id'], finish=stream.finish)
                    try: client.wal(begin, end, {**identity, 'system': 'different-cluster'})
                    except IntegrityError: pass
                    else: raise AssertionError('Changed cluster accepted')
                report['checks'].append('real physical base and WAL upload; changed cluster rejected')

                def verify_base(stage, producer):
                    verifier = project + '-verify'
                    names.append(verifier)
                    command(['run', '--name', verifier, '--label', label, '--network', 'none', '--read-only',
                             '--memory', '128m', '--cpus', '1', '--cap-drop', 'ALL', '--user', reader_uid,
                             '--mount', 'type=bind,source=' + str(stage) + ',target=/input,readonly',
                             '--entrypoint', 'pg_verifybackup', IMAGE, '/input'])

                prepared = prepare_database(repository, incremental['id'], target, forbidden_paths=[root],
                    verify_base=verify_base, owner=(os.geteuid(), os.getegid()))
                assert prepared['state'] == 'prepared'
                restored = project + '-restored'
                start(restored, ['--network', 'none', '--tmpfs', '/replay:rw,size=512m',
                                '--mount', 'type=bind,source=' + prepared['directory'] + ',target=/input,readonly',
                                '--entrypoint', '/bin/sh'],
                      ['-ec', 'mkdir /replay/data; cp -R /input/. /replay/data/; chown -R 999:999 /replay/data; chmod 700 /replay/data; exec gosu postgres postgres -D /replay/data -c shared_preload_libraries= -c listen_addresses='])
                ready(restored)
                assert sql("SELECT string_agg(id::text||':'||body,',' ORDER BY id) FROM fixture_items", restored) == '1:after-base,3:wal-only'
                assert sql('SELECT pg_is_in_recovery()', restored) == 'f'
                assert lsn(sql('SELECT pg_last_wal_replay_lsn()', restored)) >= end
                assert sql('SELECT COUNT(*) FROM pg_replication_slots') == '0'
                assert json.loads(command(['inspect', source]))[0]['State']['StartedAt'] == started
                report['checks'].append('pg_verifybackup, isolated replay, SQL update/delete/insert, replay LSN, no slots or source restart')
                # Recycle only this disposable source's WAL to exercise the real
                # server error, not a mocked gap. The previous commit must survive.
                sql("ALTER SYSTEM SET wal_keep_size='0'")
                sql('SELECT pg_reload_conf()')
                for _ in range(40):
                    if sql('SHOW wal_keep_size') == '0': break
                    time.sleep(.05)
                else: raise RuntimeError('Fixture WAL retention reload timed out')
                for _ in range(12):
                    sql('SELECT pg_switch_wal()')
                    sql('CHECKPOINT')
                later = lsn(client.identity()['flush_lsn'])
                with closing(Journal(root / 'gap-journal.sqlite')) as journal:
                    try:
                        with client.wal(end, later, identity) as stream:
                            repository.upload('database', 'c' * 32, stream, journal,
                                producer={'kind': 'postgres-wal', **identity, 'start_lsn': end, 'end_lsn': later},
                                parent=incremental['id'], finish=stream.finish)
                    except Gap as error:
                        assert 'recycled' in str(error), str(error)
                    else: raise AssertionError('Recycled WAL accepted')
                assert repository.head('database')['commit'] == incremental['id']
                report['checks'].append('real recycled WAL rejected; previous committed recovery point retained')
                report.update(state='PASS', baseline_bytes=baseline['bytes'], wal_bytes=incremental['bytes'], replay_end=end)
    except BaseException as error:
        report.update(state='FAIL', error=str(error))
        report['logs'] = {name: subprocess.run(docker + ['logs', '--tail', '30', name], capture_output=True, text=True, timeout=10).stderr for name in names}
        raise
    finally:
        cleanup = []
        for name in reversed(names):
            probe = subprocess.run(docker + ['inspect', name], capture_output=True, text=True, timeout=15)
            if probe.returncode: continue
            try:
                row = json.loads(probe.stdout)[0]
                if row['Config']['Labels'].get('garden.test.run') != nonce: raise RuntimeError('Fixture ownership mismatch')
                if row['State']['Running']: command(['stop', '--time', '20', name])
                command(['rm', '--volumes', name])
            except Exception as error: cleanup.append(str(error))
        if cleanup: report.update(state='CLEANUP_FAILED', cleanup_errors=cleanup)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
        if cleanup: raise RuntimeError('Fixture cleanup failed; see report')
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
