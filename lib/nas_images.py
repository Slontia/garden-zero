"""Compare immutable artifacts across classic and containerd Docker stores."""


def locked_identity(info, lock):
    expected = lock.get('id')
    if info['Architecture'] != lock.get('architecture', info['Architecture']):
        raise RuntimeError('Image architecture not validated')
    if info['Id'] == expected: return expected
    # Classic Docker exposes the configuration digest as Id; containerd may
    # expose the manifest digest. A verified RepoDigest binds the same artifact.
    reference = lock.get('image', '')
    if '@sha256:' in reference and reference.split('@', 1)[1] == expected:
        if any(value.endswith('@' + expected) for value in info.get('RepoDigests', [])):
            return expected
    raise RuntimeError('Pinned image content identity does not match the validated artifact')


def reference_identity(info, reference):
    if '@sha256:' not in reference: raise RuntimeError('Digest-pinned image required')
    return locked_identity(info, {'id': reference.split('@', 1)[1], 'image': reference})
