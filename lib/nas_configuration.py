"""Resolve and validate the selected instance at invocation, never at import."""
import json
from pathlib import Path
from nas_paths import config_path


def cfg(path=None):
    c = json.loads((Path(path) if path is not None else config_path(__file__)).read_text())
    source = Path(__file__).resolve()
    if source.parent.name == 'lib' and Path(c['root']).resolve() != source.parents[1]:
        raise RuntimeError('Checkout does not match configured NAS root; refusing to control another instance')
    return c
