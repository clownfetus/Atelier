# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, json, threading
from atelier.config import _CACHE

_PATH = os.path.join(_CACHE, "extracted_assets.json")
EXTRACTION_VERSION = 2
_lock = threading.Lock()
_data: dict = {}   # game_rel → {cache_path, pak, pfx}
_names: dict = {}  # basename.lower() → game_rel

def _rebuild():
    global _names
    _names = {os.path.basename(gr).lower(): gr for gr in _data}

def _load():
    global _data
    if os.path.exists(_PATH):
        try:
            with open(_PATH, encoding="utf-8") as f:
                _data = json.load(f)
        except Exception:
            _data = {}
    _rebuild()

def _save():
    from atelier.storage import atomic_json
    atomic_json(_PATH, _data)

_load()

def get(game_rel: str):
    return _data.get(game_rel) or _data.get(game_rel.lower())

def by_name(basename: str):
    """game_rel for basename (no ext, case-insensitive), or None."""
    return _names.get(basename.lower())

def cache_base(game_rel: str) -> str:
    """Extracted cache path (no ext) for game_rel, or empty string if not recorded."""
    e = get(game_rel)
    return e["cache_path"] if e else ""

def source_stamp(pak):
    """Fingerprint a container even when a game update keeps its filename."""
    if not pak:
        return None
    from atelier.config import PAKS
    stem = os.path.splitext(os.path.join(PAKS, pak))[0]
    stamp = []
    for ext in (".utoc", ".ucas"):
        try:
            info = os.stat(stem + ext)
            stamp.append([info.st_size, info.st_mtime_ns])
        except OSError:
            stamp.append(None)
    return stamp


def record(game_rel: str, cache_path: str, pak: str, pfx: str, *, extraction_version=EXTRACTION_VERSION):
    with _lock:
        _data[game_rel] = {"cache_path": os.path.abspath(cache_path), "pak": pak, "pfx": pfx,
                          "source_stamp": source_stamp(pak), "extraction_version": extraction_version}
        _names[os.path.basename(game_rel).lower()] = game_rel
        _save()

def mark(game_rel: str, **fields):
    """Merge extra fields into an existing entry, leaving cache_path/pak/pfx alone.

    Used for facts learned ABOUT a copy after it was extracted, which record() must not have to
    know about — currently only `mip_refreshed`, meaning "the paks claim an optional top mip for
    this asset and a re-extract still did not produce one, so stop asking".
    """
    with _lock:
        e = _data.get(game_rel) or _data.get(game_rel.lower())
        if not e:
            return
        e.update(fields)
        _save()


def record_many(entries):
    """entries: iterable of (game_rel, cache_path, pak, pfx)"""
    stamps = {}
    with _lock:
        for game_rel, cache_path, pak, pfx in entries:
            if pak not in stamps:
                stamps[pak] = source_stamp(pak)
            _data[game_rel] = {"cache_path": os.path.abspath(cache_path), "pak": pak, "pfx": pfx,
                              "source_stamp": stamps[pak], "extraction_version": EXTRACTION_VERSION}
            _names[os.path.basename(game_rel).lower()] = game_rel
        _save()

def clear():
    """Drop every entry, in memory AND on disk — the Reset Data path.

    routes.reset_data() deletes _CACHE wholesale, but this module keeps `_data` in memory and
    re-saves it on the next record()/remove(), which recreated extracted_assets.json full of
    entries pointing into the _cache/import tree that had just been deleted.
    """
    with _lock:
        _data.clear()
        _names.clear()
        try:
            if os.path.exists(_PATH): os.remove(_PATH)
        except OSError:
            pass


def remove(game_rel: str):
    with _lock:
        name_key = os.path.basename(game_rel).lower()
        removed  = _data.pop(game_rel, None) or _data.pop(game_rel.lower(), None)
        if removed and _names.get(name_key) in (game_rel, game_rel.lower()):
            _names.pop(name_key, None)
        _save()

def iter_skin(cid: str, skin_id: str):
    """Yield (game_rel, info) for extracted assets under Characters/{cid}/{skin_id}/."""
    pfx = f"characters/{cid.lower()}/{skin_id.lower()}/"
    with _lock:
        snapshot = list(_data.items())
    for gr, info in snapshot:
        if gr.lower().startswith(pfx):
            yield gr, info

def iter_prefix(prefix: str):
    """Yield (game_rel, info) for extracted assets with game_rel starting with prefix.
    Empty prefix yields all entries."""
    with _lock:
        snapshot = list(_data.items())
    if not prefix:
        yield from snapshot
        return
    p = prefix.lower().rstrip("/") + "/"
    for gr, info in snapshot:
        if gr.lower().startswith(p):
            yield gr, info
