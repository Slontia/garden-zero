"""Instance-scoped operation locks and transient UI state; no lifecycle imports."""
import contextlib
import datetime
import threading
from pathlib import Path
from nas_locks import file_lock
from nas_runtime import context, runtime_dir
from nas_registry import APPS

_OPERATIONS = {}
_GUARD = threading.Lock()


def directory(c=None, root=None):
    path = Path(root) if root is not None else runtime_dir(context() if c is None else c)
    path.mkdir(mode=0o750, exist_ok=True)
    return path


@contextlib.contextmanager
def lock(shared=False, blocking=False, timeout=0, *, c=None, root=None):
    with file_lock(directory(c, root) / 'lifecycle.lock', shared=shared, blocking=blocking, timeout=timeout):
        yield


@contextlib.contextmanager
def resource_lock(app, operation, shared=False, busy_message='此功能正在执行其他操作，请稍后重试', *, c=None, root=None):
    if not isinstance(app, str) or not app or any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in app):
        raise RuntimeError('Invalid operation resource')
    path = directory(c, root)
    with lock(shared=True, root=path):
        with file_lock(path / ('app-' + app + '.lock'), shared=shared, message=busy_message):
            key = (str(path), app)
            if not shared:
                with _GUARD:
                    _OPERATIONS[key] = {**operation, 'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
            try:
                yield
            finally:
                if not shared:
                    with _GUARD: _OPERATIONS.pop(key, None)


@contextlib.contextmanager
def application_lock(app, operation, shared=False, *, c=None, root=None):
    if app not in APPS or APPS[app].get('protected'):
        raise RuntimeError('Invalid or protected application')
    with resource_lock(app, operation, shared=shared, c=c, root=root,
                       busy_message='此应用正在执行互斥操作（启停、升级或模型准备/配置），请稍后重试；账号列表仍可查看'):
        yield


def application_operations(*, c=None, root=None):
    path = str(Path(root) if root is not None else runtime_dir(context() if c is None else c))
    with _GUARD:
        return {app: dict(value) for (instance, app), value in _OPERATIONS.items() if instance == path}


@contextlib.contextmanager
def database_lock(c=None, *, root=None):
    with file_lock(directory(c, root) / 'postgres.lock', blocking=True):
        yield
