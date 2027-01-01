# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Distinguish Windows host-path aliases from file redirection.

Asset-relative names are case-sensitive even on Windows. A legitimate 8.3
spelling of an existing host ancestor is not a symlink, junction or alternate
asset name. Keep the filename check strict and accept only aliases Windows
itself reports; never resolve a link and then authorise its target.
"""
import os
from pathlib import Path
import stat


def _plain(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return True  # a not-yet-created target still needs safe ancestors
    return not (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _normal_prefix(path):
    # Extended drive and UNC spellings describe the same path, not a new target.
    value = str(path)
    if os.name == "nt":
        if value.lower().startswith("\\\\?\\unc\\"):
            return Path("\\\\" + value[8:])
        if value.startswith("\\\\?\\") and len(value) > 6 and value[5:7] == ":\\":
            return Path(value[4:])
    return path


def _short_name(path):
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    return Path(buffer.value).name if 0 < length < len(buffer) else None


def ordinary_location(path, *, exact=True, host_root=None):
    """Check the path without permitting redirects or a differently named asset.

    On Windows, compare a genuine short alias only in the explicitly supplied
    host root or its ancestors. Asset-relative folders and files retain
    their exact names. A missing leaf is permitted for callers preparing a new
    file; callers must separately enforce type, identity and hardlink checks.
    """
    original = Path(path)
    if not original.is_absolute() or ".." in original.parts:
        return False
    try:
        resolved = _normal_prefix(original.resolve())
        path = _normal_prefix(original)
        if not _plain(original):
            return False
        matches = str(path) == str(resolved) if exact else path == resolved
        if matches:
            return True
        if os.name != "nt" or host_root is None or len(path.parts) != len(resolved.parts):
            return False
        if path.anchor.casefold() != resolved.anchor.casefold():
            return False
        root = _normal_prefix(Path(host_root).resolve())
        if not resolved.is_relative_to(root):
            return False

        # Only a verified short-name spelling can explain a differing
        # component. Reject reparse points on the raw path before accepting it.
        if not all(_plain(parent) for parent in original.parents):
            return False
        prefix = Path(resolved.anchor)
        for i, (given, actual) in enumerate(zip(path.parts[1:], resolved.parts[1:]), 1):
            prefix /= actual
            if given == actual or not exact and given.casefold() == actual.casefold():
                continue
            if i >= len(root.parts):
                return False
            if given.casefold() == actual.casefold():
                continue
            alias = _short_name(prefix)
            if not alias or given.casefold() != alias.casefold():
                return False
        return True
    except (OSError, RuntimeError, ValueError):
        return False
