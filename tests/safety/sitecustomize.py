"""Extra accident guard for reviewed unit tests, not an OS security sandbox."""
import os
from pathlib import Path
import re
import sys

if os.environ.get('GARDEN_TEST_ISOLATED') == '1':
    def audit(event, args):
        if event == 'subprocess.Popen':
            executable = Path(os.fsdecode(args[0])).name
            if not re.fullmatch(r'python(?:3(?:\.\d+)?)?|node', executable):
                raise RuntimeError('Isolated test attempted external command: ' + executable)
        if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.rename', 'open'):
            paths = args[:2] if event == 'os.rename' else args[:1]
            if event == 'open':
                mode, flags = args[1:3]
                if not (isinstance(mode, str) and any(ch in mode for ch in 'wax+') or
                        isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
                    return
            for value in paths:
                if isinstance(value, int): continue
                path = Path(os.fsdecode(value)).absolute()
                if path == Path('/dev/null'): continue
                if not any(path.is_relative_to(root) for root in (Path('/tmp'), Path('/dev/shm'))):
                    raise RuntimeError('Isolated test attempted write outside temporary storage: ' + str(path))
        if event == 'socket.connect':
            address = args[1]
            if isinstance(address, str):
                if not address.startswith(('/tmp/', '/dev/shm/')):
                    raise RuntimeError('Isolated test attempted host socket access')
            elif isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost'):
                raise RuntimeError('Isolated test attempted external network access')
    sys.addaudithook(audit)
