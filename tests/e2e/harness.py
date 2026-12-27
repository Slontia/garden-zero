#!/usr/bin/env python3
"""Real web + Unix controller + upgrade state machine with disposable adapters.

Never imports production config or invokes Docker. Fixture-only HTTP controls
exist solely in this process, bound to loopback, and are not shipped in web/.
"""
import contextlib
import copy
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = 'isolated-browser-password'


def main():
    with tempfile.TemporaryDirectory(prefix='garden-e2e-') as directory, contextlib.ExitStack() as patches:
        root = Path(directory)
        for name in ('config', 'secrets', 'state', 'data', 'locks', 'logs', 'source/templates'):
            (root / name).mkdir(parents=True)
        (root / 'data/example.txt').write_text('isolated read-only content\n')
        (root / 'data/outside').symlink_to('/etc/passwd')
        c = {'host': str(root), 'root': str(root / 'source'), 'project': 'fixture',
             'data': str(root / 'data'), 'ml_enabled': False}
        (root / 'config/config.json').write_text(json.dumps(c))
        (root / 'secrets/agent-token').write_text('isolated-agent-token')
        salt = b'isolated-fixture-salt'
        admin = {'username': 'admin', 'salt': salt.hex(),
                 'hash': hashlib.scrypt(PASSWORD.encode(), salt=salt, n=16384, r=8, p=1).hex()}
        (root / 'secrets/admin.json').write_text(json.dumps(admin))
        os.environ['NAS_HOST_CONFIG'] = str(root / 'config/config.json')
        os.environ['NAS_CREDENTIALS_DIR'] = str(root / 'secrets')
        os.environ['NAS_DATA'] = str(root / 'data')
        os.environ['NAS_CONTROL_SOCKET'] = str(root / 'control.sock')
        os.environ.pop('NAS_SSO_CONFIG', None)
        os.environ.pop('NAS_PUBLIC_ORIGIN', None)
        sys.path[:0] = [str(ROOT / 'lib'), str(ROOT / 'web')]
        import nasctl as n
        import nas_updates as upgrades
        import nas_apps
        import nas_builtin
        import nas_runtime
        import nas_operations, nas_commands, nas_volume
        import nas_capacity
        from nas_backup_control import begin, operation, check, Interrupted
        state = {'coverage': 'verified', 'smb': False, 'backup_thread': None,
                 'release': threading.Event(), 'commands': []}
        old = {'source': 'joplin/server:3.7.3', 'image': 'joplin/server@sha256:' + 'a' * 64,
               'id': 'sha256:' + 'a' * 64, 'architecture': 'amd64'}
        new = {'source': 'joplin/server:3.8.1', 'image': 'joplin/server@sha256:' + 'b' * 64,
               'id': 'sha256:' + 'b' * 64, 'architecture': 'amd64'}

        def reset(coverage='verified'):
            if any(upgrades.state(c, app).get('state') in ('checking', 'applying')
                   for app, spec in nas_apps.APPS.items() if spec.get('upgrade')):
                raise RuntimeError('A fixture task is still running')
            state.update(coverage=coverage, smb=False, commands=[], cloud={})
            state['release'].set()
            if state['backup_thread']: state['backup_thread'].join(3)
            state['release'].clear()
            for path in (root / 'state/app-updates').glob('*.json'): path.unlink()
            (root / 'config/image-overrides.json').unlink(missing_ok=True)
            (root / 'config/versions.json').write_text(json.dumps({'JOPLIN_IMAGE': old}))
            (root / 'source/templates/versions.lock.json').write_text(json.dumps({'JOPLIN_IMAGE': old}))
            (root / 'config/compose.env').write_text('JOPLIN_IMAGE=' + old['image'] + '\n')
            (root / 'config/nas.yml').write_text('fixture')

        def start_backup():
            row = begin(c, 'cloud'); ready = threading.Event()
            def work():
                try:
                    with operation(c, 'cloud', row), n.lock(shared=True):
                        ready.set()
                        try:
                            while True: check(); time.sleep(.02)
                        except Interrupted:
                            if not state['release'].wait(15): raise RuntimeError('Fixture release timeout')
                            raise
                except Interrupted: pass
            thread = threading.Thread(target=work, daemon=True); state['backup_thread'] = thread
            thread.start()
            if not ready.wait(3): raise RuntimeError('Fixture backup did not acquire shared lock')

        def status(config):
            apps = {}
            for ident in ('joplin', 'shared', 'git'):
                app = copy.deepcopy(nas_apps.APPS[ident])
                if ident != 'joplin': app.pop('upgrade', None)
                app.update(id=ident, state='stopped', running=False, features=[],
                           storage={'data': True, 'database': bool(app.get('database'))})
                apps[ident] = app
            return {'docker': 'ready', 'apps': apps, 'resources': {}, 'git': {'keys': [], 'repositories': []},
                    'data_access': {'state': 'verified'}, 'file_access': {'mode': 'full_sync'},
                    'cloud': copy.deepcopy(state.get('cloud',{})), 'syncthing': {}, 'storage_blocked': False, 'operations': {}, 'ports': {}}

        def file_access(config):
            on = state['smb']
            return {'capabilities': {'smb': {'ready': on, 'running': on,
                    'state': 'ready' if on else 'stopped', 'host': 'smb.fixture.invalid',
                    'port': 445, 'share': 'nas'}}, 'storage_blocked': False}

        def docker(config, args, timeout=900):
            state['commands'].append(args)
            if args[:2] == ['image', 'inspect']:
                return json.dumps([{'Architecture': 'amd64', 'Id': new['id'], 'RepoDigests': [new['image']]}])
            return ''

        patches.enter_context(patch.object(n, 'cfg', return_value=c))
        patches.enter_context(patch.object(n, 'LOCK_ROOT', root / 'locks'))
        patches.enter_context(patch.object(nas_operations, 'runtime_dir', return_value=root / 'locks'))
        for name in ('volume', 'verify_mount'):
            patches.enter_context(patch.object(nas_volume, name))
        patches.enter_context(patch.object(nas_commands, 'wait_services'))
        patches.enter_context(patch.object(nas_commands, 'inventory', return_value=[]))
        patches.enter_context(patch.object(n, 'status', side_effect=status))
        patches.enter_context(patch.object(nas_builtin, 'snapshot', side_effect=file_access))
        patches.enter_context(patch.object(nas_builtin, 'power', side_effect=lambda c, key, enabled: state.update(smb=enabled)))
        patches.enter_context(patch.object(nas_runtime, 'verify_daemon'))
        patches.enter_context(patch.object(nas_capacity, 'check'))
        from types import SimpleNamespace
        patches.enter_context(patch.object(upgrades.shutil, 'disk_usage', return_value=SimpleNamespace(free=32*1024**3)))
        patches.enter_context(patch.object(upgrades, 'command', side_effect=docker))
        patches.enter_context(patch.object(upgrades, 'fetch', return_value={'results': [{'name': '3.8.1'}]}))
        patches.enter_context(patch.object(upgrades, 'assess_backup', side_effect=lambda c: {
            'state': state['coverage'], 'reason': '隔离备份适配器：无法确认' if state['coverage'] != 'verified' else '隔离资源已覆盖'}))
        reset()
        agent = n.UnixServer(str(root / 'control.sock'), n.Agent)
        thread = threading.Thread(target=agent.serve_forever, daemon=True); thread.start()
        spec = importlib.util.spec_from_file_location('garden_web_e2e', ROOT / 'web/app.py')
        web = importlib.util.module_from_spec(spec); spec.loader.exec_module(web)
        class Handler(web.Handler):
            def do_POST(self):
                if self.path != '/__fixture': return super().do_POST()
                try:
                    body = self.read_json()
                    action = body['action']
                    if action == 'reset': reset(body.get('coverage', 'verified'))
                    elif action == 'backup': start_backup()
                    elif action == 'release': state['release'].set()
                    elif action == 'cloud-progress': state['cloud'] = body['cloud']
                    else: raise ValueError('Unknown fixture control')
                    return self.json(200, {'ok': True})
                except Exception as error: return self.json(400, {'error': str(error)})
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 18767), Handler)
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        print('Isolated web/controller fixture ready', flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally:
            state['release'].set()
            server.server_close(); agent.shutdown(); agent.server_close(); thread.join(3)

if __name__ == '__main__': main()
