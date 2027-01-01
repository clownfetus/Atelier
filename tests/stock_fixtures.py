# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Small synthetic IoStore containers. Importing this module creates no application state."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest.mock import patch


def _utoc(path, rows, *, mount='Marvel/Content/Marvel/', identity=7, extra=None, **kwargs):
    def text(s):
        return struct.pack('<I', len(s)+1) + s.encode('ascii') + b'\0'

    # Single directory containing the full virtual filenames.
    files = len(rows)
    directory = text('../../../'+mount) + struct.pack('<IIIIII', 1, *([0xffffffff]*3), 0, files)
    directory += b''.join(struct.pack('<III', i, i+1 if i+1 < files else 0xffffffff, i)
                          for i in range(files))
    directory += struct.pack('<I', files) + b''.join(text(name+'.uasset') for _, name, _ in rows)
    imports = {pid: links for pid, _, links in rows}
    imports.update(extra or {})
    chunks = [(pid, 1, f'{path.stem}:{pid}'.encode()) for pid, _, _ in rows]
    chunks.append((identity, 6, _header(imports, identity=identity, **kwargs)))
    prefix = bytearray(144)
    prefix[:16] = b'-==--==--==--==-'
    prefix[16] = 8
    struct.pack_into('<9IQ', prefix, 20, 144, len(chunks), len(chunks), 12,
                     0, 0, 4096, len(directory), 1, identity)
    prefix[80] = 8
    ids, offlen, blocks, payload = bytearray(), bytearray(), bytearray(), bytearray()
    for n, (pid, kind, data) in enumerate(chunks):
        ids += struct.pack('<QHBB', pid, 0, 0, kind)
        offlen += (4096*n).to_bytes(5, 'big') + len(data).to_bytes(5, 'big')
        blocks += len(payload).to_bytes(5, 'little') + len(data).to_bytes(3, 'little')*2 + b'\0'
        payload += data
    path.write_bytes(prefix + ids + offlen + blocks + directory + bytes(len(chunks)*24))
    path.with_suffix('.ucas').write_bytes(payload)


def _header(dependencies, *, identity=7, redirects=(), localised=()):
    data = bytearray(len(dependencies) * 16)
    for n, users in enumerate(dependencies.values()):
        offset = n * 16
        if users:
            struct.pack_into('<II', data, offset, len(users), len(data)-offset)
            data.extend(struct.pack(f'<{len(users)}Q', *users))
        # A false positive inside a shader hash, followed by a four-byte
        # misalignment for the next package's import IDs.
        struct.pack_into('<II', data, offset+8, 1, len(data)-offset-8)
        data.extend(struct.pack('<Q', 3)+bytes(12))
    prefix = struct.pack('<IIQI', 0x496F436E, 3, identity, len(dependencies))
    ids = struct.pack(f'<{len(dependencies)}Q', *dependencies)
    tail = bytes(12) + struct.pack('<I', len(localised))
    tail += b''.join(struct.pack('<QQ', pid, 0) for pid in localised)
    tail += struct.pack('<I', len(redirects))
    tail += b''.join(struct.pack('<QQQ', *pair, 0) for pair in redirects)
    return prefix + ids + struct.pack('<I', len(data)) + data + tail


@contextmanager
def original_packages(*paths):
    """Use real dependency checks against a temporary stock index and original bytes."""
    from atelier import asset_evidence, config, index, texture_history

    with TemporaryDirectory(prefix='originals-') as tmp, ExitStack() as stack:
        root = Path(tmp)
        paks = root / 'paks'
        paks.mkdir()
        mapping = root / 'game.usmap'
        mapping.write_bytes(b'synthetic mapping')
        _utoc(paks / 'base.utoc', [(i, path, ()) for i, path in enumerate(paths, 2)])
        for module, key, value in ((config, 'PAKS', str(paks)), (index, 'PAKS', str(paks)),
                                   (config, 'USMAP', str(mapping)), (config, 'TOOLS', str(root / 'tools')),
                                   (index, '_CACHE_FILE', str(root / 'index.json')), (index, '_INDEX', None),
                                   (index, '_PROGRESS', index.index_progress()), (texture_history, '_comparison', 0),
                                   (index, '_FAILED', []), (index, '_OPT_MIPS', set()),
                                   (index, '_LOOKUP', None), (index, '_LOOKUP_FOR', None)):
            stack.enter_context(patch.object(module, key, value))
        stack.enter_context(patch.object(texture_history, '_path', return_value=root / 'history.sqlite3'))
        stack.enter_context(patch.object(index, 'warm_views'))
        stack.callback(asset_evidence.invalidate)

        def add_original(path):
            _utoc(paks / 'second.utoc', [(1, path, ())], identity=8)
            index._INDEX = None
            asset_evidence.invalidate()

        yield add_original
