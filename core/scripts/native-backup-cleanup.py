#!/usr/bin/env python3
"""Systemd post-exit cleanup; optional orphan recovery never kills live owners."""
import sys
sys.dont_write_bytecode=True
import argparse
from pathlib import Path
from nasctl import cfg
from nas_native_cleanup import cleanup,task_id
p=argparse.ArgumentParser();group=p.add_mutually_exclusive_group(required=True);group.add_argument('--task');group.add_argument('--orphans',action='store_true');args=p.parse_args()
if args.task:
 task_id(args.task)
 if '/nas-native-'+args.task+'.service' not in Path('/proc/self/cgroup').read_text():raise SystemExit('Task cleanup must run inside its registered systemd unit')
cleanup(cfg(),args.task)
