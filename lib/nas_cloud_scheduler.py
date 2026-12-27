"""Background cloud scheduling; depends on engines, never the reverse."""
import time
from pathlib import Path
from nas_locks import BusyError
from nas_continuous import online_due,MIN_INTERVAL

def serve():
    from nas_configuration import cfg
    from nas_operations import lock
    from nas_state import audit
    from nas_commands import inventory
    from nas_cloud_state import account_lock
    from nas_cloud import automatic_accounts,start_backup,maintain_accounts
    from nas_recovery import enabled
    from nas_backup_control import read as control_read, save as control_save, status as control_status
    orphan_checked=False
    while True:
        c=None
        try:
            c=cfg()
            if not orphan_checked:
                from nas_native_cleanup import cleanup
                cleanup(c);orphan_checked=True
            now=time.time();path=Path(c['host'])/'state/cloud-online-auto.json'
            from nas_native_config import enabled as native_enabled, availability
            native=native_enabled(c)
            if native:
                from nas_native_monitor import maintain
                maintain(c)  # Space protection also runs when every account is disabled.
            if availability(c)['available'] and enabled(c):maintain_accounts(c)
            if availability(c)['available'] and enabled(c) and automatic_accounts(c) and not (Path(c['host'])/'state/deployment-blocked').exists():
                state=control_read(path,{});job=control_status(c)['operation']
                if online_due(state,job,now,interval=30 if native else MIN_INTERVAL):
                    # Probe at most once per interval, including while dependencies are disabled.
                    control_save(path,{'next_at':now+(30 if native else MIN_INTERVAL)})
                    with lock(shared=True, c=c):
                        rows={row['service']:row for row in inventory(c)}
                        ready=all(rows.get(service,{}).get('state')=='running' and rows[service].get('health')=='healthy' for service in ('database','cloud-gateway'))
                    if ready:
                        with account_lock(c):start_backup(c,automatic=True)
        except Exception as error:
            if c and not isinstance(error,BusyError):
                try:audit(c,'continuous-backup-error',str(error))
                except Exception:pass
        time.sleep(30)
