"""Resolve live acceptance paths from the selected instance, never a drive letter."""
import sys
sys.dont_write_bytecode=True
import json,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
from nas_paths import config_path
def configuration():
 if os.environ.get('GARDEN_LIVE_ACCEPTANCE')!='1':raise RuntimeError('Live acceptance requires explicit GARDEN_LIVE_ACCEPTANCE=1 after reviewing script side effects; use tools/dev/test.py for isolated tests')
 return json.loads(config_path(__file__).read_text())
def host_path():return Path(configuration()['host'])
def source_path():return Path(configuration()['root'])
