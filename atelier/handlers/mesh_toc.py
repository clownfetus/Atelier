# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Lazy IoStore directory lookup for streamed mesh LOD recovery."""

import os
import sys
import threading

import io_lib
from atelier.config import PAKS
from atelier.index import _virtual_path
from atelier.inflight import key_lock

_toc_cache: dict = {}
_toc_lock = threading.Lock()
_toc_closed = False
_generation = 0


def _path_to_gr(raw):
    if not raw.lower().endswith('.uasset'):
        return None
    path, _ = _virtual_path(raw)
    return path[:-7] if path else None


def clear_toc_cache(*, closing=False):
    """Invalidate outstanding parses as well as cached entries on a path or key change."""
    global _generation, _toc_closed
    with _toc_lock:
        _generation += 1
        if closing:
            _toc_closed = True
        _toc_cache.clear()


def close_toc_cache():
    """Drop the parsed block tables before Python.NET repeatedly collects the heap."""
    clear_toc_cache(closing=True)


def _get_toc(cont_basename: str):
    """Read just the container selected by index_lookup and memoise misses."""
    with key_lock("mesh_toc", cont_basename):
        with _toc_lock:
            if _toc_closed:
                return None
            if cont_basename in _toc_cache:
                return _toc_cache[cont_basename]
            generation = _generation
            utoc = os.path.join(PAKS, cont_basename)
        entry = None
        if os.path.isfile(utoc):
            try:
                toc = io_lib.parse_toc(utoc)
                entries = io_lib.parse_dir_index(toc)
                toc.buf = None
                toc._dir = {gr.lower(): index for path, index in entries if (gr := _path_to_gr(path))}
                entry = (toc, utoc[:-5] + ".ucas")
            except Exception as error:
                print(f"  [warn] mesh directory {cont_basename}: {error}", file=sys.stderr, flush=True)
        with _toc_lock:
            if _toc_closed or _generation != generation:
                return None
            _toc_cache[cont_basename] = entry
            return entry
