#!/usr/bin/env python3
"""Explicit migration from exclusive SMB writing to a full-copy shared space."""
import sys as _nas_sys
_nas_sys.dont_write_bytecode=True
import argparse,datetime,json,shutil,subprocess
from pathlib import Path
from nas_configuration import cfg
from nas_runtime import docker
from nas_operations import lock
from nas_commands import compose
from nas_state import audit
from nas_volume import volume
from nas_sync import prepare,api

def main():
 p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');a=p.parse_args();c=cfg()
 if not a.apply:print(json.dumps({'mode':'read_only','space':'共享','source':'data/shared','sync':'full-copy sendreceive','history_versions':20,'conflicts':'unlimited copies','mac_pairing':'required'},ensure_ascii=False));return
 with lock(c=c):
  volume(c)
  state=Path(c['host'])/'state';stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');saved=state/('full-sync-migration-'+stamp);saved.mkdir(mode=0o700)
  for source in [Path(c['host'])/'config/config.json',state/'syncthing/config.xml']:
   shutil.copyfile(source,saved/source.name)
  c['sync_folders_pending']=False
  c['file_access']={'mode':'full_sync','write_roots':['shared'],'writer_selection':'disabled','implemented':True}
  config=Path(c['host'])/'config/config.json';config.write_text(json.dumps(c,indent=2)+'\n')
  compose(c,'up','-d','--no-build','--wait','--wait-timeout','90','syncthing')
  summary=prepare(c)
  (saved/'result.json').write_text(json.dumps({'state':'prepared_pending_pairing','summary':summary},indent=2)+'\n');audit(c,'full-sync-migration',{'space':'shared','history':20,'pairing':'pending'})
 print('Full-copy shared space prepared; Mac pairing required. Evidence: '+str(saved))
if __name__=='__main__':main()
