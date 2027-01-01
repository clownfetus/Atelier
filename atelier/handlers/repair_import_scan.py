# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Bounded read-only UE5 Zen import preflight for folder texture repair.

Uses Atelier's IoStore reader and the verified moved-texture catalogue.
"""
from dataclasses import dataclass
from pathlib import Path
import struct

from atelier import index, jobs
import io_lib
from atelier.texture_history import MOUNT, moves_for

_GAME = "/game/marvel/"
_MAX_CHUNK = 4 * 1024 * 1024
_MAX_SCAN = 128 * 1024 * 1024


def needs_texture_check(relative, lookup):
    entry = lookup.get(relative.lower())
    return not entry or entry[2] != MOUNT or bool(moves_for(relative[:-7]))


def complete_exports(toc, entries):
    """A partial directory can hide a material or texture, even in an apparently VFX-only mod."""
    remaining = {n for n, chunk in enumerate(toc.chunk_ids) if chunk[-1] == 1}
    for path, chunk in entries:
        if path.lower().endswith((".uasset", ".umap")):
            if chunk not in remaining:
                return False
            remaining.remove(chunk)
    return not remaining


def is_vfx_only(entries):
    """Classify by real mounted paths, never the filename or only the first asset."""
    found = False
    for path, _ in entries:
        rel, mount = index._virtual_path(path)
        if mount != MOUNT or not rel.lower().startswith("vfx/"):
            return False
        found |= rel.lower().endswith((".uasset", ".umap"))
    return found


def imports(data):
    """Return distinct imported package names in first-use order."""
    return tuple(dict.fromkeys(name for name, _, _ in import_objects(data)))


def import_objects(data):
    """Read package names, public hash indices and identities from a Zen import map."""
    if len(data) < 52:
        raise ValueError("Short Zen summary")
    versioned, header = struct.unpack_from("<II", data)
    hashes, start, end, bundles, dependencies, dep_entries, names_at = struct.unpack_from("<7I", data, 24)
    if (versioned not in (0, 1) or not 52 <= hashes <= start <= end < bundles <= dependencies
            <= dep_entries <= names_at < header <= len(data)
            or (start - hashes) % 8 or (end - start) % 8 or (bundles - end) % 72
            or names_at + 4 > header):
        raise ValueError("Unsupported Zen summary")
    count = struct.unpack_from("<I", data, names_at)[0]
    if not count:
        if start != end or names_at + 4 != header:
            raise ValueError("Unresolved Zen imports")
        return
    if count > 8192 or names_at + 16 + 14 * count > header:
        raise ValueError("Invalid Zen name count")
    size, algorithm = struct.unpack_from("<IQ", data, names_at + 4)
    lengths = names_at + 16 + 8 * count
    pos = lengths + 2 * count
    strings_end = pos + size
    if algorithm != 0xC1640000 or strings_end + 4 * count != header:
        raise ValueError("Unsupported Zen name batch")
    names = []
    for n in range(count):
        size = struct.unpack_from(">H", data, lengths + 2 * n)[0]
        wide = bool(size & 0x8000)
        size = (size & 0x7fff) * (2 if wide else 1)
        if not size or pos + size > strings_end:
            raise ValueError("Invalid Zen package name")
        name = data[pos:pos + size].decode("utf-16-le" if wide else "utf-8")
        number = struct.unpack_from("<i", data, strings_end + 4 * n)[0]
        if not name.startswith("/") or "\0" in name or number < 0:
            raise ValueError("Unsupported imported package name")
        names.append(f"{name}_{number - 1}" if number else name)
        pos += size
    if pos != strings_end:
        raise ValueError("Incomplete Zen package names")
    for (value,) in struct.iter_unpack("<Q", memoryview(data)[start:end]):
        kind = value >> 62
        if kind == 2:
            package, export = (value >> 32) & 0x3fffffff, value & 0xffffffff
            if package >= count or export >= (start - hashes) // 8:
                raise ValueError("Unresolved Zen package import")
            key, = struct.unpack_from("<Q", data, hashes + 8 * export)
            yield names[package], export, key
        elif kind != 1 and value != 0xffffffffffffffff:
            raise ValueError("Unsupported Zen import kind")


def _read(toc, ucas, size, chunk, kind):
    """Reject unsupported or excessive extents before the existing decoder runs."""
    if not 0 <= chunk < len(toc.chunk_ids) or toc.chunk_ids[chunk][-1] != kind:
        raise ValueError("Unexpected IoStore chunk")
    offset, length = toc.offlen[chunk]
    if not 0 < length <= _MAX_CHUNK or offset % toc.cblk_size:
        raise ValueError("Unsupported IoStore extent")
    first = offset // toc.cblk_size
    count = (length + toc.cblk_size - 1) // toc.cblk_size
    if first + count > len(toc.blocks):
        raise ValueError("Incomplete IoStore chunk")
    for n, (start, packed, raw, method) in enumerate(toc.blocks[first:first + count]):
        if (not 0 < packed <= toc.cblk_size or not min(length-n*toc.cblk_size, toc.cblk_size) <= raw <= toc.cblk_size
                or start + packed > size or method > len(toc.methods)
                or (method and toc.methods[method-1].lower() != "oodle") or (not method and packed != raw)):
            raise ValueError("Unsupported IoStore block")
    data = io_lib.read_chunk(toc, str(ucas), chunk)
    if len(data) != length:
        raise ValueError("Short IoStore chunk")
    return data


@dataclass(frozen=True)
class Result:
    assets: tuple[str, ...] = ()
    materials: tuple[str, ...] = ()
    clean: frozenset[str] = frozenset()
    vfx_only: bool = False

    @property
    def unchanged(self):
        # Texture paths were checked separately. Only material packages have
        # import maps that can require link repairs.
        return self.vfx_only or (bool(self.assets) and set(self.materials) == self.clean)


def inspect(utoc, lookup):
    """Make no assertion about paths we cannot read; the existing repair handles them."""
    try:
        toc = io_lib.parse_toc(utoc)
        if toc.encrypted or toc.signed or toc.version != 5 or toc.partition_count != 1 or not 0 < toc.cblk_size <= 1024 * 1024:
            return Result()
        entries = io_lib.parse_dir_index(toc)
        if not complete_exports(toc, entries) or len(toc.offlen) != len(toc.chunk_ids):
            return Result()
        if is_vfx_only(entries):
            return Result(materials=tuple(
                index._virtual_path(path)[0][:-7] for path, _ in entries
                if path.lower().endswith(".uasset") and path.rsplit("/", 1)[-1].lower().startswith("mi_")
            ), vfx_only=True)
        assets, candidates = {}, {}
        for path, chunk in entries:
            if not path.lower().endswith(".uasset"):
                continue
            rel, mount = index._virtual_path(path)
            if mount != MOUNT or not rel or rel[:-7].lower() in assets:
                return Result()
            path = rel[:-7]
            assets[path.lower()] = path
            leaf = path.rsplit("/", 1)[-1].lower()
            if leaf.startswith("t_") and needs_texture_check(rel, lookup):
                # Missing and reassigned textures need the full owner/unknown-link accounting.
                return Result()
            if leaf.startswith("mi_"):
                candidates[path] = chunk
        if not assets:
            return Result()
        ucas = Path(utoc).with_suffix(".ucas")
        size = ucas.stat().st_size
        heads = [n for n, chunk in enumerate(toc.chunk_ids) if chunk[-1] == 6]
        if len(heads) != 1 or not _read(toc, ucas, size, heads[0], 6).startswith(b"nCoI\x03\0\0\0"):
            return Result()
        if sum(toc.offlen[chunk][1] for chunk in candidates.values()) > _MAX_SCAN:
            return Result()
        clean = set()
        for ordinal, (path, chunk) in enumerate(candidates.items(), 1):
            jobs.checkpoint()
            if ordinal == 1 or ordinal % 32 == 0:
                jobs.progress(f"Scanning material imports ({ordinal}/{len(candidates)}).")
            try:
                paths = imports(_read(toc, ucas, size, chunk, 1))
            except (ValueError, OSError, RuntimeError, IndexError, struct.error):
                continue
            # Only Marvel imports can be moved by TextureRepair; unfamiliar roots fall back.
            if all(_known(name, assets, lookup) for name in paths):
                clean.add(path)
        return Result(tuple(assets.values()), tuple(candidates), frozenset(clean))
    except (ValueError, OSError, RuntimeError, IndexError, struct.error):
        return Result()


def _known(name, assets, lookup):
    name = name.lower()
    if name.startswith(("/script/", "/engine/")):
        return True
    if not name.startswith(_GAME):
        return False
    relative = name[len(_GAME):]
    target = lookup.get(relative + ".uasset")
    return relative in assets or bool(target and target[2] == MOUNT)
