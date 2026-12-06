"""Apply service-declared user-runtime settings without resolving private env files."""
import json
from pathlib import Path
from nas_runtime import identity


def render(c):
    import yaml
    identity(c)
    definition = yaml.safe_load((Path(c['root']) / 'compose/nas.yml').read_text())
    definition['name'] = c['project']
    definition.pop('x-web', None)
    for service in definition['services'].values():
        overlay = service.pop('x-garden-user-runtime', {})
        for key, value in overlay.items():
            if key not in ('user', 'cap_add', 'ports', 'environment', 'tmpfs'):
                raise RuntimeError('Unsupported declared user-runtime property')
            if key == 'environment': value = {**service.get(key, {}), **value}
            service[key] = value
    return (json.dumps(definition, indent=2) + '\n').encode()
