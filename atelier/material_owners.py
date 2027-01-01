# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""On-demand ownership checks against the installed UE5 package store.

Index direct imports without walking mesh data or extracting unrelated
textures. Union base and patch references conservatively.
The storage format follows FIoContainerHeader and FFilePackageStoreEntry in
the CUE4Parse revision pinned by toolchain/tools.lock.json.
"""
from dataclasses import dataclass
from hashlib import file_digest, sha256
import os
from pathlib import Path
import re
import struct
import threading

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
    return (index._aes_fingerprint(), *index.stock_signature())


def _ranges(blob, identity, exports):
    # NoExportInfo stores two relative array views per package. A shader hash
    # occupies 20 bytes so a package ID is not necessarily 8-byte aligned.
    if not 44 <= len(blob) <= 128 << 20:
        raise ValueError(_UNKNOWN)
    magic, version, container, count = struct.unpack_from('<IIQI', blob)
    start = 24 + 8*count
    if (magic != 0x496F436E or version != 3 or container != identity
            or count > io_lib.MAX_ENTRIES or start > len(blob)):
        raise ValueError(_UNKNOWN)
    size, = struct.unpack_from('<I', blob, start-4)
    end = start + size
    if size < 16*count or end + 20 > len(blob) or blob[end:end+8] != bytes(8):
        raise ValueError(_UNKNOWN)
    packages = np.frombuffer(blob, '<u8', count, 20)
    if (np.unique(packages).size != count or np.unique(exports).size != len(exports)
            or len(exports) and not np.isin(exports, packages, kind='sort').all()):
        raise ValueError(_UNKNOWN)
    entries = np.frombuffer(blob, '<u4', 4*count, start).reshape(-1, 4)
    # Both the package list and the shader list are relative to their own
    # array views. Check for overlap across *both* kinds before indexing.
    views = entries.reshape(-1, 2)
    active = np.flatnonzero(views[:, 0])
    starts = start + 8*active + views[active, 1]
    ends = starts + np.where(active % 2, 20, 8)*views[active, 0]
    order = np.argsort(starts)
    # In NoExportInfo the variable arrays fill the entire payload following
    # the entries. A shortened or zeroed count can leave an orphaned import.
    # A gap is just as unsafe as an overlap, including at either boundary.
    first = start + 16*count
    if not len(active):
        if first != end:
            raise ValueError(_UNKNOWN)
    elif (starts[order[0]] != first or ends[order[-1]] != end
          or np.any(ends[order[:-1]] != starts[order[1:]])):
        raise ValueError(_UNKNOWN)
    imports = active % 2 == 0
    active, starts, ends = active[imports]//2, starts[imports], ends[imports]
    if np.any(ends[:-1] > starts[1:]):
        raise ValueError(_UNKNOWN)
    # A redirect or localised package can also supply a reference indirectly.
    cursor = end + 8
    names, = struct.unpack_from('<I', blob, cursor)
    cursor += 4
    if names:
        length, = struct.unpack_from('<I', blob, cursor)
        cursor += 12 + names*10 + length
    indirect = []
    for stride in (16, 24):
        if cursor + 4 > len(blob):
            raise ValueError(_UNKNOWN)
        number, = struct.unpack_from('<I', blob, cursor)
        cursor += 4
        stop = cursor + stride * number
        if stop > len(blob) or number > io_lib.MAX_ENTRIES:
            raise ValueError(_UNKNOWN)
        indirect.append(blob[cursor:stop])
        cursor = stop
    if cursor != len(blob):
        raise ValueError(_UNKNOWN)
    return packages, active, starts, ends, indirect


def _imports(blob, identity, exports, wanted):
    """Original two-ID search, also used as a control for the batched reader."""
    packages, active, starts, ends, indirect = _ranges(blob, identity, exports)
    owners = {key: set() for key in wanted}
    for key, matches in owners.items():
        if any(key in table for table in indirect):
            raise ValueError(_UNKNOWN)
        if not len(active):
            continue
        at = int(starts[0])
        while (found := blob.find(key, at, int(ends[-1]))) >= 0:
            row = int(np.searchsorted(starts, found, side='right')) - 1
            if row >= 0 and found+8 <= ends[row] and not (found-starts[row]) % 8:
                matches.add(int(packages[active[row]]).to_bytes(8, 'little'))
            at = found+1
    return owners


@dataclass(slots=True)
class _Reverse:
    packages: np.ndarray
    by_package: np.ndarray
    ends: np.ndarray
    targets: np.ndarray
    sorted_targets: np.ndarray
    rows: np.ndarray
    indirect: list

    def importers(self, pid):
        lo = self.sorted_targets.searchsorted(np.uint64(pid))
        hi = self.sorted_targets.searchsorted(np.uint64(pid), 'right')
        return self.packages[self.rows[lo:hi]]

    def imports(self, pid):
        pos = self.packages.searchsorted(np.uint64(pid), sorter=self.by_package)
        if pos == len(self.packages) or self.packages[self.by_package[pos]] != pid:
            return ()
        row = int(self.by_package[pos])
        return self.targets[self.ends[row-1] if row else 0:self.ends[row]]

    def redirected(self, pid):
        key = int(pid).to_bytes(8, 'little')
        return any(key in table for table in self.indirect)


def _reverse(blob, identity, exports):
    """Index actual import elements once. Keep edges packed, not Python sets."""
    packages, active, starts, ends, indirect = _ranges(blob, identity, exports)
    counts = (ends-starts)//8
    total = int(counts.sum())
    if total > 8_000_000:
        raise ValueError(_UNKNOWN)
    jobs.checkpoint()
    # The checked byte offsets can be unaligned after a shader hash. Project
    # only valid 8-byte reads from a strided view and discard the header.
    values = np.ndarray(len(blob)-7, '<u8', buffer=blob, strides=(1,))
    offsets = np.repeat(starts - 8*(counts.cumsum()-counts), counts)
    offsets += 8*np.arange(total)
    targets = values[offsets]
    del offsets
    jobs.checkpoint()
    order = targets.argsort()
    rows = np.repeat(active.astype('u4'), counts)[order]
    boundaries = np.zeros(len(packages), dtype='u4')
    boundaries[active] = counts
    boundaries.cumsum(out=boundaries)
    return _Reverse(packages.copy(), packages.argsort(), boundaries, targets,
                    targets[order], rows, indirect)


def _header_extents(path, toc, heads):
    if len(heads) != 1 or toc.partition_count != 1 or not 0 < toc.cblk_size <= 1024*1024:
        raise ValueError(_UNKNOWN)
    n = int(heads[0])
    offset, size = toc.offlen[n]
    if offset % toc.cblk_size or not 0 < size <= 128*1024*1024:
        raise ValueError(_UNKNOWN)
    first = offset // toc.cblk_size
    last = first + (size + toc.cblk_size - 1)//toc.cblk_size
    if last > len(toc.blocks) or last-first > 65536:
        raise ValueError(_UNKNOWN)
    ucas = Path(path).with_suffix('.ucas')
    length = ucas.stat().st_size
    extents = []
    for block in range(first, last):
        if block % 256 == 0:
            jobs.checkpoint()
        pos, packed, raw, method = toc.blocks[block]
        if (not 0 < packed <= toc.cblk_size or not 0 < raw <= toc.cblk_size or pos+packed > length
                or method > len(toc.methods) or (method and toc.methods[method-1].casefold() != 'oodle')
                or (not method and packed != raw)):
            raise ValueError(_UNKNOWN)
        extents.append((pos, (packed + 15) & ~15 if toc.encrypted else packed))
    return tuple(extents)


def _header(path, toc, heads):
    _header_extents(path, toc, heads)
    n = int(heads[0])
    blob = io_lib.read_chunk(toc, str(Path(path).with_suffix('.ucas')), n)
    if len(blob) != toc.offlen[n][1]:
        raise ValueError(_UNKNOWN)
    return blob


def _packed_digest(path, extents):
    """Recheck the exact header blocks without another directory or import pass."""
    digest = sha256()
    with open(Path(path).with_suffix('.ucas'), 'rb') as f:
        for pos, length in extents:
            f.seek(pos)
            data = f.read(length)
            if len(data) != length:
                raise ValueError(_UNKNOWN)
            digest.update(data)
    return digest.digest()


class _Store:
    """One immutable-after-build, stock-only pass. Never read it back from disk."""

    def __init__(self, lookup):
        self.lookup = lookup
        self.headers = {}
        self.sources = []
        self.failed = set()
        self.ambiguous = set()
        self.shadowed = {}
        self.indirect = set()
        self.names = {}       # package ID -> exact winning index tuple
        self.positions = {}   # winning virtual name -> (package ID, chunk index)
        self.edges = 0
        self._unindexed = False
        self._maps = set()

    def map_conflict(self, path):
        """Maps and assets share the same extensionless package namespace."""
        return path.casefold() in self._maps

    @property
    def directory_complete(self):
        """Absence needs the live directories and the lookup to agree in both directions.

        Positions are unique indexed winners. A smaller set also detects a lost
        winner when its entire container disappears. Individual identities and
        indirect references still need their own checks.
        """
        return (bool(self.positions) and not self.failed and not self._unindexed
                and len(self.positions) == len(self.lookup))

    def _directory(self, container, toc, ids):
        # Borrow strings and tuples from the existing lookup. Resolve from
        # both directions so a stale or corrupt cached winner cannot win.
        seen = bytearray(toc.entry_count)
        for ordinal, (raw, i) in enumerate(io_lib.parse_dir_index(toc)):
            if ordinal % 4096 == 0:
                jobs.checkpoint()
            chunk = toc.chunk_ids[i]
            if chunk[-1] != 1:
                if raw.lower().endswith('.uasset') and index._virtual_path(raw)[0]:
                    self._unindexed = True
                continue
            pid = int.from_bytes(chunk[:8], 'little')
            name, mount = index._virtual_path(raw)
            if seen[i]:
                self.ambiguous.add(pid)
                self._unindexed = True
            seen[i] = 1
            if name and name.lower().endswith('.umap'):
                self._maps.add(name[:-5].casefold())
            elif not name or not name.lower().endswith('.uasset'):
                self._unindexed = True
            row = self.lookup.get(name.lower()) if name else None
            if name and name.lower().endswith('.uasset') and (not row or row[0] in self.positions):
                # An unknown path, a duplicate, or a later container shadowing
                # the cached winner. Never infer a free path from that lookup.
                self._unindexed = True
            shadowed = row is not None and row[1] != container
            if shadowed:
                # The lower-case lookup can pair a base MVP/ with a patched
                # Mvp/. Only the older spelling may differ. Both copies must
                # still agree on mount and package ID when the winner arrives.
                prior = self.shadowed.setdefault(row[0], pid)
                if prior != pid:
                    self.ambiguous.update((prior, pid))
            if (not row or (not shadowed and row[0] != name) or row[2] != mount
                    or not name.endswith('.uasset')
                    or not raw.replace('\\', '/').endswith(index.mount_join(mount, name))):
                self.ambiguous.add(pid)
                if row and row[0] in self.positions:
                    self.ambiguous.add(self.positions[row[0]][0])
                continue
            if self.names.setdefault(pid, row) != row:
                self.ambiguous.add(pid)
            # The indexed winner must be the *last* occurrence, exactly once
            # in that directory. An earlier identical path may be shadowed.
            if row[0] in self.positions:
                self.ambiguous.update((pid, self.positions[row[0]][0]))
            if not shadowed:
                prior = self.shadowed.get(row[0])
                if prior is not None and (prior != pid or prior in self.ambiguous):
                    self.ambiguous.update((prior, pid))
                self.positions[row[0]] = pid, i
        # A patch can contain a replacement by package ID even if the
        # directory omits its name. Never fall back to the base asset then.
        missing = (ids['kind'] == 1) & (np.frombuffer(seen, np.uint8) == 0)
        if missing.any():
            self._unindexed = True
            self.ambiguous.update(map(int, ids['package'][missing]))

    def add(self, path):
        toc = io_lib.parse_toc(path)
        container = os.path.basename(path)
        ids = np.frombuffer(toc.buf, _CHUNK, toc.entry_count, toc.off_chunkids)
        exports = ids['package'][ids['kind'] == 1]
        extents, signature = (), None
        heads = np.flatnonzero(ids['kind'] == 6)
        self._directory(container, toc, ids)
        if len(exports) or len(heads):
            extents = _header_extents(path, toc, heads)
            signature = _packed_digest(path, extents)
            blob = _header(path, toc, heads)
            if _packed_digest(path, extents) != signature:
                raise ValueError(_UNKNOWN)
            parsed = _reverse(blob, toc.container_id, exports)
            for table in parsed.indirect:
                # Localised and redirect rows are 16 and 24 bytes. Record
                # all aligned IDs conservatively, including target IDs.
                self.indirect.update(map(int, np.frombuffer(table, '<u8')))
            self.edges += len(parsed.targets)
            self.headers[container] = parsed
        self.sources.append((path, sha256(toc.buf).digest(), extents, signature))

    def unchanged(self):
        """Use only at publication. Stamps alone do not prove unchanged bytes."""
        for path, toc_hash, extents, packed in self.sources:
            jobs.checkpoint()
            with open(path, 'rb') as stream:
                if file_digest(stream, 'sha256').digest() != toc_hash:
                    return False
            if extents and _packed_digest(path, extents) != packed:
                return False
        return not self.failed

    def package(self, path):
        name = path+'.uasset'
        row = self.lookup.get(name.lower())
        if not row:
            raise LookupError('missing' if not self.failed else 'unavailable')
        if row[0] != name:
            raise LookupError('spelling')
        if name not in self.positions or row[1] not in self.headers:
            raise LookupError('winner')
        pid, position = self.positions[name]
        if pid in self.ambiguous or self.names.get(pid) != row:
            raise LookupError('collision')
        return pid, position, row[1], row[2]

    def name(self, pid):
        row = self.names.get(pid)
        if not row or row[0] not in self.positions or self.positions[row[0]][0] != pid:
            raise LookupError('unresolved')
        if pid in self.ambiguous:
            raise LookupError('collision')
        return row[0][:-7], row[2]

    def importers(self, pid):
        result = set()
        for header in self.headers.values():
            users = header.importers(pid)
            if len(users) + len(result) > 65536:
                raise LookupError('limit')
            result.update(map(int, users))
        return result

    def redirected(self, pid):
        return pid in self.indirect


_lock = threading.Lock()
_epoch = 0
_cached = None


def invalidate():
    global _epoch, _cached
    with _lock:
        _epoch += 1
        _cached = None


def stock(stamp, *, exact=False):
    """One builder across *all* materials, reference requests and private edits."""
    global _cached
    with key_lock('stock-package-store'):
        lookup = index.index_lookup()
        with _lock:
            epoch = _epoch
            cached = _cached[1] if _cached and _cached[0] == stamp and _cached[1].lookup is lookup else None
        # File identity and ChangeTime are useful cache hints, but even a
        # seemingly strong stamp can coalesce consecutive Windows writes.
        # Ownership gates requesting exact proof always read the header bytes.
        # Avoid holding the invalidation lock while reading the files.
        if cached and ((not exact and all(row[3] is not None for row in stamp[2])) or cached.unchanged()):
            with _lock:
                if epoch != _epoch:
                    raise ValueError(_UNKNOWN)
                return cached
        with _lock:
            _cached = None
        store = _Store(lookup)
        paths = stamp[1]
        if not paths or len(paths) > 512:
            raise ValueError(_UNKNOWN)
        for position, path in enumerate(paths, 1):
            jobs.checkpoint()
            jobs.progress('Checking installed package references…', position, len(paths))
            try:
                store.add(path)
            except (OSError, ValueError, IndexError, struct.error, OverflowError, RuntimeError):
                store.failed.add(os.path.basename(path))
            if (len(store.names) + len(store.ambiguous) > 2_000_000 or store.edges > 16_000_000
                    or len(store.indirect) > 1_000_000):
                raise ValueError(_UNKNOWN)
        store.failed.update(r['container'] for r in index.index_warnings())
        jobs.checkpoint()
        if installation() != stamp or index.index_lookup() is not lookup:
            raise ValueError(_UNKNOWN)
        with _lock:
            if epoch != _epoch:
                raise ValueError(_UNKNOWN)
            if not store.failed:
                _cached = stamp, store
        return store


def _costume(path):
    for pattern in (r'Characters/(\d{4})/(\d{7})/', r'Characters/GameMode/\d+/(\d{4})/(\d{7})/',
                    r'Characters/Common/Transformation/(\d{4})/Skins/(\d{7})/'):
        if match := re.match(pattern, path or '', re.I):
            return match.groups()
    return None


def _owners(stamp, material, mesh, *, store=None):
    # Apply this gate independently of any cached scope or pairing decision.
    store = store if store is not None else stock(stamp, exact=True)
    key, _, _, mount = store.package(material)
    body, _, _, mesh_mount = store.package(mesh)
    if (store.failed or mount != _MOUNT or mesh_mount != _MOUNT or key == body
            or any(h.redirected(key) or h.redirected(body) for h in store.headers.values())):
        raise ValueError(_UNKNOWN)
    references = store.importers(key)
    if references - {body}:
        raise ValueError(_SHARED)
    if references != {body}:
        raise ValueError(_UNKNOWN)
    # A costume can borrow another costume's mesh. Check direct users of the
    # mesh as well, including game-mode and transformation packages.
    pending = store.importers(body)
    if len(pending) > 64:
        raise ValueError(_SHARED)
    for pid in pending:
        relative, mount = store.name(pid)
        if store.redirected(pid) or mount != _MOUNT or _costume(relative) != _costume(mesh):
            raise ValueError('Another costume or an unknown package uses this mesh. Choose a different material.')
    return True


class _Review:
    """Short-lived source identity for one read-only list. No caller supplies a stamp."""

    def __init__(self):
        self.epoch = _epoch
        self.lookup = index.index_lookup()
        self.stamp = installation()
        self.store = None

    def current(self):
        if self.stamp is None or index.index_lookup() is not self.lookup or self.epoch != _epoch:
            raise ValueError(_UNKNOWN)
        return self.stamp


def review_group(pairs):
    """Check each direct owner, then discard every answer if the installation changed."""
    jobs.checkpoint()
    review = _Review()
    try:
        # Weak file identities still need the ordinary exact checks for each use.
        files = review.stamp[2]
        strong = review.stamp[1] and files and all(row[3] is not None for row in files)
        results = []
        for material, mesh in pairs:
            jobs.checkpoint()
            try:
                if strong:
                    verified = verify(material, mesh, _review=review)
                else:
                    verified = verify(material, mesh)
                results.append(bool(verified))
            except ValueError:
                results.append(False)
        if installation() != review.current() or (review.store is not None and not review.store.unchanged()):
            raise ValueError(_UNKNOWN)
        jobs.checkpoint()
        return tuple(results)
    finally:
        review.stamp = review.lookup = review.store = None


def verify(material, mesh, *, _review=None):
    config.validate_game_rel(material)
    config.validate_game_rel(mesh)
    scope = _costume(mesh)
    if not scope or _costume(material) != scope:
        raise ValueError('Choose a material from the same costume as this mesh.')
    try:
        with key_lock('material-owners', mesh, material):
            stamp = installation() if _review is None else _review.current()
            if _review is not None:
                if _review.store is None:
                    _review.store = stock(stamp, exact=True)
                _owners(stamp, material, mesh, store=_review.store)
                return True  # Provisional. Never give a publication receipt to a group.
            store = stock(stamp, exact=True)
            _owners(stamp, material, mesh, store=store)
            if installation() != stamp or not store.unchanged():
                raise ValueError(_UNKNOWN)
            return stamp
    except (OSError, LookupError, struct.error, OverflowError, RuntimeError) as error:
        raise ValueError(_UNKNOWN) from error
