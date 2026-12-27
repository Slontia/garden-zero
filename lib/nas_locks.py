"""Filesystem lock primitives; no controller, application or provider imports."""
from contextlib import contextmanager
import fcntl
from pathlib import Path
import time

class BusyError(RuntimeError):
    """An operation could not acquire its declared resource before its deadline."""

@contextmanager
def file_lock(path, *, shared=False, timeout=0, blocking=False,
              message='有应用或互斥维护操作正在进行，请稍后重试'):
    path = Path(path)
    if path.is_symlink():
        raise RuntimeError('Linked operation lock refused')
    with path.open('a') as stream:
        deadline = time.monotonic() + max(0, timeout)
        while True:
            try:
                fcntl.flock(stream, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) |
                            (0 if blocking else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BusyError(message) from None
                time.sleep(min(.05, remaining))
        yield
