"""On-demand ownership checks against the installed UE5 package store.

Read the import lists for two exact package IDs, without walking mesh data or
extracting unrelated textures. Union base and patch references conservatively.
The storage format follows FIoContainerHeader and FFilePackageStoreEntry in
the CUE4Parse revision pinned by toolchain/tools.lock.json.
"""
from functools import lru_cache
import os
from pathlib import Path
import re
import struct

import numpy as np

from atelier import config, index, jobs
from atelier.inflight import key_lock
import io_lib

_UNKNOWN = 'Could not verify every installed package reference. The shared material was left alone.'
_SHARED = 'This material is used by another asset. Choose a slot whose material belongs only to this mesh.'
_CHUNK = np.dtype([('package', '<u8'), ('number', '<u2'), ('pad', 'u1'), ('kind', 'u1')])
_MOUNT = 'Marvel/Content/Marvel/'


def installation():
    """Refresh the decision on any change to a directory, container or key."""
    def stamp(path):
        stat = os.stat(path)
        return stat.st_size, stat.st_mtime_ns
    return (index._aes_fingerprint(), tuple((path, stamp(path), stamp(Path(path).with_suffix('.ucas')))
                                            for path in index._index_utocs()))


def _imports(blob, identity, exports, wanted):
    # NoExportInfo stores two relative array views per package. A shader hash
    # occupies 20 bytes so a package ID is not necessarily 8-byte aligned.
    if len(blob) < 44:
        raise ValueError(_UNKNOWN)
    magic, version, container, count = struct.unpack_from('<IIQI', blob)
    start = 24 + 8*count
    if magic != 0x496F436E or version != 3 or container != identity or start > len(blob):
        raise ValueError(_UNKNOWN)
    size, = struct.unpack_from('<I', blob, start-4)
    end = start + size
    if size < 16*count or end + 20 > len(blob) or blob[end:end+8] != bytes(8):
        raise ValueError(_UNKNOWN)
    packages = np.frombuffer(blob, '<u8', count, 20)
    if len(exports) and not np.isin(exports, packages, kind='sort').all():
        raise ValueError(_UNKNOWN)
    entries = np.frombuffer(blob, '<u4', 4*count, start).reshape(-1, 4)
    counts = entries[:, 0].astype('i8')
    active = np.flatnonzero(counts)
    starts = start + 16*active + entries[active, 1]
    ends = starts + 8*counts[active]
    if len(active) and (starts[0] < start + 16*count or ends[-1] > end or np.any(ends[:-1] > starts[1:])):
        raise ValueError(_UNKNOWN)
    owners = {key:set() for key in wanted}
    for key, matches in owners.items():
        at = start + 16*count
        while (found := blob.find(key, at, end)) >= 0:
            row = int(np.searchsorted(starts, found, side='right')) - 1
            if row >= 0 and found+8 <= ends[row] and not (found-starts[row]) % 8:
                matches.add(int(packages[active[row]]).to_bytes(8, 'little'))
            at = found+1
    # A redirect or localised package can also supply a reference indirectly.
    cursor = end + 8
    names, = struct.unpack_from('<I', blob, cursor)
    cursor += 4
    if names:
        length, = struct.unpack_from('<I', blob, cursor)
        cursor += 12 + names*10 + length
    for stride in (16, 24):
        if cursor + 4 > len(blob):
            raise ValueError(_UNKNOWN)
        number, = struct.unpack_from('<I', blob, cursor)
        cursor += 4
        stop = cursor + stride * number
        if stop > len(blob) or any(blob.find(key, cursor, stop) >= 0 for key in wanted):
            raise ValueError(_UNKNOWN)
        cursor = stop
    if cursor != len(blob):
        raise ValueError(_UNKNOWN)
    return owners


def _header(path, toc, heads):
    if len(heads) != 1 or toc.partition_count != 1 or not 0 < toc.cblk_size <= 1024*1024:
        raise ValueError(_UNKNOWN)
    n = int(heads[0])
    offset, size = toc.offlen[n]
    if offset % toc.cblk_size or not 0 < size <= 128*1024*1024:
        raise ValueError(_UNKNOWN)
    first = offset // toc.cblk_size
    last = first + (size + toc.cblk_size - 1)//toc.cblk_size
    if last > len(toc.blocks):
        raise ValueError(_UNKNOWN)
    ucas = Path(path).with_suffix('.ucas')
    length = ucas.stat().st_size
    for block in range(first, last):
        pos, packed, raw, method = toc.blocks[block]
        if (not 0 < packed <= toc.cblk_size or not 0 < raw <= toc.cblk_size or pos+packed > length
                or method > len(toc.methods) or (method and toc.methods[method-1].casefold() != 'oodle')
                or (not method and packed != raw)):
            raise ValueError(_UNKNOWN)
    blob = io_lib.read_chunk(toc, str(ucas), n)
    if len(blob) != size:
        raise ValueError(_UNKNOWN)
    return blob


def _package_id(path):
    from atelier.handlers.mesh_toc import _get_toc
    row = index.index_lookup().get(path.lower()+'.uasset')
    if not row or row[0] != path+'.uasset' or row[2] != _MOUNT:
        raise ValueError(_UNKNOWN)
    entry = _get_toc(row[1])
    if not entry or path.lower() not in entry[0]._dir:
        raise ValueError(_UNKNOWN)
    toc = entry[0]
    key = toc.chunk_ids[toc._dir[path.lower()]]
    if key[-1] != 1:
        raise ValueError(_UNKNOWN)
    return key[:8]


def _costume(path):
    for pattern in (r'Characters/(\d{4})/(\d{7})/', r'Characters/GameMode/\d+/(\d{4})/(\d{7})/',
                    r'Characters/Common/Transformation/(\d{4})/Skins/(\d{7})/'):
        if match := re.match(pattern, path or '', re.I):
            return match.groups()
    return None


@lru_cache(maxsize=64)
def _owners(stamp, material, mesh):
    key, body = _package_id(material), _package_id(mesh)
    if key == body:
        raise ValueError(_UNKNOWN)
    references = {key:set(), body:set()}
    paths = [row[0] for row in stamp[1]]
    for position, path in enumerate(paths, 1):
        jobs.checkpoint()
        jobs.progress('Checking which packages use this material…', position, len(paths))
        toc = io_lib.parse_toc(path)
        ids = np.frombuffer(toc.buf, _CHUNK, toc.entry_count, toc.off_chunkids)
        exports = ids['package'][ids['kind'] == 1]
        if not len(exports):
            continue
        blob = _header(path, toc, np.flatnonzero(ids['kind'] == 6))
        for package, owners in _imports(blob, toc.container_id, exports, references).items():
            references[package].update(owners)
        if references[key] - {body}:
            raise ValueError(_SHARED)
    if references[key] != {body}:
        raise ValueError(_UNKNOWN)
    # A costume can borrow another costume's mesh. Check direct users of the
    # mesh as well, including game-mode and transformation packages.
    pending = references[body]
    if len(pending) > 64:
        raise ValueError(_SHARED)
    for path in reversed(paths):
        if not pending:
            break
        jobs.checkpoint()
        toc = io_lib.parse_toc(path)
        if not any(toc.buf.find(p, toc.off_chunkids, toc.off_offlen) >= 0 for p in pending):
            continue
        for name, i in io_lib.parse_dir_index(toc):
            chunk = toc.chunk_ids[i]
            if chunk[-1] != 1 or chunk[:8] not in pending:
                continue
            relative, mount = index._virtual_path(name)
            if mount != _MOUNT or _costume(relative) != _costume(mesh):
                raise ValueError('Another costume or an unknown package uses this mesh. Choose a different material.')
            pending.remove(chunk[:8])
    if pending:
        raise ValueError(_UNKNOWN)
    return True


def verify(material, mesh):
    config.validate_game_rel(material)
    config.validate_game_rel(mesh)
    scope = _costume(mesh)
    if not scope or _costume(material) != scope:
        raise ValueError('Choose a material from the same costume as this mesh.')
    try:
        with key_lock('material-owners', mesh, material):
            stamp = installation()
            _owners(stamp, material, mesh)
            if installation() != stamp:
                raise ValueError(_UNKNOWN)
            return stamp
    except (OSError, IndexError, struct.error, OverflowError, RuntimeError) as error:
        raise ValueError(_UNKNOWN) from error
