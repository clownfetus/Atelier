# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Settings that survive Reset data: backups and feature switches.

Standard library only. They live in `<data folder>/_preferences/settings.json`. Reset data
removes named folders inside the data folder (assets, _cache, _logs, Tools/Mappings, the AES
key file) and empties mr_config.json; it leaves `_preferences` alone, so turning backups off or
pointing them at another folder is not undone by a reset. Keep `_preferences` out of
api_reset_data's list. Each channel (normal, experimental) has its own data folder and so its
own file. Sections are plain JSON objects; unknown keys are kept as written.
"""
import json
import os
import tempfile
import threading

FOLDER = "_preferences"
FILE = "settings.json"
_lock = threading.RLock()


def path(data_root):
    return os.path.join(data_root, FOLDER, FILE)


def _read_all(data_root):
    try:
        with open(path(data_root), encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read(data_root, section):
    with _lock:
        value = _read_all(data_root).get(section)
    return dict(value) if isinstance(value, dict) else {}


def write(data_root, section, value):
    """Replace one section atomically; a crash leaves the old file or the new one."""
    if not isinstance(value, dict):
        raise TypeError("settings section must be a dict")
    with _lock:
        data = _read_all(data_root)
        data[section] = value
        target = path(data_root)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=os.path.dirname(target))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
    return dict(value)
