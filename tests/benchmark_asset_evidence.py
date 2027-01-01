# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in synthetic cache measurements. Run python tests/benchmark_asset_evidence.py.

The helpers can also surround an already configured local reader. No helper
configures an installation, reads a project or records paths or command lines.
"""
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
from functools import cache
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import threading
from time import perf_counter_ns
from unittest.mock import patch


def summary(ms):
    """Nearest-rank p95, including the maximum when there are only three runs."""
    values = sorted(ms)
    return dict(n=len(values), median=median(values), p95=values[math.ceil(.95 * len(values)) - 1],
                min=values[0], max=values[-1])


def cache_bytes(root):
    total = 0
    root = Path(root)
    if not root.is_symlink() and not root.is_junction():
        for folder, dirs, files in root.walk():
            dirs[:] = [d for d in dirs if not (folder / d).is_junction()]
            for name in files:
                path = folder / name
                if not path.is_symlink() and path.is_file():
                    total += path.stat().st_size
    return total


@contextmanager
def read_counts():
    """Count local parser, component, native pipe and extraction attempts.

    Count process starts on successful Popen. No per-request object from the
    observed application is retained after this context exits.
    """
    from atelier import hostos, import_server
    from atelier.handlers import costume_components
    import io_lib

    counts = Counter(dict.fromkeys(("tables", "directories", "headers", "packages", "other_chunks",
                                    "duplicate_package_reads", "builds", "native_requests",
                                    "unpack_calls", "unpack_inputs", "process_starts"), 0))
    seen = set()
    lock = threading.Lock()
    original = io_lib._read_chunk
    launch = subprocess.Popen.__init__
    run = hostos.run_exe

    def chunk(t, ucas_path, idx, tail_bytes):
        kind = t.chunk_ids[idx][-1] if 0 <= idx < t.entry_count else 0
        with lock:
            counts[{6: "headers", 1: "packages"}.get(kind, "other_chunks")] += 1
            if kind == 1:
                key = (str(ucas_path), idx)
                counts["duplicate_package_reads"] += int(key in seen)
                seen.add(key)
        return original(t, ucas_path, idx, tail_bytes)

    def process(*args, **kwargs):
        launch(*args, **kwargs)
        with lock:
            counts["process_starts"] += 1

    def tool(args, **kwargs):
        if "unpack" in args or "extract_iostore_legacy" in args:
            with lock:
                counts["unpack_calls"] += 1
                counts["unpack_inputs"] += args.count("--filter")
        return run(args, **kwargs)

    def counted(func, key):
        def invoke(*args, **kwargs):
            with lock:
                counts[key] += 1
            return func(*args, **kwargs)
        return invoke

    with ExitStack() as scope:
        for obj, attr, key in ((io_lib, "parse_toc", "tables"), (io_lib, "parse_dir_index", "directories"),
                               (import_server._Worker, "request", "native_requests"),
                               (costume_components, "stock_evidence", "builds")):
            if hasattr(obj, attr):  # Also measure a baseline predating stock_evidence.
                scope.enter_context(patch.object(obj, attr, counted(getattr(obj, attr), key)))
        scope.enter_context(patch.object(io_lib, "_read_chunk", chunk))
        scope.enter_context(patch.object(subprocess.Popen, "__init__", process))
        scope.enter_context(patch.object(hostos, "run_exe", tool))
        yield counts


@cache
def _memory_api():
    import ctypes
    from ctypes import wintypes

    class MemoryCounters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD),
                    ("peak", ctypes.c_size_t), ("current", ctypes.c_size_t),
                    ("quota_and_pagefile", ctypes.c_size_t * 6)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD)
    return kernel, MemoryCounters


def _tree_bytes(pid):
    """Sample the current Windows working set for the root and live children."""
    import ctypes
    from atelier.window_game import _kernel, _ProcessEntry

    children = defaultdict(list)
    handle = _kernel.CreateToolhelp32Snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        more = _kernel.Process32FirstW(handle, ctypes.byref(entry))
        while more:
            children[entry.th32ParentProcessID].append(entry.th32ProcessID)
            more = _kernel.Process32NextW(handle, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _kernel.CloseHandle(handle)

    kernel, MemoryCounters = _memory_api()
    memory = MemoryCounters()
    memory.size = ctypes.sizeof(memory)
    total = missed = 0
    pending = [pid]
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(children[current])
        process = kernel.OpenProcess(0x1000, False, current)  # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            if process and kernel.K32GetProcessMemoryInfo(process, ctypes.byref(memory), memory.size):
                total += memory.current
            else:
                missed += 1  # A child may have exited between enumeration and sampling.
        finally:
            if process:
                _kernel.CloseHandle(process)
    return total, missed


@contextmanager
def working_set(pid=None, interval=0.05):
    """Sample aggregate resident bytes on Windows. Short-lived peaks may be missed."""
    result = dict(peak_tree_bytes=None, samples=0, missed=0)
    if os.name != "nt":
        yield result
        return
    stop = threading.Event()

    def sample():
        try:
            total, missed = _tree_bytes(pid or os.getpid())
        except OSError:
            result["missed"] += 1
            return
        result["missed"] += missed
        if total:
            result["samples"] += 1
            result["peak_tree_bytes"] = max(result["peak_tree_bytes"] or 0, total)

    def monitor():
        while not stop.wait(interval):
            sample()

    sample()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield result
    finally:
        stop.set()
        thread.join()
        sample()


def _elapsed(start):
    return round((perf_counter_ns() - start) / 1e6, 4)


def _trial(start, number):
    # Import confines all Atelier paths, including the initial config, to
    # throwaway synthetic data before importing the reader.
    import test_asset_evidence_cache as fixture
    from atelier import asset_evidence as reader, jobs

    def lookup():
        result = reader.snapshot(fixture._SKIN, fixture._FORMS, generation=reader.generation())
        if result.outcome != "complete" or len(result.bindings) != 2:
            raise AssertionError("Expected both synthetic surfaces")
        return result

    def check_one_build(counts):
        if (counts["builds"] != 1 or counts["headers"] != 1 or not counts["packages"]
                or counts["duplicate_package_reads"]):
            raise AssertionError(f"Expected one build with one header read: {counts}")

    output = {"process_to_import_ms": _elapsed(start)}
    with fixture.stock() as root, working_set() as sample:
        reader.invalidate()
        with read_counts() as cold:
            start = perf_counter_ns()
            first = lookup()
            output["cold_ms"] = _elapsed(start)
        check_one_build(cold)
        size = cache_bytes(root / "_cache/asset-evidence")
        times = []
        with read_counts() as warm:
            for _ in range((7, 7, 6)[number]):
                start = perf_counter_ns()
                result = lookup()
                times.append(_elapsed(start))
                if result != first:
                    raise AssertionError("Changed stock result during a warm lookup")
        if any(warm[key] for key in ("builds", "headers", "packages", "unpack_calls", "native_requests")):
            raise AssertionError(f"Observed repeated extraction or scan: {warm}")
        if not size or cache_bytes(root / "_cache/asset-evidence") != size:
            raise AssertionError("Missing or growing warm cache")
        output.update(digest=fixture._digest(first), warm_ms=times, cold=cold, warm=warm,
                      cache_bytes=size, memory=sample)

    if number == 0:
        with fixture.stock(), read_counts() as parallel:
            reader.invalidate()
            replies = fixture.simultaneous(lookup)
            check_one_build(parallel)
            if len(replies) != 8 or any(row != first for row in replies):
                raise AssertionError("Inconsistent parallel snapshots")
            output["concurrent"] = dict(requests=len(replies), counts=parallel)
        with fixture.stock():
            reader.invalidate()
            start = perf_counter_ns()
            try:
                fixture.cancel_during_build(lookup)
            except jobs.Cancelled:
                output["cancelled_build_ms"] = _elapsed(start)
            else:
                raise AssertionError("Cancelled build completed")
            with read_counts() as retry:
                if lookup() != first or retry["builds"] != 1:
                    raise AssertionError("Retry reused a cancelled result")
    return output


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--sample":
        print(json.dumps(_trial(int(sys.argv[2]), int(sys.argv[3])), allow_nan=False))
        return
    if len(sys.argv) != 1:
        raise SystemExit(__doc__)
    runs = []
    for n in range(3):
        command = [sys.executable, "-B", __file__, "--sample", str(perf_counter_ns()), str(n)]
        runs.append(json.loads(subprocess.check_output(command, text=True, timeout=120)))
    if len({row["digest"] for row in runs}) != 1:
        raise AssertionError("Synthetic stock differs between fresh processes")
    print(json.dumps({
        "scope": "Synthetic IoStore snapshots. Component extraction simulated. OS cache uncontrolled.",
        "process_to_import_ms": summary(row["process_to_import_ms"] for row in runs),
        "cold_ms": summary(row["cold_ms"] for row in runs),
        "warm_ms": summary(ms for row in runs for ms in row["warm_ms"]),
        "runs": runs,
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
