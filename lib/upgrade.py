#!/usr/bin/env python3
"""Explicit same-major upgrades. Check downloads/pins images; apply needs backup confirmation."""
import sys
sys.dont_write_bytecode=True
import argparse,json
from nasctl import cfg
from nas_runtime import identity,verify_daemon
from nas_updates import action

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app')
    parser.add_argument('operation',choices=('check','apply','status'))
    parser.add_argument('--version',help='Exact stable version; check without this queries upstream')
    parser.add_argument('--plan',dest='plan_id')
    parser.add_argument('--confirm',action='store_true')
    parser.add_argument('--confirm-backup',action='store_true',help='Confirm release notes reviewed and recoverable pre-upgrade backup saved')
    args=parser.parse_args();c=cfg();identity(c)
    if args.operation!='status':verify_daemon(c)
    result=action(c,{'app':args.app,'operation':args.operation,'version':args.version,'plan_id':args.plan_id,'confirmed':args.confirm,'backup_confirmed':args.confirm_backup},background=False)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result['upgrade'].get('state') in ('failed','interrupted'):return 1
    return 0
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as error:raise SystemExit(str(error))
