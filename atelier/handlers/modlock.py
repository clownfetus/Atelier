# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Reads the SOFT mod-lock that older Atelier releases could write (a deterrent, NOT encryption).
Those releases appended a marker to a mod's .ucas: the literal tag `UE5SCO` + the password
REVERSED + `UE5SCO` again. Atelier no longer writes it, because the game now flags containers that
carry it. On unpack (open/repatch), Atelier still scans a mod's files for the tag; if present it
asks for the password, reverses the input, and compares it to the stored (reversed) code. Repatch
rebuilds the container from its assets, so a repatched copy never carries the marker."""
import os
from atelier import mod_archive, mod_inputs

TAG = b"UE5SCO"
_MAX_CODE_BYTES = 1024**2


def _rev(s):
    return s[::-1]


def _scan_bytes(b):
    """Return the stored CODE (reversed password) between the two tags, or None."""
    i = b.find(TAG)
    if i < 0:
        return None
    start = i + len(TAG)
    j = b.find(TAG, start, start + _MAX_CODE_BYTES + len(TAG))
    if j < start:
        return None
    try:
        return b[start:j].decode("utf-8")
    except UnicodeError:
        return None


def _scan_blocks(blocks):
    """Retain only a possible split tag or one bounded marker across reads."""
    tail = b''
    for block in blocks:
        data = tail + block
        start = data.find(TAG)
        if start < 0:
            tail = data[1 - len(TAG):]
            continue
        tail = data[start:]
        if tail.find(TAG, len(TAG)) >= 0 or len(tail) >= _MAX_CODE_BYTES + 2 * len(TAG):
            return _scan_bytes(tail)
    return None


def _scan_zip(zpath, budget):
    with mod_archive.open_zip(zpath, budget=budget) as archive:
        for entry in archive.infolist():
            if not entry.is_dir() and entry.filename.lower().endswith(mod_inputs.CONTAINERS):
                with archive.open(entry) as source:
                    code = _scan_blocks(budget.blocks(source, entry.file_size))
                if code:
                    return code
    return None


def lock_code(mod_source):
    """Scan a directory, ZIP or loose package using one aggregate budget."""
    mod_source = os.fspath(mod_source)
    if os.path.isdir(mod_source):
        paths = mod_inputs.folder_inputs(mod_source)
    elif mod_source.lower().endswith('.zip'):
        paths = [mod_source]
    else:
        base = os.path.splitext(mod_source)[0] if mod_source.lower().endswith(mod_inputs.CONTAINERS) else mod_source
        paths = [base + ext for ext in ('.ucas', '.utoc', '.pak') if os.path.isfile(base + ext)]
    budget = mod_archive.ImportBudget(mod_archive.MAX_EXPANDED_BYTES)
    for path in paths:
        if path.lower().endswith('.zip'):
            code = _scan_zip(path, budget)
        elif path.lower().endswith(mod_inputs.CONTAINERS):
            with open(path, 'rb') as source:
                size = os.fstat(source.fileno()).st_size
                budget.reserve(size)
                code = _scan_blocks(budget.blocks(source, size))
        else:
            continue
        if code:
            return code
    return None

def is_locked(mod_source):
    return lock_code(mod_source) is not None

def verify(entered, code):
    """User's design: reverse the entered password and match it to the stored code."""
    return bool(code) and _rev(entered or "") == code

def unlock(mod_source, entered):
    """True if `entered` opens the mod (or the mod isn't locked at all)."""
    code = lock_code(mod_source)
    return code is None or verify(entered, code)
