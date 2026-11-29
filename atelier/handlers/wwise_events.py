"""Resolve bank event hashes against Wwise asset names in the installed game."""
from functools import lru_cache
import json
from pathlib import Path
import posixpath
import subprocess
import tempfile
import threading

from atelier import config, hostos, import_server

_names_lock = threading.Lock()
_names_index = None
_names_loose = ()
_names_by_hash = {}


def asset_name(path: str) -> str:
    path = path.replace("\\", "/").lstrip("/")
    low = path.casefold()
    if not low.endswith(".uasset") or "/wwise/assets/" not in "/" + low:
        return ""
    return posixpath.basename(path)[:-7]


def _event_hash(name: str) -> int:
    # Wwise FNV-1, using the asset stem as in XzoundWave's IndexEventNames.
    value = 2166136261
    for char in name.lower().encode("utf-8"):
        value = ((value * 16777619) & 0xffffffff) ^ char
    return value


def _name_index(paks_dir, loose_names):
    global _names_index, _names_loose, _names_by_hash
    entries = None
    if config.PAKS and Path(paks_dir or config.PAKS).resolve() == Path(config.PAKS).resolve():
        from atelier.index import ensure_index
        try:
            entries = ensure_index()
        except OSError:
            pass
    with _names_lock:
        if entries is _names_index and loose_names == _names_loose:
            return _names_by_hash

        names = {}
        def add(name):
            if not name:
                return
            event_id = _event_hash(name)
            previous = names.setdefault(event_id, name)
            if previous.casefold() != name.casefold():
                names[event_id] = ""  # Leave hash collisions unnamed.

        for name in loose_names:
            add(name)
        for path, _, _ in entries or ():
            add(asset_name(path))
        _names_index, _names_loose, _names_by_hash = entries, loose_names, names
        return names


@lru_cache(maxsize=16)
def _read_hierarchy(tool_path, version, hierarchy):
    with tempfile.TemporaryDirectory(prefix="atelier-bank-events-") as tmp:
        path = Path(tmp) / "hierarchy.bin"
        path.write_bytes(hierarchy)
        result = hostos.run_exe([tool_path, "bank-events", str(version), str(path)],
                                capture_output=True, text=True, timeout=25)
    if result.returncode != 0:
        raise ValueError("Could not read the Wwise bank events.")
    return json.loads(result.stdout)


def clip_names(chunks, version, *, paks_dir, loose_names) -> dict[int, list[str]]:
    hierarchy = next((chunk.payload for chunk in chunks if chunk.tag == b"HIRC"), b"")
    tool_path = str(import_server.tool_path())
    if not hierarchy or not hostos.installed_tool(tool_path):
        return {}
    try:
        events = _read_hierarchy(tool_path, version, hierarchy)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return {}
    if not events:
        return {}
    names = _name_index(paks_dir, loose_names)
    return {
        int(media_id): list(dict.fromkeys(names[event_id] for event_id in event_ids if names.get(event_id)))
        for media_id, event_ids in events.items()
    }
