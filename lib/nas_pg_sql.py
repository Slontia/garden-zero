"""PostgreSQL administration transport bound to the supplied instance."""
import subprocess
from nas_runtime import docker


def sql(c, query, database='postgres', capture=False):
    args = docker(c) + [
        'exec', '-i', c['project'] + '-database-1', 'psql', '-X',
        '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', database, '-At',
    ]
    result = subprocess.run(args, input=query, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError('Shared PostgreSQL provisioning failed; inspect local database logs')
    return result.stdout.strip() if capture else None
