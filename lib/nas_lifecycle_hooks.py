"""Third-party readiness adapters selected by capability declarations."""
def ready(adapter,c):
 if adapter=='joplin':
  from nas_joplin import prepare
  return prepare(c)
 raise RuntimeError('Unknown lifecycle readiness adapter: '+adapter)
