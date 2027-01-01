# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve bank event hashes against Wwise asset names in the installed game."""
from collections import Counter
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
    return _resolved(events, _name_index(paks_dir, loose_names))


class ClipEvents(list):
    """Preserve all display names, even for shared playback containers."""

    def __init__(self, event_ids, names, counts):
        # A named event that triggers one recording anchors its subtitle.
        # Unnamed actions cannot supply text. Many recordings also have one
        # of those, alongside their exact, named dialogue event.
        self.has_direct_event = any(names.get(i) and counts[i] == 1 for i in event_ids)
        super().__init__(dict.fromkeys(names[i] for i in event_ids if names.get(i)))


def _resolved(events, names):
    counts = Counter(i for ids in events.values() for i in ids)
    return {int(mid): ClipEvents(ids, names, counts) for mid, ids in events.items()}


def batch_clip_names(hierarchies, version, *, paks_dir, loose_names):
    """Resolve independent HIRC tables without starting one process per bank."""
    tool = str(import_server.tool_path())
    if not hierarchies or not hostos.installed_tool(tool):
        return {}
    names = _name_index(paks_dir, loose_names)
    try:
        with tempfile.TemporaryDirectory(prefix="atelier-bank-events-") as tmp:
            for i, hierarchy in enumerate(hierarchies.values()):
                (Path(tmp) / f"{i}.bin").write_bytes(hierarchy)
            result = hostos.run_exe([tool, "bank-events", str(version), tmp],
                                    capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            batches = json.loads(result.stdout)
            return {key: _resolved(batches[str(i)], names) for i, key in enumerate(hierarchies)
                    if batches.get(str(i)) is not None}
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return {}

    # Existing installations can still search with a single-bank helper.
    resolved = {}
    for key, hierarchy in hierarchies.items():
        try:
            resolved[key] = _resolved(_read_hierarchy(tool, version, hierarchy), names)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            continue
    return resolved
