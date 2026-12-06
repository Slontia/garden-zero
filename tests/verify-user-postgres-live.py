#!/usr/bin/env python3
"""Explicit disposable user-instance base/WAL recovery proof. No production/cloud."""
import sys
sys.dont_write_bytecode = True
import argparse
from contextlib import closing
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from nasctl import cfg, DOCKER
from nas_database import sql
from nas_pg_backup import Client
from nas_pg_stream import lsn
from nas_pg_restore import prepare_database
from nas_stream import Repository, Journal, Missing


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--run', action='store_true')
    args = parser.parse_args(); c = cfg()
    host = Path(c['host'])
    if not args.run or c.get('execution', {}).get('mode') != 'user' or not c.get('instance_id', '').startswith('acceptance'):
        raise RuntimeError('Only explicit disposable user acceptance instances are allowed')
    if host.parent.parent != Path('/var/tmp') or not host.parent.name.startswith('garden-rootless-acceptance-'):
        raise RuntimeError('Expected dedicated disposable fixture runtime')
    work = Path(tempfile.mkdtemp(prefix='pg-stream-', dir=host / 'runtime'))
    destination = Path(tempfile.mkdtemp(prefix='garden-user-pg-restore-', dir='/dev/shm'))
    nonce = secrets.token_hex(8); name = 'garden-pg-restore-' + nonce
    table = 'acceptance_' + nonce
    image = json.loads((host / 'config/versions.json').read_text())['POSTGRES_IMAGE']['image']
    created = False
    def docker(args, **kw): return subprocess.run(list(DOCKER) + args, check=True, **kw)
    def query(text): return sql(c, text, capture=True)
    class Store:
        def __init__(self): self.root = work / 'objects'; self.root.mkdir()
        def path(self, key):
            path = self.root / key
            if path.is_absolute() and (not path.is_relative_to(self.root) or '..' in path.parts): raise RuntimeError('Invalid object key')
            return path
        def empty(self): return not any(self.root.iterdir())
        def get(self, key, limit):
            path = self.path(key)
            if not path.exists(): raise Missing(key)
            if path.stat().st_size > limit: raise RuntimeError('Object budget exceeded')
            return path.read_bytes()
        def put(self, key, value):
            path = self.path(key); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(value)
    result = {'state': 'running', 'restore_directory': str(destination)}
    try:
        query('CREATE TABLE ' + table + "(id int PRIMARY KEY, body text); INSERT INTO " + table + " VALUES(1,'before'),(3,'delete');")
        client = Client(c); identity = client.identity()
        repo = Repository(Store(), secrets.token_bytes(32), initialize=True)
        with closing(Journal(work / 'journal.sqlite')) as journal:
            base_id = secrets.token_hex(16)
            print('Capturing isolated physical baseline; source stays online', flush=True)
            with client.base(base_id) as stream:
                baseline = repo.upload('database', base_id, stream, journal,
                                       producer={'kind': 'postgres-base', **identity}, finish=stream.finish, chunk_size=1024**2)
            start = baseline['result']['end_lsn']
            query('UPDATE ' + table + " SET body='updated' WHERE id=1; DELETE FROM " + table + ' WHERE id=3; INSERT INTO ' + table + " VALUES(2,'after');")
            end = lsn(query('SELECT pg_current_wal_flush_lsn()'))
            wal_id = secrets.token_hex(16)
            with client.wal(start, end, identity) as stream:
                delta = repo.upload('database', wal_id, stream, journal, parent=base_id,
                                    producer={'kind': 'postgres-wal', **identity, 'start_lsn': start, 'end_lsn': end}, finish=stream.finish, chunk_size=1024**2)
            print('Baseline and WAL captured; validating isolated recovery', flush=True)
            def verify(directory, producer):
                if producer['image'] != identity['image']: raise RuntimeError('Recovery image changed')
                docker(['run', '--rm', '--network', 'none', '--read-only', '--user', '0:0', '--cap-drop', 'ALL',
                        '--memory', '128m', '--mount', f'type=bind,source={directory},target=/restore,readonly',
                        '--entrypoint', 'pg_verifybackup', image, '/restore'], stdout=subprocess.DEVNULL)
            prepared = prepare_database(repo, wal_id, destination, forbidden_paths=[c['data'], c['host'], c['mount']],
                                        verify_base=verify, owner=(os.getuid(), os.getgid()))
        docker(['run', '-d', '--name', name, '--label', 'garden.fixture=user-pg-restore', '--network', 'none',
                '--read-only', '--user', '0:0', '--memory', '256m', '--memory-swap', '256m', '--cpus', '0.25',
                '--shm-size', '32m', '--tmpfs', '/tmp:size=16m', '--tmpfs', '/var/run/postgresql:size=8m',
                '--mount', f'type=bind,source={prepared["directory"]},target=/var/lib/postgresql/data',
                '--entrypoint', '/usr/local/bin/docker-entrypoint.sh', image, 'postgres', '-c', 'shared_buffers=16MB'], stdout=subprocess.DEVNULL)
        created = True
        deadline = time.monotonic() + 120
        while subprocess.run(list(DOCKER) + ['exec', name, 'pg_isready', '-U', 'postgres'], capture_output=True).returncode:
            if time.monotonic() > deadline: raise RuntimeError('Isolated replay readiness timeout')
            time.sleep(.5)
        def restored(text): return subprocess.check_output(list(DOCKER) + ['exec', name, 'psql', '-X', '-U', 'postgres', '-Atc', text], text=True).strip()
        assert restored('SELECT id||\':\'||body FROM ' + table + ' ORDER BY id').splitlines() == ['1:updated', '2:after']
        assert lsn(restored('SELECT pg_last_wal_replay_lsn()')) >= end
        assert query('SELECT COUNT(*) FROM pg_replication_slots') == '0'
        result.update(state='PASS', baseline_bytes=baseline['bytes'], wal_bytes=delta['bytes'], sql_and_wal_verified=True)
        print('PASS: user-mode baseline, WAL, official verification, isolated SQL replay and no replication slots', flush=True)
    except BaseException as error:
        result.update(state='FAIL', error=str(error))
        raise
    finally:
        failures = []
        if created:
            try:
                subprocess.run(list(DOCKER) + ['exec', '--user', '999:999', name, 'pg_ctl', '-D', '/var/lib/postgresql/data', 'stop', '-m', 'fast', '-t', '30'], stdout=subprocess.DEVNULL, timeout=40)
                actual = json.loads(subprocess.check_output(list(DOCKER) + ['inspect', name], text=True))[0]['State']
                if actual['Status'] != 'exited' or actual['ExitCode'] != 0: raise RuntimeError('Recovery database did not stop cleanly')
                docker(['wait', name], stdout=subprocess.DEVNULL)
                docker(['rm', name], stdout=subprocess.DEVNULL)
            except Exception as error: failures.append(str(error))
        try: query('DROP TABLE IF EXISTS ' + table)
        except Exception as error: failures.append(str(error))
        if failures: result.update(state='CLEANUP_FAILED', cleanup_errors=failures)
        (work / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        print('Private fixture evidence:', work, flush=True)
        if failures and sys.exc_info()[0] is None: raise RuntimeError('Fixture cleanup incomplete; inspect its private evidence')


if __name__ == '__main__': main()
