#!/usr/bin/env python3
"""Explicit same-major upgrades. Check downloads/pins images; apply checks cloud coverage before changing versions."""
import sys
sys.dont_write_bytecode=True
import argparse,json
from nas_configuration import cfg
from nas_runtime import identity,verify_daemon
from nas_updates import action

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app')
    parser.add_argument('operation',choices=('check','apply','status'))
    parser.add_argument('--version',help='Exact stable version; check without this queries upstream')
    parser.add_argument('--plan',dest='plan_id')
    parser.add_argument('--backup-confirmation',help='Accept the incomplete-backup risk using the token returned for this plan')
    args=parser.parse_args();c=cfg();identity(c)
    if args.operation!='status':verify_daemon(c)
    result=action(c,{'app':args.app,'operation':args.operation,'version':args.version,'plan_id':args.plan_id,'backup_confirmation':args.backup_confirmation},background=False)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result['upgrade'].get('state') in ('failed','interrupted','awaiting_backup_confirmation'):return 1
    return 0
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as error:raise SystemExit(str(error))
