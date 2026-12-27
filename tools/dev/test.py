#!/usr/bin/env python3
"""Run only reviewed isolated suites; never discover live acceptance scripts."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]

def main():
    suites = json.loads((ROOT / 'tests/suites.json').read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=[*suites, 'all'], default='all')
    parser.add_argument('--report', type=Path, help='Optional JSON report outside the source tree')
    args = parser.parse_args()
    if args.report and args.report.resolve().is_relative_to(ROOT):
        parser.error('Keep generated test reports outside the source tree')
    names = sum(suites.values(), []) if args.suite == 'all' else suites[args.suite]
    if any(Path(name).name != name or not name.startswith('verify-') for name in names):
        raise RuntimeError('Invalid isolated test manifest')
    if args.suite in ('all', 'contracts') and not shutil.which('node'):
        raise SystemExit('Install Node.js to run isolated browser-script contracts; Docker fallback is disabled')
    results = []
    with tempfile.TemporaryDirectory(prefix='garden-tests-') as directory:
        env = {**os.environ, 'XDG_CONFIG_HOME': directory,
               'GARDEN_TEST_ISOLATED': '1', 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': str(ROOT / 'tests/safety')}
        env.pop('NAS_HOST_CONFIG', None)
        for name in names:
            started = time.monotonic()
            try:
                run = subprocess.run([sys.executable, '-B', str(ROOT / 'tests' / name)],
                                     cwd=directory, env=env, capture_output=True, text=True, timeout=180)
                code, output = run.returncode, run.stdout + run.stderr
            except subprocess.TimeoutExpired:
                code, output = 124, 'Isolated test exceeded 180 seconds'
            results.append({'test': name, 'exit_code': code,
                            'seconds': round(time.monotonic() - started, 3), 'output': output})
            print(('PASS' if code == 0 else 'FAIL') + ': ' + name, flush=True)
            if code: print(output, flush=True)
    report = {'state': 'passed' if all(r['exit_code'] == 0 for r in results) else 'failed',
              'scope': 'reviewed isolated suites; no live NAS or provider acceptance', 'tests': results}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2))
    print(f"{sum(r['exit_code'] == 0 for r in results)}/{len(results)} scripts passed")
    return 0 if report['state'] == 'passed' else 1

if __name__ == '__main__': sys.exit(main())
