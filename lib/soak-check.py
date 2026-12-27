#!/usr/bin/env python3
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import contextlib,json,time,urllib.request
from pathlib import Path
from nas_configuration import cfg
from nas_commands import inventory
from nas_volume import verify_mount,volume
from nas_state import read_state,autostart
from nas_operations import lock
from nas_registry import MODULES
from nas_policy import observation

def probe(c):
    from nas_recovery import enabled
    from nas_database import application_databases, sql
    from nas_ports import local
    if not enabled(c): return True
    with contextlib.ExitStack() as stack:
        try: stack.enter_context(lock(shared=True, c=c))
        except RuntimeError: return True  # Exclusive maintenance is not a service failure.
        volume(c); verify_mount(c)
        active = {row['service']: row for row in inventory(c)}
        expected = {service for module in autostart(c) for service in MODULES[module]}
        for service in expected:
            row = active.get(service)
            if not row or row['state'] != 'running' or row['health'] != 'healthy':
                raise RuntimeError('Selected service is not ready: ' + service)
            if row['oom']: raise RuntimeError('OOM recorded: ' + service)
        for database in application_databases(c):
            sql(c, 'SELECT 1', database, capture=True)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(local(c, 'meta', '/health'), timeout=10) as response:
            if response.status != 200: raise RuntimeError('Management HTTP probe failed')
    return False

def main():
    c=cfg();p=Path(c['host'])/'state/soak.json';now=time.time();previous=read_state(c,'soak.json',{})
    problem=None;paused=False
    try:paused=probe(c)
    except Exception as error:problem=str(error)
    record=observation(previous,now,problem=problem,paused=paused,boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),storage_generation=c.get('image_uuid') or c['database_storage']['uuid'])
    if record['history']!=previous.get('history',previous.get('errors',[])):
        history=Path(c['host'])/'logs/soak-history.jsonl'
        with history.open('a') as f:f.write(json.dumps({'time':now,'previous':previous,'current':record})+'\n')
    p.write_text(json.dumps(record,indent=2))
    print('NAS observation:',record['state'],'samples=',record['samples'],'continuous_seconds=',record['window_seconds'])
if __name__=='__main__':main()
