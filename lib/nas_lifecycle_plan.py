"""Pure lifecycle planning from registered capabilities; no commands or state IO."""
from nas_registry import MODULES, MODULE_POLICY, available, dependents, service_policy


def starting(c, requested, desired, *, enable_all=False):
    if requested == 'all':
        selected = list(MODULES) if enable_all else list(desired['modules'])
        return [m for m in selected if available(c, m)]
    if requested not in MODULES:
        raise RuntimeError('Unknown module')
    if not available(c, requested):
        raise RuntimeError('Module is not enabled or prepared: ' + requested)
    selected = [requested]
    for child in dependents(requested)[1:]:
        spec = MODULE_POLICY.get(child, {})
        if available(c, child) and desired.get(spec.get('preference'), True):
            selected.append(child)
    return selected


def stopping(requested, business):
    modules = list(MODULES) if requested == 'all' else list(business) if requested == 'business' else dependents(requested)
    if any(module not in MODULES for module in modules):
        raise RuntimeError('Unknown module')
    return modules


def stop_groups(services):
    groups = {}
    for service in services:
        groups.setdefault(service_policy(service).get('shutdown_order', 10), []).append(service)
    return [groups[key] for key in sorted(groups)]


def parent_services(module):
    parent = MODULE_POLICY.get(module, {}).get('parent')
    return MODULES[parent] if parent else []
