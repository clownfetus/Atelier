"""Small synthetic IoStore containers. Importing this module creates no application state."""
import struct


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
